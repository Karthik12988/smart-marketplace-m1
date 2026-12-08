"""Exact description lookup and guided suffix-structure traces for Sessions 9 and 10."""

from array import array
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from typing import Sequence


Documents = Sequence[tuple[str, str]]


def scan_substrings(documents: Documents, needle: str) -> list[str]:
    """Return matching document IDs in input order for a nonempty literal."""
    if not needle:
        return []
    return [product_id for product_id, text in documents if needle in text]


def _text_symbol(character: str) -> int:
    return ord(character) + 1


def _suffix_order(symbols: array, separators: int) -> array:
    """Rank successively doubled prefixes using a single integer sort key."""
    size = len(symbols)
    if size < 2:
        return array('I', range(size))
    ranks = array('I', (symbol + separators + 1 for symbol in symbols))
    order = list(range(size))
    width = max(ranks) + 1
    gap = 1
    while gap < size:
        limit = size - gap

        def rank_pair(position):
            following = ranks[position + gap] if position < limit else 0
            return ranks[position] * width + following

        order.sort(key=rank_pair)
        next_ranks = array('I', [0]) * size
        previous_key = -1
        rank = 0
        for position in order:
            key = rank_pair(position)
            if key != previous_key:
                rank += 1
                previous_key = key
            next_ranks[position] = rank
        if rank == size:
            break
        ranks = next_ranks
        width = rank + 1
        gap *= 2
    return array('I', order)


def _adjacent_prefixes(symbols: array, order: array) -> array:
    """Compute LCP against the previous sorted suffix with Kasai's algorithm."""
    size = len(order)
    inverse = array('I', [0]) * size
    for rank, position in enumerate(order):
        inverse[position] = rank
    prefixes = array('I', [0]) * size
    common = 0
    for position, rank in enumerate(inverse):
        if rank == 0:
            common = 0
            continue
        previous = order[rank - 1]
        limit = size - max(position, previous)
        while common < limit and symbols[position + common] == symbols[previous + common]:
            common += 1
        prefixes[rank] = common
        common = max(0, common - 1)
    return prefixes


class SuffixArrayIndex:
    """One suffix array with distinct, non-queryable separators for each document."""

    def __init__(self, documents: Documents):
        self._ids = []
        self._starts = array('I')
        self._symbols = array('i')
        for number, (product_id, text) in enumerate(documents, 1):
            self._ids.append(product_id)
            self._starts.append(len(self._symbols))
            self._symbols.extend(map(_text_symbol, text))
            self._symbols.append(-number)
        self._order = _suffix_order(self._symbols, len(self._ids))
        self._prefixes = _adjacent_prefixes(self._symbols, self._order)
        self.stats = {
            'documents': len(self._ids),
            'characters': len(self._symbols) - len(self._ids),
            'suffixes': len(self._order),
            'lcp_entries': len(self._prefixes),
            'max_lcp': max(self._prefixes, default=0),
        }

    def _compare_prefix(self, position: int, pattern: tuple[int, ...]) -> int:
        for offset, target in enumerate(pattern):
            # Each suffix reaches a negative separator before leaving the array.
            current = self._symbols[position + offset]
            if current != target:
                return -1 if current < target else 1
        return 0

    def _bound(self, pattern: tuple[int, ...], upper: bool = False, start: int = 0) -> int:
        left, right = start, len(self._order)
        while left < right:
            middle = (left + right) // 2
            difference = self._compare_prefix(self._order[middle], pattern)
            if difference < 0 or (upper and difference == 0):
                left = middle + 1
            else:
                right = middle
        return left

    def search(self, needle: str) -> list[str]:
        if not needle:
            return []
        pattern = tuple(map(_text_symbol, needle))
        start = self._bound(pattern)
        end = self._bound(pattern, upper=True, start=start)
        owners = {
            bisect_right(self._starts, self._order[rank]) - 1
            for rank in range(start, end)
        }
        return [self._ids[owner] for owner in sorted(owners)]


