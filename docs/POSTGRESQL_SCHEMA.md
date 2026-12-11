# PostgreSQL schema foundation

The Alembic chain is `001 → 002 → 003 → 004 → 005 → 006 → 007`. Revision 001 establishes publishers and feeds, 002 adds collection execution, 003 adds core records, 004 adds provenance, 005 adds annotation history, 006 adds model history, and 007 adds views. Downgrades remove views before their dependencies and remove foreign-key children before parents. Alembic manages its own version table outside the 15 application tables.

## Table definitions

Types use PostgreSQL names. **Required** means `NOT NULL`; unmarked columns permit SQL NULL. Primary keys are required and indexed, and UNIQUE constraints create indexes. **Now** means `DEFAULT now()`; all timestamps below are `timestamptz`. FK deletes are RESTRICT unless an exception is stated.

### 001 · Sources

- **publishers** — `publisher_id text PK`; required `name text`, `domain text UNIQUE`; optional `base_url text`, `category text DEFAULT 'tech_media'`, `credibility_score smallint`; required `created_at`, `updated_at` (Now). Category is one of `tech_media`, `business_media`, `research_org`, `company_newsroom`, `job_board`. Score is 0–100. Indexes on `lower(name)` and `category`.
- **source_feeds** — `feed_id text PK`; required `publisher_id text FK → publishers`, `feed_url text UNIQUE`, `ai_focus boolean DEFAULT true`, `enabled boolean DEFAULT true`, `created_at` (Now); optional `feed_type text DEFAULT 'rss'`, `topic text`, `last_fetched_at`. Feed type is `rss`, `atom`, or `api`. Indexes on `publisher_id` and `enabled WHERE enabled`.

### 002 · Collection execution

- **collection_runs** — `run_id text PK`; required `started_at` (Now), `status text DEFAULT 'running'`, `errors jsonb DEFAULT '[]'`, and `created_at` (Now); optional `finished_at`, `trigger text DEFAULT 'manual'`. Required nonnegative integer counters, default 0 — `feeds_configured`, `feeds_successful`, `feeds_failed`, `articles_discovered`, `articles_new`, `duplicates_removed`. Status is `running`, `success`, `partial`, or `failed`; trigger is `manual` or `scheduled`; finish cannot precede start. Indexes on descending `started_at` and `status`.
- **collection_run_sources** — `run_source_id bigint GENERATED ALWAYS AS IDENTITY PK`; required `run_id text FK → collection_runs` and `status text`; optional `feed_id text FK → source_feeds`, `http_status smallint`, `error text`, `duration_ms integer` (nonnegative). Required nonnegative counters `articles_seen`, `articles_accepted`, `new_articles` default to 0; accepted cannot exceed seen. Status is `ok`, `empty_feed`, `partial_parse`, `parse_error`, `request_error`, `no_payload`, or `timeout`. UNIQUE `(run_id, feed_id)`; indexes on `run_id`, `feed_id`, and `status`.

### 003 · Core records

Each table has a required `raw_record jsonb`, `record_version text DEFAULT '1.0'`, `collected_at`, and `created_at` (Now). News also defaults `collected_at` to Now. The importer must preserve the approved original envelope fields and exclude credentials, including those embedded in URLs, and restricted content before insertion.

- **news_articles** — `article_id text PK`; required `headline text` (nonblank), `canonical_url text UNIQUE`, `is_deleted boolean DEFAULT false`, `updated_at` (Now); optional `feed_id text FK → source_feeds`, `description text`, `article_text text`, `raw_url text`, `publisher text` (original display text), `published_at`, `text_quality text DEFAULT 'ok'` (`ok`, `weak`, `empty`), `heuristic_ai_hint text`, `event_id text`, `group_id text`, `content_hash text`. Publisher identity comes through the feed. Indexes on descending `published_at`, `feed_id`, `group_id`, `event_id`, and `content_hash`.
- **startups** — `startup_id text PK`; required `canonical_name text`, `updated_at` (Now); optional `domain text UNIQUE`, `source_publisher_id text FK → publishers`, `source_url text`, `employee_count integer` (nonnegative). Indexes on `lower(canonical_name)` and `source_publisher_id`.
- **products** — `product_id text PK`; required `product_name text`, `updated_at` (Now); optional `startup_id text FK → startups ON DELETE SET NULL`, `startup_name text`, `pricing_model text DEFAULT 'UNKNOWN'`, `source_publisher_id text FK → publishers`, `product_url text`. Pricing allows `FREE`, `FREEMIUM`, `PAID`, `TRIAL`, `ENTERPRISE`, and `UNKNOWN`. Indexes on `startup_id`, `lower(product_name)`, and a unique partial index on `(startup_id, product_name) WHERE startup_id IS NOT NULL`.
- **research_papers** — `paper_id text PK`; required `title text`, `authors text[] DEFAULT '{}'`, `paper_url text UNIQUE`; optional `github_url text`, `github_stars integer` (nonnegative), `summary text`, `published_date`, `source_publisher_id text FK → publishers`. Indexes on descending `published_date` and GIN on `authors`.
- **jobs** — `job_id text PK`; required `company text`, `posted_date`, `is_remote boolean DEFAULT false`, `role_family text`; optional `source_url text UNIQUE`, `source_publisher_id text FK → publishers`. Indexes on `role_family`, `is_remote`, and descending `posted_date`.

