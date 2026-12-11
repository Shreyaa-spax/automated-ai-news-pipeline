"""Dataset diagnostics for the annotation queue and labelled CSV."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ml.bootstrap import ensure_import_paths

ensure_import_paths()

from ml.dataset_loader import load_labelled_rows, read_csv
from ml.labels import LabelError, normalize_label
from ml.paths import annotation_queue_path, labelled_news_path, reports_dir
from ml.preprocess import normalize_whitespace


def diagnose_rows(rows: list[dict], source_path: str) -> dict:
    urls = [normalize_whitespace(row.get("canonical_url")).lower() for row in rows]
    unique_urls = {url for url in urls if url}
    publishers = {
        normalize_whitespace(row.get("publisher"))
        for row in rows
        if normalize_whitespace(row.get("publisher"))
    }
    quality = Counter(row.get("text_quality") or "unknown" for row in rows)
    labelled = unlabelled = uncertain = relevant = irrelevant = invalid = 0
    for row in rows:
        try:
            label = normalize_label(row.get("relevance_label"))
        except LabelError:
            invalid += 1
            continue
        if label is None:
            unlabelled += 1
        elif label == "uncertain":
            uncertain += 1
        elif label == 1:
            labelled += 1
            relevant += 1
        elif label == 0:
            labelled += 1
            irrelevant += 1

    missing_headline = sum(1 for row in rows if not normalize_whitespace(row.get("headline")))
    missing_text = sum(
        1
        for row in rows
        if not normalize_whitespace(row.get("description"))
        and not normalize_whitespace(row.get("article_text"))
    )
    majority = max(relevant, irrelevant, 1)
    minority = min(relevant, irrelevant) if (relevant and irrelevant) else 0
    imbalance_ratio = (majority / minority) if minority else None
    return {
        "source_path": source_path,
        "total_candidate_articles": len(rows),
        "unique_urls": len(unique_urls),
        "duplicate_url_count": max(0, len([url for url in urls if url]) - len(unique_urls)),
        "labelled_count": labelled,
        "unlabelled_count": unlabelled,
        "relevant_count": relevant,
        "irrelevant_count": irrelevant,
        "uncertain_count": uncertain,
        "invalid_label_count": invalid,
        "missing_headline_count": missing_headline,
        "missing_text_count": missing_text,
        "publisher_count": len(publishers),
        "publishers": sorted(publishers),
        "text_quality_counts": dict(quality),
        "class_imbalance_ratio_majority_over_minority": imbalance_ratio,
        "notes": (
            "Class imbalance means accuracy is a weak headline metric. "
            "Do not fabricate extra examples to force a 50/50 split."
        ),
    }


def diagnose_path(path: str) -> dict:
    if not os.path.exists(path):
        return {"ok": False, "error": f"File not found: {path}"}
    rows = read_csv(path)
    report = diagnose_rows(rows, path)
    report["ok"] = True
    return report


def validate_labelled(path: str | None = None) -> dict:
    labelled_path = path or labelled_news_path()
    loaded = load_labelled_rows(labelled_path)
    report = diagnose_path(labelled_path)
    report["trainable_count"] = len(loaded["trainable"])
    report["invalid_details"] = [item["error"] for item in loaded["invalid"][:20]]
    report["ready_to_train"] = (
        report.get("ok")
        and len(loaded["trainable"]) >= 20
        and report.get("relevant_count", 0) >= 5
        and report.get("irrelevant_count", 0) >= 5
        and not loaded["invalid"]
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Print NewsLens ML dataset diagnostics.")
    parser.add_argument("--queue", default=annotation_queue_path())
    parser.add_argument("--labelled", default=labelled_news_path())
    args = parser.parse_args()
    payload = {
        "annotation_queue": diagnose_path(args.queue) if os.path.exists(args.queue) else {"ok": False, "error": "missing"},
        "labelled_news": validate_labelled(args.labelled) if os.path.exists(args.labelled) else {"ok": False, "error": "missing"},
    }
    os.makedirs(reports_dir(), exist_ok=True)
    out = os.path.join(reports_dir(), "dataset_diagnostics.json")
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
    print(json.dumps(payload, indent=2))
    print(f"\nWrote {out}")
    labelled = payload.get("labelled_news") or {}
    if labelled.get("ok") and not labelled.get("ready_to_train"):
        print(
            "\nHuman labels are not yet sufficient for genuine model training. "
            "Do not treat placeholder or heuristic values as accuracy results."
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
