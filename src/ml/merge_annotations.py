"""Safely merge human pilot annotations into the main labelled dataset."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ml.dataset_loader import ANNOTATION_COLUMNS, canonical_url, read_csv, write_csv
from ml.labels import LabelError, normalize_label
from ml.paths import labelled_news_path


def _identity(row: dict) -> str:
    url = canonical_url(row.get("canonical_url"))
    if url:
        return f"url:{url}"
    article_id = (row.get("article_id") or "").strip()
    return f"id:{article_id}" if article_id else ""


def _identities(row: dict) -> list[str]:
    """Use URL as primary identity and article_id as a stable fallback."""
    keys = []
    url = canonical_url(row.get("canonical_url"))
    article_id = (row.get("article_id") or "").strip()
    if url:
        keys.append(f"url:{url}")
    if article_id:
        keys.append(f"id:{article_id}")
    return keys


def _merge_notes(existing: str, incoming: str) -> str:
    existing, incoming = existing.strip(), incoming.strip()
    if not incoming or incoming == existing:
        return existing
    if not existing:
        return incoming
    return f"{existing} | {incoming}"


def merge_annotations(main_rows: list[dict], pilot_rows: list[dict]) -> tuple[list[dict], dict]:
    """Return a merge plan. Label conflicts prevent the caller from writing."""
    index: dict[str, dict] = {}
    for row in main_rows:
        for key in _identities(row):
            if key in index:
                raise ValueError(f"Main dataset has duplicate identity {key}; resolve it before merging.")
            index[key] = row

    conflicts: list[dict] = []
    unmatched: list[str] = []
    updated = 0
    seen_pilot: set[str] = set()
    output = [dict(row) for row in main_rows]
    output_index = {key: row for row in output for key in _identities(row)}
    for number, pilot in enumerate(pilot_rows, start=2):
        key = _identity(pilot)
        if not key:
            unmatched.append(f"row {number}: no canonical_url or article_id")
            continue
        if key in seen_pilot:
            conflicts.append({"row": number, "identity": key, "existing": "duplicate pilot record", "incoming": pilot.get("relevance_label", "")})
            continue
        seen_pilot.add(key)
        target = next((output_index[candidate] for candidate in _identities(pilot) if candidate in output_index), None)
        if target is None:
            unmatched.append(f"row {number}: {key}")
            continue
        raw_label = (pilot.get("relevance_label") or "").strip()
        if not raw_label:
            continue
        try:
            incoming_label = normalize_label(raw_label)
        except LabelError as exc:
            conflicts.append({"row": number, "identity": key, "existing": "invalid pilot label", "incoming": str(exc)})
            continue
        existing_raw = (target.get("relevance_label") or "").strip()
        try:
            existing_label = normalize_label(existing_raw)
        except LabelError as exc:
            conflicts.append({"row": number, "identity": key, "existing": existing_raw, "incoming": str(exc)})
            continue
        if existing_label is not None and existing_label != incoming_label:
            conflicts.append({"row": number, "identity": key, "existing": existing_raw, "incoming": raw_label})
            continue
        if existing_label is None:
            target["relevance_label"] = str(incoming_label)
            updated += 1
        target["annotation_notes"] = _merge_notes(
            target.get("annotation_notes", ""), pilot.get("annotation_notes", "")
        )
    return output, {"updated": updated, "conflicts": conflicts, "unmatched": unmatched}


def _atomic_write(path: str, rows: list[dict]) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    fd, temporary = tempfile.mkstemp(prefix=".labelled_news_", suffix=".csv", dir=directory)
    os.close(fd)
    try:
        write_csv(temporary, rows, ANNOTATION_COLUMNS)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", default=os.path.join(os.path.dirname(labelled_news_path()), "annotation_pilot.csv"))
    parser.add_argument("--main", default=labelled_news_path())
    args = parser.parse_args()
    main_rows, pilot_rows = read_csv(args.main), read_csv(args.pilot)
    merged, report = merge_annotations(main_rows, pilot_rows)
    if report["conflicts"]:
        print(f"Found {len(report['conflicts'])} conflict(s); no changes were written. Review these rows:")
        for conflict in report["conflicts"]:
            print(f"  pilot row {conflict['row']}: {conflict['identity']} main={conflict['existing']!r} pilot={conflict['incoming']!r}")
        return 2
    _atomic_write(args.main, merged)
    print(f"Merged {report['updated']} new human labels into {args.main}.")
    if report["unmatched"]:
        print(f"Skipped {len(report['unmatched'])} unmatched pilot row(s):")
        for item in report["unmatched"]:
            print(f"  {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
