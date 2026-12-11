# NewsLens ML · AI Intelligence Pipeline

NewsLens collects AI and business news, startup, product, research-paper and job records into a consistent dataset. The project addresses two problems: repeated collection from heterogeneous sources, and unreliable evaluation when AI suggestions, human labels, or related stories are mixed across cohorts.

## Project highlights

- Collect and validate five domains with canonical identities, retries and source provenance.
- Review articles by cohort, train five TF-IDF classifiers and evaluate the selected model on a frozen holdout.
- Explore publisher coverage, pipeline status and predictions in Streamlit.

The deployed system contains **10,000 unique news articles**, **13,262 domain records**, and **10,000 predictions** with **100% processing coverage**. The Decision Tree achieved **95.24% development accuracy** and **77.78% independent held-out accuracy**. The full test suite passed **227 tests**.

## Architecture

```mermaid
flowchart LR
  S[RSS, job APIs, YC, AI tools and arXiv] --> C[Async collection]
  C --> V[Validation and URL deduplication]
  V --> R[Entity resolution]
  R --> D[PostgreSQL optional storage]
  D --> E[Atomic JSON and CSV exports]
  R --> E
  D --> P[Predictions from an explicitly activated verified run]
  E --> U[Streamlit intelligence dashboard]
  H[Recovered news and local human review] --> W[Append-only annotation workspace]
  W --> T[Grouped training and frozen held-out evaluation]
  T --> P
```

The root Python 3.14 environment uses aiohttp, Pydantic, SQLAlchemy 2, Psycopg 3, Alembic, PostgreSQL 18 on Neon, scikit-learn, Streamlit, Plotly and pytest. Configured RSS and job API sources are in [config/collection_sources.json](config/collection_sources.json). Startup and product inputs use the public YC registry and AI Tools List, and papers use arXiv with optional GitHub enrichment. News and jobs use a 24-hour discovery window, bounded transient-fetch retries and URL-based deduplication. PostgreSQL upserts reuse article identities and record source attempts and typed provenance.

Production `ai_intelligence` is at Alembic `007` with 15 application tables and five views. It contains **13,262 domain records**, including **10,000 distinct news articles**, 1,100 startups, 1,100 products, 1,000 research papers and 62 jobs. The [historical backfill](docs/NEWS_BACKFILL.md) added 9,602 archive articles to the previous 398. The private annotation workspace matches the production article IDs. The dashboard distinguishes the production snapshot, original source exports and local reviews. See the [PostgreSQL guide](docs/POSTGRESQL_SCHEMA.md) for grants and test isolation.

See the [architecture and data-flow diagrams](docs/ARCHITECTURE.md) and the [dashboard walkthrough](docs/DEMONSTRATION.md). See [release and hosted collection](docs/RELEASE_CHECKLIST.md) for deployment.

## Local setup and commands

From the repository root in PowerShell:

```powershell
py -3.14 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe -B src/main.py
.\venv\Scripts\python.exe -m streamlit run src/dashboard.py
.\venv\Scripts\python.exe -m streamlit run src/annotation_app.py --server.address 127.0.0.1
```

The collector defaults to files unless the local or process environment explicitly enables PostgreSQL. Existing process variables override the root CLI's local storage settings. Use the process-local Psycopg setup in the PostgreSQL guide if Windows blocks the packaged binary. The actual `.env` stays local. [The environment template](.env.example) names supported options.

- `PIPELINE_STORAGE_MODE` selects `files` or `postgresql`. `DATABASE_URL` is the application connection; migrations use separate owner credentials.
- `NEWSLENS_SOURCE_CONFIG` optionally points to a replacement source configuration. HTTPS and unique source names are required.
- `NEWSLENS_ANNOTATION_WORKSPACE` optionally overrides `data/ml/workspace/annotations.sqlite`. `NEWSLENS_ANNOTATION_SUGGESTIONS` optionally selects an archived suggestions CSV or Git source.
- `NEWSLENS_VALIDATED_MANIFEST` optionally activates a locally trusted, verified model run in the PostgreSQL pipeline. Leave the legacy provisional inference mode disabled for routine collection.
- `NEWSLENS_DASHBOARD_DB=1` enables cached, read-only monitoring. `NEWSLENS_DASHBOARD_PREDICTIONS=1` enables limited prediction samples with a reader that already has the required privileges.
- Provider API keys are optional for legacy enrichment. Unit tests and the scheduled workflow do not receive paid LLM credentials.

Individual jobs can still run from `src/scrapers/startups.py`, `src/scrapers/products.py`, `src/scrapers/papers.py`, `src/signals/crawler.py`, `src/resolver/apply_resolver.py` and `src/export.py`.

### Migrate a database

On a fresh sandbox database, set the migration-owner URL in the process environment and run:

~~~powershell
.\venv\Scripts\python.exe -m alembic heads
.\venv\Scripts\python.exe -m alembic upgrade 007 --sql
.\venv\Scripts\python.exe -m alembic upgrade 007
~~~