@dataclass(slots=True)
class _State:
    length: int
    link: int = -1
    edges: dict[int, int] = field(default_factory=dict)


def _build_automaton(text: str, steps: list[dict] | None = None) -> tuple[list[_State], int]:
    states = [_State(0)]
    last = clones = 0
    for character in text:
        symbol = ord(character)
        current = len(states)
        states.append(_State(states[last].length + 1))
        parent = last
        trace = None if steps is None else {
            'character': character, 'state': current, 'added_from': [], 'clone': None,
        }
        while parent >= 0 and symbol not in states[parent].edges:
            states[parent].edges[symbol] = current
            if trace is not None:
                trace['added_from'].append(parent)
            parent = states[parent].link
        if parent < 0:
            states[current].link = 0
        else:
            target = states[parent].edges[symbol]
            if states[parent].length + 1 == states[target].length:
                states[current].link = target
            else:
                clone = len(states)
                original_link = states[target].link
                states.append(_State(states[parent].length + 1, original_link, states[target].edges.copy()))
                redirected = None if trace is None else []
                while parent >= 0 and states[parent].edges.get(symbol) == target:
                    states[parent].edges[symbol] = clone
                    if redirected is not None:
                        redirected.append(parent)
                    parent = states[parent].link
                states[target].link = states[current].link = clone
                clones += 1
                if trace is not None:
                    trace['clone'] = {'state': clone, 'copied_state': target,
                                      'inherited_link': original_link, 'redirected_from': redirected}
        if trace is not None:
            trace['suffix_link'] = states[current].link
            steps.append(trace)
        last = current
    return states, clones


class SuffixAutomataIndex:
    """One automaton per description, stored as packed state and transition arrays."""

    def __init__(self, documents: Documents):
        self._ids = []
        self._roots = array('I')
        self._offsets = array('I', [0])
        self._labels = array('I')
        self._targets = array('I')
        characters = clones = 0
        for product_id, text in documents:
            self._ids.append(product_id)
            base = len(self._offsets) - 1
            self._roots.append(base)
            states, document_clones = _build_automaton(text)
            for state in states:
                for label, target in sorted(state.edges.items()):
                    self._labels.append(label)
                    self._targets.append(base + target)
                self._offsets.append(len(self._labels))
            characters += len(text)
            clones += document_clones
        self.stats = {
            'documents': len(self._ids), 'characters': characters,
            'states': len(self._offsets) - 1, 'transitions': len(self._labels), 'clones': clones,
        }

    def _contains(self, state: int, pattern: tuple[int, ...]) -> bool:
        for label in pattern:
            start, end = self._offsets[state], self._offsets[state + 1]
            edge = bisect_left(self._labels, label, start, end)
            if edge == end or self._labels[edge] != label:
                return False
            state = self._targets[edge]
        return True

    def search(self, needle: str) -> list[str]:
        if not needle:
            return []
        pattern = tuple(map(ord, needle))
        return [product_id for product_id, root in zip(self._ids, self._roots) if self._contains(root, pattern)]


