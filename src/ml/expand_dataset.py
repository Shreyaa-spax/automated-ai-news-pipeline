"""Opt-in, isolated RSS expansion batches for NewsLens ML."""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import re
import sys
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)
from ml.bootstrap import ensure_import_paths
ensure_import_paths()
from ml.collect_candidates import GENERAL_NEWS_SOURCES, fetch_feeds, heuristic_hint
from ml.dataset_loader import ANNOTATION_COLUMNS, canonical_url, news_record_to_row, read_csv
from ml.paths import annotation_queue_path, expansions_dir, ml_root
from signals.crawler import NEWS_SOURCES

EXTRA_COLUMNS = ["source_feed_url", "source_feed_category", "expansion_run_id"]
OUTPUT_COLUMNS = ANNOTATION_COLUMNS + EXTRA_COLUMNS
PROTECTED_FILES = {
    "annotation_queue.csv", "annotation_queue_with_suggestions.csv", "label_quality_audit.csv",
    "human_verified_evaluation.csv", "human_annotation_ledger.csv", "provisional_training.csv",
    "labelled_news.csv", "raw/candidates.json",
}
RESTRICTED_ML_FEED_DOMAINS = {"theguardian.com"}
RESTRICTED_DEFAULT_FEEDS = {"The Guardian World", "The Guardian Business", "The Guardian Technology"}


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        config = json.load(f)
    sources = config.get("sources", [])
    seen = set()
    for source in sources:
        name, url = str(source.get("name", "")).strip(), str(source.get("url", "")).strip()
        if not name or not url.startswith(("https://", "http://")):
            raise ValueError("Each configured source needs a name and HTTP(S) URL.")
        if source.get("permitted") is not True:
            raise ValueError(f"Configured feed {name!r} must explicitly set permitted: true.")
        hostname = url.split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0].lower()
        if any(hostname == domain or hostname.endswith("." + domain) for domain in RESTRICTED_ML_FEED_DOMAINS):
            if not str(source.get("permission_reference", "")).strip():
                raise ValueError(f"Feed {name!r} is restricted for ML use; set permission_reference only after written permission is documented.")
        if name.lower() in seen or url.lower() in seen:
            raise ValueError(f"Duplicate configured source: {name} / {url}")
        seen.update((name.lower(), url.lower()))
    return config


def configured_sources(config: dict) -> list[dict]:
    sources = [dict(source) for source in NEWS_SOURCES if source["name"] not in RESTRICTED_DEFAULT_FEEDS]
    sources.extend(dict(source) for source in GENERAL_NEWS_SOURCES if source["name"] not in RESTRICTED_DEFAULT_FEEDS)
    sources.extend(dict(source) for source in config.get("sources", []))
    seen_names, seen_urls = set(), set()
    for source in sources:
        name = str(source.get("name", "")).strip().casefold()
        url = str(source.get("url", "")).strip().casefold().rstrip("/")
        if not name or not url.startswith(("https://", "http://")):
            raise ValueError("Every expansion feed needs a name and HTTP(S) URL.")
        if name in seen_names or url in seen_urls:
            raise ValueError(f"Duplicate expansion feed name or URL: {source.get('name')} ({source.get('url')}).")
        seen_names.add(name)
        seen_urls.add(url)
    return sources


def _headline_key(headline: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (headline or "").lower()).strip()


def _tokens(key: str) -> set[str]:
    return {token for token in key.split() if len(token) > 2}


