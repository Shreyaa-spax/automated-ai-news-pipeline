# Portfolio descriptions

**GitHub** — Multi-domain Python intelligence pipeline with PostgreSQL,
Streamlit, provenance-preserving ingestion, and a leakage-aware local
news classification workflow.

**Resume** — Built a multi-domain data pipeline with transactional PostgreSQL
upserts, deduplication, source-level monitoring, and a Streamlit review
workspace. Implemented versioned scikit-learn models with frozen held-out
cohorts and tested persistence on an isolated Neon branch.

**LinkedIn** — NewsLens brings AI and business news, startup, product,
research and job data into one pipeline. It pairs PostgreSQL ingestion with
a Streamlit dashboard and an append-only human annotation workflow. The
verified local run used 101 training articles and a separate 36-article holdout.

**Interview** — Explain the separation between collection identity, immutable
human annotation events, and predictions. Walk through URL deduplication,
transactional collection provenance, cohort reservation, and why the model
is selected on development macro-F1 before scoring a frozen holdout.

## Verified resume wording

- Built a Python and PostgreSQL pipeline for 13,262 records across five
  domains, including 10,000 unique news articles. Verified incremental
  imports with a zero-pending replay and isolated Neon integration tests.
- Implemented a Streamlit review workspace and a five-classifier TF-IDF
  comparison with group isolation, versioned artifacts and resumable
  inference. The initial human evaluation is complete. Production holds all 10,000 approved predictions.

## Resume summary

Built a five-domain Python and PostgreSQL pipeline with 13,262 records,
including 10,000 unique news articles. Implemented a Streamlit annotation
workflow, group-aware five-model comparison and resumable batch inference.
Validated the system with 227 passing tests, including 11 isolated Neon
integration tests. Selected a Decision Tree from five classifiers by development macro-F1, evaluated it on 36 held-out articles (28 correct), and persisted 10,000 versioned predictions with least-privilege production access. The holdout contains 36 articles from 30 groups and no SiliconANGLE examples.