### 004 · Provenance

- **collection_run_records** — `run_record_id bigint GENERATED ALWAYS AS IDENTITY PK`, required `run_source_id bigint FK → collection_run_sources`. Nullable text keys `news_article_id → news_articles`, `startup_id → startups`, `product_id → products`, `paper_id → research_papers`, `job_id → jobs`. Exactly one domain FK must be populated. Each FK uses RESTRICT and has an index.

### 005 · Annotation history

- **ai_suggestions** — `suggestion_id bigint GENERATED ALWAYS AS IDENTITY PK`; required `article_id text FK → news_articles`, `suggested_label text` (`1`, `0`, `uncertain`), `provider text`, `model_name text`, `created_at` (Now); optional `confidence numeric` in [0, 1], `prompt_version text`, `rationale text`, `raw_response jsonb`. The raw response may be a JSON object containing only the normalized label and/or confidence matching the typed fields. The writer must vet rationale text and omit provider payloads, credentials, headers, and restricted content. Index on `(article_id, created_at)`; multiple suggestions per article are allowed.
- **human_annotations** — `annotation_id bigint GENERATED ALWAYS AS IDENTITY PK`; required `article_id text FK → news_articles`, `label text` (`1`, `0`, `uncertain`), `annotation_role text` (`HUMAN_TRAINING`, `HUMAN_VERIFIED_HELD_OUT`), `annotator_id text`, `created_at` (Now); optional `annotation_notes text`, `annotation_guideline_version text`. UNIQUE `(article_id, annotation_id)`; index on `(annotator_id, created_at)`. The statement-level trigger rejects UPDATE, DELETE and TRUNCATE, including statements matching zero rows.
- **current_human_labels** — `article_id text PK and FK → news_articles`, required `annotation_id bigint` and `updated_at` (Now). The non-deferrable composite FK `(article_id, annotation_id)` targets `human_annotations(article_id, annotation_id)` with RESTRICT.

### 006 · Model history

- **model_runs** — `model_run_id text PK`; required text `model_name`, `model_version`, `dataset_fingerprint`, and `run_status DEFAULT 'running'`; required `training_sample_count integer`, `random_seed integer DEFAULT 42`, `hyperparameters jsonb DEFAULT '{}'`, `started_at` and `created_at` (Now). Optional `evaluation_sample_count integer`, `metrics jsonb`, `artifact_path text`, and `completed_at`. Counts are nonnegative, JSON fields are objects when present, completion cannot precede start, and status is `running`, `success`, or `failed`. Index on `(model_name, started_at)`. The execution ID is the sole uniqueness requirement.
- **article_predictions** — `prediction_id bigint GENERATED ALWAYS AS IDENTITY PK`; required `article_id text FK → news_articles`, `model_run_id text FK → model_runs`, `predicted_label smallint` (0 or 1), `predicted_at` (Now); optional `confidence numeric` in [0, 1] and `class_probabilities jsonb` (object). UNIQUE `(article_id, model_run_id)` and index on `model_run_id`.

## Revision 007 · Views

