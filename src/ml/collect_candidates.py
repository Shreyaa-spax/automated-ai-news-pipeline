"""Export unlabelled news candidates using the existing RSS crawler primitives.

This does not change the default 24-hour news pipeline. It is an opt-in
collection path for the ML annotation queue.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
from datetime import datetime, timedelta, timezone

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ml.bootstrap import ensure_import_paths

ensure_import_paths()

from ml.dataset_loader import (
    ANNOTATION_COLUMNS,
    canonical_url,
    news_record_to_row,
    read_csv,
    write_csv,
)
from ml.labels import normalize_label
from ml.paths import (
    annotation_queue_path,
    candidates_json_path,
    ensure_ml_dirs,
    labelled_news_path,
    reports_dir,
)
from ml.preprocess import combine_title_description
from signals.crawler import AI_KEYWORDS, NEWS_SOURCES, fetch, is_ai_job, parse_news_feed

# General public RSS feeds used only for the ML candidate pool so annotators
# can see both Relevant and Irrelevant articles. These are not labelled datasets.
GENERAL_NEWS_SOURCES = [
    {"name": "BBC World", "url": "https://feeds.bbci.co.uk/news/world/rss.xml", "category": "general"},
    {"name": "BBC Business", "url": "https://feeds.bbci.co.uk/news/business/rss.xml", "category": "business"},
    {"name": "BBC Technology", "url": "https://feeds.bbci.co.uk/news/technology/rss.xml", "category": "technology"},
    {"name": "The Guardian World", "url": "https://www.theguardian.com/world/rss", "category": "general"},
    {"name": "The Guardian Business", "url": "https://www.theguardian.com/business/rss", "category": "business"},
    {"name": "The Guardian Technology", "url": "https://www.theguardian.com/technology/rss", "category": "technology"},
    {"name": "NPR News", "url": "https://feeds.npr.org/1001/rss.xml", "category": "general"},
    {"name": "NPR Business", "url": "https://feeds.npr.org/1017/rss.xml", "category": "business"},
    {"name": "NPR Technology", "url": "https://feeds.npr.org/1019/rss.xml", "category": "technology"},
    {"name": "CNBC Top News", "url": "https://www.cnbc.com/id/100003114/device/rss/rss.html", "category": "general"},
    {"name": "CNBC Business", "url": "https://www.cnbc.com/id/10001147/device/rss/rss.html", "category": "business"},
]

REQUEST_TIMEOUT_SECONDS = 10
MAX_CONCURRENT_FEEDS = 2
REQUEST_SPACING_SECONDS = 0.35


def _read_rows_if_present(path: str) -> list[dict]:
    return read_csv(path) if os.path.exists(path) else []


def _identity(row: dict) -> str:
    url = canonical_url(row.get("canonical_url"))
    return f"url:{url}" if url else f"id:{row.get('article_id', '')}"


def merge_candidate_rows(
    fresh_rows: list[dict],
    old_queue_rows: list[dict],
    labelled_rows: list[dict],
) -> tuple[list[dict], list[str]]:
    """Union records by canonical URL while retaining human labels and notes.

    Existing labelled_news.csv values take precedence over annotation-queue
    values on a conflict. No output row is assigned a heuristic label.
    """
    merged: dict[str, dict] = {}
    conflicts: list[str] = []

    def absorb(row: dict, source: str) -> None:
        key = _identity(row)
        if key == "id:":
            return
        if key not in merged:
            merged[key] = {column: row.get(column, "") or "" for column in ANNOTATION_COLUMNS}
            return
        current = merged[key]
        for column in ANNOTATION_COLUMNS:
            incoming = row.get(column, "") or ""
            present = current.get(column, "") or ""
            if column in {"relevance_label", "annotation_notes"}:
                if incoming and present and str(incoming).strip() != str(present).strip():
                    conflicts.append(f"{key}:{column}")
                if incoming and (not present or source == "labelled"):
                    current[column] = incoming
            elif incoming and not present:
                current[column] = incoming
            elif incoming and column in {"heuristic_ai_hint", "text_quality"}:
                current[column] = incoming

    # Priority is deliberate: completed human data first, then annotated queue,
    # then newly collected candidates.
    for row in labelled_rows:
        absorb(row, "labelled")
    for row in old_queue_rows:
        absorb(row, "queue")
    for row in fresh_rows:
        absorb(row, "fresh")

    rows = list(merged.values())
    rows.sort(key=lambda row: (row.get("heuristic_ai_hint", ""), row.get("publisher", ""), row.get("headline", "")))
    return rows, conflicts


def heuristic_hint(title: str, description: str) -> str:
    """Organize the Excel queue. Never copy this into relevance_label."""
    if is_ai_job(title, description):
        return "keyword_suggests_relevant"
    return "keyword_suggests_irrelevant"


def _load_existing_news(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    return data if isinstance(data, list) else []


async def fetch_feeds(
    sources: list[dict],
    require_fresh: bool,
    lookback_days: int | None,
    per_source_limit: int | dict[str, int] | None = None,
    timeout_seconds: float = REQUEST_TIMEOUT_SECONDS,
    require_article_url: bool = False,
) -> tuple[list[dict], list[dict]]:
    import aiohttp

    records = []
    connector = aiohttp.TCPConnector(limit=MAX_CONCURRENT_FEEDS)
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_FEEDS)
    request_lock = asyncio.Lock()
    statuses: list[dict] = []

    async def bounded_fetch(source: dict):
        try:
            async with semaphore:
                async with request_lock:
                    await asyncio.sleep(REQUEST_SPACING_SECONDS)
                    payload = await fetch(
                        session,
                        source["url"],
                        timeout=aiohttp.ClientTimeout(total=timeout_seconds),
                    )
                return source, payload, ""
        except Exception as exc:
            return source, None, f"{type(exc).__name__}: {exc}"

    async with aiohttp.ClientSession(connector=connector) as session:
        results = await asyncio.gather(
            *[bounded_fetch(source) for source in sources], return_exceptions=True
        )
        for result in results:
            if isinstance(result, Exception):
                statuses.append({"source": "unknown", "status": "request_error", "articles": 0, "raw_entries": 0, "error": str(result)})
                continue
            source, xml_data, fetch_error = result
            if not xml_data:
                print(f"{source['name']}: no payload")
                statuses.append({"source": source["name"], "category": source.get("category", "ai"), "url": source["url"], "status": "request_error" if fetch_error else "no_payload", "articles": 0, "raw_entries": 0, "error": fetch_error or "No response payload (HTTP, network, or timeout failure)."})
                continue
            try:
                import feedparser
                parsed_feed = feedparser.parse(xml_data)
                raw_entries = len(parsed_feed.entries)
                parse_result = parse_news_feed(
                    source["name"],
                    source["url"],
                    xml_data,
                    require_fresh=require_fresh,
                    lookback_days=lookback_days,
                    fallback_to_feed_url=not require_article_url,
                    robust_fields=require_article_url,
                    return_diagnostics=True,
                )
                parsed, parse_diagnostics = parse_result
                if isinstance(per_source_limit, dict):
                    source_limit = per_source_limit.get(source["name"])
                else:
                    source_limit = per_source_limit
                source_limit = source.get("per_source_limit", source_limit)
                accepted = parsed[:source_limit] if source_limit is not None else parsed
                print(f"{source['name']}: {len(accepted)} articles")
                records.extend(accepted)
                statuses.append({
                    "source": source["name"],
                    "category": source.get("category", "ai"),
                    "url": source["url"],
                    "status": "partial_parse" if parsed_feed.bozo and parsed else "ok" if parsed else "empty_feed",
                    "raw_entries": raw_entries,
                    "articles": len(accepted),
                    "parsed_articles": len(parsed),
                    "rejected_by_parser": max(0, raw_entries - len(parsed)),
                    "parser_rejection_reasons": {
                        key: value for key, value in parse_diagnostics.items()
                        if key not in {"entries_seen", "accepted"} and value
                    },
                    "feedparser_bozo": bool(parsed_feed.bozo),
                    "feedparser_error": str(getattr(parsed_feed, "bozo_exception", "")) if parsed_feed.bozo else "",
                    "limited_by_source_cap": max(0, len(parsed) - len(accepted)),
                    "per_source_limit": source_limit,
                    "error": str(getattr(parsed_feed, "bozo_exception", "")) if parsed_feed.bozo else "",
                })
            except Exception as exc:
                print(f"{source['name']}: parse failed ({exc})")
                statuses.append({"source": source["name"], "category": source.get("category", "ai"), "url": source["url"], "status": "parse_error", "articles": 0, "raw_entries": 0, "error": f"{type(exc).__name__}: {exc}"})
    return records, statuses


def dedupe_records(records: list[dict]) -> list[dict]:
    seen = set()
    unique = []
    for record in records:
        url = canonical_url((record.get("source") or {}).get("url", ""))
        if not url or url in seen:
            continue
        seen.add(url)
        unique.append(record)
    return unique


def records_to_queue_rows(records: list[dict]) -> list[dict]:
    rows = []
    for record in records:
        content = record.get("content") or {}
        hint = heuristic_hint(content.get("title", ""), content.get("text", ""))
        rows.append(news_record_to_row(record, heuristic_hint=hint))
    rows.sort(key=lambda row: (row["heuristic_ai_hint"], row["publisher"], row["headline"]))
    return rows


async def collect_candidates(
    include_existing: bool = True,
    include_general_sources: bool = True,
    require_fresh: bool = False,
    existing_news_path: str = "data/news.json",
    lookback_days: int | None = 60,
) -> dict:
    if lookback_days is not None and not 30 <= lookback_days <= 90:
        raise ValueError("lookback_days must be between 30 and 90, or None.")
    ensure_ml_dirs()
    sources = list(NEWS_SOURCES)
    if include_general_sources:
        sources.extend(GENERAL_NEWS_SOURCES)
    live, source_status = await fetch_feeds(
        sources, require_fresh=require_fresh, lookback_days=lookback_days
    )
    existing = _load_existing_news(existing_news_path) if include_existing else []
    collected = existing + live
    combined = dedupe_records(collected)
    fresh_rows = records_to_queue_rows(combined)
    old_queue = _read_rows_if_present(annotation_queue_path())
    old_labelled = _read_rows_if_present(labelled_news_path())
    rows, label_conflicts = merge_candidate_rows(fresh_rows, old_queue, old_labelled)
    duplicate_count = max(0, len(collected) - len(combined))
    labelled_count = sum(1 for row in rows if normalize_label(row.get("relevance_label")) in (0, 1))
    relevant_count = sum(1 for row in rows if normalize_label(row.get("relevance_label")) == 1)
    irrelevant_count = sum(1 for row in rows if normalize_label(row.get("relevance_label")) == 0)
    missing_headline_count = sum(1 for row in rows if not row.get("headline", "").strip())
    missing_description_count = sum(1 for row in rows if not row.get("description", "").strip())
    missing_date_count = sum(1 for row in rows if not row.get("published_at", "").strip())
    missing_url_count = sum(1 for row in rows if not row.get("canonical_url", "").strip())

    with open(candidates_json_path(), "w", encoding="utf-8") as handle:
        json.dump(
            {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "require_fresh": require_fresh,
                "lookback_days": lookback_days,
                "source_count": len(sources),
                "source_status": source_status,
                "records": combined,
            },
            handle,
            indent=2,
            ensure_ascii=False,
        )
    write_csv(annotation_queue_path(), rows, ANNOTATION_COLUMNS)
    # Keep a complete candidate/label ledger. Existing human labels survive
    # collection; new rows are blank. This is the training CSV after review.
    write_csv(labelled_news_path(), rows, ANNOTATION_COLUMNS)

    n_keyword_relevant = sum(
        1 for row in rows if row["heuristic_ai_hint"] == "keyword_suggests_relevant"
    )
    result = {
        "ok": True,
        "candidates_json": candidates_json_path(),
        "annotation_queue": annotation_queue_path(),
        "labelled_template": labelled_news_path(),
        "total_unique": len(rows),
        "from_existing_news_json": len(existing),
        "from_live_feeds": len(live),
        "unique_articles": len(rows),
        "duplicate_records_removed": duplicate_count,
        "source_count": len(sources),
        "source_status": source_status,
        "missing_headline_count": missing_headline_count,
        "missing_description_count": missing_description_count,
        "missing_publication_date_count": missing_date_count,
        "missing_url_count": missing_url_count,
        "human_labelled_count": labelled_count,
        "relevant_count": relevant_count,
        "irrelevant_count": irrelevant_count,
        "unlabelled_count": len(rows) - labelled_count - sum(1 for row in rows if normalize_label(row.get("relevance_label")) == "uncertain"),
        "uncertain_count": sum(1 for row in rows if normalize_label(row.get("relevance_label")) == "uncertain"),
        "label_conflicts_preserved_from_labelled_file": len(label_conflicts),
        "lookback_days": lookback_days,
        "keyword_suggests_relevant": n_keyword_relevant,
        "keyword_suggests_irrelevant": len(rows) - n_keyword_relevant,
        "require_fresh": require_fresh,
        "note": (
            "heuristic_ai_hint is only a sorting aid from existing keyword logic. "
            "Leave relevance_label blank until a human fills 1, 0, or uncertain."
        ),
    }
    report_path = os.path.join(reports_dir(), "collection_diagnostics.json")
    with open(report_path, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, ensure_ascii=False)
    result["diagnostics_report"] = report_path
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Collect unlabelled news candidates for Excel annotation."
    )
    parser.add_argument(
        "--fresh-only",
        action="store_true",
        help="Keep the crawler's 24-hour window (default is to keep full RSS history).",
    )
    parser.add_argument(
        "--no-general-sources",
        action="store_true",
        help="Use only the existing AI news feeds (likely too few negatives).",
    )
    parser.add_argument(
        "--no-existing",
        action="store_true",
        help="Do not merge data/news.json into the candidate pool.",
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=60,
        choices=range(30, 91),
        metavar="30..90",
        help="Maximum age in days when an RSS item has a publication date (default: 60). RSS feeds may expose only a shorter history.",
    )
    args = parser.parse_args()
    result = asyncio.run(
        collect_candidates(
            include_existing=not args.no_existing,
            include_general_sources=not args.no_general_sources,
            require_fresh=args.fresh_only,
            lookback_days=None if args.fresh_only else args.lookback_days,
        )
    )
    print(json.dumps(result, indent=2))
    print(
        "\nFor safe, publisher-balanced Excel annotation, run "
        "src/ml/create_annotation_pilot.py, then merge completed labels with "
        "src/ml/merge_annotations.py. See docs/ANNOTATION_GUIDE.md."
    )
    print(f"Keyword list used only as a hint (not labels): {', '.join(AI_KEYWORDS[:8])}...")
    print(
        "Example combined text that the models will see:",
        combine_title_description("Example title", "Example summary")[:80],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
