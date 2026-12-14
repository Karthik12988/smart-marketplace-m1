"""Loopback web interface for the Smart Marketplace M3 prototype."""

import argparse
from dataclasses import asdict
from functools import lru_cache
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

from benchmarks import load_report
from core import (
    FIXTURE_QUERY, Query, catalogue_csv, collision_demo, duplicate_report, event_trace,
    fixture_evidence, load_catalogue, make_events, oracle, parse_catalogue_csv,
    scan, scan_trace,
)
from exact import Conflict, Workspaces
from membership import BloomFilter
from probabilistic import analytics, duplicates, membership


ROOT = Path(__file__).resolve().parent
DEMO_SIZES = (20, 1000, 12000)
PAGE_SIZE = 8
CSV_LIMIT = 8 * 1024 * 1024
IMPORT_LIMIT = 20000
STATIC = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/styles.css': ('styles.css', 'text/css; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
    '/exact.js': ('exact.js', 'text/javascript; charset=utf-8'),
    '/probabilistic.js': ('probabilistic.js', 'text/javascript; charset=utf-8'),
}
EXACT_GET = {'inventory', 'substring', 'category'}
EXACT_POST = {'inventory', 'category', 'aggregate', 'offline'}
PROBABILISTIC_GET = {'analytics': analytics, 'membership': membership, 'duplicates': duplicates}
SORT_KEYS = {
    'id': lambda product: product.id,
    'price_asc': lambda product: (product.price, product.id),
    'price_desc': lambda product: (-product.price, product.id),
    'stock': lambda product: (-product.stock, product.id),
    'title': lambda product: (product.title.casefold(), product.id),
}


@lru_cache(maxsize=len(DEMO_SIZES))
def demo_catalogue(size):
    return tuple(load_catalogue(size))


@lru_cache(maxsize=1)
def fixture_with_scales():
    evidence = fixture_evidence()
    scales = []
    for size in DEMO_SIZES:
        products = demo_catalogue(size)
        trace = scan_trace(products, FIXTURE_QUERY)
        scales.append({
            'size': size, 'matches': trace['match_count'], 'checks': trace['predicate_checks'],
            'blocks': trace['block_reads'], 'verified': trace['result_ids'] == oracle(products, FIXTURE_QUERY),
        })
    return {**evidence, 'scales': scales}


class MarketplaceServer(ThreadingHTTPServer):
    def __init__(self, address):
        super().__init__(address, MarketplaceHandler)
        self.workspaces = Workspaces()


