"""Merge human audit labels into a separate held-out evaluation ledger."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ml.dataset_loader import canonical_url, read_csv, write_csv
from ml.labels import LabelError, normalize_label
from ml.paths import (
    annotation_queue_path,
    human_verified_evaluation_path,
    label_quality_audit_path,
    labelled_news_path,
    suggestion_queue_path,
)


def _keys(row: dict) -> list[str]:
    keys = []
    url = canonical_url(row.get("canonical_url"))
    article_id = (row.get("article_id") or "").strip()
    if url:
        keys.append(f"url:{url}")
    if article_id:
        keys.append(f"id:{article_id}")
    return keys


def _merge_note(old: str, new: str) -> str:
    old, new = old.strip(), new.strip()
    if not new or new == old:
        return old
    return f"{old} | {new}" if old else new


def merge_human_audit_rows(existing_rows: list[dict], audit_rows: list[dict]) -> tuple[list[dict], dict]:
    """Plan a conflict-safe merge. This function never mutates its inputs."""
    output = [dict(row) for row in existing_rows]
    index: dict[str, dict] = {}
    for row in output:
        for key in _keys(row):
            if key in index:
                raise ValueError(f"Evaluation ledger contains duplicate identity {key}.")
            index[key] = row

    conflicts, unmatched = [], []
    added = updated = 0
    seen_audit: set[str] = set()
    for number, audit in enumerate(audit_rows, start=2):
        keys = _keys(audit)
        if not keys:
            unmatched.append(f"row {number}: missing article_id and canonical_url")
            continue
        primary = keys[0]
        if primary in seen_audit:
            conflicts.append({"row": number, "identity": primary, "existing": "duplicate audit record", "incoming": audit.get("human_verified_label", "")})
            continue
        seen_audit.add(primary)
        raw_label = (audit.get("human_verified_label") or "").strip()
        if not raw_label:
            continue
        try:
            label = normalize_label(raw_label)
        except LabelError as exc:
            conflicts.append({"row": number, "identity": primary, "existing": "", "incoming": str(exc)})
            continue
        if label is None:
            continue

        target = next((index[key] for key in keys if key in index), None)
        if target is None:
            target = dict(audit)
            target["human_verified_label"] = str(label)
            target["human_review_notes"] = (audit.get("human_review_notes") or "").strip()
            target["evaluation_role"] = "HUMAN_VERIFIED_HELD_OUT"
            target["label_provenance"] = "HUMAN_VERIFIED"
            output.append(target)
            for key in keys:
                index[key] = target
            added += 1
            continue

        try:
            old_label = normalize_label(target.get("human_verified_label"))
        except LabelError as exc:
            conflicts.append({"row": number, "identity": primary, "existing": target.get("human_verified_label", ""), "incoming": str(exc)})
            continue
        if old_label is not None and old_label != label:
            conflicts.append({"row": number, "identity": primary, "existing": str(old_label), "incoming": str(label)})
            continue
        if old_label is None:
            target["human_verified_label"] = str(label)
            target["evaluation_role"] = "HUMAN_VERIFIED_HELD_OUT"
            target["label_provenance"] = "HUMAN_VERIFIED"
            updated += 1
        old_note = target.get("human_review_notes", "")
        merged_note = _merge_note(old_note, audit.get("human_review_notes", ""))
        if merged_note != old_note:
            target["human_review_notes"] = merged_note
            updated += 1
    return output, {"added": added, "updated": updated, "conflicts": conflicts, "unmatched": unmatched}


def _atomic_write(path: str, rows: list[dict]) -> None:
    fields = list(dict.fromkeys(key for row in rows for key in row)) if rows else ["article_id", "canonical_url", "human_verified_label"]
    directory = os.path.dirname(os.path.abspath(path))
    fd, temporary = tempfile.mkstemp(prefix=".human_verified_", suffix=".csv", dir=directory)
    os.close(fd)
    try:
        write_csv(temporary, rows, fields)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", default=label_quality_audit_path())
    parser.add_argument("--output", default=human_verified_evaluation_path())
    args = parser.parse_args()
    if os.path.abspath(args.audit) == os.path.abspath(args.output):
        parser.error("evaluation ledger must be separate from the review file")
    protected = {annotation_queue_path(), suggestion_queue_path(), labelled_news_path()}
    if os.path.abspath(args.output) in {os.path.abspath(path) for path in protected}:
        parser.error("refusing to use an existing source dataset or training ledger as the evaluation output")
    existing = read_csv(args.output) if os.path.exists(args.output) else []
    merged, report = merge_human_audit_rows(existing, read_csv(args.audit))
    if report["conflicts"]:
        print("Conflicts found; no evaluation file was written:")
        for item in report["conflicts"]:
            print(f"  row {item['row']}: {item['identity']} existing={item['existing']!r} incoming={item['incoming']!r}")
        return 2
    if report["added"] or report["updated"]:
        _atomic_write(args.output, merged)
    print(f"Human verified labels added={report['added']} updated={report['updated']}.")
    print(f"Held-out evaluation ledger: {args.output}")
    print("The suggestion file and labelled_news.csv were not written.")
    if report["unmatched"]:
        print(f"Unmatched rows skipped: {len(report['unmatched'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
