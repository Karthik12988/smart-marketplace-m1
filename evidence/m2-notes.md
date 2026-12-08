# Milestone M2 evidence and viva guide

Smart Marketplace Search and Real-Time Analytics System · Algorithm Engineering for Data Systems (26CS5206E) · Sessions 7–12

From the project directory, run `python m2_evidence.py` to generate the evidence and `python verify.py` to check both milestones. The ranges in these traces use zero-based half-open notation `[start, end)`. The **Exact services** page accepts one-based inclusive positions and also supports empty intervals. [Generated evidence JSON](m2.json)

## L07_T07 · Range queries and lazy updates

**Fixture and implementation.** Run `range_evidence()` in `ranges.py`. The daily sales series is `[2, 0, 4, 1, 5, 2, 0, 3, 6, 1]`. The Fenwick tree answers `[2,9)`, adds 3 at index 4, and repeats the sum. The stock fixture is `[8, 5, 11, 14, 2, 0, 9, 18]`. The lazy segment tree adds 2 to the full range, adds 3 to `[2,6)`, and subtracts 1 from `[5,8)`.

**Expected and observed.** The sales total moves from 21 to 24. The edited day has 8 sales, the full series has 27, and the empty suffix has 0. The stock experiment returns 92 across the full range, 46 across `[2,6)`, 4 at the single position `[5,6)`, and 0 on an empty range. All 3,200 seeded range checks matched the arrays, including the empty-array, single-element, full-range, and overlapping cases.

**Timing and viva.** The report contains median wall times across three trials of 120 mixed operations on 128, 1,024, and 4,096 items. Each tree and its array baseline receive the same operation sequence. Construction is excluded. Compare Fenwick with array point updates and the lazy tree with array range updates. Both trees use linear space and logarithmic operations. Explain why a Fenwick range sum subtracts two prefix sums and why lazy tags must be included when combining child aggregates.

## L08_T08 · Persistent catalogue snapshots

**Fixture and implementation.** Run `snapshot_evidence()` in `ranges.py`. Create V0 with `[8, 5, 11, 14, 2, 0, 9, 18]`. Set index 2 to 3 for V1, then set index 5 to 7 for V2. Revisit V0 after both changes and compare each version with its full-copy array.

| Version | Expected and observed stock total | Shared-tree nodes retained | Full-copy array slots retained |
| --- | ---: | ---: | ---: |
| V0 | 67 | 15 | 8 |
| V1 | 59 | 19 | 16 |
| V2 | 66 | 23 | 24 |

**Fat-node trace and viva.** At index 5 the history records 0 at V0 and 7 at V2. A V1 lookup finds the latest entry at or before V1 and returns 0. The report includes the analogous lookups at index 2 and shallow byte measurements. Node counts describe retained objects, while array slots describe references. Compare bytes using the report's measurement scope. Updates extend the latest version and older roots remain readable, which is partial persistence. Explain what additional write operation full persistence would allow and how structural sharing saves allocations after the initial tree build.

## L09_T09 · Suffix arrays and longest common prefixes

**Fixture and implementation.** Use the `banana` construction trace in `substrings.substring_evidence()`. Sorted suffix starts are `[5, 3, 1, 0, 4, 2]`, with adjacent LCP lengths `[0, 1, 3, 0, 0, 2]`. Both vectors matched the hand calculation. The guided DC3 trace sorts sampled triples at positions 1, 2, 4, and 5, names their ranks, sorts the mod-0 positions, and merges them into the same suffix order. The fixture uses unique sampled triples. The report explains when tied triples require recursion.

**Document-boundary check.** The description fixture uses `banana`, `bandana`, `alpha`, `beta`, and `Straße 🎧`. Indexed and direct results match. The query `ana` returns D01 and D02, `band` returns D02, and `missing` returns no documents. The apparent join `habe` crosses from the end of `alpha` into `beta` and returns no documents.

**Model and viva.** The application constructs the suffix order by rank doubling and computes adjacent LCPs with Kasai's algorithm. Querying uses two binary searches on the suffix array, then collects and deduplicates the owning documents. Distinct sentinels enforce document boundaries. Explain how index construction cost, query count and output size affect the choice between this index and a direct scan.

## L10_T10 · Suffix automata

**Fixture and implementation.** Replay each character extension for `banana` in the same evidence. Examine the rows where a clone copies transitions and redirects suffix links to preserve valid substring equivalence. The completed fixture has 10 states, including 3 clones.

**Expected and observed.** The per-document automata agreed with the suffix array and direct scan on all seven fixture patterns, including `ANA` with zero matches, the Unicode `🎧` match in D05, and the boundary-spanning `habe`. The five descriptions contain 30 characters. The suffix index stores 35 suffix positions including separators. The automata contain 40 states and 54 transitions. The report records these as structural counts.

**Model and viva.** A membership query follows one transition per character within a single document automaton. Searching the full collection walks the pattern in each document's automaton and returns matching IDs in input order. Explain which repeated single-description queries benefit from this structure and what changes when the workload searches many documents simultaneously.

## L11_T11 · Category paths and dynamic forests

**Fixture and implementation.** Run `category_evidence()` in `category_offline.py`. The fixture path **Laptops → Computing → Marketplace → Peripherals → Audio** has weights `[15, 5, 1, 3, 7]`. Heavy-light decomposition maps the path to two Fenwick ranges and returns 31, matching the parent-walk oracle.

**Dynamic operation trace.** The link-cut forest cuts **Audio** from **Peripherals**, which disconnects it from **Laptops**. Linking **Audio** under **Computing** creates the path **Laptops → Computing → Audio**, whose total is 27 in both the dynamic forest and a rebuilt static decomposition. Linking **Marketplace** to **Audio** from that state would form a cycle. The trace rejects the link and confirms the total stays 27.

**Model and viva.** The app uses the static decomposition for category query explanations, and rebuilds the decomposition after a valid category move. The link-cut implementation demonstrates maintaining paths across changing topology. Explain the trade-off between rebuilding the simpler static structure for occasional edits and maintaining a dynamic forest for frequent updates.

## L12_T12 · Offline historical queries

**Fixture and implementation.** Run `offline_evidence()` in `category_offline.py`. The fixed 16-event product series uses numeric ID suffixes `[1, 3, 2, 3, 4, 1, 3, 5, 2, 6, 4, 1, 5, 3, 6, 2]`. The seven intervals in caller order are `[0,16)`, `[1,11)`, `[3,14)`, `[8,12)`, `[0,16)`, `[9,9)`, and `[15,16)`. Mo's algorithm sorts by the left block with alternating right-end order. It tracks frequencies as the window moves and returns the counts in caller order.

**Expected and observed.** Both Mo's algorithm and the independent sets returned `[6, 6, 6, 4, 6, 0, 1]`. The sorted window took 53 endpoint moves. The independent scans visited 58 event positions. At `[1,14)`, sorted blocks count 8 product IDs at or below P00003 using edge scans and binary searches on complete blocks. The square-root sum trace on the numeric suffixes returns 42 for that range, matching direct summation.

**Model and viva.** Endpoint moves and independent visits measure operations with different costs. Use the measurements as a workload trace alongside the observed results. Explain how Mo's batch advantage depends on interval overlap and the known query set, when a simple scan can fit a small request, and how a sum tree serves online updates and fixed aggregate queries.
