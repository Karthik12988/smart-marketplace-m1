# Smart Marketplace Search and Real-Time Analytics System

Milestone M1 for Algorithm Engineering for Data Systems (26CS5206E), covering Sessions 1–6. This local prototype includes exact catalogue filtering, CSV validation, a seeded event replay, exact duplicate review and a reproducible performance evaluation. All sample records are synthetic.

## Run locally

Run the server from this project directory with Python 3.10 or later.

```powershell
python app.py
```

If port 8765 is busy, run `python app.py --port 8766` and open `http://127.0.0.1:8766`. Press Ctrl+C in the server terminal to stop it. The prototype uses only the Python standard library. [Open the marketplace on port 8765.](http://127.0.0.1:8765)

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
```

Verification exercises the Sessions 1–6 acceptance checks. The benchmark records its settings, runtime, hardware and measurements. Use `python benchmarks.py --help` for custom sizes, repetitions and output location. [Measured JSON report](evidence/benchmark.json)

The session notes contain the input fixtures, expected checks, model assumptions and viva prompts. [M1 evidence and viva guide](evidence/session-notes.md)
