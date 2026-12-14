"""Probabilistic catalogue membership and distinct visitor estimation."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable, Iterator


def _seed_key(seed: int) -> bytes:
    if type(seed) is not int or not 0 <= seed < 2**64:
        raise ValueError("Seed must be an unsigned 64-bit integer.")
    return seed.to_bytes(8, "big")


def _fingerprint(value: str, key: bytes, purpose: bytes, size: int) -> bytes:
    return hashlib.blake2b(value.encode("utf-8"), digest_size=size, key=key, person=purpose).digest()


def _prime_at_least(size: int) -> int:
    if size <= 2:
        return 2
    candidate = size | 1
    while any(candidate % divisor == 0 for divisor in range(3, math.isqrt(candidate) + 1, 2)):
        candidate += 2
    return candidate


class BloomFilter:
    """Insertion-only membership with a packed bit array and stable seeded hashes."""

    def __init__(self, capacity: int, target_fpr: float = 0.01, seed: int = 42):
        if type(capacity) is not int or capacity < 1:
            raise ValueError("Bloom capacity must be a positive integer.")
        if not isinstance(target_fpr, (float, int)) or not 0 < target_fpr < 1:
            raise ValueError("Bloom false-positive target must be between 0 and 1.")
        self._key = _seed_key(seed)
        self.capacity = capacity
        self.seed = seed
        self.target_fpr = target_fpr
        self.hashes = max(1, round(-math.log(target_fpr) / math.log(2)))
        # Recompute the size after rounding k to preserve the modeled target.
        required = -self.hashes * capacity / math.log1p(-target_fpr ** (1 / self.hashes))
        self.bits = _prime_at_least(max(self.hashes, math.ceil(required)))
        self._array = bytearray((self.bits + 7) // 8)

    def _positions(self, value: str) -> Iterator[int]:
        digest = _fingerprint(value, self._key, b"market-bloom", 16)
        position = int.from_bytes(digest[:8], "big") % self.bits
        # A nonzero stride has a full cycle modulo the prime bit count.
        stride = 1 + int.from_bytes(digest[8:], "big") % (self.bits - 1)
        for _ in range(self.hashes):
            yield position
            position = (position + stride) % self.bits

    def add(self, value: str) -> None:
        for position in self._positions(value):
            self._array[position >> 3] |= 1 << (position & 7)

    def __contains__(self, value: object) -> bool:
        if not isinstance(value, str):
            return False
        return all(self._array[position >> 3] & (1 << (position & 7)) for position in self._positions(value))

    def expected_fpr(self, distinct_inserts: int) -> float:
        """Approximate rate under the uniform-hash model."""
        return (-math.expm1(-self.hashes * distinct_inserts / self.bits)) ** self.hashes

    @property
    def stats(self) -> dict:
        predicted = self.expected_fpr(self.capacity)
        return {
            "bits": self.bits, "hashes": self.hashes, "memory_bytes": len(self._array),
            "capacity": self.capacity, "seed": self.seed, "target_fpr": self.target_fpr,
            "predicted_fpr": predicted, "expected_fpr": predicted,
        }


def membership_report(
    known_ids: Iterable[str], candidate_ids: Iterable[str], target_fpr: float = 0.01, seed: int = 42,
) -> dict:
    """Count skipped exact checks and verify the resulting decisions against an oracle."""
    exact_ids = set(known_ids)
    bloom = BloomFilter(max(1, len(exact_ids)), target_fpr, seed)
    for value in exact_ids:
        bloom.add(value)

    counts = {"true_positives": 0, "true_negatives": 0, "false_positives": 0, "false_negatives": 0}
    results = []
    exact_checks = total = 0
    gate_agrees = True
    for value in candidate_ids:
        maybe = value in bloom
        gated_match = value in exact_ids if maybe else False
        known = value in exact_ids
        gate_agrees &= gated_match == known
        exact_checks += maybe
        total += 1
        category = ("true_" if maybe == known else "false_") + ("positives" if maybe else "negatives")
        counts[category] += 1
        if len(results) < 12:
            results.append({"id": value, "maybe": maybe, "known": known})

    absent = counts["true_negatives"] + counts["false_positives"]
    return {
        "known": len(exact_ids), "candidates": total,
        "expected_positives": counts["true_positives"] + counts["false_negatives"],
        **counts, "exact_checks": exact_checks, "saved_checks": total - exact_checks,
        "observed_fpr": counts["false_positives"] / absent if absent else 0.0,
        "expected_fpr": bloom.expected_fpr(len(exact_ids)), "memory_bytes": bloom.stats["memory_bytes"],
        "bits": bloom.bits, "hashes": bloom.hashes, "verified": gate_agrees and all(value in bloom for value in exact_ids),
        "results": results,
    }


class HyperLogLog:
    """Mergeable distinct-count sketch with one byte per register."""

    def __init__(self, precision: int = 8, seed: int = 42):
        if type(precision) is not int or not 4 <= precision <= 16:
            raise ValueError("HyperLogLog precision must be between 4 and 16.")
        self.precision = precision
        self.seed = seed
        self._key = _seed_key(seed)
        self._tail_bits = 64 - precision
        self._mask = (1 << self._tail_bits) - 1
        self._registers = bytearray(1 << precision)

    def _register_rank(self, value: str) -> tuple[int, int]:
        hashed = int.from_bytes(_fingerprint(value, self._key, b"market-hll", 8), "big")
        register = hashed >> self._tail_bits
        tail = hashed & self._mask
        return register, self._tail_bits - tail.bit_length() + 1

    def add(self, value: str) -> None:
        register, rank = self._register_rank(value)
        self._registers[register] = max(self._registers[register], rank)

    def estimate(self) -> float:
        size = len(self._registers)
        empty = self._registers.count(0)
        alpha = {16: 0.673, 32: 0.697, 64: 0.709}.get(size, 0.7213 / (1 + 1.079 / size))
        raw = alpha * size * size / sum(2.0 ** -rank for rank in self._registers)
        if raw <= 2.5 * size and empty:
            return size * math.log(size / empty)
        return raw

    def merge(self, other: HyperLogLog) -> HyperLogLog:
        if not isinstance(other, HyperLogLog) or (self.precision, self.seed) != (other.precision, other.seed):
            raise ValueError("HyperLogLog sketches must have the same precision and seed.")
        self._registers[:] = map(max, zip(self._registers, other._registers))
        return self

    @property
    def stats(self) -> dict:
        size = len(self._registers)
        return {
            "precision": self.precision, "seed": self.seed, "registers": size, "memory_bytes": size,
            "expected_relative_error": 1.04 / math.sqrt(size), "empty_registers": self._registers.count(0),
        }


def visitor_report(ids: Iterable[str], precision: int = 8, seed: int = 42) -> dict:
    """Compare one-pass and merged sketches against an independently exact set."""
    sketch = HyperLogLog(precision, seed)
    shards = (HyperLogLog(precision, seed), HyperLogLog(precision, seed))
    exact_ids = set()
    events = 0
    for events, value in enumerate(ids, 1):
        exact_ids.add(value)
        sketch.add(value)
        shards[events % 2].add(value)
    estimate = sketch.estimate()
    exact = len(exact_ids)
    merged = shards[0].merge(shards[1])
    merge_matches = merged._registers == sketch._registers
    return {
        "events": events, "exact": exact, "estimate": estimate,
        "relative_error": abs(estimate - exact) / exact if exact else 0.0,
        **sketch.stats, "merge_matches": merge_matches,
        "verified": merge_matches and math.isfinite(estimate) and (estimate > 0 if exact else estimate == 0),
    }


def _scalable_evidence() -> dict:
    budget = 0.01
    filters = []
    rows = []
    items = [f"P{index:05d}" for index in range(71)]
    cursor = 0
    for generation, capacity in enumerate((16, 32, 64)):
        layer_budget = budget / 2 ** (generation + 1)
        layer = BloomFilter(capacity, layer_budget, seed=631 + generation)
        additions = items[cursor:cursor + capacity]
        cursor += len(additions)
        for value in additions:
            layer.add(value)
        filters.append(layer)
        rows.append({
            "layer": generation + 1, "capacity": capacity, "inserted": len(additions),
            "budget": layer_budget, "memory_bytes": layer.stats["memory_bytes"],
            "all_inserted_found": all(any(value in candidate for candidate in filters) for value in items[:cursor]),
        })
    combined_fpr_bound = sum(layer.expected_fpr(row["inserted"]) for layer, row in zip(filters, rows))
    return {
        "fixture": "Insert 71 IDs in order into layers with doubling capacities 16, 32 and 64.",
        "budget": budget, "layers": rows, "combined_fpr_bound": combined_fpr_bound,
        "verified": cursor == len(items) and combined_fpr_bound <= budget and all(row["all_inserted_found"] for row in rows),
        "interpretation": "Query all layers with OR. Sum the per-layer modeled risks for a union bound.",
    }


def _deletion_evidence() -> dict:
    positions = {"A": (1, 3), "B": (1, 5)}
    counters = [0] * 8
    for indices in positions.values():
        for index in indices:
            counters[index] += 1
    before = counters.copy()
    bits = [int(count > 0) for count in before]
    for index in positions["A"]:
        counters[index] -= 1
        bits[index] = 0
    b_counted = all(counters[index] for index in positions["B"])
    b_ordinary = all(bits[index] for index in positions["B"])
    a_counted = all(counters[index] for index in positions["A"])
    return {
        "positions": positions, "operation": "Delete one confirmed insertion of A.",
        "counters_before": before, "counters_after": counters, "ordinary_bits_after": bits,
        "counting_a_maybe": a_counted, "counting_b_maybe": b_counted, "ordinary_b_maybe": b_ordinary,
        "verified": b_counted and not b_ordinary and not a_counted,
        "interpretation": "A and B share index 1. Decrement counters for a confirmed outstanding insertion if its counts stayed within counter capacity.",
    }


def _cuckoo_evidence() -> dict:
    # Buckets hold one fingerprint. Alternate bucket = current bucket XOR fingerprint mask.
    fingerprints = {"A": 1, "B": 2, "C": 3}
    primary = {"A": 0, "B": 2, "C": 0}
    masks = {1: 1, 2: 1, 3: 2}
    buckets = [None] * 4
    steps = []

    def record(operation):
        steps.append({"operation": operation, "buckets": buckets.copy()})

    def contains(value):
        fp = fingerprints[value]
        first = primary[value]
        return fp in (buckets[first], buckets[first ^ masks[fp]])

    buckets[primary["A"]] = fingerprints["A"]
    record("Insert A into bucket 0.")
    buckets[primary["B"]] = fingerprints["B"]
    record("Insert B into bucket 2.")
    first = primary["C"]
    evicted = buckets[first]
    force_relocation = buckets[first ^ masks[fingerprints["C"]]] is not None and evicted is not None
    buckets[first] = fingerprints["C"]
    record("Both candidates were occupied. Insert C into bucket 0 and evict A.")
    buckets[first ^ masks[evicted]] = evicted
    record("Move A into its alternate bucket 1.")
    present_before_delete = all(contains(value) for value in fingerprints)
    buckets[primary["B"]] = None
    record("Delete the confirmed fingerprint for B from bucket 2.")
    return {
        "fingerprints": fingerprints, "primary": primary, "xor_masks": masks, "steps": steps,
        "verified": force_relocation and present_before_delete and contains("A") and contains("C") and not contains("B"),
        "interpretation": "This fixture uses distinct fingerprints. In a real filter, verify an insertion before removal to avoid deleting an unrelated matching fingerprint.",
    }


def membership_evidence() -> dict:
    """Replay fixed present and absent IDs and trace deletion-capable variants."""
    rows = []
    for size, target, seed in ((300, 0.05, 37), (300, 0.01, 41), (2000, 0.01, 53), (5000, 0.01, 61)):
        known = [f"P{index:06d}" for index in range(size)]
        absent = [f"A{index:06d}" for index in range(5000)]
        candidates = known[:20] + absent
        report = membership_report(known, candidates, target, seed)
        report.pop("results")
        rows.append({"seed": seed, "target_fpr": target, "absent_candidates": len(absent), **report})
    scalable = _scalable_evidence()
    counting = _deletion_evidence()
    cuckoo = _cuckoo_evidence()
    return {
        "verified": all(row["verified"] for row in [*rows, scalable, counting, cuckoo]),
        "rows": rows, "scalable": scalable, "counting": counting, "cuckoo": cuckoo,
        "interpretation": "Bit-array payload excludes object overhead. The modeled false-positive rate uses uniform hashes and the known distinct insert count. Exact oracles are measured separately from gated lookups.",
    }


def visitor_evidence() -> dict:
    """Replay fixed cardinalities with repeat visitors and several hash seeds."""
    rows = []
    for size in (1, 3, 32, 512, 4096):
        distinct = [f"visitor-{index:06d}" for index in range(size)]
        events = distinct + distinct[::3]
        for precision in (6, 8, 10):
            for seed in (19, 42, 97):
                row = visitor_report(events, precision, seed)
                rows.append({**row, "expected_exact": size})

    values = ["visitor-000001"] * 6
    tiny = visitor_report(values, precision=4)
    tiny["estimate_with_one_event"] = visitor_report(values[:1], precision=4)["estimate"]
    tiny["empty_estimate"] = HyperLogLog(4).estimate()
    tiny["verified"] &= tiny["empty_estimate"] == 0 and tiny["estimate"] == tiny["estimate_with_one_event"]

    traced = HyperLogLog(4)
    register_trace = []
    for value in ("visitor-000001", "visitor-000017", "visitor-000001", "visitor-000022"):
        register, rank = traced._register_rank(value)
        previous = traced._registers[register]
        traced.add(value)
        register_trace.append({
            "id": value, "register": register, "rank": rank, "before": previous, "after": traced._registers[register],
        })

    merge = visitor_report(["A", "B", "C", "B", "D", "A", "E", "C"])
    rejections = []
    for precision, seed in ((7, 42), (8, 9)):
        try:
            HyperLogLog().merge(HyperLogLog(precision, seed))
        except ValueError:
            rejections.append({"precision": precision, "seed": seed})
    merge["incompatible_rejected"] = rejections
    merge["verified"] &= len(rejections) == 2
    return {
        "verified": (tiny["verified"] and merge["verified"]
                     and all(row["verified"] and row["exact"] == row["expected_exact"] for row in rows)),
        "rows": rows, "tiny_repeated": tiny, "merge": merge, "register_trace": register_trace,
        "interpretation": "Raw estimates use the harmonic mean of register powers. Linear counting uses empty registers for small cardinalities. The asymptotic relative standard error 1.04/sqrt(registers) describes sampling variation. Merge takes registerwise maxima with matching precision and seed.",
    }
