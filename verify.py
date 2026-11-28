"""Reproduce the correctness checks for Milestone M1."""

from dataclasses import replace
from http import HTTPStatus
from http.client import HTTPConnection
import json
from threading import Thread
import unittest

from app import MarketplaceHandler, MarketplaceServer, fixture_with_scales
from benchmarks import load_report, run_benchmarks
from core import (
    FIXTURE_EXPECTED_IDS, FIXTURE_QUERY, Query, catalogue_csv, collision_demo,
    duplicate_report, event_trace, fixture_evidence, load_catalogue, make_events,
    oracle, parse_catalogue_csv, scan,
)


class MilestoneTests(unittest.TestCase):
    def test_session_1_fixture_and_scales(self):
        fixture = fixture_evidence()
        self.assertTrue(fixture['passed'])
        self.assertEqual(fixture['observed_ids'], list(FIXTURE_EXPECTED_IDS))
        self.assertTrue({'P00005'}.issubset(fixture['observed_ids']))
        self.assertTrue({'P00006', 'P00010'}.isdisjoint(fixture['observed_ids']))
        self.assertEqual([(row['size'], row['matches'], row['checks'], row['blocks'], row['verified'])
                          for row in fixture_with_scales()['scales']],
                         [(20, 6, 38, 3, True), (1000, 125, 1482, 125, True),
                          (12000, 1334, 17609, 1500, True)])
        queries = (Query(), Query('Unknown'), Query('Audio', 0), FIXTURE_QUERY,
                   replace(FIXTURE_QUERY, text='LIGHTWEIGHT LAPTOP FOR PROGRAMMING'))
        for size in (0, 20, 1000, 12000):
            products = load_catalogue(size)
            for query in queries:
                with self.subTest(size=size, query=query):
                    self.assertEqual([product.id for product in scan(products, query)], oracle(products, query))

    def test_session_3_doubling_buffer(self):
        events = make_events(load_catalogue(20), 16)
        self.assertEqual(events, make_events(load_catalogue(20), 16))
        report = event_trace(events)
        self.assertTrue(report['verified'])
        self.assertEqual([row['copies'] for row in report['steps'][:9]], [0, 1, 2, 0, 4, 0, 0, 0, 8])
        self.assertEqual((report['final_capacity'], report['total_copies'], report['total_cost']), (16, 15, 31))
        self.assertEqual((report['max_actual_cost'], report['max_amortized_cost']), (9, 3))

    def test_session_4_actual_and_false_fingerprint_matches(self):
        demo = collision_demo()
        self.assertTrue(demo['verified'])
        self.assertEqual((demo['candidate_checks'], demo['naive_checks'], demo['collision_count']), (6, 10, 5))
        self.assertEqual([group['ids'] for group in demo['duplicate_groups']], [['P00001', 'P00006']])
        reports = [duplicate_report(load_catalogue(20), bits) for bits in (4, 8, 12)]
        self.assertEqual([report['candidate_checks'] for report in reports], [15, 5, 3])
        self.assertTrue(all(report['verified'] and report['exact_match_pairs'] == 2 for report in reports))

    def test_sessions_2_5_and_6_measure_exact_results(self):
        captured = load_report()
        self.assertEqual(captured['settings']['sizes'], [20, 1000, 12000])
        for evidence in (captured, run_benchmarks(sizes=(20, 100, 1000), trials=3)):
            for section in ('layout', 'milestone'):
                self.assertTrue(all(row['correctness'] for row in evidence[section]['rows']))
            profile = evidence['optimization']
            self.assertTrue(profile['result_ids_equal'])
            self.assertTrue(profile['before_profile'] and profile['after_profile'])

    def test_csv_contract(self):
        products = load_catalogue(20)
        products[0] = replace(products[0], description='Quoted "text", with\na newline and ₹')
        self.assertEqual(parse_catalogue_csv('\ufeff' + catalogue_csv(products)), products)
        with self.assertRaisesRegex(ValueError, 'repeated product ID'):
            parse_catalogue_csv(catalogue_csv([products[0], products[0]]))
        with self.assertRaisesRegex(ValueError, 'price'):
            parse_catalogue_csv(catalogue_csv([replace(products[0], price=-1)]))


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class QuietHandler(MarketplaceHandler):
            def log_message(self, *_args):
                pass

        cls.server = MarketplaceServer(('127.0.0.1', 0))
        cls.server.RequestHandlerClass = QuietHandler
        cls.worker = Thread(target=cls.server.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.worker.join()
        cls.server.server_close()

    def request(self, path, csv=None, session='fixture-test-session'):
        data = None if csv is None else json.dumps({'csv': csv}).encode('utf-8')
        connection = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            connection.request('GET' if data is None else 'POST', path, body=data, headers={
                'X-Market-Session': session,
                'Content-Type': 'application/json',
            })
            with connection.getresponse() as response:
                return response.status, response.read()
        finally:
            connection.close()

    def api(self, path, csv=None, session='fixture-test-session', status=HTTPStatus.OK):
        observed_status, body = self.request(path, csv, session)
        self.assertEqual(observed_status, status, body)
        return json.loads(body)

    def test_catalogue_search_sort_and_pagination(self):
        status, body = self.request('/')
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIn('Product catalogue', body.decode())
        match = self.api('/api/catalogue?dataset=20&category=Laptops&max_price=60000&stock=1&sort=price_asc')
        self.assertTrue(match['verified'])
        self.assertEqual(match['result_count'], 6)
        prices = [product['price'] for product in match['products']]
        self.assertEqual(prices, sorted(prices))
        self.assertEqual(prices[-1], 60000)
        second_page = self.api('/api/catalogue?dataset=20&page=2')
        self.assertEqual(second_page['products'][0]['id'], 'P00009')
        self.assertEqual(second_page['page_count'], 3)
        self.assertEqual(self.api('/api/catalogue?dataset=20&text=contoso')['result_count'], 0)

    def test_validated_import_does_not_replace_active_data_on_error(self):
        csv = catalogue_csv(load_catalogue(20)[:2])
        self.assertEqual(self.api('/api/import', csv), {'count': 2})
        invalid = self.api('/api/import', 'unknown,fields\n1,2', status=HTTPStatus.BAD_REQUEST)
        self.assertIn('CSV header', invalid['error'])
        self.assertEqual(self.api('/api/catalogue?dataset=imported')['total'], 2)
        isolated = self.api('/api/catalogue?dataset=imported', session='a-different-browser-tab', status=HTTPStatus.BAD_REQUEST)
        self.assertIn('Upload the catalogue again', isolated['error'])

    def test_evidence_endpoints(self):
        self.assertTrue(self.api('/api/fixture')['passed'])
        self.assertTrue(self.api('/api/events?count=9')['verified'])
        self.assertTrue(self.api('/api/fingerprints?demo=1')['verified'])
        self.assertTrue(self.api('/api/benchmarks')['optimization']['result_ids_equal'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