class MarketplaceHandler(BaseHTTPRequestHandler):
    def response(self, status, body, content_type, **headers):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        for name, value in headers.items():
            self.send_header(name.replace('_', '-'), value)
        self.end_headers()
        self.wfile.write(body)

    def json_response(self, body, status=HTTPStatus.OK):
        self.response(status, json.dumps(body, ensure_ascii=False).encode('utf-8'),
                      'application/json; charset=utf-8')

    def session(self):
        token = self.headers.get('X-Market-Session', '')
        if not re.fullmatch(r'[a-zA-Z0-9_-]{16,64}', token):
            raise ValueError('Refresh this tab and try again.')
        return token

    def dataset(self, params):
        dataset = params.get('dataset', '1000')
        if dataset == 'imported':
            return 'imported', None
        if not isinstance(dataset, str) or dataset not in ('20', '1000', '12000'):
            raise ValueError('Select a supported catalogue size.')
        return dataset, demo_catalogue(int(dataset))

    def workspace(self, params):
        dataset, products = self.dataset(params)
        return self.server.workspaces.get(self.session(), dataset, products)

    def products(self, params):
        dataset, products = self.dataset(params)
        if dataset == 'imported':
            return self.server.workspaces.get(self.session(), dataset).products
        return products

    def do_GET(self):
        url = urlsplit(self.path)
        params = {key: values[-1] for key, values in parse_qs(url.query).items()}
        try:
            if url.path in STATIC:
                name, content_type = STATIC[url.path]
                self.response(HTTPStatus.OK, (ROOT / 'static' / name).read_bytes(), content_type)
            elif url.path == '/api/catalogue':
                self.catalogue(params)
            elif url.path == '/api/fixture':
                self.json_response(fixture_with_scales())
            elif url.path == '/api/events':
                self.events(params)
            elif url.path == '/api/fingerprints':
                self.fingerprints(params)
            elif url.path == '/api/benchmarks':
                self.json_response(load_report())
            elif url.path == '/api/exact/evidence':
                self.response(HTTPStatus.OK, (ROOT / 'evidence' / 'm2.json').read_bytes(),
                              'application/json; charset=utf-8')
            elif url.path == '/api/probabilistic/evidence':
                self.response(HTTPStatus.OK, (ROOT / 'evidence' / 'm3.json').read_bytes(),
                              'application/json; charset=utf-8')
            elif url.path.startswith('/api/probabilistic/'):
                service = PROBABILISTIC_GET.get(url.path.removeprefix('/api/probabilistic/'))
                if service is None:
                    self.json_response({'error': 'Page not found.'}, HTTPStatus.NOT_FOUND)
                else:
                    self.json_response(service(self.products(params), params))
            elif url.path.startswith('/api/exact/') and url.path.rsplit('/', 1)[1] in EXACT_GET:
                self.exact(url.path.rsplit('/', 1)[1], params)
            elif url.path == '/api/sample.csv':
                self.response(HTTPStatus.OK, catalogue_csv(demo_catalogue(20)).encode('utf-8'),
                              'text/csv; charset=utf-8', Content_Disposition='attachment; filename="sample-catalogue.csv"')
            else:
                self.json_response({'error': 'Page not found.'}, HTTPStatus.NOT_FOUND)
        except FileNotFoundError:
            self.json_response({'error': 'The evidence report is unavailable. See the README for the replay command.'},
                               HTTPStatus.SERVICE_UNAVAILABLE)
        except (TypeError, ValueError) as error:
            self.json_response({'error': str(error)}, HTTPStatus.BAD_REQUEST)

    def do_POST(self):
        route = self.path.removeprefix('/api/exact/')
        exact = self.path.startswith('/api/exact/') and route in EXACT_POST
        if self.path != '/api/import' and not exact:
            self.json_response({'error': 'Page not found.'}, HTTPStatus.NOT_FOUND)
            return
        try:
            session = self.session()
            if self.headers.get_content_type() != 'application/json':
                raise ValueError('Expected a JSON request.')
            length = int(self.headers.get('Content-Length', '0'))
            limit = 64 * 1024 if exact else CSV_LIMIT
            if not 0 < length <= limit:
                raise ValueError('The request body is empty or too large.')
            payload = json.loads(self.rfile.read(length))
            if exact:
                if not isinstance(payload, dict):
                    raise ValueError('Expected a JSON object.')
                self.exact(route, payload, update=True)
                return
            if not isinstance(payload, dict) or not isinstance(payload.get('csv'), str):
                raise ValueError('Upload a valid UTF-8 CSV file.')
            raw_csv = payload['csv']
            capacity = min(IMPORT_LIMIT, raw_csv.count('\n') + 1)
            products = parse_catalogue_csv(raw_csv, membership=BloomFilter(capacity, target_fpr=.01))
            if not 1 <= len(products) <= IMPORT_LIMIT:
                raise ValueError('Upload between 1 and 20,000 products.')
            self.server.workspaces.set(session, 'imported', tuple(products))
            self.json_response({'count': len(products)})
        except Conflict as error:
            self.json_response({'error': str(error)}, HTTPStatus.CONFLICT)
        except (TypeError, ValueError) as error:
            self.json_response({'error': str(error)}, HTTPStatus.BAD_REQUEST)

    def exact(self, route, params, update=False):
        if update and route in ('inventory', 'category'):
            with self.server.workspaces.lock:
                workspace = self.workspace(params)
                result = workspace.update(params) if route == 'inventory' else workspace.category(params, move=True)
            self.json_response(result)
            return

        workspace = self.workspace(params)
        if route == 'inventory':
            result = workspace.inventory(params)
        elif route == 'category':
            result = workspace.category(params)
        elif route == 'substring':
            result = workspace.substring(params, self.server.workspaces.indexes)
        elif route == 'aggregate':
            result = workspace.aggregate(params)
        else:
            result = workspace.offline(params)
        self.json_response(result)

    def catalogue(self, params):
        dataset, products = self.dataset(params)
        version = 0
        if dataset == 'imported':
            products, version = self.workspace(params).catalogue(params)
        elif self.headers.get('X-Market-Session'):
            workspace = self.server.workspaces.find(self.session(), dataset)
            if workspace is not None:
                products, version = workspace.catalogue(params)
            elif params.get('version', '0') != '0':
                raise ValueError('This catalogue has only its original version V0.')
        elif params.get('version', '0') != '0':
            raise ValueError('Send the browser session to query inventory history.')
        price = params.get('max_price')
        if price is not None and (not price.isdecimal() or len(price) > 12):
            raise ValueError('Enter a valid maximum price in whole rupees.')
        query = Query(params.get('category', ''), int(price) if price is not None else None,
                      params.get('stock') == '1', params.get('text', '').strip()[:200])
        sort = params.get('sort', 'id')
        if sort not in SORT_KEYS:
            raise ValueError('Select a supported sort order.')
        matches = scan(products, query)
        expected = oracle(products, query)
        result_ids = [product.id for product in matches]
        ordered = sorted(matches, key=SORT_KEYS[sort])
        page_count = max(1, (len(matches) + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(page_count, max(1, int(params.get('page', '1'))))
        offset = (page - 1) * PAGE_SIZE
        self.json_response({
            'total': len(products), 'available': sum(product.stock > 0 for product in products), 'version': version,
            'categories': sorted({product.category for product in products}, key=str.casefold),
            'result_count': len(matches), 'page': page, 'page_count': page_count, 'page_size': PAGE_SIZE,
            'verified': result_ids == expected, 'products': [asdict(product) for product in ordered[offset:offset + PAGE_SIZE]],
        })

    def events(self, params):
        count = int(params.get('count', '8'))
        if not 1 <= count <= 256:
            raise ValueError('Replay between 1 and 256 events.')
        events = make_events(self.products(params), count)
        self.json_response({'events': [asdict(event) for event in events], **event_trace(events)})

    def fingerprints(self, params):
        bits = int(params.get('bits', '12'))
        if not 1 <= bits <= 32:
            raise ValueError('Choose a fingerprint width from 1 to 32 bits.')
        if params.get('demo') == '1':
            report = collision_demo()
        else:
            products = self.products(params)
            if len(products) > 1000 and bits < 8:
                raise ValueError('Use at least 8 bits above 1,000 products, or try the collision demo.')
            report = duplicate_report(products, bits)
        self.json_response(report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    with MarketplaceServer(('127.0.0.1', args.port)) as server:
        print(f'Smart Marketplace M3 is running at http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
