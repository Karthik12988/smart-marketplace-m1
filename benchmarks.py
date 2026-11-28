"""Reproduce the Session 2, 5 and 6 experiments with Python's standard library."""

from __future__ import annotations

import argparse
from array import array
from collections import OrderedDict
import cProfile
from dataclasses import asdict, fields
import json
import os
from pathlib import Path
import platform
import pstats
import random
from statistics import median
import sys
from tempfile import NamedTemporaryFile
from time import get_clock_info, perf_counter_ns

from core import Product, Query, load_catalogue, matches, oracle, scan


REPORT_PATH = Path(__file__).resolve().parent / "evidence" / "benchmark.json"
DEFAULT_SIZES = (20, 1_000, 12_000)
SHUFFLE_SEED = 2026

QUERIES = (
    Query("Laptops", 60_000, True),
    Query("Laptops", 90_000, False),
    Query("Laptops", 75_000, True, "lightweight"),
    Query("Audio", 8_000, True),
    Query("Audio", 15_000, False),
    Query("Accessories", 3_500, True),
    Query("Accessories", None, True),
    Query("Monitors", 25_000, True),
    Query("Monitors", 35_000, False),
    Query("Storage", 10_000, True),
    Query("Storage", None, False),
    Query("", 5_000, True),
)


def _timed(functions, trials, repeats):
    samples = {name: [] for name in functions}
    methods = tuple(functions.items())
    for _, function in methods:
        function()
    for trial in range(trials):
        offset = trial % len(methods)
        for name, function in methods[offset:] + methods[:offset]:
            started = perf_counter_ns()
            for _ in range(repeats):
                function()
            samples[name].append((perf_counter_ns() - started) / repeats / 1_000_000)
    return samples


def _ids(results):
    return [product.id for product in results]


def build_category_index(products):
    index = {}
    for product in products:
        index.setdefault(product.category, []).append(product)
    return index


def indexed_scan(products, index, query):
    candidates = index.get(query.category, ()) if query.category else products
    return scan(candidates, query)


def _fused_batch(products, queries):
    """Read each product once and route it to applicable queries in input order."""
    by_category = {}
    unfiltered = []
    answers = [[] for _ in queries]
    for query, answer in zip(queries, answers):
        group = by_category.setdefault(query.category, []) if query.category else unfiltered
        group.append((query, answer))
    for product in products:
        for query, answer in by_category.get(product.category, ()):
            if matches(product, query):
                answer.append(product)
        for query, answer in unfiltered:
            if matches(product, query):
                answer.append(product)
    return answers


def _block_transfers(offsets, records_per_block=16, resident_blocks=32):
    """Simulate an LRU cache of fixed-size blocks; offsets point into three-field records."""
    cache = OrderedDict()
    misses = 0
    for offset in offsets:
        block = offset // (3 * records_per_block)
        if block in cache:
            cache.move_to_end(block)
            continue
        misses += 1
        cache[block] = None
        if len(cache) > resident_blocks:
            cache.popitem(last=False)
    return misses


def _layout_experiment(products, expected, trials):
    category_ids = {category: code for code, category in enumerate(sorted({p.category for p in products}))}
    laptop_code = category_ids.get(QUERIES[0].category, -1)
    max_price = QUERIES[0].max_price
    packed = array("I")
    for product in products:
        packed.extend((category_ids[product.category], product.price, product.stock))

    sequential = array("I", range(0, len(packed), 3))
    shuffled = list(sequential)
    random.Random(SHUFFLE_SEED).shuffle(shuffled)
    scattered = array("I", shuffled)

    def packed_scan(offsets):
        return [
            offset // 3
            for offset in offsets
            if packed[offset] == laptop_code
            and packed[offset + 1] <= max_price
            and packed[offset + 2] > 0
        ]

    for traversal in (sequential, scattered):
        observed = [products[index].id for index in sorted(packed_scan(traversal))]
        if observed != expected:
            raise ValueError("Packed traversal disagrees with the full catalogue oracle")

    samples = _timed({"sequential": lambda: packed_scan(sequential),
                      "scattered": lambda: packed_scan(scattered)}, trials, _repeats(len(products), 40_000))
    return {
        "size": len(products),
        "match_count": len(expected),
        "packed_bytes": len(packed) * packed.itemsize,
        "offset_bytes_per_traversal": len(sequential) * sequential.itemsize,
        "sequential_ms": median(samples["sequential"]),
        "scattered_ms": median(samples["scattered"]),
        "sequential_trials_ms": samples["sequential"],
        "scattered_trials_ms": samples["scattered"],
        "simulated_sequential_transfers": _block_transfers(sequential),
        "simulated_scattered_transfers": _block_transfers(scattered),
        "correctness": True,
    }


