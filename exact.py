"""State and exact-service adapters for Milestone M2."""

from collections import OrderedDict
from dataclasses import asdict, replace
from secrets import token_hex
from threading import RLock

from category_offline import CategoryPaths, SortedBlocks, catalogue_hierarchy, mo_distinct
from core import make_events
from ranges import Fenwick, LazySegmentTree, StockHistory
from substrings import SuffixArrayIndex, SuffixAutomataIndex, scan_substrings


class Conflict(ValueError):
    """A write was based on an expired catalogue or version."""


MAX_STOCK = 999_999_999_999
MAX_INDEX_CHARACTERS = 1_000_000
PREVIEW = 12
MAX_JSON_INTEGER = 2**53 - 1


def json_total(value):
    return value if abs(value) <= MAX_JSON_INTEGER else str(value)


def whole(value, name, minimum, maximum):
    if type(value) is int:
        result = value
    elif isinstance(value, str) and 1 <= len(value) <= 14 and value.removeprefix('-').isascii() and value.removeprefix('-').isdigit():
        result = int(value)
    else:
        raise ValueError(f'{name} must be a whole number.')
    if not minimum <= result <= maximum:
        raise ValueError(f'{name} must be between {minimum:,} and {maximum:,}.')
    return result


def bounds(params, size, start='start', end='end', preview=None):
    """Convert one-based inclusive intervals, including [k, k−1], to half-open."""
    left = whole(params.get(start, 1), start.capitalize(), 1, size + 1) - 1
    default_end = size if preview is None else min(size, left + preview)
    right = whole(params.get(end, default_end), end.capitalize(), 0, size)
    if right < left:
        raise ValueError('End must reach the start position. Use end = start − 1 for an empty range.')
    return left, right


class TextIndexes:
    def __init__(self):
        self.lock = RLock()
        self.products = None
        self.indexes = {}

    def search(self, products, needle, method):
        with self.lock:
            if self.products is not products:
                self.products = products
                self.indexes.clear()
            if method not in self.indexes:
                documents = [(product.id, product.description) for product in products]
                if sum(len(description) for _, description in documents) + len(documents) > MAX_INDEX_CHARACTERS:
                    raise ValueError('This catalogue is too large for the in-memory index. Select Direct scan.')
                build = SuffixArrayIndex if method == 'suffix_array' else SuffixAutomataIndex
                self.indexes[method] = build(documents)
            index = self.indexes[method]
            return index.search(needle), index.stats


