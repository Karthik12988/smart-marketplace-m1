"""Exact category paths and historical event queries for Sessions 11–12."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from math import isqrt

from ranges import Fenwick


def catalogue_hierarchy(categories: Iterable[str]) -> dict[str, str | None]:
    """Group category labels without shadowing any imported name."""
    leaves = sorted(set(categories), key=lambda name: (name.casefold(), name))
    used = set(leaves)

    def reserve(preferred: str) -> str:
        name = preferred
        suffix = 2
        while name in used:
            name = f"{preferred} ({suffix})"
            suffix += 1
        used.add(name)
        return name

    root, computing, peripherals, other = map(reserve, ("Marketplace", "Computing", "Peripherals", "Other"))
    parents = {root: None, computing: root, peripherals: root, other: root}
    preferred_groups = {
        "laptops": computing, "storage": computing, "networking": computing,
        "audio": peripherals, "monitors": peripherals, "accessories": peripherals,
    }
    parents.update((name, preferred_groups.get(name.casefold(), other)) for name in leaves)
    return parents


class CategoryPaths:
    """Heavy-light decomposition of a snapshot of one rooted category tree."""

    def __init__(self, parents: Mapping[str, str | None], weights: Mapping[str, int]):
        self.parents = dict(parents)
        self.weights = {name: weights.get(name, 0) for name in parents}
        roots = [node for node, parent in parents.items() if parent is None]
        if len(roots) != 1:
            raise ValueError("The category hierarchy must have one root.")
        root = roots[0]
        children = {node: [] for node in parents}
        for node, parent in parents.items():
            if parent is not None:
                if parent not in children:
                    raise ValueError(f"Unknown category parent {parent!r}.")
                children[parent].append(node)

        order = [root]
        self.depth = {root: 0}
        for node in order:
            for child in children[node]:
                self.depth[child] = self.depth[node] + 1
                order.append(child)
        if len(order) != len(parents):
            raise ValueError("The category hierarchy contains a cycle or disconnected nodes.")

        subtree_sizes: dict[str, int] = {}
        heavy_child: dict[str, str | None] = {}
        for node in reversed(order):
            subtree_sizes[node] = 1 + sum(subtree_sizes[child] for child in children[node])
            heavy_child[node] = max(children[node], key=subtree_sizes.__getitem__, default=None)

        self.head: dict[str, str] = {}
        self.position: dict[str, int] = {}
        sequence: list[int] = []
        pending = [(root, root)]
        while pending:
            node, head = pending.pop()
            self.head[node] = head
            self.position[node] = len(sequence)
            sequence.append(self.weights[node])
            heavy = heavy_child[node]
            pending.extend((child, child) for child in reversed(children[node]) if child != heavy)
            if heavy is not None:
                pending.append((heavy, head))
        self.tree = Fenwick(sequence)

    def naive_nodes(self, start: str, end: str) -> list[str]:
        if start not in self.parents or end not in self.parents:
            raise ValueError("Choose two nodes present in the category hierarchy.")
        upward: list[str] = []
        node: str | None = start
        while node is not None:
            upward.append(node)
            node = self.parents[node]
        ancestor_set = set(upward)
        downward = []
        node = end
        while node not in ancestor_set:
            downward.append(node)
            node = self.parents[node]
        return upward[:upward.index(node) + 1] + list(reversed(downward))

    def path(self, start: str, end: str) -> dict:
        """Return HLD's inclusive node sum alongside the independent parent walk."""
        nodes = self.naive_nodes(start, end)
        left, right = start, end
        segments = []
        while self.head[left] != self.head[right]:
            if self.depth[self.head[left]] < self.depth[self.head[right]]:
                left, right = right, left
            head = self.head[left]
            segments.append([self.position[head], self.position[left] + 1])
            left = self.parents[head]
        lo, hi = sorted((self.position[left], self.position[right]))
        segments.append([lo, hi + 1])
        total = sum(self.tree.sum(lo, hi) for lo, hi in segments)
        expected = sum(self.weights[node] for node in nodes)
        return {"total": total, "expected": expected, "nodes": nodes,
                "segments": segments, "verified": total == expected}


@dataclass(eq=False, slots=True)
class _Node:
    weight: int
    left: _Node | None = None
    right: _Node | None = None
    parent: _Node | None = None
    reverse: bool = False
    total: int = field(init=False)

    def __post_init__(self) -> None:
        self.total = self.weight


def _auxiliary_root(node: _Node) -> bool:
    parent = node.parent
    return parent is None or (parent.left is not node and parent.right is not node)


def _toggle(node: _Node) -> None:
    node.left, node.right = node.right, node.left
    node.reverse = not node.reverse


def _push(node: _Node) -> None:
    if node.reverse:
        for child in (node.left, node.right):
            if child is not None:
                _toggle(child)
        node.reverse = False


def _pull(node: _Node) -> None:
    node.total = node.weight + sum(child.total for child in (node.left, node.right) if child is not None)


