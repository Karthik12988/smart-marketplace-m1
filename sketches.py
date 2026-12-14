"""Bounded frequency, latency and heavy-hitter summaries for Sessions 15, 16 and 18."""

from __future__ import annotations

from array import array
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from hashlib import blake2b
from heapq import merge
from math import asin, ceil, e, isfinite, log, pi
from operator import attrgetter
from random import Random
from sys import getsizeof


PREVIEW = 15
TRACE_PREVIEW = 12
MAX_COUNTERS = 2_000_000
MAX_COUNT = (1 << 64) - 1


def _retained_bytes(value, seen=None) -> int:
    """Python object-size estimate, counting shared referents once."""
    if seen is None:
        seen = set()
    identity = id(value)
    if identity in seen:
        return 0
    seen.add(identity)
    size = getsizeof(value)
    if isinstance(value, dict):
        for key, item in value.items():
            size += _retained_bytes(key, seen) + _retained_bytes(item, seen)
    elif isinstance(value, (list, tuple)):
        size += sum(_retained_bytes(item, seen) for item in value)
    elif isinstance(value, _Centroid):
        size += _retained_bytes(value.mean, seen) + _retained_bytes(value.weight, seen)
    return size


def _rank(counts) -> list[tuple[str, int]]:
    return sorted(counts.items(), key=lambda row: (-row[1], row[0]))


class CountMinSketch:
    """Point estimates for nonnegative integer updates, using keyed row hashes."""

    def __init__(self, epsilon: float = 0.05, delta: float = 0.05, seed: int = 42):
        if not 0 < epsilon < 1 or not 0 < delta < 1:
            raise ValueError('Choose epsilon and delta strictly between zero and one.')
        if type(seed) is not int or not 0 <= seed <= MAX_COUNT:
            raise ValueError('The seed must be an unsigned 64-bit integer.')
        self.depth = ceil(-log(delta))
        width = e / epsilon
        if width > MAX_COUNTERS // self.depth:
            raise ValueError('These error parameters require too many sketch counters.')
        self.width = ceil(width)
        self.total = 0
        self._keys = [seed.to_bytes(8, 'big') + row.to_bytes(4, 'big') for row in range(self.depth)]
        self._rows = [array('Q', [0]) * self.width for _ in range(self.depth)]

    def columns(self, key: str) -> tuple[int, ...]:
        data = key.encode('utf-8')
        return tuple(int.from_bytes(blake2b(data, key=row_key, digest_size=8).digest(), 'big') % self.width
                     for row_key in self._keys)

    def add(self, key: str, count: int = 1) -> None:
        if type(count) is not int or count < 0 or self.total + count > MAX_COUNT:
            raise ValueError('Count-Min updates must be nonnegative integers within the 64-bit counter limit.')
        for row, column in zip(self._rows, self.columns(key)):
            row[column] += count
        self.total += count

    def counters(self, key: str) -> tuple[int, ...]:
        return tuple(row[column] for row, column in zip(self._rows, self.columns(key)))

    def estimate(self, key: str) -> int:
        return min(self.counters(key))

    @property
    def memory_bytes(self) -> int:
        return getsizeof(self) + _retained_bytes(self._rows) + _retained_bytes(self._keys)


def frequency_report(queries: Iterable[str], epsilon: float = 0.05, delta: float = 0.05,
                     seed: int = 42, probe: str | None = None) -> dict:
    sketch = CountMinSketch(epsilon, delta, seed)
    exact = Counter()
    for query in queries:
        sketch.add(query)
        exact[query] += 1

    def estimate_row(key: str) -> dict:
        count = exact[key]
        estimate = sketch.estimate(key)
        return {'key': key, 'exact': count, 'estimate': estimate, 'error': estimate - count}

    rows = [estimate_row(key) for key, _ in _rank(exact)]
    probe_row = None if probe is None else estimate_row(probe)
    checked = rows if probe_row is None else [*rows, probe_row]
    bound = epsilon * sketch.total
    return {'verified': all(row['exact'] <= row['estimate'] <= sketch.total for row in checked),
            'total': sketch.total, 'distinct': len(exact), 'width': sketch.width, 'depth': sketch.depth,
            'epsilon': epsilon, 'delta': delta, 'seed': seed, 'error_bound': bound,
            'max_error': max((row['error'] for row in checked), default=0),
            'within_bound': sum(row['error'] <= bound for row in rows),
            'probe': probe_row, 'memory_bytes': sketch.memory_bytes, 'exact_memory_bytes': _retained_bytes(exact),
            'counter_bytes': sketch.width * sketch.depth * sketch._rows[0].itemsize, 'rows': rows[:PREVIEW]}