class CatalogueWorkspace:
    def __init__(self, products):
        self.products = products
        self.lock = RLock()
        self.generation = token_hex(12)
        self.history = None
        self.parents = None

    def stock_history(self):
        if self.history is None:
            self.history = StockHistory([product.stock for product in self.products])
        return self.history

    def version(self, params):
        latest = self.history.latest if self.history is not None else 0
        return whole(params.get('version', latest), 'Version', 0, latest)

    def stocks(self, version):
        if self.history is None or version == 0:
            return [product.stock for product in self.products]
        return self.history.values(version)

    def catalogue(self, params):
        with self.lock:
            version = self.version(params)
            if version == 0:
                return self.products, version
            stocks = self.stocks(version)
            return [product if stock == product.stock else replace(product, stock=stock)
                    for product, stock in zip(self.products, stocks)], version

    def inventory(self, params):
        with self.lock:
            size = len(self.products)
            left, right = bounds(params, size, preview=PREVIEW)
            version = self.version(params)
            history = self.stock_history()
            total = history.sum(version, left, right)
            expected = sum(self.stocks(version)[left:right])
            rows = [dict(asdict(self.products[index]), position=index + 1, stock=history.get(version, index))
                    for index in range(left, min(right, left + PREVIEW))]
            return dict(size=size, version=version, latest=history.latest, generation=self.generation,
                        start=left + 1, end=right, total=json_total(total), expected=json_total(expected), verified=total == expected,
                        retained_nodes=history.node_count(), products=rows)

    def update(self, params):
        with self.lock:
            if params.get('generation') != self.generation:
                raise Conflict('This catalogue was replaced. Reload the snapshot before saving.')
            history = self.stock_history()
            base = whole(params.get('version'), 'Version', 0, MAX_STOCK)
            if base != history.latest:
                raise Conflict('A newer inventory version exists. Reload it before saving.')
            position = whole(params.get('position'), 'Position', 1, len(self.products))
            stock = whole(params.get('stock'), 'Stock', 0, MAX_STOCK)
            version = history.update(position - 1, stock)
            return dict(version=version, position=position, id=self.products[position - 1].id, stock=stock)

    def substring(self, params, indexes):
        with self.lock:
            version = self.version(params)
        needle = params.get('pattern', '')
        if not isinstance(needle, str) or not 1 <= len(needle) <= 200:
            raise ValueError('Enter a description substring with 1 to 200 characters.')
        documents = [(product.id, product.description) for product in self.products]
        expected = scan_substrings(documents, needle)
        method = params.get('method', 'suffix_array')
        if method == 'scan':
            result, stats = expected, {'documents': len(documents)}
        elif method in ('suffix_array', 'automaton'):
            result, stats = indexes.search(self.products, needle, method)
        else:
            raise ValueError('Choose a supported substring algorithm.')
        sample = set(result[:PREVIEW])
        with self.lock:
            matches = [dict(asdict(product), stock=product.stock if self.history is None else self.history.get(version, index))
                       for index, product in enumerate(self.products) if product.id in sample]
        return dict(version=version, method=method, pattern=needle, count=len(result),
                    stats=stats, verified=result == expected, matches=matches)

    def category(self, params, move=False):
        with self.lock:
            version = self.version(params)
            if self.parents is None:
                self.parents = catalogue_hierarchy({product.category for product in self.products})
            parents = self.parents
            movement = None
            if move:
                if params.get('generation') != self.generation:
                    raise Conflict('This catalogue was replaced. Reload the hierarchy before moving categories.')
                child, parent = params.get('child'), params.get('parent')
                if not isinstance(child, str) or not isinstance(parent, str) or child not in parents or parent not in parents:
                    raise ValueError('Select two nodes in the current hierarchy.')
                original = parents[child]
                if original is None:
                    raise ValueError('The hierarchy root cannot be moved.')
                ancestor = parent
                while ancestor is not None and ancestor != child:
                    ancestor = parents[ancestor]
                if ancestor == child:
                    raise ValueError('This move would create a category cycle.')
                parents = {**parents, child: parent}
                movement = dict(child=child, from_parent=original, to_parent=parent)

            weights = dict.fromkeys(parents, 0)
            root = next(node for node, parent in parents.items() if parent is None)
            for product, stock in zip(self.products, self.stocks(version)):
                weights[product.category] += stock
            start = params.get('from', min((product.category for product in self.products), key=str.casefold))
            end = params.get('to', root)
            if not isinstance(start, str) or not isinstance(end, str) or start not in parents or end not in parents:
                raise ValueError('Select two nodes in the current hierarchy.')
            path = CategoryPaths(parents, weights).path(start, end)
            if move:
                self.parents = parents
            return {**path, 'version': version, 'generation': self.generation,
                    'from': start, 'to': end, 'root': root, 'parents': parents, 'movement': movement,
                    'weights': {node: json_total(stock) for node, stock in weights.items()},
                    'total': json_total(path['total']), 'expected': json_total(path['expected'])}

    def aggregate(self, params):
        lab = params.get('lab')
        updates = params.get('updates', [])
        if not isinstance(updates, list) or len(updates) > 20 or any(not isinstance(row, dict) for row in updates):
            raise ValueError('Provide up to 20 range-lab updates.')
        if lab == 'sales':
            values = list(daily_sales(self.products))
            tree = Fenwick(values)
        elif lab == 'stock':
            with self.lock:
                values = self.stocks(self.version(params))
            tree = LazySegmentTree(values)
        else:
            raise ValueError('Choose sales or stock for the range lab.')
        size = len(values)
        left, right = bounds(params, size)
        before = tree.sum(left, right)
        for update in updates:
            delta = whole(update.get('delta'), 'Change', -MAX_STOCK, MAX_STOCK)
            if lab == 'sales':
                first = whole(update.get('position'), 'Day', 1, size) - 1
                last = first + 1
            else:
                first, last = bounds(update, size, 'start', 'end')
            values[first:last] = [value + delta for value in values[first:last]]
            if any(not 0 <= value <= MAX_STOCK for value in values[first:last]):
                raise ValueError('The adjustment would put a quantity outside the supported range.')
            if lab == 'sales':
                tree.add(first, delta)
            else:
                tree.add(first, last, delta)
        total = tree.sum(left, right)
        expected = sum(values[left:right])
        return dict(lab=lab, size=size, start=left + 1, end=right, before=json_total(before), total=json_total(total),
                    expected=json_total(expected), verified=total == expected, values=values[left:min(right, left + 14)])

    def offline(self, params):
        size = whole(params.get('count', 64), 'View events', 1, 512)
        events = view_events(self.products, size)
        raw = params.get('intervals')
        if not isinstance(raw, list) or not 1 <= len(raw) <= 500 or any(not isinstance(row, list) or len(row) != 2 for row in raw):
            raise ValueError('Provide 1 to 500 intervals as pairs of positions.')
        intervals = [bounds(dict(start=start, end=end), size) for start, end in raw]
        ids = [event.product_id for event in events]
        result = mo_distinct(ids, intervals)
        threshold = params.get('threshold', '') or ids[0]
        if not isinstance(threshold, str) or len(threshold) > 200:
            raise ValueError('The product ID threshold must contain no more than 200 characters.')
        left, right = intervals[0]
        blocks = SortedBlocks(ids)
        count = blocks.count_le(left, right, threshold)
        expected = sum(product_id <= threshold for product_id in ids[left:right])
        result.pop('trace', None)
        return {**result, 'intervals': raw, 'events': [asdict(event) for event in events[:PREVIEW]],
                'event_count': size, 'sorted': {'threshold': threshold, 'count': count, 'expected': expected,
                                                'verified': count == expected}}


class Workspaces:
    def __init__(self):
        self.lock = RLock()
        self.data = OrderedDict()
        self.indexes = TextIndexes()

    def get(self, session, dataset, products=None):
        with self.lock:
            key = (session, dataset)
            if key not in self.data:
                if products is None:
                    raise ValueError('This import has expired. Upload the catalogue again.')
                self.set(session, dataset, products)
            self.data.move_to_end(key)
            return self.data[key]

    def find(self, session, dataset):
        with self.lock:
            key = (session, dataset)
            workspace = self.data.get(key)
            if workspace is not None:
                self.data.move_to_end(key)
            return workspace

    def set(self, session, dataset, products):
        with self.lock:
            key = (session, dataset)
            self.data[key] = CatalogueWorkspace(products)
            self.data.move_to_end(key)
            if len(self.data) > 32:
                self.data.popitem(last=False)


def daily_sales(products):
    return tuple(sum(event.action == 'purchase' for event in make_events(products, 40, seed=42 + day))
                 for day in range(14))


def view_events(products, count):
    size = count * 3
    while True:
        views = [event for event in make_events(products, size) if event.action == 'view']
        if len(views) >= count:
            return views[:count]
        size *= 2
