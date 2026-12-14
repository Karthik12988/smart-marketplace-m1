# Milestone M3 evidence and viva guide

Smart Marketplace Search and Real-Time Analytics System · Algorithm Engineering for Data Systems (26CS5206E) · Sessions 13–18

From the project directory, run `python m3_evidence.py` to regenerate the seeded experiments and `python verify.py` to check the milestones. The M3 dashboard replays synthetic data and computes exact references for side-by-side comparison. [Generated evidence JSON](m3.json)

## L13_T13 · Bloom filters for catalogue membership

**Fixture and implementation.** Run `membership_evidence()` in `membership.py`. Each row loads a fixed set of product IDs and probes 20 present IDs and 5,000 absent IDs. The insertion-only Bloom filter uses a packed bit array and double hashing with a nonzero stride. A negative probe skips the exact membership lookup. A positive probe reaches the exact ID set, which decides the result during CSV import.

**Expected and observed.** All inserted IDs remained visible and all gated decisions matched the exact set. For 300 inserted IDs and a 1% target, the modeled rate was 0.998%. The experiment saw 61 false positives among 5,000 absent probes, or 1.22%, using 360 bytes of bit storage. The 2,000-ID case saw 39 false positives and the 5,000-ID case saw 51 at the same target. The estimates use the standard uniform-hash occupancy model. Bit-array bytes measure the packed payload.

**Variant traces and viva.** The scalable fixture inserts 71 IDs into layers with capacities 16, 32, and 64, reserving successive modeled risk budgets of 0.5%, 0.25%, and 0.125%. Membership is the logical OR across layers. In the counting example, A and B share position 1. Decrementing counters for A keeps B visible. Clearing A’s bits loses B. The cuckoo trace inserts C into a crowded bucket, moves the displaced fingerprint for A to its alternate bucket, and then removes the confirmed B fingerprint. Derive how array width and hash count change the modeled false-positive rate, and explain why deletion needs proof of a prior outstanding insertion.

## L14_T14 · HyperLogLog for unique visitors

**Fixture and implementation.** Run `visitor_evidence()` in `membership.py`. Replay each fixed set of visitor IDs and repeat every third ID. The trace shows a hash selecting a register and setting its maximum leading-zero rank. Linear counting uses the empty registers for small cardinalities. When one visitor is repeated six times at precision 4, the estimate is 1.033, identical to the single-event estimate. An empty sketch estimates zero.

**Expected and observed.** The 4,096-visitor case produced these absolute relative errors. The evidence includes estimates for all five exact cardinalities and three hash seeds.

| Precision | Register bytes | Seed 19 | Seed 42 | Seed 97 |
| ---: | ---: | ---: | ---: | ---: |
| 6 | 64 | 12.94% | 2.74% | 5.12% |
| 8 | 256 | 6.34% | 0.22% | 0.38% |
| 10 | 1,024 | 4.40% | 0.43% | 0.39% |

**Model and viva.** The expected relative standard error is approximately `1.04 / √m` in the large-cardinality regime with `m` registers and a suitable hash. Individual runs vary. Merging by registerwise maximum matched a one-pass sketch on the split fixture. Explain why the same hash convention, precision, and seed are needed and why summing two estimates counts overlapping visitors twice.

## L15_T15 · Count-Min Sketch for search frequency

**Fixture and implementation.** Run `frequency_evidence()` in `sketches.py`. Its narrow collision trace puts 100 `gaming laptop` updates and one `rare query 7` update in the same counter. The one-row, three-column sketch estimates the rare query at 101. The exact count is 1. On the 4,096-query skewed stream, the evidence compares four parameter settings with a full frequency map.

**Expected and observed.** Every tested estimate was at least its exact count. The maximum observed excess decreased from 1,073 with a 14×3 sketch at epsilon 0.2 to 33 with a 55×3 sketch at epsilon 0.05 and delta 0.1. The 55×3 counters occupy 1,320 payload bytes. Including retained Python row and key storage, the report estimates 1,919 bytes for the sketch and 40,235 for the exact map. For epsilon 0.05, lowering delta to 0.01 used five rows and the observed maximum excess was 25. The loosest sketch exceeded its modeled additive bound on one of 525 distinct observed keys.

**Model and viva.** Set the width to `ceil(e / epsilon)` and depth to `ceil(ln(1 / delta))`. Under independent uniform row hashes and nonnegative updates, each row can only add collision counts. The probability that a queried key’s minimum exceeds its exact count by more than `epsilon × total updates` is at most delta under that model. Explain why narrower rows and fewer rows affect distinct parts of the argument, and why these point queries require a supplied key.

