"""Rebuild the Excel annotation queue from data/ml/raw/candidates.json or data/news.json."""

from __future__ import annotations

import argparse
import json
import os
import sys

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ml.bootstrap import ensure_import_paths

ensure_import_paths()

from ml.collect_candidates import merge_candidate_rows, records_to_queue_rows
from ml.dataset_loader import ANNOTATION_COLUMNS, read_csv, write_csv
from ml.paths import annotation_queue_path, candidates_json_path, ensure_ml_dirs, labelled_news_path


def load_candidate_records(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict) and isinstance(payload.get("records"), list):
        return payload["records"]
    raise ValueError(f"Unrecognized candidate file format: {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Create annotation_queue.csv from collected JSON.")
    parser.add_argument("--input", default=None)
    args = parser.parse_args()
    source = args.input
    if not source:
        source = candidates_json_path() if os.path.exists(candidates_json_path()) else "data/news.json"
    if not os.path.exists(source):
        print(f"No candidate file found at {source}")
        return 1
    ensure_ml_dirs()
    records = load_candidate_records(source)
    fresh_rows = records_to_queue_rows(records)
    old_queue = read_csv(annotation_queue_path()) if os.path.exists(annotation_queue_path()) else []
    old_labelled = read_csv(labelled_news_path()) if os.path.exists(labelled_news_path()) else []
    rows, conflicts = merge_candidate_rows(fresh_rows, old_queue, old_labelled)
    write_csv(annotation_queue_path(), rows, ANNOTATION_COLUMNS)
    if not os.path.exists(labelled_news_path()):
        write_csv(labelled_news_path(), [], ANNOTATION_COLUMNS)
    print(f"Wrote {len(rows)} rows to {annotation_queue_path()}")
    print("Existing human labels and notes were preserved; new labels remain blank.")
    if conflicts:
        print(f"Label conflicts detected: {len(conflicts)}. labelled_news.csv values were retained.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