@dataclass(frozen=True, slots=True)
class _Centroid:
    mean: float
    weight: int


class TDigest:
    """Buffered t-digest with a tail-sensitive arcsine scale and weighted centroids."""

    def __init__(self, compression: int = 50):
        if type(compression) is not int or not 5 <= compression <= 1_000:
            raise ValueError('Compression must be a whole number from 5 to 1,000.')
        self.compression = compression
        self.buffer_limit = 4 * compression
        self.peak_buffer = 0
        self.length = 0
        self.minimum = float('inf')
        self.maximum = float('-inf')
        self._buffer: list[float] = []
        self._centroids: list[_Centroid] = []

    def add(self, value: float) -> None:
        value = float(value)
        if not isfinite(value):
            raise ValueError('The t-digest accepts finite measurements only.')
        self.length += 1
        self.minimum = min(self.minimum, value)
        self.maximum = max(self.maximum, value)
        self._buffer.append(value)
        self.peak_buffer = max(self.peak_buffer, len(self._buffer))
        if len(self._buffer) == self.buffer_limit:
            self.compress()

    def _scaled_rank(self, weight: int) -> float:
        return self.compression / pi * asin(2 * weight / self.length - 1)

    def compress(self) -> None:
        if not self._buffer:
            return
        buffer_centroids = (_Centroid(value, 1) for value in sorted(self._buffer))
        merged = iter(merge(self._centroids, buffer_centroids, key=attrgetter('mean')))
        result = []
        current = next(merged)
        weight_before = 0
        left_scale = self._scaled_rank(weight_before)
        for incoming in merged:
            combined_weight = current.weight + incoming.weight
            right_scale = self._scaled_rank(weight_before + combined_weight)
            if right_scale - left_scale <= 1:
                fraction = incoming.weight / combined_weight
                mean = _interpolate(current.mean, incoming.mean, fraction)
                current = _Centroid(mean, combined_weight)
            else:
                result.append(current)
                weight_before += current.weight
                left_scale = self._scaled_rank(weight_before)
                current = incoming
        result.append(current)
        self._centroids = result
        self._buffer.clear()

    def quantile(self, q: float) -> float:
        if not 0 <= q <= 1 or not self.length:
            raise ValueError('A quantile needs at least one measurement and a fraction from zero to one.')
        self.compress()
        if q == 0 or self.length == 1:
            return self.minimum
        if q == 1:
            return self.maximum

        rank = q * (self.length - 1)
        before = previous_position = 0
        previous_value = self.minimum
        for centroid in self._centroids:
            position = before + (centroid.weight - 1) / 2
            if rank <= position:
                fraction = (rank - previous_position) / (position - previous_position)
                return _interpolate(previous_value, centroid.mean, fraction)
            previous_position, previous_value = position, centroid.mean
            before += centroid.weight
        fraction = (rank - previous_position) / (self.length - 1 - previous_position)
        return _interpolate(previous_value, self.maximum, fraction)

    @property
    def centroid_count(self) -> int:
        self.compress()
        return len(self._centroids)

    @property
    def memory_bytes(self) -> int:
        self.compress()
        return getsizeof(self) + _retained_bytes(self._centroids) + _retained_bytes(self._buffer)


def _interpolate(left: float, right: float, fraction: float) -> float:
    if left == right:
        return left
    mean = left * (1 - fraction) + right * fraction
    return min(right, max(left, mean))


def _exact_quantile(ordered: Sequence[float], q: float) -> float:
    rank = q * (len(ordered) - 1)
    left = int(rank)
    right = min(left + 1, len(ordered) - 1)
    return _interpolate(ordered[left], ordered[right], rank - left)


