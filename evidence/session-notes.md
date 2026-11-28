# Milestone M1 evidence and viva guide

Smart Marketplace Search and Real-Time Analytics System · Algorithm Engineering for Data Systems (26CS5206E) · Sessions 1–6

Run `python verify.py` and `python benchmarks.py` from the project directory. The reference workload starts with a 20-product hand fixture and scales to reproducible larger catalogues. Prices are integer INR, stock is in whole units, and replay events use anonymous synthetic user IDs. [Benchmark data](benchmark.json)

## L01_T01 · Computational models and the exact scan

**Input and implementation.** Use `load_catalogue(20)` and `Query("Laptops", 60000, True)` in `core.py`. `fixture_evidence()` returns the records, query, traced scan and manual reference. Count category, price and stock predicates separately because short-circuit evaluation can stop a record after the first failing predicate.

**Expected and observed.** With the inclusive price cap, the six hand-checked IDs are `P00001`, `P00003`, `P00005`, `P00009`, `P00013` and `P00017` in catalogue order. `fixture_evidence()` returned the same six IDs. The scan also matched the independent oracle at the two larger sizes.

| Products | Exact matches | Predicate checks | Simulated blocks at eight records each |
| ---: | ---: | ---: | ---: |
| 20 | 6 | 38 | 3 |
| 1,000 | 125 | 1,482 | 125 |
| 12,000 | 1,334 | 17,609 | 1,500 |

**Model and viva.** The RAM scan visits every product and uses Θ(n) work for the structured filters. The external-memory model counts `ceil(n/B)` reads when the projected records are fixed width, stored contiguously, cold initially and read in blocks of `B` records. Output writes and variable-length text fetches are separate costs. A sequential pass has good locality without tuning the code to a cache block size. On an ideal PRAM with `n` workers, computing flags has Θ(n) work and constant span. Stable output compaction using a prefix sum has logarithmic span and linear work under the same abstraction. Explain what happens to the lower bound on execution time with a finite number of workers and why equal RAM work can produce different wall-clock timings.

## L02_T02 · Memory layout and hardware bottlenecks

**Input and implementation.** The same packed catalogue projection is traversed in contiguous order and through a deterministic shuffled index order. Both traversals visit every test record and use equivalent filtering. Run `python benchmarks.py` and inspect `layout`, including all available trial timings.

**Expected and observed.** Both traversals returned the same matches at all three sizes. Predict which traversal should have more useful bytes per fetched cache line. At 12,000 rows the captured sequential and scattered medians were 0.967 ms and 0.981 ms. The simulated figures were 750 and 11,519 block transfers, using 16 records per block and 32 resident blocks. The report contains guided cache, SIMD, NUMA and GPU traces under `layout.hardware_traces`.

**Model and viva.** Sequential access favors cache line reuse and prefetching. Indirect traversal also loads indexes and can consume a cache line for a single useful record. Branch-heavy early exits can save work on skewed data. With less predictable outcomes, a branch-light mask over packed numeric columns can expose more SIMD opportunities. For a NUMA trace, compare a thread that reads pages on its own socket with the same thread reading remote pages across the socket link. For a GPU trace, add host-to-device transfer, launch, device filtering and result transfer. Compare one small query with a batch that can reuse device-resident data. Explain why interpreter overhead, clock noise and warm caches limit what elapsed times establish about the underlying hardware.

## L03_T03 · Amortised event-buffer growth

**Input and implementation.** Replay `make_events(load_catalogue(20), count=16, seed=42)` through `event_trace()` in `core.py`. The backing array starts at capacity one. On the append after a full array, it doubles capacity and copies each existing item before writing the new one.

**Expected and observed.** The trace agreed with the hand calculation. The first eight appends copied `0, 1, 2, 0, 4, 0, 0, 0` records. The ninth copied eight records and cost nine units including its write. The first nine appends took 15 copies and 24 total units of work. The 16-append replay finished at 15 copies, 31 units and capacity 16. The maximum amortised cost was three units.

**Model and viva.** The copied capacities are powers of two. For any nonempty prefix of `n` appends, their sum is below `2n`, so writes and copies together cost below `3n`. The accounting method charges three units per append. Its running credit is `3n` minus cumulative actual cost, which is nonnegative by the bound. The potential method takes `Φ = max(0, 2 × size − capacity)`. Away from a resize, the potential increases by at most two, so the amortised cost is at most three. When a full array of capacity `C` doubles, the actual cost is `C + 1` and the potential changes from `C` to `2`, giving amortised cost three. Explain how this bounds every input prefix without using a probability distribution.

