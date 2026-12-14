"""Generate deterministic fixtures and exact-reference comparisons for M3."""

import argparse
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from core import load_catalogue
from membership import membership_evidence, visitor_evidence
from near_duplicates import duplicate_evidence
from probabilistic import analytics
from sketches import frequency_evidence, heavy_hitter_evidence, latency_evidence


REPORT_PATH = Path(__file__).resolve().parent / 'evidence' / 'm3.json'


def run_evidence():
    sessions = {
        'membership': membership_evidence(), 'visitors': visitor_evidence(),
        'frequency': frequency_evidence(), 'latency': latency_evidence(),
        'near_duplicates': duplicate_evidence(), 'heavy_hitters': heavy_hitter_evidence(),
    }
    example = analytics(load_catalogue(1000), {})
    return {'milestone': 'M3', 'sessions': [13, 14, 15, 16, 17, 18],
            'verified': example['verified'] and all(section['verified'] for section in sessions.values()),
            'guarantees': {
                'membership': 'A standard Bloom filter has no false negatives after valid inserts. False positives are possible.',
                'visitors': 'HyperLogLog cardinality error is statistical. Compatible sketches merge by register maxima.',
                'frequency': 'For nonnegative updates, Count-Min estimates are at least exact counts. The additive bound is probabilistic.',
                'latency': 't-digest errors are measured against exact linear quantiles in this replay.',
                'near_duplicates': 'Candidate precision and recall are empirical. Each proposed match uses exact Jaccard.',
                'heavy_hitters': 'Misra–Gries and Space-Saving tracked count intervals and frequent-item inclusion follow deterministic bounds.',
            }, **sessions, 'catalogue_replay': example}


def load_evidence(path=REPORT_PATH):
    with Path(path).open(encoding='utf-8') as source:
        return json.load(source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=REPORT_PATH)
    args = parser.parse_args()
    result = run_evidence()
    if not result['verified']:
        raise SystemExit('An M3 experiment violated its reference invariant.')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=args.output.parent, mode='w', encoding='utf-8', delete=False) as output:
        json.dump(result, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write('\n')
    Path(output.name).replace(args.output)
    print(f'M3 evidence saved to {args.output.resolve()}.')


if __name__ == '__main__':
    main()