- **v_current_human_labels** joins the mutable pointer to the immutable event on both article and annotation IDs. It exposes label, role, annotator, notes, guideline version, event creation time and pointer update time. Event history remains queryable in `human_annotations`.
- **v_training_dataset** provides article text and dataset-loader metadata including `headline`, `description`, `article_text`, canonical URL, publisher, collection and publication timestamps, event/group IDs, quality and heuristic metadata, annotation notes and `relevance_label`. It includes active articles with current human training labels of `1` or `0`.
- **v_human_verified_evaluation** shares the training projection and uses only active articles with current held-out binary human labels. It is a live convenience view. A reproducible evaluation benchmark requires a separately frozen snapshot. Snapshot tables remain deferred.
- **v_article_label_summary** returns one row per active article, its current human label and role, whether it has a current annotation, and separate counts of all human events, AI suggestions and predictions. Each count is aggregated by article before the joins.
- **v_source_collection_performance** returns one row per configured feed, including unused feeds, with publisher ID. An attempt is one `collection_run_sources` row tied to that feed. `ok` and `empty_feed` count as successes, `partial_parse` is separate, and the four error/no-payload/timeout statuses count as failures. Records collected counts all typed provenance rows, including repeated records across attempts. It aggregates provenance by attempt before counting attempts. Last collection is the maximum of the run finish time, or its start time when unfinished. The success rate divides successes by all attempts and is NULL for zero attempts. Attempts with no feed ID remain in the underlying history.

## Frozen requirements and implementation decisions

The inherited requirements include append-only annotations, immediate composite pointer ownership, restrictive provenance deletes, independent model executions, and training/held-out separation with uncertain and soft-deleted records excluded. AI suggestions and predictions never populate human labels automatically.

The new revisions use text `1`, `0`, and `uncertain` for reviewable labels, matching the annotation workflow, and numeric binary labels for predictions, matching the predictor. New events use bigint identities; each model execution gets its own caller-supplied text ID. Confidence is stored as unscaled numeric to enforce exact bounds before rounding. Class probability objects use class labels as keys by convention; omit confidence and class probabilities when a model only exposes an uncalibrated decision score. Model metadata follows the existing JSON reports, and metrics may be absent for incomplete runs. One prediction per article and execution prevents duplicate writes. Source success and partial status categories follow the definitions above. Existing file-based ML code and artifacts are preserved.

## Annotation transactions and roles

In one transaction, insert a new `human_annotations` event and return its `annotation_id`. Then insert or update `current_human_labels` for the same article and explicitly set `updated_at` on update. The immediate composite FK enforces ownership at the pointer statement. Commit both changes together. Correct an annotation by inserting a new event. Preserve previous events for audit.

Provision a migration owner and distinct non-owner application roles. Grant database CONNECT and schema USAGE, then grant only required table and identity-sequence privileges. A human reviewer writer needs SELECT and INSERT on `human_annotations` and SELECT, INSERT and UPDATE on `current_human_labels`. Keep UPDATE, DELETE and TRUNCATE on `human_annotations` out of the writer's direct and inherited grants. Suggestion writers need no write access to either human label table. Read-only consumers can receive SELECT on the views they need. Keep schema CREATE and ownership privileges with the migration owner. Role provisioning is an explicit administrator operation outside Alembic.

## Windows client and isolated database validation

Run from the repository root. Use the process-local Psycopg settings verified with the installed PostgreSQL 17 client.

```powershell
$pgBin = 'C:\Program Files\PostgreSQL\17\bin'
$env:PSYCOPG_IMPL = 'python'
$env:Path = "$pgBin;$env:Path"
```

After authorization, select the dedicated test PostgreSQL server and replace the host, port, and administrator below if needed. An administrator with CREATEROLE and CREATEDB creates the dedicated login and database once. Both utilities prompt for passwords; `createuser` also prompts for the new role password.