def _dc3_banana(text: str, expected: list[int]) -> dict:
    """Trace the nonrecursive DC3 case where the sampled triples are all distinct."""
    size = len(text)
    symbols = [ord(character) for character in text] + [0] * 3
    sample = [position for position in range(size) if position % 3]
    triples = sorted((tuple(symbols[position:position + 3]), position) for position in sample)
    assert len(triples) == len({triple for triple, _ in triples})
    assert size % 3 == 0
    rank = {position: name for name, (_, position) in enumerate(triples, 1)}
    mod12 = [position for _, position in triples]
    mod0 = sorted(range(0, size, 3), key=lambda position: (symbols[position], rank[position + 1]))
    comparisons = []
    merged = []
    first = second = 0
    while first < len(mod0) and second < len(mod12):
        left, right = mod0[first], mod12[second]
        residue = right % 3
        left_key = (*symbols[left:left + residue], rank.get(left + residue, 0))
        right_key = (*symbols[right:right + residue], rank.get(right + residue, 0))
        choose_left = left_key < right_key
        chosen = left if choose_left else right
        comparisons.append({'mod0': left, 'sample': right, 'sample_residue': residue,
                            'mod0_key': list(left_key), 'sample_key': list(right_key), 'chosen': chosen})
        merged.append(chosen)
        first += choose_left
        second += not choose_left
    merged.extend(mod0[first:])
    merged.extend(mod12[second:])
    return {
        'text': text, 'sample_positions': sample,
        'sample_sort': [{'position': position, 'residue': position % 3, 'triple': list(triple),
                         'rank': rank[position]} for triple, position in triples],
        'mod0_order': mod0, 'sample_order': mod12, 'merge_steps': comparisons,
        'result': merged, 'verified': merged == expected,
        'rule': 'A tied sampled triple needs recursive naming. In this fixture the names are unique. '
                'Compare one symbol plus a sampled rank against residue 1, and two symbols plus a sampled rank against residue 2. '
                'Zero pads the end of the text. Symbols in the trace are Unicode integers.',
    }


def substring_evidence() -> dict:
    """Return the toy construction traces and independently checked query results."""
    toy = 'banana'
    symbols = array('i', map(_text_symbol, toy))
    order = _suffix_order(symbols, 0)
    prefixes = _adjacent_prefixes(symbols, order)
    expected_order = [5, 3, 1, 0, 4, 2]
    expected_lcp = [0, 1, 3, 0, 0, 2]
    suffix_trace = {
        'text': toy, 'order': list(order), 'lcp': list(prefixes), 'expected_order': expected_order,
        'expected_lcp': expected_lcp,
        'rows': [{'position': position, 'suffix': toy[position:], 'lcp': prefix}
                 for position, prefix in zip(order, prefixes)],
        'verified': list(order) == expected_order and list(prefixes) == expected_lcp,
    }
    dc3 = _dc3_banana(toy, expected_order)
    trace = []
    states, clones = _build_automaton(toy, trace)
    automaton_trace = {
        'text': toy, 'clones': clones, 'states': len(states), 'rows': trace,
        'transitions': [{'state': number, 'max_length': state.length, 'suffix_link': state.link,
                         'edges': [{'symbol': chr(symbol), 'target': target}
                                   for symbol, target in sorted(state.edges.items())]}
                        for number, state in enumerate(states)],
        'verified': clones == 3 and len(states) == 10,
    }
    documents = [('D01', 'banana'), ('D02', 'bandana'), ('D03', 'alpha'), ('D04', 'beta'),
                 ('D05', 'Straße 🎧')]
    suffix_array = SuffixArrayIndex(documents)
    automata = SuffixAutomataIndex(documents)
    queries = []
    for needle, expected in [('ana', ['D01', 'D02']), ('band', ['D02']), ('habe', []),
                              ('missing', []), ('ANA', []), ('🎧', ['D05']), ('', [])]:
        scan = scan_substrings(documents, needle)
        suffix_results = suffix_array.search(needle)
        automaton_results = automata.search(needle)
        queries.append({'needle': needle, 'expected': expected, 'scan': scan,
                        'suffix_array': suffix_results, 'automaton': automaton_results,
                        'verified': scan == suffix_results == automaton_results == expected})
    return {
        'verified': (suffix_trace['verified'] and dc3['verified'] and automaton_trace['verified']
                     and all(row['verified'] for row in queries)),
        'documents': [{'id': product_id, 'description': text} for product_id, text in documents],
        'suffix_array': suffix_trace, 'dc3': dc3, 'automaton': automaton_trace, 'queries': queries,
        'stats': {'suffix_array': suffix_array.stats, 'automaton': automata.stats},
    }