## L04_T04 · Fingerprints and exact verification

**Input and implementation.** Run `collision_demo()` in `core.py` for a small forced-collision fixture, then use `duplicate_report()` or the app to change the catalogue fingerprint width. The fixed default seed makes the experiment repeatable. Every matching fingerprint identifies a candidate pair for an exact description comparison.

**Expected and observed.** The one-bit, five-row example found six fingerprint candidates among ten naive pairs. Exact verification resolved five unequal collisions and the single genuine pair `P00001` and `P00006`. On the 20-row fixture, 4-, 8- and 12-bit fingerprints produced 15, 5 and 3 candidates among 190 naive pairs. In all three runs, the exact groups were `P00001` and `P00006`, and `P00008` and `P00018`.

**Model and viva.** Under approximately uniform `b`-bit fingerprints for distinct descriptions, a distinct pair hits the same bucket with probability about `2⁻ᵇ`. Add this contribution over the unequally described pairs, and account for every truly identical pair separately. Fingerprint computation also depends on total text length. Well-distributed dictionary keys give expected constant-time table access, while crowded fingerprint buckets can still force quadratic pair checks. Contrast a bound averaged over hash seeds with the sequence-wide append bound in Session 3.

## L05_T05 · Profile, change one factor and rerun

**Input and implementation.** Use the same fixed queries and catalogue for the before and after profiles. Inspect `optimization` in `benchmark.json`. The baseline repeatedly filters the full catalogue. The changed path selects a prebuilt category bucket before applying the same exact filter. Query latency and the cost of constructing the category index are visible in the report.

**Expected and observed.** Both paths returned the same IDs in the same order for all 12 queries. On 12,000 records, median batch time went from 12.22 ms to 5.28 ms, with index construction outside this particular timing. The profile counted 144,000 calls to the predicate before the change and 37,987 after it. The timing trials ran separately from the instrumented profile. Compare individual trials in `optimization.before_trials_ms` and `optimization.after_trials_ms`.

**Model and viva.** The category lookup changes how many products reach the exact predicate. If a category contains `k` of `n` products, the candidate pass scales with `k` after the index has been built. It can still match a full scan's linear asymptotic cost when category size grows proportionally with `n`. Explain what the timing gain buys, how much extra memory it needs, and how changes in category selectivity or query mix could reverse the choice.

## L06_T06 · Milestone decision

**Input and implementation.** Inspect `milestone` in `benchmark.json`. The experiments compare one exact scan with a category lookup followed by exact filtering and compare repeated scans, repeated indexed queries and a fused batch pass. All methods use identical inputs. The benchmark records construction cost and index memory alongside query times and compares IDs to the oracle.

**Expected and observed.** The single-request and batch results preserved the expected match IDs and order. The captured run used Windows 11, a 16-logical-CPU Intel host and CPython 3.13.5, with five timed trials per method. Values below are medians rounded from that run. Re-running the benchmark produces new timings.

| Products | Scan, µs/query | Warm index, µs/query | Index build, ms | Extra index bytes | Estimated requests for index to win |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 20 | 2.39 | 1.68 | 0.0013 | 896 | 2 |
| 1,000 | 89.99 | 43.90 | 0.059 | 9,152 | 2 |
| 12,000 | 1,128.27 | 513.13 | 0.710 | 103,328 | 2 |

At 12,000 products, repeated scans, warm indexed queries and the fused pass took 12.53 ms, 5.32 ms and 7.26 ms respectively for the 12-request batch. Index memory estimates cover the extra dictionary and bucket lists. With build cost `B`, scan latency `S` and warm indexed latency `I` in matching units, `B/(S−I)` gives the break-even point when `S > I`. The estimate assumes repeated similar requests and a reusable index. The three test sizes showed the same ordering for the single-query methods. The request-count estimate placed the crossover at two requests in the captured run.

**Design decision and viva.** Retain the exact sequential scan and the oracle as the M1 reference. A scan is simple and avoids construction cost for a small catalogue, an ad hoc query or an import preview. Consider the category index for many selective queries on a reused catalogue when measured gains repay construction time and memory. A fused pass can share catalogue reads across a known batch, while adding per-product query work and response wait to fill the batch. Under the I/O model, an index also depends on where the candidates reside and whether those reads are clustered. On a parallel machine, independent batches or partitions can distribute work, with throughput bounded by memory bandwidth, scheduling and output merging. For a hypothetical Indian marketplace, discuss how the plan would differ for a low-latency customer request and a nightly merchandising batch. Defend the decision with a row from the actual benchmark and state which hardware effects were modeled.