```powershell
$pgHostName = 'localhost'
$pgPort = '5432'
$pgAdmin = 'postgres'
$pgTestRole = 'pipeline_schema_test_owner'
$pgTestDb = 'pipeline_schema_test'
& "$pgBin\createuser.exe" -h $pgHostName -p $pgPort -U $pgAdmin -W -P --no-superuser --no-createdb --no-createrole $pgTestRole
if ($LASTEXITCODE -ne 0) { throw 'Test role creation failed' }
& "$pgBin\createdb.exe" -h $pgHostName -p $pgPort -U $pgAdmin -W -O $pgTestRole $pgTestDb
if ($LASTEXITCODE -ne 0) { throw 'Test database creation failed' }

$pgTestCredential = Get-Credential -UserName $pgTestRole -Message 'Dedicated test database password'
$pgTestPassword = [Uri]::EscapeDataString($pgTestCredential.GetNetworkCredential().Password)
$env:POSTGRES_TEST_DATABASE_URL = "postgresql+psycopg://${pgTestRole}:${pgTestPassword}@${pgHostName}:${pgPort}/${pgTestDb}"
$env:POSTGRES_TEST_DATABASE_AUTHORIZED = '1'
try {
    .\venv\Scripts\python.exe -B -m pytest -q -rs -p no:cacheprovider tests/test_db_migrations_integration.py
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL integration tests failed' }
} finally {
    Remove-Item Env:POSTGRES_TEST_DATABASE_URL, Env:POSTGRES_TEST_DATABASE_AUTHORIZED
    Remove-Variable pgTestCredential, pgTestPassword
}
```

The integration suite applies the full schema in a uniquely named schema inside a transaction and rolls it back. It uses only the dedicated URL and never falls back to the application `DATABASE_URL`. The offline checks generate SQL without opening a database connection.



## Pipeline storage and canonical dataset import

The root collector defaults to `PIPELINE_STORAGE_MODE=files`. Run
`.\venv\Scripts\python.exe -B src/main.py` from the project root. Set
`PIPELINE_STORAGE_MODE=postgresql` to enable database persistence. In that
mode provide a process-local `DATABASE_URL` for the migrated project database.
Keep the password in a PostgreSQL password file protected by the Windows
account or enter it through a secure session prompt. Keep DB_ECHO false for
routine operation. The repository binds values as SQL parameters and redacts
connection and row details from database errors.

PostgreSQL mode uses one transaction for a run, the observed source attempts,
valid records and their typed provenance links. A database error stops the
pipeline and prevents the new local exports from being published. On database
success, the pipeline keeps the existing JSON and CSV export paths; JSON files
are individually replaced atomically. A later file or CSV failure can leave the
committed database run available for inspection even when its exports failed.
A reused arXiv cache can refresh domain rows without creating a fictitious
collection attempt. Unknown record sources and legacy imports also receive no
invented run provenance.

### Database setup and approval gates

Use an explicitly authorized isolated `ai_intelligence_test` and a separately
authorized `ai_intelligence` application database. Confirm the PostgreSQL 17
listener and the catalog before provisioning; do not reuse a pre-existing
database of either name without verifying its ownership and purpose with the
operator. For an authorized catalog check through the password file:

```powershell
& "$pgBin\psql.exe" -X -w -h $pgHostName -p $pgPort -U $pgAdmin -d postgres -c "SHOW server_version; SELECT datname FROM pg_database ORDER BY datname"
```

For the test database use the isolated setup above with
`$pgTestDb = 'ai_intelligence_test'`. If testing non-owner permissions, provision
a dedicated non-owner role, grant the isolated test owner membership solely so
the test can use SET LOCAL ROLE, and set `POSTGRES_TEST_WRITER_ROLE` to that role.
The test applies grants to its transaction-local fixture objects, checks read
and append permissions and verifies that destructive statements are denied.
Do not give that role ownership or schema CREATE. The isolated suite is the
gate before application setup.

For the application database, provision a dedicated migration owner and a
separate application login. Use the owner with Alembic only. Grant the
application login CONNECT and schema USAGE, SELECT/INSERT/UPDATE on
`publishers`, `source_feeds`, the five core record tables and
`collection_runs`, and SELECT/INSERT on `collection_run_sources` and
`collection_run_records`, plus USAGE on their identity sequences. Give human
annotation permissions only to the distinct reviewer role described above.
Keep delete, truncate, DDL and role administration out of normal collection
privileges. After explicit application setup approval, configure the authorized
owner connection in the process environment and run:

```powershell
.\venv\Scripts\python.exe -B -m alembic upgrade 007
.\venv\Scripts\python.exe -B -m alembic current
```

Then switch to the ordinary application connection. Do not store passwords in
this repository or replace the existing .env. Existing applications can keep
their current environment keys.

### Read-only dry run and approved apply