def _rotate(node: _Node) -> None:
    parent = node.parent
    grandparent = parent.parent
    parent_was_root = _auxiliary_root(parent)
    if parent.left is node:
        moved = node.right
        parent.left, node.right = moved, parent
    else:
        moved = node.left
        parent.right, node.left = moved, parent
    if moved is not None:
        moved.parent = parent
    parent.parent, node.parent = node, grandparent
    if not parent_was_root:
        if grandparent.left is parent:
            grandparent.left = node
        else:
            grandparent.right = node
    _pull(parent)
    _pull(node)


def _splay(node: _Node) -> None:
    ancestry = [node]
    while not _auxiliary_root(ancestry[-1]):
        ancestry.append(ancestry[-1].parent)
    for ancestor in reversed(ancestry):
        _push(ancestor)
    while not _auxiliary_root(node):
        parent = node.parent
        if not _auxiliary_root(parent):
            aligned = (parent.left is node) == (parent.parent.left is parent)
            _rotate(parent if aligned else node)
        _rotate(node)


def _access(node: _Node) -> None:
    exposed = None
    current = node
    while current is not None:
        _splay(current)
        current.right = exposed
        _pull(current)
        exposed, current = current, current.parent
    _splay(node)


def _make_root(node: _Node) -> None:
    _access(node)
    _toggle(node)


def _find_root(node: _Node) -> _Node:
    _access(node)
    _push(node)
    while node.left is not None:
        node = node.left
        _push(node)
    _splay(node)
    return node


class CategoryForest:
    """Splay-based link-cut tree used for the guided dynamic topology exercise."""

    def __init__(self, weights: Mapping[str, int]):
        self._nodes = {label: _Node(weight) for label, weight in weights.items()}

    def link(self, first: str, second: str) -> None:
        left, right = self._nodes[first], self._nodes[second]
        _make_root(left)
        if _find_root(right) is left:
            raise ValueError("Link would make a cycle.")
        left.parent = right

    def cut(self, first: str, second: str) -> None:
        left, right = self._nodes[first], self._nodes[second]
        _make_root(left)
        _access(right)
        if right.left is not left or left.right is not None:
            raise ValueError("Cut requires a directly connected edge.")
        right.left, left.parent = None, None
        _pull(right)

    def connected(self, first: str, second: str) -> bool:
        return _find_root(self._nodes[first]) is _find_root(self._nodes[second])

    def path_sum(self, first: str, second: str) -> int:
        if not self.connected(first, second):
            raise ValueError("The categories are in disconnected components.")
        left, right = self._nodes[first], self._nodes[second]
        _make_root(left)
        _access(right)
        return right.total


def category_evidence() -> dict:
    parents = {"Marketplace": None, "Computing": "Marketplace", "Peripherals": "Marketplace",
               "Laptops": "Computing", "Storage": "Computing", "Audio": "Peripherals"}
    weights = {"Marketplace": 1, "Computing": 5, "Peripherals": 3,
               "Laptops": 15, "Storage": 9, "Audio": 7}
    hld = CategoryPaths(parents, weights)
    path = hld.path("Laptops", "Audio")
    forest = CategoryForest(weights)
    for node, parent in parents.items():
        if parent is not None:
            forest.link(node, parent)
    before = forest.path_sum("Laptops", "Audio")
    forest.cut("Audio", "Peripherals")
    disconnected = not forest.connected("Laptops", "Audio")
    forest.link("Audio", "Computing")
    after = forest.path_sum("Laptops", "Audio")
    try:
        forest.link("Marketplace", "Audio")
    except ValueError as error:
        rejected = True
        reason = str(error)
    else:
        rejected = False
        reason = "The forest accepted a cycle."
    rebuilt = CategoryPaths({**parents, "Audio": "Computing"}, weights).path("Laptops", "Audio")
    preserved = forest.path_sum("Laptops", "Audio") == after if rejected else False
    move = {"node": "Audio", "old_parent": "Peripherals", "new_parent": "Computing",
            "before_total": before, "disconnected_after_cut": disconnected, "after_total": after,
            "cycle_rejected": rejected, "cycle_reason": reason, "after_rejected_total_preserved": preserved,
            "rebuilt": rebuilt, "steps": [
                {"operation": "access", "nodes": ["Laptops", "Audio"], "total": before},
                {"operation": "cut", "nodes": ["Audio", "Peripherals"], "disconnected": disconnected},
                {"operation": "link", "nodes": ["Audio", "Computing"]},
                {"operation": "access", "nodes": ["Laptops", "Audio"], "total": after},
                {"operation": "reject link", "nodes": ["Marketplace", "Audio"], "rejected": rejected},
            ]}
    verified = (path["verified"] and rebuilt["verified"] and before == path["total"] == 31
                and after == rebuilt["total"] == 27 and disconnected and rejected and preserved)
    return {"parents": parents, "weights": weights, "path": path, "move": move, "verified": verified}


def _validate_range(length: int, left: int, right: int) -> None:
    if not 0 <= left <= right <= length:
        raise ValueError(f"Expected a half-open range between 0 and {length}.")


