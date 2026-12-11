# Historical news recovery and annotation

The recovery tool reads JSON arrays, JSON objects with a `records` array, CSV,
and blobs addressed by Git commit and path. It normalizes existing URLs,
headlines, descriptions and dates, keeps the first row for each URL in input
order, and attaches source file and row locations for every occurrence. A
collection time and a publication time remain separate. Missing headline or
URL keeps a row out of the corpus. Missing observed publication date,
description or publisher stays missing. Existing label fields appear in the
audit and do not become labels on recovered records. Publisher names match
known configured feeds when the name is an exact match. Local recovery output
still needs review before any new production import.

## Reproducing the local preparation

Run in PowerShell from the repository root. Use new output paths in a folder
you control. The commands refuse to overwrite existing output files.

```powershell
$env:PYTHONPATH = 'src'
$archive = 'git:e833ce1:data/ml'
.\venv\Scripts\python.exe -B -m ml.historical_news data/news.json git:ba61386:data/news.json NewsLens-ML/data/news.json "$archive/expansion_consolidated_20261020T103345Z.csv" "$archive/human_verified_evaluation.csv" data/signals.json --compare data/news.json --output recovered-news.json --report recovery-report.json

.\venv\Scripts\python.exe -B -m ml.annotation_workspace review.sqlite init recovered-news.json --reserve-held-out "$archive/human_verified_evaluation.csv"
.\venv\Scripts\python.exe -B -m ml.annotation_workspace review.sqlite status
.\venv\Scripts\python.exe -B -m ml.annotation_workspace review.sqlite queue review-queue.json --suggestions "$archive/annotation_queue_with_suggestions.csv"
```

The optional suggestions file supplies hints by article ID. Review the headline
and description under the [annotation guidance](ANNOTATION_GUIDE.md). Record
each decision explicitly using the article ID in the queue.

```powershell
.\venv\Scripts\python.exe -B -m ml.annotation_workspace review.sqlite annotate '<article-id>' 1 --role HUMAN_TRAINING --annotator '<reviewer-id>' --human-verified --guideline-version 'v1'
.\venv\Scripts\python.exe -B -m ml.annotation_workspace review.sqlite export-training verified-training.csv
.\venv\Scripts\python.exe -B -m ml.annotation_workspace review.sqlite export-events reviewed-events.json
```

Use `0`, `1`, or `uncertain`, with notes when uncertain or borderline. Related
articles share a cohort through normalized URL, event ID, and normalized
headline links. The first role assigned to a group stays fixed within the
workspace. Archived verified holdout rows reserve their groups; the reviewed
labels and timestamps stay in the reference ledger until explicitly reviewed
for adoption into the local workflow. Avoid starting a fresh workspace
without carrying forward held-out reservations. Substantially rewritten
syndicated stories still need reviewer attention.

Corrections append events in one transaction and the current-label view selects
the most recent event. A conflicting binary decision within a group must be
resolved before another binary decision is entered. A PostgreSQL-shaped event
export preserves the annotation fields and chronology. Replaying those events
against PostgreSQL requires confirming article identity, inserting each event
and updating its current pointer in the same transaction, and separate approval
for production writes. This tool operates entirely on local files.

## Freezing a held-out evaluation

Once each binary class has at least 10 distinct human-verified held-out groups,
freeze a version and export it.

```powershell
.\venv\Scripts\python.exe -B -m ml.annotation_workspace review.sqlite freeze
.\venv\Scripts\python.exe -B -m ml.annotation_workspace review.sqlite export-snapshot holdout-v1.json --version 1
```

A snapshot copies the exact input text, membership, binary labels, annotation
IDs and cohort groups, plus its version, creation time and SHA-256 fingerprint.
Later corrections affect new versions only. Compare models against the same
snapshot fingerprint. Training CSV export includes verified binary training
events only. The standard CSV trainer excludes rows tagged held-out, their
detected relatives, explicitly non-human labels, and soft-deleted records.
Older manually maintained CSVs without provenance columns remain accepted
for compatibility and require review before use.

The existing five models use local TF-IDF word unigrams and bigrams over
headline and description. The standard trainer uses a group-aware split with
random seed 42; its minimum is 20 training rows with at least five examples
per class. The historical provisional workflow used AI-derived training labels
and a 20-row verified held-out set. Those results describe that historical
experiment. The current annotation target is at least 100 reviewed training
articles with both classes well represented, plus at least 10 independent
held-out groups per class. Review near-duplicates, sampling balance, and
unseen sources before quoting generalization metrics.



## Sprint workspace and backups

The portable workspace defaults to `data/ml/workspace/annotations.sqlite`.
The sprint copied the original ledger with SQLite's backup API and kept its
source files unchanged. The workspace directory is ignored by Git. Keep the
recovered corpus and SQLite workspace together for local backup and migration.
To back up an open workspace safely, use SQLite's backup API:

```powershell
@'
from contextlib import closing
from pathlib import Path
import sqlite3
source = Path("data/ml/workspace/annotations.sqlite").resolve()
target = Path("data/ml/workspace/annotations-backup.sqlite")
with target.open("xb"):
    pass
with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True)) as old, closing(sqlite3.connect(target)) as copy:
    old.backup(copy)
    assert copy.execute("PRAGMA integrity_check").fetchone()==("ok",)
'@ | .\venv\Scripts\python.exe -B -
```

Restore by copying the checked backup to a new filename, point
`NEWSLENS_ANNOTATION_WORKSPACE` to it, and confirm the progress counts before
reviewing. Preserve the original file. The Streamlit annotation app uses
that same workspace. It stores article position per reviewer and cohort,
shows correction history, and keeps archived AI hints out of held-out review.