def deduplicate_rows(rows: list[dict], known_rows: list[dict], near_threshold: float = .88):
    """Deduplicate by canonical URL, then conservative title similarity."""
    seen_urls = {canonical_url(r.get("canonical_url")) for r in known_rows}
    known_titles = [_headline_key(r.get("headline", "")) for r in known_rows if _headline_key(r.get("headline", ""))]
    postings: dict[str, list[int]] = {}
    for i, title in enumerate(known_titles):
        for token in _tokens(title):
            postings.setdefault(token, []).append(i)
    kept, detail = [], {"duplicate_url": 0, "near_duplicate_headline": 0, "by_source": {}}
    for row in rows:
        source_name = row.get("publisher") or "Unknown"
        source_detail = detail["by_source"].setdefault(source_name, {"duplicate_url": 0, "near_duplicate_headline": 0})
        url = canonical_url(row.get("canonical_url"))
        if not url or url in seen_urls:
            detail["duplicate_url"] += 1
            source_detail["duplicate_url"] += 1
            continue
        key = _headline_key(row.get("headline", ""))
        candidates = set()
        for token in _tokens(key):
            candidates.update(postings.get(token, []))
        if key and any(SequenceMatcher(None, key, known_titles[i]).ratio() >= near_threshold for i in candidates):
            detail["near_duplicate_headline"] += 1
            source_detail["near_duplicate_headline"] += 1
            continue
        seen_urls.add(url)
        idx = len(known_titles)
        known_titles.append(key)
        for token in _tokens(key):
            postings.setdefault(token, []).append(idx)
        kept.append(row)
    return kept, detail


def _read_optional(path: str) -> list[dict]:
    return read_csv(path) if os.path.isfile(path) else []


def existing_rows() -> list[dict]:
    rows = _read_optional(annotation_queue_path())
    for path in sorted(Path(expansions_dir()).glob("*.csv")):
        rows.extend(read_csv(str(path)))
    return rows


