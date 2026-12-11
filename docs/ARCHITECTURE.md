# Architecture

The Python 3.14 collector assembles news, startups, products, research papers and jobs. Pydantic validates incoming records. PostgreSQL stores normalized identities and lineage. Local exports and the annotation workspace feed Streamlit pages.

## System and ingestion

```mermaid
flowchart LR
  Sources[RSS, job feeds, YC, AI Tools List and arXiv] --> Fetch[Bounded asynchronous source fetches]
  Fetch --> Validate[Pydantic record validation]
  Validate --> Dedup[Canonical URL and domain identity]
  Dedup --> Resolve[Startup and product entity resolution]
  Resolve --> Store[Transactional upserts and run provenance]
  Resolve --> Export[Atomic JSON and CSV]
  Store --> PG[(PostgreSQL at revision 007)]
  PG --> Stats[Cached inventory and monitoring]
  Export --> UI[Streamlit dashboard]
  Stats --> UI
```

## PostgreSQL relationships

```mermaid
erDiagram
  PUBLISHERS ||--o{ SOURCE_FEEDS : publishes
  SOURCE_FEEDS o|--o{ NEWS_ARTICLES : supplies
  COLLECTION_RUNS ||--o{ COLLECTION_RUN_SOURCES : records
  SOURCE_FEEDS ||--o{ COLLECTION_RUN_SOURCES : attempted
  COLLECTION_RUN_SOURCES ||--o{ COLLECTION_RUN_RECORDS : observes
  NEWS_ARTICLES o|--o{ COLLECTION_RUN_RECORDS : linked
  NEWS_ARTICLES ||--o{ HUMAN_ANNOTATIONS : receives
  HUMAN_ANNOTATIONS ||--o| CURRENT_HUMAN_LABELS : selected
  NEWS_ARTICLES ||--o{ ARTICLE_PREDICTIONS : scored
  MODEL_RUNS ||--o{ ARTICLE_PREDICTIONS : produces
```

Run-record provenance also links startups, products, papers and jobs. Predictions are unique by article and model run. The current-label pointer references an annotation belonging to the same article. Annotation events are append-only. See the [schema and migration guide](POSTGRESQL_SCHEMA.md).

## ML and serving

```mermaid
flowchart LR
  Workspace[(Private SQLite review workspace)] --> Split[Binary verified labels and isolated groups]
  Split --> Train[TF-IDF and five classifiers on development split]
  Split --> Frozen[Frozen held-out articles, labels and digest]
  Train --> Pick[Select maximum development macro-F1 and refit]
  Pick --> Eval[Evaluate selected model once]
  Frozen --> Eval
  Pick --> Bundle[Versioned manifest and digest-verified artifact]
  Bundle --> Infer[Bounded inference for missing article and run pairs]
  Infer --> Local[Private prediction output]
  Infer --> DB[(PostgreSQL predictions)]
  Eval --> View[ML Intelligence]
  Local --> View
```

The Decision Tree selected on development data reached 95.24% development accuracy and 77.78% held-out accuracy. The held-out sample has 36 articles across 30 groups and excludes SiliconANGLE. See the [verified run and deployment guide](FINAL_ACTIVATION.md).

## Scheduled execution

```mermaid
flowchart LR
  Schedule[06:00 UTC or manual collect] --> Gate[Explicit collection variable and protected environment]
  Gate --> Guard[Verify approved database host, role and TLS]
  Guard --> Run[Collect, validate, deduplicate and persist]
  Run --> Brief[Publisher-balanced local brief]
  Manual[Manual validate] --> Offline[Pytest, dependency check and offline migrations]
```

Database production and local export views have different freshness. The dashboard labels the inventory snapshot timestamp and uses the verified local manifest for detailed model results. Hosted model inference requires an approved private artifact delivery mechanism.