def mo_distinct(events: Sequence[str], ranges: Sequence[tuple[int, int]]) -> dict:
    """Answer range-distinct queries in caller order and log changes to the Mo window."""
    block_size = max(1, isqrt(len(events)))
    for left, right in ranges:
        _validate_range(len(events), left, right)

    def window_order(index: int) -> tuple[int, int]:
        left, right = ranges[index]
        block = left // block_size
        return block, -right if block % 2 else right

    order = sorted(range(len(ranges)), key=window_order)
    left = right = moves = 0
    frequencies: dict[str, int] = {}
    results = [0] * len(ranges)
    trace = []

    def add(index: int) -> None:
        product = events[index]
        frequencies[product] = frequencies.get(product, 0) + 1

    def remove(index: int) -> None:
        product = events[index]
        count = frequencies[product] - 1
        if count == 0:
            del frequencies[product]
        else:
            frequencies[product] = count

    for index in order:
        start, stop = ranges[index]
        shift = abs(start - left) + abs(stop - right)
        while left > start:
            left -= 1
            add(left)
        while right < stop:
            add(right)
            right += 1
        while left < start:
            remove(left)
            left += 1
        while right > stop:
            right -= 1
            remove(right)
        moves += shift
        results[index] = len(frequencies)
        trace.append({"query": index, "left": start, "right": stop,
                      "distinct": results[index], "moves": shift, "total_moves": moves})

    expected = [len(set(events[start:stop])) for start, stop in ranges]
    return {"results": results, "expected": expected, "moves": moves,
            "naive_visits": sum(stop - start for start, stop in ranges), "order": order,
            "block_size": block_size, "trace": trace, "verified": results == expected}


def _block_parts(length: int, block_size: int, left: int, right: int) -> Iterator[tuple[int, int, int | None]]:
    """Yield full indexed blocks and unaligned parts in the supplied query range."""
    while left < right:
        block = left // block_size
        stop = min(length, (block + 1) * block_size)
        covered_end = min(stop, right)
        full_block = left == block * block_size and stop == covered_end
        yield left, covered_end, block if full_block else None
        left = covered_end


class SortedBlocks:
    """Static square-root buckets with sorted entries for threshold counts."""

    def __init__(self, values: Sequence[str]):
        self.values = tuple(values)
        self.block_size = max(1, isqrt(len(values)))
        self.blocks = [sorted(values[left:left + self.block_size])
                       for left in range(0, len(values), self.block_size)]

    def _threshold_steps(self, left: int, right: int, threshold: str) -> Iterator[dict]:
        _validate_range(len(self.values), left, right)
        for start, stop, block in _block_parts(len(self.values), self.block_size, left, right):
            if block is None:
                count = sum(value <= threshold for value in self.values[start:stop])
                method = "edge scan"
            else:
                count = bisect_right(self.blocks[block], threshold)
                method = "binary search"
            yield {"left": start, "right": stop, "count": count, "method": method}

    def count_le(self, left: int, right: int, threshold: str) -> int:
        return sum(step["count"] for step in self._threshold_steps(left, right, threshold))

    def count_at_most(self, left: int, right: int, threshold: str) -> dict:
        steps = list(self._threshold_steps(left, right, threshold))
        count = sum(step["count"] for step in steps)
        expected = sum(value <= threshold for value in self.values[left:right])
        return {"left": left, "right": right, "threshold": threshold, "block_size": self.block_size,
                "count": count, "expected": expected, "steps": steps, "verified": count == expected}


def sqrt_sum_trace(values: Sequence[int], left: int, right: int) -> dict:
    _validate_range(len(values), left, right)
    block_size = max(1, isqrt(len(values)))
    block_sums = [sum(values[start:start + block_size]) for start in range(0, len(values), block_size)]
    steps = []
    for start, stop, block in _block_parts(len(values), block_size, left, right):
        total = sum(values[start:stop]) if block is None else block_sums[block]
        steps.append({"left": start, "right": stop, "total": total,
                      "method": "edge scan" if block is None else "stored sum"})
    total = sum(step["total"] for step in steps)
    expected = sum(values[left:right])
    return {"values": list(values), "left": left, "right": right, "block_size": block_size,
            "total": total, "expected": expected, "steps": steps, "verified": total == expected}


def offline_evidence() -> dict:
    events = [f"P{value:05d}" for value in (1, 3, 2, 3, 4, 1, 3, 5, 2, 6, 4, 1, 5, 3, 6, 2)]
    ranges = [(0, 16), (1, 11), (3, 14), (8, 12), (0, 16), (9, 9), (15, 16)]
    mo = mo_distinct(events, ranges)
    sorted_blocks = SortedBlocks(events).count_at_most(1, 14, "P00003")
    sqrt_blocks = sqrt_sum_trace([int(event[1:]) for event in events], 1, 14)
    return {"events": events, "ranges": ranges, "mo": mo, "sorted_blocks": sorted_blocks,
            "sqrt_blocks": sqrt_blocks,
            "verified": (mo["verified"] and mo["results"] == [6, 6, 6, 4, 6, 0, 1]
                         and sorted_blocks["verified"] and sqrt_blocks["verified"])}