def safe_write_csv(path: str, rows: list[dict]) -> None:
    target = Path(path).resolve()
    root = Path(ml_root()).resolve()
    if target.parent != Path(expansions_dir()).resolve():
        raise ValueError("Expansion output must be directly inside data/ml/expansions.")
    if not target.name.startswith("expansion_") or target.suffix.lower() != ".csv":
        raise ValueError("Output name must be a versioned expansion_*.csv file.")
    try:
        relative = target.relative_to(root).as_posix().lower()
    except ValueError as exc:
        raise ValueError("Output must remain under data/ml/expansions.") from exc
    if relative in PROTECTED_FILES:
        raise ValueError("Refusing to write to a protected dataset file.")
    os.makedirs(target.parent, exist_ok=True)
    # Exclusive create: never truncate or replace a prior batch.
    with open(target, "x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            out = {key: row.get(key, "") for key in OUTPUT_COLUMNS}
            out["relevance_label"] = ""
            out["annotation_notes"] = ""
            writer.writerow(out)


def build_rows(records: list[dict], run_id: str) -> list[dict]:
    out = []
    for record in records:
        row = news_record_to_row(record, heuristic_hint=heuristic_hint(
            (record.get("content") or {}).get("title", ""), (record.get("content") or {}).get("text", "")
        ))
        source = record.get("source") or {}
        row.update(source_feed_url=source.get("feed_url", ""), source_feed_category=source.get("category", ""), expansion_run_id=run_id)
        out.append(row)
    return out


async def run_expansion(target: int, per_source_limit: int, sources: list[dict], timeout: float,
                        lookback_days: int | None, dry_run: bool = False, output_dir: str | None = None) -> dict:
    if not 1 <= target <= 5000:
        raise ValueError("target must be between 1 and 5000 (2,000–5,000 is the normal expansion range).")
    if per_source_limit < 1:
        raise ValueError("per-source limit must be positive")
    baseline = existing_rows()
    have_urls = {canonical_url(r.get("canonical_url")) for r in baseline if canonical_url(r.get("canonical_url"))}
    remaining = max(0, target - len(have_urls))
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if remaining == 0:
        return {"run_id": run_id, "target": target, "baseline_unique": len(have_urls), "raw_entries": 0, "collected_rows": 0, "rejected_rows": 0, "unique_added": 0, "message": "Target already met."}
    limited = [{**source, "per_source_limit": min(int(source.get("per_source_limit", per_source_limit)), remaining)} for source in sources]
    records, statuses = await fetch_feeds(limited, require_fresh=False, lookback_days=lookback_days,
                                           per_source_limit=per_source_limit, timeout_seconds=timeout,
                                           require_article_url=True)
    rows = build_rows(records, run_id)
    for row, record in zip(rows, records):
        s = record.get("source") or {}
        row["source_feed_url"] = next((x["url"] for x in limited if x["name"] == s.get("name")), "")
        row["source_feed_category"] = next((x.get("category", "") for x in limited if x["name"] == s.get("name")), "")
    unique, duplicate_counts = deduplicate_rows(rows, baseline)
    additions = unique[:remaining]
    for status in statuses:
        status["missing_headline"] = sum(not r.get("headline", "").strip() for r in additions if r.get("publisher") == status["source"])
        status["missing_description"] = sum(not r.get("description", "").strip() for r in additions if r.get("publisher") == status["source"])
        status["missing_date"] = sum(not r.get("published_at", "").strip() for r in additions if r.get("publisher") == status["source"])
        status["missing_url"] = sum(not r.get("canonical_url", "").strip() for r in rows if r.get("publisher") == status["source"])
        status["unique_added"] = sum(r.get("publisher") == status["source"] for r in additions)
        source_dupes = duplicate_counts["by_source"].get(status["source"], {})
        status["duplicate_urls"] = source_dupes.get("duplicate_url", 0)
        status["near_duplicate_headlines"] = source_dupes.get("near_duplicate_headline", 0)
    raw_entries = sum(s.get("raw_entries", 0) for s in statuses)
    parser_rejected = sum(s.get("rejected_by_parser", 0) for s in statuses)
    report = {
        "run_id": run_id, "created_at": datetime.now(timezone.utc).isoformat(), "dry_run": dry_run,
        "target_unique_articles": target, "baseline_unique_articles": len(have_urls),
        "remaining_to_target": remaining, "raw_entries": raw_entries,
        "collected_rows": len(rows), "parser_rejected_or_malformed": parser_rejected,
        "duplicate_urls": duplicate_counts["duplicate_url"],
        "near_duplicate_headlines": duplicate_counts["near_duplicate_headline"],
        "duplicate_counts_by_source": duplicate_counts["by_source"],
        "target_limited_rows": max(0, len(unique) - len(additions)), "unique_added": len(additions),
        "rejected_rows": parser_rejected + duplicate_counts["duplicate_url"] + duplicate_counts["near_duplicate_headline"],
        "missing_headline": sum(not r.get("headline", "").strip() for r in additions),
        "missing_description": sum(not r.get("description", "").strip() for r in additions),
        "missing_publication_date": sum(not r.get("published_at", "").strip() for r in additions),
        "missing_url": sum(not r.get("canonical_url", "").strip() for r in rows),
        "human_labels_added": 0, "source_status": statuses,
    }
    if not dry_run:
        root = Path(output_dir or expansions_dir())
        os.makedirs(root, exist_ok=True)
        csv_path, report_path = str(root / f"expansion_{run_id}.csv"), str(root / f"expansion_{run_id}_report.json")
        safe_write_csv(csv_path, additions)
        with open(report_path, "x", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
        report["output_csv"], report["report_json"] = csv_path, report_path
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/ml_expansion_sources.json")
    parser.add_argument("--target", type=int)
    parser.add_argument("--per-source-limit", type=int)
    parser.add_argument("--source", action="append", help="Select a source name; repeatable")
    parser.add_argument("--dry-run", action="store_true", help="Fetch a bounded sample and report without writing any file")
    parser.add_argument("--lookback-days", type=int)
    args = parser.parse_args(argv)
    config = load_config(args.config)
    try:
        sources = configured_sources(config)
    except ValueError as exc:
        parser.error(str(exc))
    if args.source:
        wanted = {name.casefold() for name in args.source}
        sources = [s for s in sources if s["name"].casefold() in wanted]
        missing = wanted - {s["name"].casefold() for s in sources}
        if missing:
            parser.error("Unknown source(s): " + ", ".join(sorted(missing)))
    if not sources:
        parser.error("No RSS sources selected")
    result = asyncio.run(run_expansion(
        args.target or int(config.get("target_unique_articles", 2000)),
        args.per_source_limit or int(config.get("per_source_limit", 150)), sources,
        float(config.get("timeout_seconds", 12)),
        args.lookback_days if args.lookback_days is not None else config.get("lookback_days", 90),
        args.dry_run,
    ))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