Use PowerShell from the repository root:

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location) 'src')
.\venv\Scripts\python.exe -B -m db.import_datasets --dry-run
```

The inputs are `startups_resolved.json`, `products.json`,
`research_papers.json`, `jobs.json`, and `news.json`. CSV exports, alternate
JSON copies, and mapping or signal files are excluded. The importer validates
the existing schema plus database-required attributes and reports one-based
row numbers and safe reason codes. It reports duplicates according to database
identities, not URL reuse across distinct products. Source names match the
configured collectors; company URLs are not treated as publisher identities.
The canonical input envelopes contain no human annotation fields, and the
importer writes neither AI nor human labels.

News, papers and URL-bearing jobs upsert by sanitized URL. Startup websites
upsert by normalized domain, except shared Y Combinator profile URLs, which
use the profile URL as the stable identity. Products use a stable hash of name,
listed startup name, and sanitized URL; the collector's inferred startup name
is retained as text and does not establish a startup FK. Jobs without URLs
derive an ID from company, role family and UTC posting date. Keep the first row
for a tied collection timestamp in a duplicate group, and keep the newest when
timestamps differ. Upserts preserve database primary keys and existing soft
deletion state. Legacy date-only and timezone-naive timestamps are read as UTC.
The sanitizer drops URL credentials, queries and fragments, secret-bearing keys
and recognized credential text before persisting envelopes or typed columns.

Review the dry-run results and obtain separate import approval. Only then use
the project application connection for:

```powershell
.\venv\Scripts\python.exe -B -m db.import_datasets --apply ai_intelligence --batch-size 200
```

Apply checks the configured and connected database names. It commits each
batch, reports committed input counts and final table totals, and stops on a
failed batch. Earlier committed batches can be safely rerun. Source JSON and
CSV files remain untouched.



## Neon integration and production setup

Select the `integration-test` branch in Neon's Connect dialog and turn off
connection pooling. Record the verified direct hostname as
`POSTGRES_TEST_EXPECTED_HOST` and keep the URL in the ignored local `.env`
under `POSTGRES_TEST_DATABASE_URL`. Preserve the Neon SSL and channel-binding
parameters. The branch-to-endpoint mapping comes from the Neon console;
branch databases may share a name. Tests reject pooled endpoints, routing
overrides, and Neon URLs that do not require TLS.

Run from the root after authorizing the isolated branch. Use the process-local
Psycopg settings above if the packaged Windows driver is blocked.

```powershell
$env:POSTGRES_TEST_EXPECTED_HOST = '<confirmed-direct-integration-test-host>'
@'
import os
import pytest
from dotenv import dotenv_values

values = dotenv_values(".env", interpolate=False)
os.environ["POSTGRES_TEST_DATABASE_URL"] = values["POSTGRES_TEST_DATABASE_URL"]
os.environ["POSTGRES_TEST_DATABASE_AUTHORIZED"] = "1"
raise SystemExit(pytest.main(["-q", "-rs", "tests/test_db_migrations_integration.py"]))
'@ | .\venv\Scripts\python.exe -B -
```

The launcher reads only the test credential into the test process. The suite
opens one direct connection, applies Alembic to `007` in a unique schema,
isolates tests with savepoints, and rolls back the whole schema. The
least-privilege check uses a temporary NOLOGIN writer in that transaction.
Accounts without permission to create and assume it may supply a dedicated
writer via `POSTGRES_TEST_WRITER_ROLE`. Do not use the Neon migration login or
an administrative account as the application writer.

Production needs separate approval and its own confirmed direct endpoint.
Provision `ai_intelligence` on that branch if using the current importer,
which validates the actual database name. Use a migration owner for Alembic
and a non-owner app login with only the grants listed above. Verify the
production migration head and app grants, then obtain separate authorization
for the actual dataset import. Keep test and production credentials separate.

### Production credential separation and rollout

Keep three connection configurations separate in the ignored local `.env` or
a secrets manager. Use `NEON_PRODUCTION_SETUP_URL` for the direct,
console-confirmed production endpoint with the provisioning login. Keep a
separate `NEON_PRODUCTION_MIGRATION_URL` for the dedicated migration owner of
`ai_intelligence`. Reserve `DATABASE_URL` for the ordinary application writer
on that database. Retain the Neon TLS and channel-binding parameters. If
Neon supplies a plain `postgresql://` URL, use the
`postgresql+psycopg://` scheme with SQLAlchemy and preserve the rest of the
connection configuration. The isolated test URL stays under its existing key.

1. Confirm the production hostname in the Neon console and verify TLS and
   separation from the test endpoint. Inventory databases and roles read-only.
