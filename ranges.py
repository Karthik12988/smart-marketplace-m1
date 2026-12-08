"""Exact point and range analytics and partially persistent stock snapshots."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from random import Random
from statistics import median
from sys import getsizeof
from time import perf_counter
from typing import Sequence


def _bounds(size: int, left: int, right: int) -> None:
    if not 0 <= left <= right <= size:
        raise ValueError(f"Range must satisfy 0 ≤ start ≤ end ≤ {size}.")


def _index(size: int, index: int) -> None:
    if not 0 <= index < size:
        raise ValueError(f"Index {index} is outside the {size}-item sequence.")


class Fenwick:
    """Point additions and half-open range sums with one indexed array."""

    def __init__(self, values: Sequence[int]):
        self._tree = [0, *values]
        for position in range(1, len(self._tree)):
            parent = position + (position & -position)
            if parent < len(self._tree):
                self._tree[parent] += self._tree[position]

    def __len__(self) -> int:
        return len(self._tree) - 1

    def add(self, index: int, delta: int) -> None:
        _index(len(self), index)
        position = index + 1
        while position < len(self._tree):
            self._tree[position] += delta
            position += position & -position

    def prefix(self, end: int) -> int:
        """Sum the first end values, excluding index end."""
        _bounds(len(self), 0, end)
        total = 0
        while end:
            total += self._tree[end]
            end -= end & -end
        return total

    def sum(self, left: int, right: int) -> int:
        _bounds(len(self), left, right)
        return self.prefix(right) - self.prefix(left)


class LazySegmentTree:
    """Half-open range additions and sums using deferred uniform changes."""

    def __init__(self, values: Sequence[int]):
        self._size = len(values)
        self._totals = [0] * (4 * self._size)
        self._lazy = [0] * (4 * self._size)
        if self._size:
            self._build(values, 1, 0, self._size)

    def __len__(self) -> int:
        return self._size

    def _build(self, values: Sequence[int], node: int, start: int, end: int) -> None:
        if end - start == 1:
            self._totals[node] = values[start]
            return
        middle = (start + end) // 2
        self._build(values, 2 * node, start, middle)
        self._build(values, 2 * node + 1, middle, end)
        self._totals[node] = self._totals[2 * node] + self._totals[2 * node + 1]

    def add(self, left: int, right: int, delta: int) -> None:
        _bounds(self._size, left, right)
        if left < right and delta:
            self._update(1, 0, self._size, left, right, delta)

    def _update(self, node: int, start: int, end: int, left: int, right: int, delta: int) -> None:
        if left <= start and end <= right:
            self._lazy[node] += delta
            self._totals[node] += (end - start) * delta
            return
        middle = (start + end) // 2
        if left < middle:
            self._update(2 * node, start, middle, left, right, delta)
        if middle < right:
            self._update(2 * node + 1, middle, end, left, right, delta)
        # The two child totals omit this node's deferred increment.
        self._totals[node] = (
            self._totals[2 * node] + self._totals[2 * node + 1] + (end - start) * self._lazy[node]
        )

    def sum(self, left: int, right: int) -> int:
        _bounds(self._size, left, right)
        return self._query(1, 0, self._size, left, right, 0) if left < right else 0

    def _query(self, node: int, start: int, end: int, left: int, right: int, inherited: int) -> int:
        if left <= start and end <= right:
            return self._totals[node] + (end - start) * inherited
        middle = (start + end) // 2
        inherited += self._lazy[node]
        total = 0
        if left < middle:
            total += self._query(2 * node, start, middle, left, right, inherited)
        if middle < right:
            total += self._query(2 * node + 1, middle, end, left, right, inherited)
        return total


@dataclass(frozen=True, slots=True)
class _Node:
    total: int
    left: _Node | None = None
    right: _Node | None = None


def _build_snapshot(values: Sequence[int], start: int, end: int) -> _Node:
    if end - start == 1:
        return _Node(values[start])
    middle = (start + end) // 2
    left = _build_snapshot(values, start, middle)
    right = _build_snapshot(values, middle, end)
    return _Node(left.total + right.total, left, right)


def _copy_path(node: _Node, start: int, end: int, index: int, stock: int) -> tuple[_Node, int]:
    if end - start == 1:
        return (node, 0) if node.total == stock else (_Node(stock), 1)
    left, right = node.left, node.right
    middle = (start + end) // 2
    if index < middle:
        left, copied = _copy_path(left, start, middle, index, stock)
    else:
        right, copied = _copy_path(right, middle, end, index, stock)
    if copied == 0:
        return node, 0
    return _Node(left.total + right.total, left, right), copied + 1


def _snapshot_sum(node: _Node, start: int, end: int, left: int, right: int) -> int:
    if left <= start and end <= right:
        return node.total
    middle = (start + end) // 2
    total = 0
    if left < middle:
        total += _snapshot_sum(node.left, start, middle, left, right)
    if middle < right:
        total += _snapshot_sum(node.right, middle, end, left, right)
    return total


class StockHistory:
    """Read every snapshot and append updates to the latest version only."""

    def __init__(self, values: Sequence[int]):
        if any(value < 0 for value in values):
            raise ValueError("Stock quantities must be nonnegative.")
        self._size = len(values)
        self._roots = [_build_snapshot(values, 0, self._size) if self._size else None]
        self._retained = [max(0, 2 * self._size - 1)]

    def __len__(self) -> int:
        return self._size

    @property
    def latest(self) -> int:
        return len(self._roots) - 1

    def _version(self, version: int) -> None:
        if not 0 <= version <= self.latest:
            raise ValueError(f"Choose a snapshot version from V0 to V{self.latest}.")

    def update(self, index: int, new_stock: int) -> int:
        _index(self._size, index)
        if new_stock < 0:
            raise ValueError("Stock quantities must be nonnegative.")
        root, copied = _copy_path(self._roots[-1], 0, self._size, index, new_stock)
        self._roots.append(root)
        self._retained.append(self._retained[-1] + copied)
        return self.latest

    def sum(self, version: int, left: int, right: int) -> int:
        self._version(version)
        _bounds(self._size, left, right)
        return _snapshot_sum(self._roots[version], 0, self._size, left, right) if left < right else 0

    def get(self, version: int, index: int) -> int:
        _index(self._size, index)
        return self.sum(version, index, index + 1)

    def values(self, version: int) -> list[int]:
        self._version(version)
        root = self._roots[version]
        if root is None:
            return []
        values = []
        pending = [root]
        while pending:
            node = pending.pop()
            if node.left is None:
                values.append(node.total)
            else:
                pending.extend((node.right, node.left))
        return values

    def node_count(self, version: int | None = None) -> int:
        """Unique tree nodes retained from V0 through the requested version."""
        version = self.latest if version is None else version
        self._version(version)
        return self._retained[version]


def _point_workload(values, operations, indexed):
    data = Fenwick(values) if indexed else list(values)
    observed = []
    start = perf_counter()
    for update, index, end, delta in operations:
        if update:
            if indexed:
                data.add(index, delta)
            else:
                data[index] += delta
        else:
            observed.append(data.sum(index, end) if indexed else sum(data[index:end]))
    return (perf_counter() - start) * 1000, observed


def _range_workload(values, operations, indexed):
    data = LazySegmentTree(values) if indexed else list(values)
    observed = []
    start = perf_counter()
    for update, left, right, delta in operations:
        if update:
            if indexed:
                data.add(left, right, delta)
            else:
                for index in range(left, right):
                    data[index] += delta
        else:
            observed.append(data.sum(left, right) if indexed else sum(data[left:right]))
    return (perf_counter() - start) * 1000, observed


def _timing_rows(seed):
    rng = Random(seed)
    rows = []
    for size in (128, 1024, 4096):
        values = [rng.randrange(20) for _ in range(size)]
        point_ops = []
        range_ops = []
        for operation in range(120):
            left, right = sorted(rng.choices(range(size + 1), k=2))
            change = operation % 3 != 0
            delta = rng.randrange(-3, 8)
            point_ops.append((change, rng.randrange(size) if change else left, right, delta))
            range_ops.append((change, left, right, delta))
        elapsed = [[], [], [], []]
        verified = True
        for trial in range(3):
            for offset, run, operations in ((0, _point_workload, point_ops), (2, _range_workload, range_ops)):
                outputs = {}
                for indexed in (True, False) if trial % 2 == 0 else (False, True):
                    duration, outputs[indexed] = run(values, operations, indexed)
                    elapsed[offset + int(not indexed)].append(duration)
                verified = verified and outputs[True] == outputs[False]
        rows.append({
            "size": size, "operations": len(point_ops), "trials": 3, "verified": verified,
            **dict(zip(("fenwick_ms", "array_point_ms", "lazy_ms", "array_range_ms"), map(median, elapsed))),
        })
    return rows


def _randomized_ranges(seed, cases):
    rng = Random(seed)
    checks = 0
    verified = True
    for size in cases:
        point_values = [rng.randrange(20) for _ in range(size)]
        range_values = point_values.copy()
        fenwick = Fenwick(point_values)
        lazy = LazySegmentTree(range_values)
        for operation in range(80):
            if operation % 5 == 0:
                left, right = 0, size
            elif operation % 5 == 1:
                left = right = size
            elif operation % 5 == 2 and size:
                left, right = size - 1, size
            else:
                left, right = sorted(rng.choices(range(size + 1), k=2))
            change = rng.randrange(-6, 7)
            if size:
                point = rng.randrange(size)
                fenwick.add(point, change)
                point_values[point] += change
            lazy.add(left, right, change)
            for index in range(left, right):
                range_values[index] += change
            boundaries = ((left, right), (0, size), (0, 0), (size, size))
            for start, end in boundaries:
                verified &= fenwick.sum(start, end) == sum(point_values[start:end])
                verified &= lazy.sum(start, end) == sum(range_values[start:end])
                checks += 2
    return checks, verified


def range_evidence() -> dict:
    """Return independently checked traces and small controlled timing trials."""
    sales = [2, 0, 4, 1, 5, 2, 0, 3, 6, 1]
    inventory = [8, 5, 11, 14, 2, 0, 9, 18]
    fenwick = Fenwick(sales)
    before = fenwick.sum(2, 9)
    fenwick.add(4, 3)
    point_trace = [before, fenwick.sum(2, 9), fenwick.sum(4, 5), fenwick.sum(0, len(sales)), fenwick.sum(10, 10)]

    lazy = LazySegmentTree(inventory)
    lazy.add(0, len(inventory), 2)
    lazy.add(2, 6, 3)
    lazy.add(5, 8, -1)
    range_trace = [lazy.sum(0, len(inventory)), lazy.sum(2, 6), lazy.sum(5, 6), lazy.sum(8, 8)]

    seed, sizes = 8127, [0, 1, 8, 63, 128]
    checks, verified = _randomized_ranges(seed, sizes)
    timings = _timing_rows(seed)
    expected_point = [21, 24, 8, 27, 0]
    expected_range = [92, 46, 4, 0]
    return {
        "verified": (verified and point_trace == expected_point and range_trace == expected_range
                     and all(row["verified"] for row in timings)),
        "fixture": {"sales": sales, "inventory": inventory, "indexing": "Zero-based half-open ranges."},
        "fenwick": {
            "operations": ["Sum [2,9)", "Add 3 at index 4", "Sum [2,9)", "Sum [4,5)",
                           "Sum [0,10)", "Sum [10,10)"],
            "expected": expected_point, "observed": point_trace,
        },
        "lazy": {
            "operations": ["Add 2 to [0,8)", "Add 3 to [2,6)", "Add −1 to [5,8)", "Sum [0,8)",
                           "Sum [2,6)", "Sum [5,6)", "Sum [8,8)"],
            "expected": expected_range, "observed": range_trace,
        },
        "randomized": {"seed": seed, "cases": sizes, "checks": checks, "verified": verified},
        "timings": timings,
        "timing_scope": ("Median wall time across three trials of 120 mixed operations, with construction excluded. "
                         "Compare each tree with its array workload on the same seeded operation sequence."),
        "complexity": {
            "fenwick": "Linear construction and storage, with logarithmic point additions and range sums.",
            "lazy": "Linear construction and storage, with logarithmic range additions and range sums.",
            "array": "A point addition takes constant time. Range addition and range sum scan the selected items.",
        },
    }


def snapshot_evidence() -> dict:
    """Compare path copying, full copies and fat-node lookups on the same edits."""
    initial = [8, 5, 11, 14, 2, 0, 9, 18]
    updates = [{"index": 2, "stock": 3}, {"index": 5, "stock": 7}]
    history = StockHistory(initial)
    full_copies = [initial.copy()]
    fat_nodes = {index: [(0, value)] for index, value in enumerate(initial)}
    node_bytes = getsizeof(_Node(0))

    for edit in updates:
        index, stock = edit["index"], edit["stock"]
        version = history.update(index, stock)
        copied = full_copies[-1].copy()
        copied[index] = stock
        full_copies.append(copied)
        fat_nodes[index].append((version, stock))

    versions = []
    verified = True
    for version, expected in enumerate(full_copies):
        observed = history.values(version)
        nodes = history.node_count(version)
        for start in range(len(initial) + 1):
            for end in range(start, len(initial) + 1):
                verified &= history.sum(version, start, end) == sum(expected[start:end])
        verified &= observed == expected
        versions.append({
            "version": version, "expected_total": sum(expected), "observed_total": history.sum(version, 0, len(initial)),
            "values": observed, "path_nodes": nodes, "new_nodes": nodes - history.node_count(version - 1) if version else nodes,
            "full_copy_slots": (version + 1) * len(initial), "path_payload_bytes": nodes * node_bytes,
            "full_copy_list_bytes": sum(getsizeof(row) for row in full_copies[:version + 1]),
        })

    lookups = []
    for index in (2, 5):
        changes = fat_nodes[index]
        changed_at = [version for version, _ in changes]
        for requested in range(len(full_copies)):
            selected, value = changes[bisect_right(changed_at, requested) - 1]
            lookups.append({"index": index, "requested_version": requested, "selected_version": selected, "stock": value})
            verified &= value == history.get(requested, index)

    return {
        "verified": verified, "fixture": initial, "updates": updates, "versions": versions,
        "fat_nodes": {
            "histories": [{"index": index, "revisions": fat_nodes[index]} for index in (2, 5)],
            "lookups": lookups,
        },
        "semantics": ("Any saved root can be queried. Updates extend the latest root, so the service is partially "
                      "persistent. Full persistence would also allow writing a new branch from an older root."),
        "memory_scope": ("The memory comparison includes shallow immutable node objects or shallow full-copy lists. "
                         "Both exclude integer objects and the outer version registry. One changed point copies "
                         "a logarithmic path after the linear initial tree build."),
    }
