# Dashboard demonstration

Use a clean checkout with synthetic fixtures for shareable captures. The test suite exercises dashboard navigation and synthetic training with `tests/test_assisted_review.py`. Keep production monitoring and prediction sampling disabled during capture. Use a neutral browser profile, hide bookmarks and use a 1440 × 900 window at 100% zoom.

## Capture sequence

1. From the project root, launch `python -m streamlit run src/dashboard.py --server.address 127.0.0.1 --server.port 8502`. Open `http://127.0.0.1:8502`.
2. Capture Home and Dataset Explorer with synthetic rows. Include filters and the publisher chart. Crop to the app viewport.
3. Capture Startup Intelligence, Product Intelligence, Research Intelligence and Job Intelligence individually. Keep the relevant filter and visible sample record in each view.
4. In ML Intelligence, capture the comparison, held-out confusion matrix and prediction coverage. For verified real metrics, capture only aggregate panels from the private dashboard and crop out individual article rows, reviewer details and local paths. Label synthetic metrics as demonstration data wherever used.
5. Capture aggregate production inventory from the Home panel. Include its snapshot timestamp. Inspect each image at full size before sharing.

## Three-minute walkthrough

- 0:00–0:30 — Introduce NewsLens and its five domains. Show the inventory and explain why stable identities and lineage matter.
- 0:30–1:05 — Filter news by publisher. Open startup, product, paper and job pages to show shared validation and domain-specific fields.
- 1:05–1:35 — Explain transactional PostgreSQL upserts, run provenance and the distinction between local exports and timestamped inventory.
- 1:35–2:25 — Open ML Intelligence. Explain human review, group-aware development splits and the frozen holdout. Show the five-model comparison and confusion matrix. The selected Decision Tree achieved 77.78% held-out accuracy on 36 articles across 30 groups. SiliconANGLE is absent from that sample.
- 2:25–3:00 — Show the 10,000-of-10,000 prediction coverage and close with append-only reviews, isolated integration tests and the gated daily workflow.