## L16_T16 · t-digest latency percentiles

**Fixture and implementation.** Run `latency_evidence()` in `sketches.py`. The sorted fixture `[1, 1, 2, 3, 8, 50, 100]` milliseconds gives p50, p95, and p99 of 3, 85, and 97 milliseconds using linear interpolation at `q × (n−1)`. At compression 50, the digest agreed with all three. The seeded latency stream adds a tail of slow responses to 4,096 readings.

**Expected and observed.** The evidence records all three percentile errors at four compression settings. These p99 errors show the trade-off in the measured fixture. Signed value error is estimate minus reference. Absolute rank error divides the estimated position’s distance from the target position by `n−1` and uses zero inside an equal-value tie interval.

| Compression | Centroids | Estimated retained bytes | p99 value error |
| ---: | ---: | ---: | ---: |
| 15 | 18 | 2,152 | +43.805 ms |
| 30 | 36 | 4,024 | +15.323 ms |
| 60 | 75 | 7,736 | −0.481 ms |
| 120 | 148 | 13,372 | −7.017 ms |

**Model and viva.** The arcsine scale uses smaller clusters near the extremes. The table measures retained centroids and buffer after compression. The evidence also records the peak buffer size and the memory estimate for the full sorted list. Explain how a small rank error can coincide with a large latency error in a sparse tail, and why these accuracy measurements are empirical.

## L17_T17 · Near-duplicate listings and locality-sensitive hashing

**Fixture and implementation.** Run `duplicate_evidence()` in `near_duplicates.py`. The labelled fixture uses identical, lightly edited, and unrelated descriptions. Normalize text with Unicode case folding and form unique word bigrams with a single-token fallback. MinHash estimates set similarity from the agreement rate of 60 components. LSH compares 15 bands of four components. A separate 64-bit SimHash path uses a Hamming cutoff. The review applies exact Jaccard similarity to candidate pairs and uses exhaustive pair comparison to measure misses on the bounded sample.

**Expected and observed.** The labelled exact pair scored 1, edited examples scored 10/12, 8/12, and 7/11, and the unrelated pair scored 0. At an exact Jaccard cutoff of 0.55 and Hamming cutoff of 12, both filters returned five of seven reference-positive pairs, with candidate precision of 100% and recall of 71.4%. Raising the Hamming cutoff to 20 returned all seven through SimHash in this fixture. With Jaccard raised to 0.75 and Hamming set to 12, each filter returned three qualifying pairs and two false positives. The evidence also repeats the comparison over three seeds.

**Model and viva.** Each description has 60 unsigned 64-bit MinHash components and one 64-bit SimHash fingerprint, or 488 bytes of numeric signature data before the Python objects, LSH buckets, and exact shingle sets. Explain the probability of sharing at least one LSH band under independent MinHash components. Explain why Jaccard is an overlap ratio and SimHash compares bit differences. Candidate precision divides qualifying candidates by retrieved candidates. Recall divides qualifying candidates by all exact-positive pairs. A missing candidate lowers recall even when every reviewed pair is correct.

## L18_T18 · Heavy hitters and approximation review

**Fixture and implementation.** Run `heavy_hitter_evidence()` in `sketches.py`. The two-counter trace processes `A, B, A, C, D, A, E, A, F, B, A`. A appears five times. Misra–Gries performs three decrement rounds and retains A at 2. Space-Saving retains A at 6 with a recorded error bound of 5. The report replays a seeded skewed product stream with 4, 8, 16, and 32 counters, recording candidate memory, estimate errors, and coverage of the corresponding exact top-k ranking.

**Expected and observed.** The 4,096-event skewed stream with eight counters gave top-eight coverage of 62.5% for each method. Misra–Gries retained a map estimated at 963 bytes, Space-Saving at 1,711 bytes, and the exact frequency map at 38,754 bytes on the measured runtime. These measures include retained Python objects for the maps. Coverage uses count descending and product ID ascending to resolve exact ties.

**Model and viva.** With `k` counters and `N` events, Misra–Gries retains any item occurring more than `N/(k+1)` times and underestimates by at most the number of decrement rounds. Space-Saving retains any item above `N/k`, and its per-key estimates have deterministic upper errors from the replacement counts. Retention can coexist with ordering errors for nearby frequencies. Derive the Misra–Gries threshold by counting the `k+1` events a full decrement round cancels. Then classify Count-Min’s probabilistic point-query bound, the statistical HyperLogLog error scale, and t-digest’s empirical quantile error.