def _rank_error(ordered: Sequence[float], estimate: float, q: float) -> float:
    if len(ordered) == 1:
        return 0.0
    maximum_rank = len(ordered) - 1
    target = q * maximum_rank
    first, past = bisect_left(ordered, estimate), bisect_right(ordered, estimate)
    if first < past:
        distance = max(first - target, target - (past - 1), 0)
    elif 0 < first < len(ordered):
        lo, hi = ordered[first - 1:first + 1]
        position = first - 1 + (estimate - lo) / (hi - lo)
        distance = abs(position - target)
    else:
        distance = abs(min(first, maximum_rank) - target)
    return distance / maximum_rank


def latency_report(values: Iterable[float], compression: int = 50) -> dict:
    digest = TDigest(compression)
    exact_values = []
    for value in values:
        reading = float(value)
        if reading < 0:
            raise ValueError('Latency measurements must be nonnegative.')
        digest.add(reading)
        exact_values.append(reading)
    exact_values.sort()
    rows = []
    if exact_values:
        for label, q in (('p50', 0.50), ('p95', 0.95), ('p99', 0.99)):
            estimate = digest.quantile(q)
            exact = _exact_quantile(exact_values, q)
            rows.append({'quantile': q, 'label': label, 'exact': exact, 'estimate': estimate,
                         'value_error': estimate - exact, 'rank_error': _rank_error(exact_values, estimate, q)})
    centroids = digest.centroid_count
    monotone = all(first['estimate'] <= second['estimate'] for first, second in zip(rows, rows[1:]))
    bounded = all(digest.minimum <= row['estimate'] <= digest.maximum for row in rows)
    retained_weight = sum(centroid.weight for centroid in digest._centroids)
    return {'verified': monotone and bounded and retained_weight == digest.length and centroids <= 2 * compression + 1,
            'total': digest.length, 'compression': compression, 'centroids': centroids,
            'memory_bytes': digest.memory_bytes, 'exact_memory_bytes': _retained_bytes(exact_values),
            'buffer_limit': digest.buffer_limit, 'peak_buffer': digest.peak_buffer,
            'mean': sum(value / digest.length for value in exact_values) if exact_values else None,
            'rows': rows}


def _check_capacity(counters: int) -> None:
    if type(counters) is not int or not 1 <= counters <= 1_024:
        raise ValueError('Choose a whole number of counters from 1 to 1,024.')


class MisraGries:
    def __init__(self, counters: int):
        _check_capacity(counters)
        self.capacity = counters
        self.counts: dict[str, int] = {}
        self.decrements = 0

    def add(self, key: str, trace: bool = False) -> dict | None:
        if key in self.counts or len(self.counts) < self.capacity:
            self.counts[key] = self.counts.get(key, 0) + 1
            return None
        self.decrements += 1
        removed = []
        for candidate, count in self.counts.items():
            if count == 1:
                removed.append(candidate)
            else:
                self.counts[candidate] = count - 1
        for candidate in removed:
            del self.counts[candidate]
        if trace:
            return {'action': 'decrement', 'removed': sorted(removed)[:PREVIEW],
                    'removed_count': len(removed), 'round': self.decrements,
                    'remaining': dict(_rank(self.counts)[:PREVIEW])}
        return None


class SpaceSaving:
    def __init__(self, counters: int):
        _check_capacity(counters)
        self.capacity = counters
        self.counters: dict[str, tuple[int, int]] = {}
        self.replacements = 0

    def add(self, key: str, trace: bool = False) -> dict | None:
        if key in self.counters:
            estimate, error = self.counters[key]
            self.counters[key] = (estimate + 1, error)
            return None
        if len(self.counters) < self.capacity:
            self.counters[key] = (1, 0)
            return None
        victim = min(self.counters, key=lambda candidate: (self.counters[candidate][0], candidate))
        estimate, _ = self.counters.pop(victim)
        self.counters[key] = (estimate + 1, estimate)
        self.replacements += 1
        if trace:
            return {'action': 'replace', 'evicted': victim, 'inherited': estimate,
                    'estimate': estimate + 1, 'error_bound': estimate}
        return None


