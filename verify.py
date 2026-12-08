"""Reproduce the correctness checks for Milestones M1 and M2."""

from dataclasses import replace
from http import HTTPStatus
from http.client import HTTPConnection
import json
from pathlib import Path
from subprocess import run
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.parse import urlencode

from app import MarketplaceHandler, MarketplaceServer, fixture_with_scales
from benchmarks import load_report, run_benchmarks
from category_offline import CategoryPaths, SortedBlocks, category_evidence, mo_distinct, offline_evidence
from core import (
    FIXTURE_EXPECTED_IDS, FIXTURE_QUERY, Query, catalogue_csv, collision_demo,
    duplicate_report, event_trace, fixture_evidence, load_catalogue, make_events,
    oracle, parse_catalogue_csv, scan,
)
from ranges import Fenwick, LazySegmentTree, StockHistory
from substrings import SuffixArrayIndex, SuffixAutomataIndex, substring_evidence


ROOT = Path(__file__).resolve().parent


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


class ExactMilestoneTests(unittest.TestCase):
    def test_session_7_range_updates_and_boundaries(self):
        values = [3, 4, 1, 9, 2]
        point = Fenwick(values)
        point.add(0, 3)
        point.add(4, -1)
        self.assertEqual(point.sum(0, 5), 21)
        self.assertEqual(point.sum(4, 5), 1)
        self.assertEqual(point.sum(5, 5), 0)
        with self.assertRaises(ValueError):
            point.sum(-1, 5)

        intervals = LazySegmentTree(values)
        intervals.add(0, 5, 2)
        intervals.add(1, 4, -1)
        intervals.add(3, 3, 12)
        expected = [5, 5, 2, 10, 4]
        for left in range(6):
            for right in range(left, 6):
                with self.subTest(left=left, right=right):
                    self.assertEqual(intervals.sum(left, right), sum(expected[left:right]))

    def test_session_8_stocks_read_old_roots(self):
        history = StockHistory([4, 8, 2, 3])
        self.assertEqual(history.update(1, 4), 1)
        self.assertEqual(history.update(3, 10), 2)
        self.assertEqual([history.values(v) for v in range(3)],
                         [[4, 8, 2, 3], [4, 4, 2, 3], [4, 4, 2, 10]])
        self.assertEqual([history.sum(v, 1, 4) for v in range(3)], [13, 9, 16])
        self.assertEqual([history.node_count(v) for v in range(3)], [7, 10, 13])
        with self.assertRaises(ValueError):
            history.get(3, 0)

    def test_sessions_9_and_10_substrings_keep_document_boundaries(self):
        documents = [('right', 'banana'), ('left', 'bandana'), ('before', 'alpha'),
                     ('after', 'beta'), ('unicode', 'a\0🙂ß')]
        queries = {'ana': ['right', 'left'], 'band': ['left'], 'habe': [],
                   'missing': [], 'ANA': [], '\0🙂': ['unicode'], '': []}
        for index in (SuffixArrayIndex(documents), SuffixAutomataIndex(documents)):
            for pattern, expected in queries.items():
                with self.subTest(index=type(index).__name__, pattern=pattern):
                    self.assertEqual(index.search(pattern), expected)
        evidence = substring_evidence()
        self.assertTrue(evidence['verified'])
        self.assertEqual(evidence['suffix_array']['order'], [5, 3, 1, 0, 4, 2])
        self.assertEqual(evidence['suffix_array']['lcp'], [0, 1, 3, 0, 0, 2])
        self.assertEqual(evidence['dc3']['result'], evidence['suffix_array']['order'])
        self.assertEqual(evidence['automaton']['clones'], 3)

    def test_session_11_path_and_cut_link_evidence(self):
        paths = CategoryPaths({'R': None, 'A': 'R', 'B': 'R', 'C': 'A'},
                              {'R': 1, 'A': 4, 'B': 8, 'C': 16})
        path = paths.path('C', 'B')
        self.assertEqual(path['nodes'], ['C', 'A', 'R', 'B'])
        self.assertEqual(path['total'], 29)
        self.assertEqual(sum(right - left for left, right in path['segments']), 4)
        self.assertEqual(paths.path('A', 'A')['total'], 4)
        evidence = category_evidence()
        self.assertTrue(evidence['verified'])
        move = evidence['move']
        self.assertEqual((move['before_total'], move['after_total']), (31, 27))
        self.assertTrue(move['disconnected_after_cut'])
        self.assertTrue(move['cycle_rejected'])
        self.assertTrue(move['after_rejected_total_preserved'])

    def test_session_12_mo_and_sorted_block_results(self):
        events = ['A', 'C', 'B', 'A', 'D', 'B']
        batch = mo_distinct(events, [(1, 5), (0, 6), (3, 3), (5, 6), (0, 2)])
        self.assertEqual(batch['results'], [4, 4, 0, 1, 2])
        self.assertEqual(batch['naive_visits'], 13)
        self.assertEqual(batch['moves'], sum(row['moves'] for row in batch['trace']))
        blocks = SortedBlocks(events)
        self.assertEqual(blocks.count_le(1, 5, 'B'), 2)
        self.assertEqual(blocks.count_le(6, 6, 'Z'), 0)
        evidence = offline_evidence()
        self.assertTrue(evidence['verified'])
        self.assertEqual(evidence['mo']['results'], [6, 6, 6, 4, 6, 0, 1])
        self.assertEqual((evidence['mo']['moves'], evidence['mo']['naive_visits']), (53, 58))
        self.assertEqual(evidence['sorted_blocks']['count'], 8)

    def test_evidence_clis_regenerate_without_overwriting_capture(self):
        with TemporaryDirectory(prefix='marketplace-check-') as directory:
            target = Path(directory)
            jobs = (
                ('benchmarks.py', ['--sizes', '20', '100', '--trials', '3'], 'benchmark.json'),
                ('m2_evidence.py', [], 'm2.json'),
            )
            for script, flags, name in jobs:
                with self.subTest(script=script):
                    destination = target / name
                    completed = run([sys.executable, '-B', str(ROOT / script), *flags, '--output', str(destination)],
                                    cwd=target, capture_output=True, text=True, timeout=30)
                    self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
                    report = json.loads(destination.read_text(encoding='utf-8'))
                    if script == 'benchmarks.py':
                        self.assertEqual(report['settings']['sizes'], [20, 100])
                    else:
                        self.assertTrue(report['verified'])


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

    def request(self, path, payload=None, session='fixture-test-session'):
        data = None if payload is None else json.dumps(payload).encode('utf-8')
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

    def api(self, path, payload=None, session='fixture-test-session', status=HTTPStatus.OK):
        observed_status, body = self.request(path, payload, session)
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
        self.assertEqual(self.api('/api/import', {'csv': csv}), {'count': 2})
        invalid = self.api('/api/import', {'csv': 'unknown,fields\n1,2'}, status=HTTPStatus.BAD_REQUEST)
        self.assertIn('CSV header', invalid['error'])
        self.assertEqual(self.api('/api/catalogue?dataset=imported')['total'], 2)
        isolated = self.api('/api/catalogue?dataset=imported', session='a-different-browser-tab', status=HTTPStatus.BAD_REQUEST)
        self.assertIn('Upload the catalogue again', isolated['error'])

    def test_evidence_endpoints(self):
        self.assertTrue(self.api('/api/fixture')['passed'])
        self.assertTrue(self.api('/api/events?count=9')['verified'])
        self.assertTrue(self.api('/api/fingerprints?demo=1')['verified'])
        self.assertTrue(self.api('/api/benchmarks')['optimization']['result_ids_equal'])
        captured = json.loads((ROOT / 'evidence' / 'm2.json').read_text(encoding='utf-8'))
        self.assertTrue(captured['verified'])
        self.assertEqual(self.api('/api/exact/evidence'), captured)

    def test_snapshot_update_conflict_history_and_tab_isolation(self):
        session = 'm2-inventory-snapshot-tab'
        path = '/api/exact/inventory'
        fixture = self.api(path + '?dataset=20&start=1&end=3', session=session)
        self.assertEqual((fixture['version'], fixture['total']), (0, 24))
        write = {'dataset': '20', 'version': 0, 'generation': fixture['generation'], 'position': 1, 'stock': 0}
        self.assertEqual(self.api(path, write, session=session),
                         {'version': 1, 'position': 1, 'id': 'P00001', 'stock': 0})
        conflict = self.api(path, write, session=session, status=HTTPStatus.CONFLICT)
        self.assertIn('newer inventory version', conflict['error'])
        self.assertEqual(self.api(path, {**write, 'version': 1, 'position': 2, 'stock': 19}, session=session)['version'], 2)
        for version, expected in enumerate((24, 16, 30)):
            report = self.api(path + f'?dataset=20&start=1&end=3&version={version}', session=session)
            self.assertEqual((report['version'], report['latest'], report['total']), (version, 2, expected))
            self.assertTrue(report['verified'])
        latest = self.api('/api/catalogue?dataset=20&stock=1', session=session)
        historical = self.api('/api/catalogue?dataset=20&stock=1&version=0', session=session)
        self.assertEqual(latest['version'], 2)
        self.assertEqual(latest['result_count'], historical['result_count'] - 1)
        self.assertEqual(latest['products'][0]['id'], 'P00002')
        self.assertEqual(historical['products'][0]['id'], 'P00001')
        isolated = self.api(path + '?dataset=20&start=1&end=3', session='m2-second-isolation-tab')
        self.assertEqual((isolated['latest'], isolated['total']), (0, 24))
        self.assertNotEqual(fixture['generation'], isolated['generation'])

    def test_exact_range_labs_apply_updates_and_allow_empty_queries(self):
        path = '/api/exact/aggregate'
        sales = self.api(path, {'dataset': '20', 'lab': 'sales', 'start': 3, 'end': 9,
                                'updates': [{'position': 3, 'delta': 2}, {'position': 9, 'delta': 8},
                                            {'position': 10, 'delta': 4}]}, session='m2-range-lab-tab')
        self.assertEqual(sales['total'], sales['before'] + 10)
        self.assertTrue(sales['verified'])
        stock = self.api(path, {'dataset': '20', 'lab': 'stock', 'start': 1, 'end': 5,
                                'updates': [{'start': 1, 'end': 3, 'delta': 2},
                                            {'start': 3, 'end': 5, 'delta': 4}]}, session='m2-range-lab-tab')
        self.assertEqual((stock['before'], stock['total']), (40, 58))
        self.assertEqual(stock['values'], [10, 7, 17, 18, 6])
        self.assertTrue(stock['verified'])
        empty = self.api(path, {'dataset': '20', 'lab': 'stock', 'start': 21, 'end': 20},
                         session='m2-range-lab-tab')
        self.assertEqual((empty['before'], empty['total'], empty['values']), (0, 0, []))

    def test_exact_substring_adapters(self):
        prefix = '/api/exact/substring?'
        for method in ('suffix_array', 'automaton', 'scan'):
            params = {'dataset': '20', 'pattern': 'Lightweight laptop for programming', 'method': method}
            result = self.api(prefix + urlencode(params))
            self.assertEqual(result['count'], 2)
            self.assertEqual([row['id'] for row in result['matches']], ['P00001', 'P00006'])
            self.assertTrue(result['verified'])
            absent = self.api(prefix + urlencode({**params, 'pattern': 'LIGHTWEIGHT'}))
            self.assertEqual(absent['count'], 0)

    def test_exact_category_move_and_cycle_rejection(self):
        session = 'm2-dynamic-category-tab'
        path = '/api/exact/category'
        params = {'dataset': '20', 'from': 'Laptops', 'to': 'Audio'}
        before = self.api(path + '?' + urlencode(params), session=session)
        self.assertEqual(before['nodes'], ['Laptops', 'Computing', 'Marketplace', 'Peripherals', 'Audio'])
        self.assertEqual(before['total'], 69)
        move = {**params, 'generation': before['generation']}
        after = self.api(path, {**move, 'child': 'Audio', 'parent': 'Computing'}, session=session)
        self.assertEqual(after['nodes'], ['Laptops', 'Computing', 'Audio'])
        self.assertTrue(after['verified'])
        self.assertEqual(after['total'], 69)
        invalid = self.api(path, {**move, 'child': 'Computing', 'parent': 'Audio'},
                           session=session, status=HTTPStatus.BAD_REQUEST)
        self.assertIn('cycle', invalid['error'])
        unchanged = self.api(path + '?' + urlencode(params), session=session)
        self.assertEqual(unchanged['parents'], after['parents'])

    def test_replacing_import_rejects_stale_writes_and_keeps_large_totals_exact(self):
        session = 'm2-import-write-guard'
        inventory = '/api/exact/inventory'
        category = '/api/exact/category'
        dataset = {'dataset': 'imported'}
        sample = load_catalogue(20)
        self.api('/api/import', {'csv': catalogue_csv(sample)}, session=session)
        before = self.api(inventory + '?dataset=imported', session=session)
        count = 9_010
        stock = 999_999_999_999
        products = [replace(sample[0], id=f'X{index}', stock=stock) for index in range(count)]
        self.api('/api/import', {'csv': catalogue_csv(products)}, session=session)
        for path, update in ((inventory, {'position': 1, 'stock': 2, 'version': 0}),
                             (category, {'child': 'Laptops', 'parent': 'Marketplace'})):
            self.api(path, {**dataset, **update, 'generation': before['generation']},
                     session=session, status=HTTPStatus.CONFLICT)
        after = self.api(inventory + f'?dataset=imported&end={count}', session=session)
        self.assertEqual((after['version'], after['total'], after['expected']), (0, str(count * stock), str(count * stock)))
        self.assertTrue(after['verified'])

    def test_exact_offline_range_batch_and_sorted_threshold(self):
        intervals = [[3, 8], [1, 10], [11, 10], [10, 10], [1, 2]]
        threshold = 'P00006'
        result = self.api('/api/exact/offline', {'dataset': '20', 'count': 10, 'intervals': intervals,
                                                'threshold': threshold})
        ids = [row['product_id'] for row in result['events']]
        self.assertEqual(len(ids), 10)
        expected = [len(set(ids[start - 1:end])) for start, end in intervals]
        self.assertEqual(result['results'], expected)
        self.assertEqual(result['results'][2:4], [0, 1])
        self.assertEqual(result['naive_visits'], 19)
        self.assertTrue(result['verified'])
        self.assertEqual(result['sorted']['count'], sum(product <= threshold for product in ids[2:8]))
        self.assertTrue(result['sorted']['verified'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