def _repeats(size, row_budget):
    return max(1, min(200, row_budget // size))


def _profile(function):
    profiler = cProfile.Profile()
    profiler.runcall(function)
    entries = []
    for (filename, line, name), (_, calls, self_time, cumulative_time, _) in pstats.Stats(profiler).stats.items():
        if filename == "~" and "disable" in name:
            continue
        location = name if filename == "~" else f"{Path(filename).name}:{line} · {name}"
        entries.append({"function": location, "calls": calls, "self_ms": self_time * 1_000,
                        "cumulative_ms": cumulative_time * 1_000})
    return sorted(entries, key=lambda entry: entry["cumulative_ms"], reverse=True)[:12]


def _search_optimization(products, trials, expected):
    def before():
        return [scan(products, query) for query in QUERIES]

    before_profile = _profile(before)
    predicate = next((entry for entry in before_profile if entry["function"].endswith(" · matches")), None)
    index = build_category_index(products)

    def after():
        return [indexed_scan(products, index, query) for query in QUERIES]

    after_profile = _profile(after)
    if list(map(_ids, before())) != expected or list(map(_ids, after())) != expected:
        raise ValueError("The optimization changed a catalogue result")

    samples = _timed({"before": before, "after": after}, trials, _repeats(len(products), 8_000))
    before_ms, after_ms = median(samples["before"]), median(samples["after"])
    bottleneck = "Repeated exact predicate evaluation over the full catalogue"
    if predicate:
        bottleneck += f" called matches {predicate['calls']:,} times in one batch"
    return {
        "size": len(products),
        "queries": len(QUERIES),
        "before_ms": before_ms,
        "after_ms": after_ms,
        "before_trials_ms": samples["before"],
        "after_trials_ms": samples["after"],
        "before_profile": before_profile,
        "after_profile": after_profile,
        "result_ids_equal": True,
        "change": "Use prebuilt category buckets before applying the exact predicate. Unrestricted queries scan all products.",
        "bottleneck": bottleneck,
        "summary": (f"One {len(QUERIES)}-query batch over {len(products):,} products had a median of "
                    f"{before_ms:.3f} ms before and {after_ms:.3f} ms after category prefiltering. "
                    "Both profiles exclude index construction. Session 6 measures construction separately."),
    }


def _catalogue_bytes(products):
    """Estimate reachable built-in object storage, counting shared values once."""
    total = sys.getsizeof(products)
    seen = {id(products)}
    names = tuple(item.name for item in fields(Product))
    for product in products:
        owned = [product, *(getattr(product, name) for name in names)]
        if hasattr(product, "__dict__"):
            owned.append(vars(product))
        for value in owned:
            if id(value) not in seen:
                total += sys.getsizeof(value)
                seen.add(id(value))
    return total


def _compare_designs(products, trials, expected):
    index = build_category_index(products)
    primary = QUERIES[0]

    def batch_scan():
        return [scan(products, query) for query in QUERIES]

    def batch_hash():
        return [indexed_scan(products, index, query) for query in QUERIES]

    def fused():
        return _fused_batch(products, QUERIES)

    for function in (batch_scan, batch_hash, fused):
        if list(map(_ids, function())) != expected:
            raise ValueError(f"{function.__name__} disagrees with the reference oracle")

    size = len(products)
    single = _timed({"scan": lambda: scan(products, primary), "hash": lambda: indexed_scan(products, index, primary),
                     "build": lambda: build_category_index(products)}, trials, _repeats(size, 40_000))
    batch = _timed({"scan": batch_scan, "hash": batch_hash, "fused": fused}, trials, _repeats(size, 8_000))
    scan_us, hash_us, build_ms = median(single["scan"]) * 1_000, median(single["hash"]) * 1_000, median(single["build"])
    savings = scan_us - hash_us
    break_even = int(build_ms * 1_000 / savings) + 1 if savings > 0 else None
    return {
        "size": size,
        "scan_us": scan_us,
        "hash_us": hash_us,
        "batch_scan_ms": median(batch["scan"]),
        "batch_hash_ms": median(batch["hash"]),
        "fused_batch_ms": median(batch["fused"]),
        "hash_build_ms": build_ms,
        "cold_hash_us": build_ms * 1_000 + hash_us,
        "hash_extra_bytes": sys.getsizeof(index) + sum(sys.getsizeof(bucket) for bucket in index.values()),
        "catalogue_bytes": _catalogue_bytes(products),
        "primary_candidates": len(index.get(primary.category, ())),
        "primary_matches": len(expected[0]),
        "break_even_queries": break_even,
        "single_trials_ms": single,
        "batch_trials_ms": batch,
        "correctness": True,
    }


def _summary(rows):
    largest = rows[-1]
    batch_methods = {"repeated scans": largest["batch_scan_ms"], "warm category buckets": largest["batch_hash_ms"],
                     "a fused pass": largest["fused_batch_ms"]}
    fastest = min(batch_methods, key=batch_methods.get)
    crossover = largest["break_even_queries"]
    estimated = (f"The build breaks even at about {crossover:,} similar requests on a stable catalogue."
                 if crossover is not None else "The primary query showed no warm bucket savings in this run.")
    cold_choice = "Use the scan for a cold primary request." if largest["scan_us"] <= largest["cold_hash_us"] else (
        "On this run, building the bucket index paid off on the first primary request.")
    return ("Keep the linear scan as the reference and use it for unfiltered requests. "
            f"At {largest['size']:,} products, the scan took {largest['scan_us']:.2f} µs and the warm category-bucket search took "
            f"{largest['hash_us']:.2f} µs after a {largest['hash_build_ms']:.3f} ms build. "
            f"The bucket containers used {largest['hash_extra_bytes']:,} extra bytes. {estimated} {cold_choice} "
            f"For the tested warm {len(QUERIES)}-request batch, {fastest} had the lowest median. "
            "Batching or an index is justified by query mix, catalogue reuse and measured memory cost.")


def _layout_summary(rows):
    largest = rows[-1]
    return (f"At {largest['size']:,} products, the sequential and scattered medians were "
            f"{largest['sequential_ms']:.3f} ms and {largest['scattered_ms']:.3f} ms. The model counted "
            f"{largest['simulated_sequential_transfers']:,} and {largest['simulated_scattered_transfers']:,} "
            "respective block transfers. The timing uses CPython and includes loop dispatch, predicate work "
            "and result creation. It cannot isolate cache events.")


def run_benchmarks(sizes=DEFAULT_SIZES, trials=5) -> dict:
    """Measure exact-query designs and return JSON-serializable evidence."""
    sizes = tuple(sorted(set(sizes)))
    if not sizes or sizes[0] < 1 or trials < 2:
        raise ValueError("Use positive catalogue sizes and at least two trials")

    layout_rows = []
    milestone_rows = []
    for size in sizes:
        products = load_catalogue(size)
        expected = [oracle(products, query) for query in QUERIES]
        layout_rows.append(_layout_experiment(products, expected[0], trials))
        milestone_rows.append(_compare_designs(products, trials, expected))

    clock = get_clock_info("perf_counter")
    return {
        "hardware": {"system": platform.platform(), "machine": platform.machine(),
                     "processor": platform.processor() or platform.machine(), "logical_cpus": os.cpu_count(),
                     "python": platform.python_version(), "implementation": platform.python_implementation(),
                     "clock": clock.implementation, "nominal_clock_resolution_s": clock.resolution,
                     "measurement_scope": "Wall time for a single CPython process. Timings include result creation. No hardware-counter data was collected."},
        "settings": {"sizes": sizes, "trials": trials, "batch_size": len(QUERIES), "batch_queries": [asdict(q) for q in QUERIES],
                     "shuffle_seed": SHUFFLE_SEED, "block_records": 16, "resident_blocks": 32,
                     "timing_protocol": "Warm up once per method. Rotate method order each trial. Median of per-invocation times. Fixture creation and correctness checks are outside timing."},
        "layout": {
            "rows": layout_rows,
            "method": "Both traversals use the same packed array of category, price and stock and an equally sized array of row offsets. Only offset order changes. The block model simulates 16 records per block and 32 resident LRU blocks.",
            "summary": _layout_summary(layout_rows),
            "hardware_traces": [
                {"topic": "Cache and branch prediction", "scenario": "Walk adjacent records or jump between the same records. Then compare branch outcomes 0,0,0,0,1,1,1,1 and 0,1,0,1,0,1,0,1.",
                 "result": "Adjacent addresses reuse loaded blocks. An illustrative one-bit predictor starting at 0 misses once on the grouped outcomes and seven times on the alternating outcomes. Short-circuit predicates can skip expensive work. Fixed-width masks can reduce data-dependent branches by evaluating predicates for every lane."},
                {"topic": "SIMD", "scenario": "Apply price and stock predicates to eight fixed-width records on a four-lane model.",
                 "result": "Two vector groups can produce eight masks, followed by mask combination and result compaction. Category integers fit the model. Python object calls and string predicates require a different representation."},
                {"topic": "NUMA", "scenario": "A toy two-node machine assigns cost 1 per local record read and 2 per remote read. Start with 8 records on node 0.",
                 "result": "Four node-0 reads plus four node-1 remote reads cost 12 units. First-touch partitioning into two local groups costs 8 units."},
                {"topic": "GPU memory", "scenario": "Copy 12 bytes per record to a device, scan packed data, and copy back a four-byte count.",
                 "result": "At 20 and 12,000 records, payload transfers are 244 and 144,004 bytes respectively. A toy model adds launch and transfer latency before device compute. Reusing resident data across a batch amortizes transfers."},
            ],
        },
        "optimization": _search_optimization(products, trials, expected),
        "milestone": {
            "rows": milestone_rows,
            "recommendation": _summary(milestone_rows),
            "model_notes": [
                "In the RAM model, scanning takes Θ(n) predicate work. The category table builds in expected Θ(n) and uses Θ(n) references. Expected category lookup is O(1), then filtering takes Θ(k) for k candidates. A broad category can make k approach n.",
                "In the I/O model, a packed scan visits Θ(ceil(n/B)) blocks of B records. Index lookups can jump between product locations. Grouping records or issuing a batch can improve locality. The packed layout experiment models block transfers separately from elapsed time.",
                "Parallel predicate work is Θ(n). With p workers the model assigns Θ(ceil(n/p)) records per worker, plus a merge, such as O(log p) span for count reduction. Stable result materialization, scheduling and bandwidth still cost time. All reported timings are single-process measurements.",
                "A batch of q independent scans reads up to qn records. Fusing shares record loads in one pass and evaluates the active predicates. Repeated bucket queries read their candidates and return stable IDs, with independent filter work per request.",
                "The predicted crossover is the first integer above build cost divided by warm single-query savings. This assumes repeated similar requests and a stable catalogue. The cold figure adds the two measured medians. Crossover depends on the measured catalogue size.",
                "Catalogue bytes count the retained Python list, product objects, instance dictionaries where present and unique field values. Hash bytes count dictionary and bucket list containers because the products and category strings are shared. Packed bytes report the payload. These estimates exclude process, allocator and temporary peak memory.",
                "A latency-sensitive Indian marketplace lookup can keep a warm category index for recurring narrow filters. Throughput-oriented daily reporting and quantitative scenario screening can amortize traversal over batches. These are workload analogies using the local experiment.",
            ],
        },
    }


def load_report(path=REPORT_PATH):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=DEFAULT_SIZES)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--output", type=Path, default=REPORT_PATH)
    arguments = parser.parse_args()
    try:
        report = run_benchmarks(arguments.sizes, arguments.trials)
    except ValueError as error:
        parser.error(str(error))

    output = arguments.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf-8", dir=output.parent, delete=False) as target:
        temp_path = Path(target.name)
        json.dump(report, target, ensure_ascii=False, indent=2)
        target.write("\n")
    try:
        temp_path.replace(output)
    finally:
        temp_path.unlink(missing_ok=True)
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()