def _candidate_report(exact, top, estimates, bounds, trace, threshold, memory_bytes, verified) -> dict:
    hits = len(top.intersection(estimates))
    missed = sorted(top - estimates.keys(), key=lambda key: (-exact[key], key))
    rows = [{'key': key, 'exact': exact[key], 'estimate': estimate,
             'error': estimate - exact[key], 'error_bound': bounds[key]} for key, estimate in _rank(estimates)]
    return {'verified': verified, 'retained': len(estimates), 'memory_bytes': memory_bytes,
            'recall': hits / len(top) if top else 1.0,
            'precision': hits / len(estimates) if estimates else float(not top),
            'missing': missed[:PREVIEW], 'missing_count': len(missed),
            'max_abs_error': max((abs(row['error']) for row in rows), default=0),
            'threshold': threshold, 'rows': rows[:PREVIEW], 'trace': trace}


def heavy_hitter_report(items: Iterable[str], counters: int = 8) -> dict:
    misra = MisraGries(counters)
    space = SpaceSaving(counters)
    exact = Counter()
    misra_trace, space_trace = [], []
    total = 0
    for total, key in enumerate(items, start=1):
        exact[key] += 1
        decrement = misra.add(key, len(misra_trace) < TRACE_PREVIEW)
        if decrement is not None:
            misra_trace.append({'position': total, 'key': key, **decrement})
        replacement = space.add(key, len(space_trace) < TRACE_PREVIEW)
        if replacement is not None:
            space_trace.append({'position': total, 'key': key, **replacement})

    ranked = _rank(exact)
    top = {key for key, _ in ranked[:counters]}
    mg_threshold = total / (counters + 1)
    mg_verified = sum(misra.counts.values()) + (counters + 1) * misra.decrements == total
    mg_verified &= (len(misra.counts) <= counters and
                    all(0 <= count - misra.counts.get(key, 0) <= misra.decrements for key, count in exact.items()) and
                    all(key in misra.counts for key, count in exact.items() if count > mg_threshold))
    misra_result = _candidate_report(exact, top, misra.counts, dict.fromkeys(misra.counts, misra.decrements),
                                     misra_trace, mg_threshold, _retained_bytes(misra.counts), bool(mg_verified))
    misra_result.update(decrements=misra.decrements, absent_error_bound=misra.decrements)

    space_estimates = {key: estimate for key, (estimate, _) in space.counters.items()}
    space_errors = {key: error for key, (_, error) in space.counters.items()}
    space_threshold = total / counters
    floor = min(space_estimates.values(), default=0) if len(space_estimates) == counters else 0
    space_verified = (len(space.counters) <= counters and sum(space_estimates.values()) == total and
                      all(0 <= estimate - exact[key] <= space_errors[key] for key, estimate in space_estimates.items()) and
                      all(count <= floor for key, count in exact.items() if key not in space_estimates) and
                      all(key in space.counters for key, count in exact.items() if count > space_threshold))
    space_result = _candidate_report(exact, top, space_estimates, space_errors, space_trace,
                                     space_threshold, _retained_bytes(space.counters), space_verified)
    space_result.update(replacements=space.replacements, absent_error_bound=floor)
    return {'verified': misra_result['verified'] and space_result['verified'], 'total': total,
            'distinct': len(exact), 'counters': counters, 'threshold': mg_threshold,
            'exact': [{'key': key, 'exact': count} for key, count in ranked[:PREVIEW]],
            'exact_memory_bytes': _retained_bytes(exact),
            'misra_gries': misra_result, 'space_saving': space_result}


def _skewed_stream(seed, count, common, prefix):
    rng = Random(seed)
    weights = tuple(range(len(common), 0, -1))
    return [rng.choices(common, weights=weights)[0] if rng.random() < 0.72
            else f'{prefix}{rng.randrange(600):04d}' for _ in range(count)]


