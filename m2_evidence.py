"""Capture reproducible Milestone M2 fixtures, oracle results and workloads."""

import argparse
import json
from pathlib import Path
import platform
from random import Random
from tempfile import NamedTemporaryFile
from time import perf_counter_ns

from category_offline import category_evidence, mo_distinct, offline_evidence
from core import load_catalogue
from exact import view_events
from ranges import range_evidence, snapshot_evidence
from substrings import SuffixArrayIndex, SuffixAutomataIndex, scan_substrings, substring_evidence


REPORT_PATH = Path(__file__).resolve().parent / 'evidence' / 'm2.json'


def substring_workload():
    rows = []
    patterns = ('laptop', 'USB-C', 'Model', 'no such catalogue term')
    for size in (20, 1000):
        documents = [(product.id, product.description) for product in load_catalogue(size)]
        reference = [scan_substrings(documents, pattern) for pattern in patterns]
        for adapter in (SuffixArrayIndex, SuffixAutomataIndex):
            start = perf_counter_ns()
            index = adapter(documents)
            build_ms = (perf_counter_ns() - start) / 1_000_000
            start = perf_counter_ns()
            results = [index.search(pattern) for pattern in patterns]
            query_ms = (perf_counter_ns() - start) / 1_000_000
            rows.append({'products': size, 'method': adapter.__name__, 'stats': index.stats,
                         'build_ms': build_ms, 'batch_query_ms': query_ms,
                         'verified': results == reference})
    return {'patterns': list(patterns), 'scope': 'One cold Python build and one four-query batch per row.',
            'rows': rows, 'verified': all(row['verified'] for row in rows)}


def offline_workload():
    seed = 712
    rng = Random(seed)
    ids = [event.product_id for event in view_events(load_catalogue(1000), 512)]
    ranges = [tuple(sorted((rng.randrange(len(ids) + 1), rng.randrange(len(ids) + 1)))) for _ in range(300)]
    return {'seed': seed, 'event_count': len(ids), 'interval_count': len(ranges),
            'intervals': ranges, **mo_distinct(ids, ranges)}


def run_evidence():
    sections = {'ranges': range_evidence(), 'snapshots': snapshot_evidence(),
                'substring': substring_evidence(), 'categories': category_evidence(), 'offline': offline_evidence()}
    workloads = {'description_lookup': substring_workload(), 'historical_views': offline_workload()}
    verified = all(section['verified'] for section in (*sections.values(), *workloads.values()))
    return {'milestone': 'M2', 'verified': verified,
            'hardware': {'system': platform.platform(), 'python': platform.python_version(),
                         'scope': 'Local Python wall-clock timings. Block and node counts describe their documented models.'},
            **sections, 'workloads': workloads}


def load_evidence(path=REPORT_PATH):
    with Path(path).open(encoding='utf-8') as source:
        return json.load(source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=REPORT_PATH)
    args = parser.parse_args()
    result = run_evidence()
    if not result['verified']:
        raise SystemExit('An M2 experiment disagreed with its reference.')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=args.output.parent, mode='w', encoding='utf-8', delete=False) as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.write('\n')
    Path(output.name).replace(args.output)
    print(f'M2 exactness checks passed. Evidence saved to {args.output.resolve()}.')


if __name__ == '__main__':
    main()
