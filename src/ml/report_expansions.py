"""Audit saved RSS expansion batches and write a safe consolidated candidate export."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ml.dataset_loader import ANNOTATION_COLUMNS, canonical_url, read_csv
from ml.expand_dataset import EXTRA_COLUMNS, deduplicate_rows
from ml.paths import annotation_queue_path, expansions_dir, ml_root


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _valid_http_url(value: str) -> bool:
    return value.startswith(("http://", "https://")) and len(value.split("//", 1)[-1]) > 1


def _valid_date(value: str) -> bool:
    if not value.strip():
        return False
    try:
        datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def _write_csv_exclusive(path: Path, rows: list[dict], fields: list[str]) -> None:
    with path.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows({field: row.get(field, "") or "" for field in fields} for row in rows)


def protected_paths() -> list[Path]:
    root = Path(ml_root())
    ml_paths = [
        root / "annotation_queue.csv", root / "annotation_queue_with_suggestions.csv",
        root / "labelled_news.csv", root / "annotation_pilot.csv", root / "label_quality_audit.csv",
        root / "human_annotation_ledger.csv", root / "human_verified_evaluation.csv",
        root / "provisional_training.csv", root / "raw" / "candidates.json",
        root / "reports" / "collection_diagnostics.json",
    ]
    # Protect root-level historical exports and JSON snapshots as well.
    historical = [path for path in root.parent.iterdir() if path.is_file()] if root.parent.exists() else []
    return ml_paths + historical


def audit_and_consolidate(write: bool = True, consolidate: bool = True) -> dict:
    root = Path(ml_root())
    batch_dir = Path(expansions_dir())
    batch_paths = sorted(batch_dir.glob("expansion_*.csv"))
    batch_paths = [path for path in batch_paths if not path.name.startswith("expansion_consolidated_")]
    run_reports = []
    for report_file in sorted(batch_dir.glob("expansion_*_report.json")):
        with report_file.open(encoding="utf-8") as handle:
            run_reports.append(json.load(handle))
    queue_path = Path(annotation_queue_path())
    queue = read_csv(str(queue_path)) if queue_path.exists() else []
    batch_rows: list[dict] = []
    per_batch: list[dict] = []
    for path in batch_paths:
        rows = read_csv(str(path))
        batch_rows.extend(rows)
        per_batch.append({"path": str(path), "rows": len(rows), "run_id": path.stem.removeprefix("expansion_")})

    # URL uniqueness is authoritative for article identity. Headline matches
    # are an additional conservative rejection and are reported separately.
    url_unique, intra = deduplicate_rows(batch_rows, [])
    additions, against_existing = deduplicate_rows(url_unique, queue)
    malformed = [row for row in batch_rows if not row.get("headline", "").strip() or not _valid_http_url(canonical_url(row.get("canonical_url", "")))]
    eligible = [row for row in additions if row.get("headline", "").strip() and _valid_http_url(canonical_url(row.get("canonical_url", "")))]
    dates = [row.get("published_at", "").strip() for row in eligible if _valid_date(row.get("published_at", ""))]
    publishers = Counter(row.get("publisher", "").strip() or "Unknown" for row in eligible)
    source_feeds = Counter(row.get("source_feed_url", "").strip() or "(feed URL missing)" for row in eligible)
    source_run_status: dict[str, dict] = {}
    for run_report in run_reports:
        for status in run_report.get("source_status", []):
            name = status.get("source", "Unknown")
            aggregate = source_run_status.setdefault(name, {"runs": 0, "successful_runs": 0, "failures": 0, "raw_entries": 0, "collected_rows": 0, "unique_added": 0, "duplicates": 0})
            aggregate["runs"] += 1
            aggregate["successful_runs"] += status.get("status") in {"ok", "partial_parse"}
            aggregate["failures"] += status.get("status") not in {"ok", "partial_parse"}
            aggregate["raw_entries"] += status.get("raw_entries", 0)
            aggregate["collected_rows"] += status.get("articles", 0)
            aggregate["unique_added"] += status.get("unique_added", 0)
            aggregate["duplicates"] += status.get("duplicate_urls", 0) + status.get("near_duplicate_headlines", 0)
    missing = {
        "headline": sum(not r.get("headline", "").strip() for r in batch_rows),
        "description": sum(not r.get("description", "").strip() for r in batch_rows),
        "publication_date": sum(not r.get("published_at", "").strip() for r in batch_rows),
        "url": sum(not r.get("canonical_url", "").strip() for r in batch_rows),
    }
    invalid_dates = sum(bool(r.get("published_at", "").strip()) and not _valid_date(r["published_at"]) for r in batch_rows)
    nonblank_human_label_values = sum(bool(row.get("relevance_label", "").strip()) for row in batch_rows)
    suggestion_columns = sorted({key for row in batch_rows for key in row if "suggest" in key.lower() or "confidence" in key.lower()})
    status_by_source: dict[str, dict] = {}
    for row in batch_rows:
        source = row.get("publisher", "").strip() or "Unknown"
        stat = status_by_source.setdefault(source, {"collected_rows": 0, "missing_headline": 0, "missing_description": 0, "missing_date": 0, "missing_url": 0})
        stat["collected_rows"] += 1
        for field, key in (("headline", "missing_headline"), ("description", "missing_description"), ("published_at", "missing_date"), ("canonical_url", "missing_url")):
            stat[key] += not bool(row.get(field, "").strip())
    for row in eligible:
        status_by_source.setdefault(row.get("publisher", "Unknown") or "Unknown", {}).setdefault("unique_added", 0)
        status_by_source[row.get("publisher", "Unknown") or "Unknown"]["unique_added"] += 1

    paths = protected_paths()
    hashes_before = {str(path): _sha256(path) for path in paths if path.exists()}
    absent_before = [str(path) for path in paths if not path.exists()]
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report_path = root / "reports" / f"expansion_audit_{now}.json"
    existing_consolidations = sorted(root.glob("expansion_consolidated_*.csv"))
    consolidated_path = root / f"expansion_consolidated_{now}.csv" if consolidate else (existing_consolidations[-1] if existing_consolidations else None)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "batch_count": len(batch_paths), "collection_run_report_count": len(run_reports), "batches": per_batch,
        "raw_feed_entries": sum(report.get("raw_entries", 0) for report in run_reports),
        "collected_rows": sum(report.get("collected_rows", 0) for report in run_reports) if run_reports else len(batch_rows),
        "rows_saved_in_batch_csvs": len(batch_rows), "unique_articles_in_batches": len(url_unique),
        "duplicate_urls_within_batches": intra["duplicate_url"],
        "reported_duplicate_urls_across_collection_runs": sum(report.get("duplicate_urls", 0) for report in run_reports),
        "reported_near_duplicate_headlines_across_collection_runs": sum(report.get("near_duplicate_headlines", 0) for report in run_reports),
        "reported_parser_rejections_across_collection_runs": sum(report.get("parser_rejected_or_malformed", 0) for report in run_reports),
        "near_duplicate_headlines_within_batches": intra["near_duplicate_headline"],
        "duplicate_articles_against_existing_queue": against_existing["duplicate_url"],
        "near_duplicate_headlines_against_existing_queue": against_existing["near_duplicate_headline"],
        "newly_added_articles": len(eligible), "malformed_records": len(malformed),
        "total_unique_articles_in_queue_plus_batches": len({canonical_url(r.get("canonical_url")) for r in queue + eligible if canonical_url(r.get("canonical_url"))}),
        "invalid_publication_dates": invalid_dates, "missing_fields": missing,
        "publisher_counts_for_new_articles": dict(sorted(publishers.items())),
        "source_feed_counts_for_new_articles": dict(sorted(source_feeds.items())),
        "publication_date_coverage": {"dated": len(dates), "undated_or_invalid": len(eligible) - len(dates),
                                      "earliest": min(dates) if dates else None, "latest": max(dates) if dates else None},
        "per_publisher_batch_counts": dict(sorted(status_by_source.items())),
        "per_source_collection_status": source_run_status,
        "sources_with_no_new_articles": sorted(name for name, status in source_run_status.items() if status["unique_added"] == 0),
        "sources_with_fewer_than_three_new_articles": sorted(name for name, status in source_run_status.items() if status["unique_added"] < 3),
        "sources_with_parser_rejections": {status.get("source", "Unknown"): status.get("rejected_by_parser", 0) for run in run_reports for status in run.get("source_status", []) if status.get("rejected_by_parser", 0)},
        "nonblank_relevance_label_values_in_source_batches": nonblank_human_label_values,
        "human_labels_added_to_consolidation": 0,
        "suggestion_or_confidence_columns_in_batches": suggestion_columns,
        "human_verified_evaluation_file_present": (root / "human_verified_evaluation.csv").exists(),
        "human_annotation_ledger_file_present": (root / "human_annotation_ledger.csv").exists(),
        "quality_audit_rows": sum(1 for _ in read_csv(str(root / "label_quality_audit.csv"))) if (root / "label_quality_audit.csv").exists() else None,
        "protected_file_hashes_before": hashes_before, "protected_files_absent_before": absent_before,
        "output_consolidated_csv": str(consolidated_path) if consolidated_path else None,
        "output_report_json": str(report_path) if write else None,
    }
    productive = sorted(source_run_status.items(), key=lambda item: (-item[1]["unique_added"], item[0]))
    low_yield = report["sources_with_no_new_articles"]
    report["recommendations_based_on_observed_run"] = [
        "Prioritize the highest observed unique-addition feeds for the next permitted collection: " + ", ".join(f"{name} ({stats['unique_added']})" for name, stats in productive[:5]) + ".",
        ("Do not raise caps on zero-yield feeds yet; they returned entries but overlapped existing article URLs. Consider adding distinct, permitted RSS feeds and review source coverage. Zero-yield feeds: " + ", ".join(low_yield) + ".") if low_yield else "No feed had zero additions in this run.",
        ("Inspect parser rejection behavior for: " + ", ".join(f"{name} ({count})" for name, count in report["sources_with_parser_rejections"].items()) + ".") if report["sources_with_parser_rejections"] else "No parser rejections were recorded.",
    ]
    if write:
        if consolidate:
            # Copy original queue rows unchanged; added expansion rows remain
            # blank-label regardless of unexpected source values.
            additions_for_export = []
            for row in eligible:
                copied = dict(row)
                copied["relevance_label"] = ""
                copied["annotation_notes"] = ""
                additions_for_export.append(copied)
            consolidated = [dict(row) for row in queue] + additions_for_export
            _write_csv_exclusive(consolidated_path, consolidated, ANNOTATION_COLUMNS + EXTRA_COLUMNS)
        os.makedirs(report_path.parent, exist_ok=True)
        with report_path.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, ensure_ascii=False)
        hashes_after = {str(path): _sha256(path) for path in paths if path.exists()}
        report["protected_files_unchanged_during_operation"] = hashes_before == hashes_after and absent_before == [str(path) for path in paths if not path.exists()]
        report["protected_file_hashes_after"] = hashes_after
        # Replace only our just-created report with the completed integrity check.
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-only", action="store_true", help="Create a fresh audit report without another consolidated CSV")
    args = parser.parse_args()
    result = audit_and_consolidate(write=True, consolidate=not args.report_only)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