Use the application writer for pipeline runs. See the [setup and grants](docs/POSTGRESQL_SCHEMA.md).

## Human review and model workflow

The annotation app and dashboard use the same portable SQLite workspace. Use the training and held-out controls, record a verified decision explicitly, and correct mistakes through the visible event history. AI hints are optional during training and hidden during held-out review. Navigation and verified decisions are saved locally. Keep the workspace and backups private. The [workspace guide](docs/HISTORICAL_NEWS_WORKFLOW.md) covers recovery, initialization, backups and cohort rules.

The five local classifiers share TF-IDF headline and description features: logistic regression, multinomial Naive Bayes, linear SVC, decision tree and random forest. The legacy provisional artifacts remain unchanged and retain their AI-derived label provenance. Verified training requires at least 100 human-reviewed binary training rows, at least 10 of each class, and a frozen holdout with at least 10 distinct groups per binary class. Related groups stay separate; uncertain and provisional labels cannot satisfy readiness. Candidate selection uses development macro-F1 on a grouped split. The selected model is evaluated once against the frozen holdout and saved with its artifact digest, input fingerprints, random seed, metadata, confusion matrix and metrics.

```powershell
$env:PYTHONPATH = 'src'
.\venv\Scripts\python.exe -B -m ml.annotation_workspace data/ml/workspace/annotations.sqlite status
.\venv\Scripts\python.exe -B -m ml.verified_run
```

Prediction persistence uses the selected run ID and article ID, is idempotent, and stores native model probabilities when available. Confidence remains empty unless calibration is established. It does not mutate human annotation history. The production writer has column-level access to register verified runs and persist predictions. Human annotation tables remain outside the writer grants.

## Dashboard, validation and automation

The dashboard includes local export totals and freshness, article filters, source and publication trends, startup/product/research/job explorers, human review, model readiness and comparisons, and optional database monitoring. Missing attributes stay blank. The dashboard caches file reads and uses bounded database reports when opted in.

```powershell
.\venv\Scripts\python.exe -B -m pytest -q -rs -p no:cacheprovider
.\venv\Scripts\python.exe -m pip check
.\venv\Scripts\python.exe -B -m alembic heads
.\venv\Scripts\python.exe -B scripts/audit_publication.py
```

The [local GitHub Actions definition](.github/workflows/newslens.yml) provides manual offline validation and a gated daily collection job at 06:00 UTC. Production collection requires separate publication approval, a protected GitHub environment, an approved hostname, an application-writer secret and an explicit enable variable. Remote settings were left untouched. Keep credentials, annotation files, archives, raw reports and model binaries local. The [publication plan](docs/PUBLICATION_PLAN.md) explains how to reconcile the two Git histories safely.

Current limitations include sparse geography, funding and skills fields, limited human evaluation coverage, and the smaller set of configured root feeds compared with the legacy remote. Keep collection and ML training local unless explicitly scheduling collection, and review expanded source permissions and evaluation balance before broadening deployment.

## Verified run 08c07ca202844c51a95434b0de389932

Of 143 human decisions, 101 binary training labels (55 relevant, 46
irrelevant) and 36 held-out labels qualified. Six uncertain responses
were excluded. The grouped 80/21 development split selected the Decision
Tree by macro-F1 (0.9481). After refitting on 101 rows, it classified
28 of 36 frozen articles correctly across 30 groups. Accuracy was 77.78%,
macro-F1 was 0.7382 and relevant precision, recall and F1 were each
0.6364. The holdout contains no SiliconANGLE articles, although they
account for 65.77% of the corpus. Results are preliminary.

Local inference covered 10,000 articles with zero failures. The model
predicted 6,541 relevant and 3,459 irrelevant, including reviewed rows.
Native probabilities are uncalibrated. Production now stores 10,000 predictions with null confidence.

See the [activation scope](docs/FINAL_ACTIVATION.md) and [portfolio](docs/PORTFOLIO.md).

## Production ML activation

Production at revision 007 contains 13,262 domain records and 10,287 ML
rows. These are 143 human annotation events (including six uncertain),
143 current pointers, one Decision Tree run and 10,000 predictions.
Database size measured 43,474,944 bytes after activation. Domain table
checksums matched before and after. Temporary annotation grants were revoked.

The ignored local environment selects the trusted verified manifest through
NEWSLENS_VALIDATED_MANIFEST. An authorized run of the existing local
entry point (python src/main.py from the configured virtual environment)
will use the model for new article/run pairs. Remote automation remains
inactive. Verified results cover a small frozen holdout of 36 articles
across 30 groups, with zero SiliconANGLE articles.

Final validation passed 227 tests with three existing skips, including
11 passing isolated Neon integration tests. Compile, pip check, Alembic
and dashboard checks passed.


## Next improvements

Broaden the frozen evaluation sample across major publishers, strengthen score calibration and add privately delivered hosted-model support after deployment review.

## License and data rights

See the [publication rights statement](docs/PUBLICATION_RIGHTS.md) for code licensing status, attribution and data exclusions.
