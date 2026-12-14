"""Reproduce the correctness checks for Milestones M1 through M3."""

from collections import Counter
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
from membership import BloomFilter, HyperLogLog, membership_evidence, membership_report, visitor_report
from near_duplicates import duplicate_fixture, near_duplicate_report, word_shingles
from probabilistic import replay
from ranges import Fenwick, LazySegmentTree, StockHistory
from sketches import CountMinSketch, TDigest, frequency_evidence, heavy_hitter_report, latency_report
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
                ('m3_evidence.py', [], 'm3.json'),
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


class ProbabilisticMilestoneTests(unittest.TestCase):
    def test_session_13_false_positives_still_use_exact_membership(self):
        known = [f'P{index:04}' for index in range(100)]
        absent = [f'New-{index:04}' for index in range(1000)]
        report = membership_report(known, [*known, *absent], target_fpr=0.2)
        self.assertTrue(report['verified'])
        self.assertEqual((report['expected_positives'], report['true_positives'], report['false_negatives']), (100, 100, 0))
        self.assertEqual(report['exact_checks'], 100 + report['false_positives'])
        self.assertEqual(report['true_negatives'], report['saved_checks'])
        self.assertEqual(report['observed_fpr'], report['false_positives'] / len(absent))
        self.assertGreater(report['false_positives'], 0)
        self.assertLessEqual(report['expected_fpr'], 0.2)
        self.assertEqual(report['memory_bytes'], (report['bits'] + 7) // 8)
        self.assertTrue(membership_evidence()['verified'])
        with self.assertRaises(ValueError):
            BloomFilter(0)

    def test_session_14_cardinality_repeat_and_merge(self):
        ids = ['visitor-' + str(index) for index in range(640)]
        events = [*ids, *ids[::2], *ids[::3]]
        report = visitor_report(iter(events), precision=10, seed=5)
        self.assertEqual(report, visitor_report(events, precision=10, seed=5))
        self.assertEqual((report['exact'], report['registers'], report['memory_bytes']), (len(set(events)), 1024, 1024))
        self.assertAlmostEqual(report['relative_error'], abs(report['estimate'] - 640) / 640)
        self.assertTrue(report['merge_matches'])
        self.assertTrue(report['verified'])
        tiny = HyperLogLog(4, 5)
        self.assertEqual(tiny.estimate(), 0)
        tiny.add(ids[0])
        once = tiny.estimate()
        for _ in range(12):
            tiny.add(ids[0])
        self.assertEqual(tiny.estimate(), once)
        self.assertLess(abs(once - 1), 0.1)
        for other in (HyperLogLog(5, 5), HyperLogLog(4, 8)):
            with self.assertRaises(ValueError):
                tiny.merge(other)

    def test_session_15_frequency_collision_and_nonnegative_update(self):
        report = frequency_evidence()['collision']
        probe = report['probe']
        self.assertTrue(report['verified'])
        self.assertEqual((probe['exact'], probe['estimate'], probe['error']), (1, 101, 100))
        self.assertEqual(report['trace'][0]['columns'], report['trace'][1]['columns'])
        sketch = CountMinSketch()
        sketch.add('laptop', 4)
        with self.assertRaises(ValueError):
            sketch.add('laptop', -1)
        self.assertEqual((sketch.estimate('laptop'), sketch.total), (4, 4))

    def test_session_16_latency_reference_and_bounded_digest_buffer(self):
        values = [1, 1, 2, 3, 8, 50, 100]
        latency = latency_report(iter(values), compression=50)
        self.assertTrue(latency['verified'])
        self.assertEqual([row['label'] for row in latency['rows']], ['p50', 'p95', 'p99'])
        for row, expected in zip(latency['rows'], (3, 85, 97)):
            self.assertAlmostEqual(row['exact'], expected)
            self.assertAlmostEqual(row['estimate'], expected)
        many = latency_report((float(value) for value in range(2000)), compression=15)
        self.assertTrue(many['verified'])
        self.assertEqual(many['total'], 2000)
        self.assertLess(many['centroids'], many['total'])
        self.assertLessEqual(many['peak_buffer'], many['buffer_limit'])
        digest = TDigest()
        for value in values:
            digest.add(value)
        self.assertEqual((digest.quantile(0), digest.quantile(1)), (1, 100))
        with self.assertRaises(ValueError):
            digest.add(float('nan'))

    def test_session_17_duplicate_candidates_pass_independent_jaccard(self):
        fixture = duplicate_fixture()
        documents = [(row['id'], row['description']) for row in fixture['documents']]
        threshold = 0.55
        report = near_duplicate_report(documents, threshold=threshold, distance=64)
        self.assertTrue(report['verified'])
        by_pair = {(row['left'], row['right']): row for row in report['pairs']}
        for label in fixture['labels']:
            pair = by_pair[label['left'], label['right']]
            exact = label['shared'] / label['union']
            self.assertAlmostEqual(pair['similarity'], exact)
            self.assertEqual(pair['accepted'], exact >= threshold)
        self.assertEqual(report['methods']['simhash']['candidates'], 28)
        self.assertGreater(report['methods']['simhash']['false_positives'], 0)
        self.assertEqual(report['methods']['simhash']['misses'], 0)
        self.assertEqual(word_shingles('Ｆａｓｔ USB, Cable'), {('fast', 'usb'), ('usb', 'cable')})

    def test_session_18_heavy_hitter_bounds_and_traces(self):
        items = list('ABACDAEAFBA')
        exact = Counter(items)
        report = heavy_hitter_report(items, counters=2)
        self.assertTrue(report['verified'])
        self.assertEqual(report['exact'][0], {'key': 'A', 'exact': 5})
        for method, direction, action in (('misra_gries', -1, 'decrement'), ('space_saving', 1, 'replace')):
            candidate = report[method]
            self.assertLessEqual(candidate['retained'], 2)
            self.assertEqual(candidate['trace'][0]['action'], action)
            self.assertIn('A', {row['key'] for row in candidate['rows']})
            for row in candidate['rows']:
                self.assertEqual(row['exact'], exact[row['key']])
                excess = direction * (row['estimate'] - exact[row['key']])
                self.assertLessEqual(0, excess)
                self.assertLessEqual(excess, row['error_bound'])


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

    def test_probabilistic_replay_reports_independent_exact_references(self):
        path = '/api/probabilistic/analytics?dataset=20&count=750&seed=61&precision=7&compression=25'
        result = self.api(path)
        self.assertEqual(result, self.api(path))
        self.assertTrue(result['verified'])
        self.assertEqual((result['milestone'], result['count'], result['catalogue_size']), ('M3', 750, 20))
        replayed = replay(tuple(product.id for product in load_catalogue(20)), 750, 61)
        self.assertEqual(result['visitors']['exact'], len(set(replayed.visitors)))
        self.assertTrue(result['visitors']['merge_matches'])

        query_counts = Counter(replayed.queries)
        frequency = result['frequency']
        self.assertEqual((frequency['distinct'], frequency['total']), (len(query_counts), 750))
        for row in [frequency['probe'], *frequency['rows']]:
            self.assertEqual(row['exact'], query_counts[row['key']])
            self.assertLessEqual(row['exact'], row['estimate'])

        ordered = sorted(replayed.latencies)
        latencies = result['latency']['rows']
        for row in latencies:
            rank = row['quantile'] * (len(ordered) - 1)
            left = int(rank)
            expected = ordered[left] + (ordered[left + 1] - ordered[left]) * (rank - left)
            self.assertAlmostEqual(row['exact'], expected)
            self.assertLessEqual(ordered[0], row['estimate'])
            self.assertLessEqual(row['estimate'], ordered[-1])
        self.assertEqual(sorted(row['estimate'] for row in latencies), [row['estimate'] for row in latencies])
        views = Counter(replayed.products)
        heavy = result['heavy_hitters']
        for row in heavy['exact']:
            self.assertEqual(row['exact'], views[row['key']])
            self.assertIn(row['key'], result['titles'])
        for method in ('misra_gries', 'space_saving'):
            self.assertTrue(heavy[method]['verified'])

    def test_probabilistic_membership_and_bloom_csv_gate(self):
        session = 'm3-membership-test-tab'
        rows = load_catalogue(20)[:3]
        self.assertEqual(self.api('/api/import', {'csv': catalogue_csv(rows)}, session=session), {'count': 3})
        controls = self.api('/api/probabilistic/membership?dataset=imported', session=session)
        self.assertEqual((controls['known'], controls['candidates'], controls['expected_positives']), (3, 1003, 3))
        self.assertEqual(controls['false_negatives'], 0)
        self.assertTrue(controls['verified'])
        for value, present in (('P00002', True), ('not-a-product', False)):
            with self.subTest(value=value):
                params = urlencode({'dataset': 'imported', 'candidate': value})
                result = self.api('/api/probabilistic/membership?' + params, session=session)
                self.assertEqual(result['results'][0]['known'], present)
                self.assertEqual(result['expected_positives'], int(present))
        invalid = self.api('/api/import', {'csv': catalogue_csv([*rows, rows[0]])}, session=session,
                           status=HTTPStatus.BAD_REQUEST)
        self.assertIn('repeated product ID', invalid['error'])
        self.assertEqual(self.api('/api/catalogue?dataset=imported', session=session)['total'], 3)

    def test_duplicate_review_handles_fixture_and_bounded_catalogue_slice(self):
        path = '/api/probabilistic/duplicates?'
        fixture = self.api(path + 'source=fixture&threshold=0.55&distance=64')
        self.assertEqual((fixture['source'], fixture['documents']), ('fixture', 8))
        self.assertTrue(fixture['verified'])
        self.assertGreater(fixture['methods']['simhash']['false_positives'], 0)
        self.assertTrue(all(row['similarity'] >= fixture['threshold'] for row in fixture['pairs'] if row['accepted']))
        sample = self.api(path + 'dataset=1000&source=catalogue&start=875')
        self.assertEqual((sample['start'], sample['end'], sample['documents']), (875, 994, 120))
        self.assertTrue(sample['verified'])
        end = self.api(path + 'dataset=20&source=catalogue&start=20')
        self.assertEqual((end['start'], end['end'], end['documents'], end['exact_pairs']), (20, 20, 1, 0))

    def test_probabilistic_routes_reject_out_of_range_settings(self):
        for suffix in ('analytics?count=0', 'analytics?seed=-1', 'analytics?precision=15',
                       'analytics?compression=201', 'analytics?epsilon=nan', 'analytics?delta=0',
                       'analytics?counters=31', 'membership?target=0', 'membership?target=inf',
                       'duplicates?threshold=.01', 'duplicates?distance=65', 'duplicates?source=other',
                       'duplicates?dataset=20&source=catalogue&start=21'):
            with self.subTest(suffix=suffix):
                result = self.api('/api/probabilistic/' + suffix, status=HTTPStatus.BAD_REQUEST)
                self.assertTrue(result['error'])
        self.api('/api/probabilistic/unknown', status=HTTPStatus.NOT_FOUND)

    def test_probabilistic_evidence_matches_capture(self):
        captured = json.loads((ROOT / 'evidence' / 'm3.json').read_text(encoding='utf-8'))
        self.assertEqual(captured['milestone'], 'M3')
        self.assertTrue(captured['verified'])
        for key in ('membership', 'visitors', 'frequency', 'latency', 'near_duplicates', 'heavy_hitters', 'catalogue_replay'):
            self.assertTrue(captured[key]['verified'], key)
        self.assertEqual(self.api('/api/probabilistic/evidence'), captured)


if __name__ == '__main__':
    unittest.main(verbosity=2)