def frequency_evidence() -> dict:
    eps, delta, seed = 0.95, 0.5, 42
    sketch = CountMinSketch(eps, delta, seed)
    common = 'gaming laptop'
    positions = sketch.columns(common)
    rare = next(key for index in range(1_000) if sketch.columns(key := f'rare query {index}') == positions)
    trace = []
    for key, count in ((common, 100), (rare, 1)):
        sketch.add(key, count)
        trace.append({'key': key, 'count': count, 'columns': list(sketch.columns(key)),
                      'counters': list(sketch.counters(key)), 'estimate': sketch.estimate(key)})
    collision = frequency_report([common] * 100 + [rare], eps, delta, seed, probe=rare)
    collision.update(trace=trace, verified=collision['verified'] and collision['probe']['error'] == 100)

    queries = _skewed_stream(seed, 4_096, ('laptop', 'phone', 'monitor', 'wireless headphones', 'USB-C hub'), 'query ')
    comparisons = [frequency_report(queries, eps, delta, seed) for eps, delta in
                   ((0.2, 0.1), (0.05, 0.1), (0.05, 0.01), (0.02, 0.01))]
    return {'verified': collision['verified'] and all(row['verified'] for row in comparisons),
            'collision': collision, 'comparisons': comparisons, 'seed': seed,
            'assumption': ('For each queried key, with independent uniform row hashes and nonnegative updates, '
                           'overestimation is at most epsilon times total updates with probability at least 1−delta. '
                           'The fixed seed is reproducible. Bound coverage here is empirical across observed keys.'),
            'memory_scope': 'Estimated Python retained storage of counter rows and their keys versus the exact count map.'}


def latency_evidence() -> dict:
    fixture = [1, 1, 2, 3, 8, 50, 100]
    known = latency_report(fixture, 50)
    expected = [3.0, 85.0, 97.0]
    known.update(values=fixture, expected=expected, verified=known['verified'] and
                 all(abs(row['exact'] - target) < 1e-9 and abs(row['value_error']) < 1e-9
                     for row, target in zip(known['rows'], expected)))
    seed = 1616
    rng = Random(seed)
    values = [round(rng.lognormvariate(5.7, 0.55) if rng.random() < 0.07 else rng.lognormvariate(3.2, 0.35), 2)
              for _ in range(4_096)]
    comparisons = [latency_report(values, compression) for compression in (15, 30, 60, 120)]
    return {'verified': known['verified'] and all(row['verified'] for row in comparisons),
            'fixture': known, 'comparisons': comparisons, 'seed': seed,
            'rank_convention': ('Exact quantiles use linear interpolation at q × (n−1). Rank error is the absolute '
                                'position error divided by n−1, with zero error inside an equivalent-value tie interval.'),
            'memory_scope': 'Estimated retained centroid and buffer storage after compression versus the full sorted list.',
            'assumption': 'These are empirical errors on seeded simulated latencies. The buffer has four slots per compression unit.'}


def heavy_hitter_evidence() -> dict:
    fixture = list('ABACDAEAFBA')
    traced = heavy_hitter_report(fixture, 2)
    traced.update(items=fixture, verified=(traced['verified'] and traced['misra_gries']['decrements'] == 3 and
                  traced['misra_gries']['rows'] == [{'key': 'A', 'exact': 5, 'estimate': 2, 'error': -3, 'error_bound': 3}] and
                  traced['space_saving']['rows'][0] == {'key': 'A', 'exact': 5, 'estimate': 6, 'error': 1, 'error_bound': 5}))
    seed = 1818
    items = _skewed_stream(seed, 4_096, ('P00001', 'P00005', 'P00010', 'P00033', 'P00035', 'P00048'), 'P01')
    comparisons = [heavy_hitter_report(items, counters) for counters in (4, 8, 16, 32)]
    return {'verified': traced['verified'] and all(row['verified'] for row in comparisons),
            'fixture': traced, 'comparisons': comparisons, 'seed': seed,
            'assumption': ('Misra–Gries guarantees retention above N/(k+1), with a lower estimate and the number '
                           'of decrement rounds as its error bound. Space-Saving guarantees retention above N/k, '
                           'with upper estimates and per-candidate replacement bounds. Both guarantees are deterministic.'),
            'ranking_scope': 'Exact top-k coverage uses count descending and key ascending for ties.',
            'memory_scope': 'Estimated retained Python map bytes, including keys and counter records.'}
