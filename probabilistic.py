"""User-facing replay and review adapters for Milestone M3."""

from collections import namedtuple
from functools import lru_cache
from random import Random

from exact import whole
from membership import membership_report, visitor_report
from near_duplicates import duplicate_fixture, near_duplicate_report
from sketches import frequency_report, heavy_hitter_report, latency_report


SEARCH_TERMS = (
    'wireless headphones', 'running shoes', 'laptop stand', 'usb c cable',
    'gaming mouse', 'travel backpack', 'water bottle', 'desk lamp',
)
Replay = namedtuple('Replay', 'visitors queries latencies products')
SEED = 42
REVIEW_SIZE = 120


def decimal(value, name, minimum, maximum):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f'{name} must be a number.') from None
    if not minimum <= result <= maximum:
        raise ValueError(f'{name} must be between {minimum:g} and {maximum:g}.')
    return result


def replay(product_ids, count, seed):
    """Generate correlated synthetic searches, views, visitors and timings."""
    rng = Random(seed)
    head = product_ids[:min(6, len(product_ids))]
    visitor_pool = max(10, count // 3)
    visitors, queries, latencies, viewed = [], [], [], []
    for _ in range(count):
        visitors.append(f'U{rng.randrange(visitor_pool):05d}')
        if rng.random() < 0.78:
            queries.append(rng.choices(SEARCH_TERMS, (36, 23, 14, 9, 7, 5, 4, 2))[0])
        else:
            queries.append(f'model {rng.randrange(max(20, count // 8)):04d}')
        latency = 12 + rng.lognormvariate(3.5, .57)
        if rng.random() < .045:
            latency += rng.uniform(100, 420)
        latencies.append(round(latency, 3))
        if rng.random() < .75:
            viewed.append(rng.choices(head, range(len(head), 0, -1))[0])
        else:
            viewed.append(rng.choice(product_ids))
    return Replay(visitors, queries, latencies, viewed)


def analytics(products, params):
    count = whole(params.get('count', 5000), 'Events', 1, 20000)
    seed = whole(params.get('seed', SEED), 'Seed', 0, 2**31 - 1)
    precision = whole(params.get('precision', 8), 'Register precision', 4, 14)
    compression = whole(params.get('compression', 50), 'Compression', 10, 200)
    counters = whole(params.get('counters', 8), 'Heavy-hitter counters', 2, 30)
    epsilon = decimal(params.get('epsilon', .05), 'Epsilon', .005, .9)
    delta = decimal(params.get('delta', .05), 'Delta', .001, .9)
    probe = params.get('query', SEARCH_TERMS[0])
    if len(probe) > 100:
        raise ValueError('The query probe must be at most 100 characters.')
    stream = replay(tuple(product.id for product in products), count, seed)
    visitors = visitor_report(stream.visitors, precision=precision, seed=seed)
    frequency = frequency_report(stream.queries, epsilon=epsilon, delta=delta, seed=seed, probe=probe)
    latency = latency_report(stream.latencies, compression=compression)
    heavy = heavy_hitter_report(stream.products, counters=counters)
    candidate_ids = {row['key'] for row in heavy['exact']}
    for method in ('misra_gries', 'space_saving'):
        candidate_ids.update(row['key'] for row in heavy[method]['rows'])
    titles = {product.id: product.title for product in products if product.id in candidate_ids}
    return {'milestone': 'M3', 'count': count, 'seed': seed, 'catalogue_size': len(products),
            'visitors': visitors, 'frequency': frequency, 'latency': latency, 'heavy_hitters': heavy,
            'titles': titles, 'verified': all(report['verified'] for report in (visitors, frequency, latency, heavy))}


def membership(products, params):
    target = decimal(params.get('target', .01), 'Target false-positive rate', .001, .3)
    ids = tuple(product.id for product in products)
    probe = params.get('candidate', '').strip()
    if len(probe) > 200:
        raise ValueError('The product ID must be at most 200 characters.')
    if probe:
        return membership_report(ids, [probe], target_fpr=target, seed=SEED)
    return membership_report(ids, membership_probes(ids), target_fpr=target, seed=SEED)


def membership_probes(ids):
    known = set(ids)
    absent = []
    number = 0
    while len(absent) < 1000:
        item = f'INTAKE-{number:05d}'
        number += 1
        if item not in known:
            absent.append(item)
    # Mix known and absent entries at the front of the result preview.
    probes = list(ids[:min(10, len(ids))])
    sample = [item for pair in zip(probes, absent) for item in pair]
    return sample + absent[len(probes):]


@lru_cache(maxsize=8)
def fixture_review(threshold, distance):
    fixture = duplicate_fixture()
    documents = [(row['id'], row['description']) for row in fixture['documents']]
    return {'source': 'fixture', 'start': 1, 'end': len(documents), 'catalogue_size': len(documents),
            'labels': fixture['labels'], **near_duplicate_report(documents, threshold=threshold, distance=distance)}


def duplicates(products, params):
    source = params.get('source', 'fixture')
    threshold = decimal(params.get('threshold', .55), 'Jaccard threshold', .05, 1)
    distance = whole(params.get('distance', 12), 'Hamming threshold', 0, 64)
    if source == 'fixture':
        return fixture_review(threshold, distance)
    if source != 'catalogue':
        raise ValueError('Select the labelled fixture or the active catalogue.')
    start = whole(params.get('start', 1), 'First product position', 1, len(products))
    active = products[start - 1:start - 1 + REVIEW_SIZE]
    documents = [(product.id, product.description) for product in active]
    return {'source': 'catalogue', 'start': start, 'end': start + len(active) - 1, 'catalogue_size': len(products),
            'labels': [], **near_duplicate_report(documents, threshold=threshold, distance=distance)}
