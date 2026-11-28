"""Loopback web interface for the Smart Marketplace M1 prototype."""

import argparse
from collections import OrderedDict
from dataclasses import asdict
from functools import lru_cache
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from benchmarks import load_report
from core import (
    FIXTURE_QUERY, Query, catalogue_csv, collision_demo, duplicate_report, event_trace,
    fixture_evidence, load_catalogue, make_events, oracle, parse_catalogue_csv,
    scan, scan_trace,
)


ROOT = Path(__file__).resolve().parent
DEMO_SIZES = (20, 1000, 12000)
PAGE_SIZE = 8
CSV_LIMIT = 8 * 1024 * 1024
IMPORT_LIMIT = 20000
STATIC = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/styles.css': ('styles.css', 'text/css; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
}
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
        self.imports = OrderedDict()
        self.import_lock = Lock()

    def get_import(self, session):
        with self.import_lock:
            products = self.imports[session]
            self.imports.move_to_end(session)
            return products

    def set_import(self, session, products):
        with self.import_lock:
            self.imports[session] = tuple(products)
            self.imports.move_to_end(session)
            if len(self.imports) > 12:
                self.imports.popitem(last=False)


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

    def products(self, params):
        dataset = params.get('dataset', '1000')
        if dataset == 'imported':
            try:
                return self.server.get_import(self.session())
            except KeyError:
                raise ValueError('This import has expired. Upload the catalogue again.') from None
        size = int(dataset)
        if size not in DEMO_SIZES:
            raise ValueError('Select a supported catalogue size.')
        return demo_catalogue(size)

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
            elif url.path == '/api/sample.csv':
                self.response(HTTPStatus.OK, catalogue_csv(demo_catalogue(20)).encode('utf-8'),
                              'text/csv; charset=utf-8', Content_Disposition='attachment; filename="sample-catalogue.csv"')
            else:
                self.json_response({'error': 'Page not found.'}, HTTPStatus.NOT_FOUND)
        except FileNotFoundError:
            self.json_response({'error': 'The benchmark report is unavailable. Run python benchmarks.py.'},
                               HTTPStatus.SERVICE_UNAVAILABLE)
        except (TypeError, ValueError) as error:
            self.json_response({'error': str(error)}, HTTPStatus.BAD_REQUEST)

    def do_POST(self):
        if self.path != '/api/import':
            self.json_response({'error': 'Page not found.'}, HTTPStatus.NOT_FOUND)
            return
        try:
            session = self.session()
            if self.headers.get_content_type() != 'application/json':
                raise ValueError('Expected a JSON request containing CSV text.')
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= CSV_LIMIT:
                raise ValueError('The import request must be smaller than 8 MB.')
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict) or not isinstance(payload.get('csv'), str):
                raise ValueError('Upload a valid UTF-8 CSV file.')
            products = parse_catalogue_csv(payload['csv'])
            if not 1 <= len(products) <= IMPORT_LIMIT:
                raise ValueError('Upload between 1 and 20,000 products.')
            self.server.set_import(session, products)
            self.json_response({'count': len(products)})
        except (TypeError, ValueError) as error:
            self.json_response({'error': str(error)}, HTTPStatus.BAD_REQUEST)

    def catalogue(self, params):
        products = self.products(params)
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
            'total': len(products), 'available': sum(product.stock > 0 for product in products),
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
        print(f'Smart Marketplace M1 is running at http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
