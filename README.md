# Smart Marketplace Search and Real-Time Analytics System

Milestone M2 for Algorithm Engineering for Data Systems (26CS5206E), covering Sessions 1–12. The local prototype adds versioned inventory, exact range totals, description substring lookup, category paths, and historical event queries to the M1 catalogue and benchmark tools. All demo records are synthetic.

## Run locally

Run the server from this project directory with Python 3.10 or later.

```powershell
python app.py
```

If port 8765 is busy, run `python app.py --port 8766` and open `http://127.0.0.1:8766`. Press Ctrl+C in the server terminal to stop it. The prototype uses only the Python standard library. [Open the marketplace on port 8765.](http://127.0.0.1:8765)

## Walk through M2

Open [Exact services](http://127.0.0.1:8765/#exact) and choose a catalogue.

1. In **Inventory & ranges**, compare day totals before and after a Fenwick point adjustment. Try a lazy segment-tree stock adjustment over a range of catalogue positions. To commit a stock change, save a point edit from the latest inventory version. Query the same positions at V0 and the new version to see which values changed. **Catalogue** uses the latest stock for the active data set.
2. In **Description search**, look for `laptop` using the suffix array, suffix automata, or direct scan. The lookup matches literal, case-sensitive text in descriptions. Select an inventory version to see the matching rows with that version's stock. Indexes build on demand. Use **Direct scan** for a catalogue above the in-memory text limit.
3. In **Category paths**, sum stock along the path from **Laptops** to **Audio** using heavy-light decomposition. Try moving **Audio** under **Computing** and inspect the new path. A move that creates a cycle is rejected. The active hierarchy is used with whichever inventory version you select.
4. In **Event history**, run a batch of view-event intervals and compare the distinct results and operation counts with independent scans. The optional product-ID threshold counts IDs at or below that value in the first interval, using lexical ID order.

UI ranges use one-based inclusive positions. An empty interval has an end one less than its start, such as start 4 and end 3. The Python algorithms use zero-based half-open ranges. Stock snapshots and category edits belong to the browser tab and selected catalogue. Restarting the server clears CSV imports and edits. The range lab is a what-if calculation.

## Walk through M1

1. In **Catalogue**, choose **Run Session 1 fixture** to apply the in-stock laptop filter with an inclusive maximum price of **₹60,000**. The match IDs should be `P00001`, `P00003`, `P00005`, `P00009`, `P00013` and `P00017`. Open the fixture’s three-size comparison to inspect how scan counters grow.
2. In **Event buffer**, inspect the seeded replay. The trace shows capacities, copied items and per-append costs, including the expensive append when the capacity doubles.
3. In **Fingerprints**, review exact description matches and check how reducing the fingerprint width increases candidate comparisons. The tiny fingerprint experiment verifies that distinct descriptions sharing a fingerprint stay separate.
4. In **Benchmarks**, inspect the timing and memory evidence for access layout, the before/after profile and the milestone decision.

The CSV import expects `id,title,description,category,price,stock,version`. Download the sample CSV from the app. Use a unique ID per row, a nonnegative whole-rupee price, nonnegative whole-unit stock and a positive integer version. The app accepts up to 20,000 records subject to its 8 MB encoded request limit. Each temporary import belongs to its browser tab and supplies the data for event replay and fingerprint review.

## Reproduce the evidence

```powershell
python verify.py
python benchmarks.py
python m2_evidence.py
```

Verification exercises the M1 and M2 acceptance checks. The M1 benchmark records its settings, runtime, hardware and measurements. Use `python benchmarks.py --help` for custom sizes, repetitions and output location. [M1 measured benchmark](evidence/benchmark.json)

The M2 evidence command regenerates the exact-service fixtures, expected and observed results, timing comparisons, and guided algorithm traces. [M2 evidence JSON](evidence/m2.json)

The session notes document the fixtures, model assumptions, and viva questions. [M1 Sessions 1–6](evidence/session-notes.md) · [M2 Sessions 7–12](evidence/m2-notes.md)
