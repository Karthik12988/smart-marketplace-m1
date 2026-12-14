"""Candidate retrieval with exact shingle-set verification for Session 17."""

from collections import defaultdict
from hashlib import blake2b, shake_256
from itertools import combinations
import re
from struct import Struct
from typing import Sequence
from unicodedata import normalize


MAX_DOCUMENTS = 120
PAIR_PREVIEW = 40
MINHASH_COMPONENTS = 60
BAND_SIZE = 4
SIMHASH_BITS = 64
DEFAULT_SEED = 1729

_WORDS = re.compile(r"[^\W_]+")
_MINHASH_DIGEST = Struct(f">{MINHASH_COMPONENTS}Q")
_LARGEST_RANK = (1 << SIMHASH_BITS) - 1


def word_shingles(description: str) -> set[tuple[str, ...]]:
    """Return case-folded word bigrams, or a singleton for a one-word text."""
    words = _WORDS.findall(normalize("NFKC", description).casefold())
    if len(words) < 2:
        return {(words[0],)} if words else set()
    return set(zip(words, words[1:]))


def jaccard(left: set, right: set) -> float:
    """Compute the exact Jaccard ratio, with two empty sets treated as identical."""
    shared = len(left & right)
    union = len(left) + len(right) - shared
    return shared / union if union else 1.0


def _fingerprints(shingles: set[tuple[str, ...]], salt: bytes) -> tuple[tuple[int, ...], int]:
    minima = [_LARGEST_RANK] * MINHASH_COMPONENTS
    votes = [0] * SIMHASH_BITS
    for shingle in shingles:
        # The separator cannot occur inside a word token.
        packed = "\x1f".join(shingle).encode("utf-8")
        ranks = _MINHASH_DIGEST.unpack(shake_256(b"market-minhash-v1" + salt + packed).digest(_MINHASH_DIGEST.size))
        for index, rank in enumerate(ranks):
            if rank < minima[index]:
                minima[index] = rank

        fingerprint = int.from_bytes(blake2b(packed, digest_size=8, key=salt, person=b"market-simhash").digest(), "big")
        for bit in range(SIMHASH_BITS):
            votes[bit] += 1 if fingerprint & (1 << bit) else -1

    simhash = sum(1 << bit for bit, vote in enumerate(votes) if vote > 0)
    return tuple(minima), simhash


def _lsh_candidates(signatures: Sequence[tuple[int, ...]]) -> set[tuple[int, int]]:
    pairs = set()
    for start in range(0, MINHASH_COMPONENTS, BAND_SIZE):
        buckets = defaultdict(list)
        for document, signature in enumerate(signatures):
            buckets[signature[start:start + BAND_SIZE]].append(document)
        for bucket in buckets.values():
            pairs.update(combinations(bucket, 2))
    return pairs


def _candidate_metrics(candidates: int, accepted: int, exact_pairs: int) -> dict:
    return {
        "candidates": candidates,
        "reviewed": candidates,
        "accepted": accepted,
        "precision": accepted / candidates if candidates else None,
        "recall": accepted / exact_pairs if exact_pairs else None,
        "false_positives": candidates - accepted,
        "misses": exact_pairs - accepted,
    }


