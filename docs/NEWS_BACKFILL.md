# Private historical news backfill

The approved production import committed 9,602 new articles in one transaction.
All 10,000 IDs match the local workspace. Collection has stopped at the target.
The other 5,492 eligible candidates remain in the private checkpoints. The reviewed local increment is
data/ml/backfill/increment.json with 9,602 rows. Its SHA-256 is
10d0a8892ca1d6f9dfd0464d76c33fbb455725642894cebdc3786f253883d8a7.
Keep the batch, inventory, source pages, annotations and backups private.
Public metadata access does not establish redistribution rights.

The insert-only import left existing rows untouched. A follow-up correction
restored 37 false credential redactions in the new batch, including 10
company URL slugs, five headlines and 22 excerpts. The production inventory
snapshot is stored separately in data/ml/backfill/production_inventory.json.
The original summary describes the pre-import sampling run.

## Sources and date windows

The collector uses the public WordPress posts endpoints on the-decoder.com
and siliconangle.com. It requests only the publisher post identifier, link,
GMT timestamp, title and excerpt. It checks robots rules, requests at most
100 posts per page, spaces requests by at least three seconds per host and
stops on access denials and rate limits. The archive sampling window was
11 December 2025 to 11 December 2026, extended back to 11 December 2022
for The Decoder and 1 April 2025 for SiliconANGLE. Dates use UTC.
All 153 checkpoint pages were retrieved. No publisher RSS association
is inferred from a WordPress post.

Run from the project root in PowerShell. Use a fresh private stage for
future increments to preserve the reviewed batch.

~~~powershell
$env:PYTHONPATH='src'
.\venv\Scripts\python.exe -B -m ml.news_backfill --hosts siliconangle.com the-decoder.com --start 2025-12-11 --end 2026-12-11 --stage data/ml/backfill-next
~~~

Use the same window and directory to resume. For incremental discovery,
advance the range with a day of overlap to cover endpoint boundaries.
Use fixed, completed windows to limit changes during pagination. Check
errors files and page counts before staging. Store a fresh authorized
read-only production projection of [canonical_url, headline] pairs in
inventory.json inside that stage. Then run:

~~~powershell
.\venv\Scripts\python.exe -B -m ml.stage_news --stage data/ml/backfill-next --target 10000
~~~

The target includes production. The summary and issue ledger describe the
batch. Canonical URL and normalized headline checks precede conservative
token similarity matching. Language screening uses English metadata and
a lightweight character and word check. Story clusters are heuristic.
The 80/20 split uses headline and excerpt keywords for sampling only.
Never present these buckets as verified classes.

## Review and activation

The existing workspace was backed up and expanded in a single transaction.
The original 36 reserved articles in 30 groups remain isolated. Initial
readiness thresholds are unchanged. Optional larger targets are 1,000
verified training articles and 200 distinct evaluation groups. Verified
local model scores can prioritize uncertain training examples. No automatic
human approvals occur. See [review instructions](FINAL_ACTIVATION.md).

Before any future production import, recheck the batch hash, database
identity, writer privileges, current Neon project usage and importer dry
run. Stop if any overlap, count, budget or identity differs from the
reviewed plan. Obtain explicit approval. Use insert-only batches with
conflict protection to preserve existing records. No synthetic collection
runs should be created. Reconcile distinct IDs, URLs and domain totals
afterwards. Keep private checkpoints out of Git.

## Final integrity checkpoint

The approved local and production ID sets match at 10,000. The workspace
contains 9,902 groups. All 153 private checkpoint pages remain available
for inspecting the 5,492 unused candidates. Do not resume collection for
this release. Sampling buckets are not ground truth. The two dominant
publishers cover 96.2% of the corpus, so include publisher and calendar
coverage when interpreting evaluation results.