2. Obtain production provisioning approval. Verify the proposed database and
   role names are unused or explicitly approved for reuse. Provision the
   dedicated database and grant application permissions without ownership.
3. Load the migration-owner URL into the Alembic process as `DATABASE_URL`
   only for schema deployment. Verify revision `007`, schema objects, and the
   ordinary writer's privileges before using its connection.
4. Run the importer dry run and obtain separate approval for its validated
   canonical rows. Load only the writer URL for the import. Verify database
   totals and keep legacy and historical candidates out of this operation.
5. Set `PIPELINE_STORAGE_MODE=postgresql` in the application process after
   validation. Supply the named application variables from the local secret
   store through the launcher. Keep the provisioning URL out of app processes.

For Free-tier use, keep the current incremental upserts, batched importer,
and reused SQLAlchemy engine. Run full table counts at the end of an import
or during an explicit audit. Dashboard pages currently read local exports
through a 30-second Streamlit cache; keep this path for routine dashboards.
If database-backed reporting is introduced, use indexed, filtered queries and
cached aggregates instead of polling whole tables. Keep collection scheduled
only as needed and keep model training and artifacts local.

### Verified production deployment

The confirmed direct Neon production endpoint now hosts the dedicated
`ai_intelligence` database at Alembic revision `007`. The owner is
`ai_intelligence_migrator`; `ai_intelligence_writer` is a non-owner login.
Before ML activation the writer had only the collection rights above and
read access to the five views. The final model grants are documented below.

The ignored local environment file holds the migration connection under
`NEON_PRODUCTION_MIGRATION_URL` and the application writer connection under
`DATABASE_URL`. The setup credential is separate. Role creation on Neon
succeeded with one role creation per committed transaction.

The schema and grants were verified before the separately approved canonical
import. Production now contains 1,100 startups, 1,100 products, 1,000 research
papers, 62 jobs, and 13 news articles. The batch importer committed all 3,275
records as the application writer, with zero rejects and zero duplicate input
identities. No historical runs, source attempts, or provenance links were
fabricated, and no suggestions, labels, or predictions were imported.

The local `.env` now sets `PIPELINE_STORAGE_MODE=postgresql`. The root CLI
loads the local storage mode, application URL and optional DB echo setting
when launched directly. Explicit process environment values take precedence.
The Windows Psycopg settings above still apply. Application connectivity was
checked read-only in production. Run synthetic writes, reruns, rollback
checks and export smoke tests on the isolated test branch. Historical files
require a separate review and approval.

### Historical news import

The separately approved historical import added 385 articles to the existing
13 news rows. The read-only recheck found 398 distinct URLs and zero pending
recovery rows. Production then contained 3,660 domain records. All 385 added
rows carry source-file lineage in `raw_record.historical_provenance`; 320
retain the observed publisher name without a verified feed link. No synthetic
collection runs, provenance links, or annotations were created. Ordinary
news upserts preserve historical lineage already stored on an article.

Verified prediction persistence is independent of annotation writes and
requires an explicit, locally trusted model manifest. The approved grants
for the production collector role are documented below.


## Verified expanded inventory

The 9,602-record increment brought production to 10,000 distinct, active news
articles and 13,262 domain rows at revision 007. All 9,602 publisher archive
records carry publisher API provenance and have null feed IDs. The original
source exports remain unchanged. The collection target is met.

## Verified ML activation at revision 007

The approved activation committed 143 immutable human events, 143 pointers,
one model run and 10,000 predictions. Domain counts remained 13,262 and
the five domain-table checksums matched. Storage measured 43,474,944 bytes.
All prediction IDs and article IDs are unique within the active run.
The composite article/annotation foreign key remains enforced and the
append-only annotation trigger is enabled. Temporary column grants on
human_annotations and current_human_labels were revoked. The writer keeps
only the documented model metadata insert and ID read privileges and
prediction insert and ID read privileges for ML. See
[exact grants and execution results](FINAL_ACTIVATION.md).

The active Decision Tree run 08c07ca202844c51a95434b0de389932 registered
the training fingerprint, artifact hash and evaluation snapshot version 1.
Held-out accuracy was 77.78% on 36 articles in 30 groups. SiliconANGLE
is absent from the holdout. The verified local manifest enables prediction
on future authorized collection runs. Hosted automation remains deferred.