def near_duplicate_report(
    documents: Sequence[tuple[str, str]], threshold: float = 0.55, distance: int = 12, *, seed: int = DEFAULT_SEED,
) -> dict:
    """Compare two candidate filters with a complete Jaccard reference on a bounded sample."""
    if len(documents) > MAX_DOCUMENTS:
        raise ValueError(f"Near-duplicate evaluation accepts at most {MAX_DOCUMENTS} descriptions.")
    if type(threshold) not in (int, float) or not 0 <= threshold <= 1:
        raise ValueError("The Jaccard threshold must be a number between 0 and 1.")
    if type(distance) is not int or not 0 <= distance <= SIMHASH_BITS:
        raise ValueError(f"The Hamming threshold must be a whole number between 0 and {SIMHASH_BITS}.")
    if type(seed) is not int or not 0 <= seed < 2**64:
        raise ValueError("The fingerprint seed must be an unsigned 64-bit integer.")
    if any(not isinstance(product_id, str) or not product_id or not isinstance(text, str) for product_id, text in documents):
        raise ValueError("Every document needs a nonempty product ID and a description string.")
    if len({product_id for product_id, _ in documents}) != len(documents):
        raise ValueError("Document IDs must be unique.")

    salt = seed.to_bytes(8, "big")
    features_by_text = {}
    shingle_sets, signatures, simhashes = [], [], []
    for _, description in documents:
        if description not in features_by_text:
            shingles = word_shingles(description)
            signature, simhash = _fingerprints(shingles, salt)
            features_by_text[description] = (shingles, signature, simhash)
        shingles, signature, simhash = features_by_text[description]
        shingle_sets.append(shingles)
        signatures.append(signature)
        simhashes.append(simhash)

    lsh_candidates = _lsh_candidates(signatures)
    pairs = []
    exact_count = lsh_accepted = simhash_candidates = simhash_accepted = reviewed = 0
    lsh_verified = True
    for left, right in combinations(range(len(documents)), 2):
        similarity = jaccard(shingle_sets[left], shingle_sets[right])
        bits_apart = (simhashes[left] ^ simhashes[right]).bit_count()
        lsh = (left, right) in lsh_candidates
        simhash = bits_apart <= distance
        exact_match = similarity >= threshold
        exact_count += exact_match
        lsh_accepted += lsh and exact_match
        simhash_candidates += simhash
        simhash_accepted += simhash and exact_match
        candidate = lsh or simhash
        reviewed += candidate

        component_matches = [first == second for first, second in zip(signatures[left], signatures[right])]
        reference_band = any(all(component_matches[start:start + BAND_SIZE])
                             for start in range(0, MINHASH_COMPONENTS, BAND_SIZE))
        lsh_verified = lsh_verified and lsh == reference_band
        if candidate or exact_match:
            pairs.append({
                "left": documents[left][0], "right": documents[right][0],
                "similarity": similarity, "minhash": sum(component_matches) / MINHASH_COMPONENTS,
                "hamming": bits_apart, "lsh": lsh, "simhash": simhash, "exact_match": exact_match,
                "accepted": candidate and exact_match,
            })

    # Show accepted and missed exact matches first, then rejected candidates.
    pairs.sort(key=lambda pair: (not pair["exact_match"], not pair["accepted"], -pair["similarity"], pair["hamming"]))
    return {
        "documents": len(documents), "threshold": threshold, "hamming_threshold": distance,
        "exact_pairs": exact_count, "reviewed_pairs": reviewed, "pairs": pairs[:PAIR_PREVIEW],
        "pair_rows_total": len(pairs), "preview_limit": PAIR_PREVIEW,
        "methods": {
            "lsh": _candidate_metrics(len(lsh_candidates), lsh_accepted, exact_count),
            "simhash": _candidate_metrics(simhash_candidates, simhash_accepted, exact_count),
        },
        "settings": {
            "seed": seed, "minhash_components": MINHASH_COMPONENTS, "lsh_bands": MINHASH_COMPONENTS // BAND_SIZE,
            "rows_per_band": BAND_SIZE, "simhash_bits": SIMHASH_BITS,
            "shingling": "Unique case-folded word bigrams with single-word fallback. Two empty shingle sets have Jaccard 1.",
            "minhash": "Each component minimizes an independent pseudorandom ranking from SHAKE-256 output.",
            "simhash": "Each distinct shingle casts one vote per bit. Ties produce zero. All sample pairs are evaluated by Hamming distance.",
            "review": "A candidate is accepted only when its exact Jaccard score meets the threshold. No catalogue records are modified.",
        },
        "verified": lsh_verified and sum(pair["exact_match"] for pair in pairs) == exact_count,
    }


def duplicate_fixture() -> dict:
    laptop = "Lightweight laptop with 16GB memory and a backlit keyboard for work"
    headphones = "Wireless headphones with noise cancellation and a soft travel case"
    documents = [
        ("D01", laptop), ("D02", laptop), ("D03", laptop + " and study"),
        ("D04", laptop.replace("backlit", "compact")),
        ("D05", "Stainless steel insulated bottle with a leakproof cap"),
        ("D06", headphones), ("D07", headphones.replace("travel", "carry")),
        ("D08", "Cotton canvas laptop sleeve with a zipper and padded lining"),
    ]
    labels = [
        ("D01", "D02", "exact", 10, 10),
        ("D01", "D03", "edited", 10, 12),
        ("D01", "D04", "edited", 8, 12),
        ("D06", "D07", "edited", 7, 11),
        ("D01", "D05", "unrelated", 0, 17),
    ]
    return {
        "documents": [{"id": product_id, "description": text} for product_id, text in documents],
        "labels": [{"left": left, "right": right, "relationship": relationship,
                    "shared": shared, "union": union} for left, right, relationship, shared, union in labels],
    }


def _comparison(report: dict) -> dict:
    return {key: report[key] for key in ("threshold", "hamming_threshold", "exact_pairs", "methods", "verified")}


def duplicate_evidence() -> dict:
    """Replay the labelled fixture and measure candidate errors across thresholds and seeds."""
    fixture = duplicate_fixture()
    documents = [(row["id"], row["description"]) for row in fixture["documents"]]
    shingle_sets = {product_id: word_shingles(text) for product_id, text in documents}
    reference = near_duplicate_report(documents)
    labels = []
    for label in fixture["labels"]:
        left, right = shingle_sets[label["left"]], shingle_sets[label["right"]]
        observed = jaccard(left, right)
        expected = label["shared"] / label["union"]
        labels.append({**label, "expected": expected, "observed": observed,
                       "verified": len(left & right) == label["shared"] and len(left | right) == label["union"]})
    threshold_sweep = [_comparison(near_duplicate_report(documents, threshold, distance))
                       for threshold, distance in ((0.4, 12), (0.55, 6), (0.55, 12), (0.55, 20), (0.75, 12), (0.9, 12))]
    seeded_trials = [{"seed": seed, **_comparison(near_duplicate_report(documents, seed=seed))}
                     for seed in (DEFAULT_SEED, DEFAULT_SEED + 1, DEFAULT_SEED + 2)]
    return {
        "fixture": fixture, "reference": reference, "labelled_pairs": labels,
        "threshold_sweep": threshold_sweep, "seeded_trials": seeded_trials,
        "verified": all(row["verified"] for row in [reference, *labels, *threshold_sweep, *seeded_trials]),
    }
