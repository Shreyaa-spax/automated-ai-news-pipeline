import asyncio
import os
import sys
import aiohttp
import feedparser
import json
import re
import html
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from utils.logger import get_logger
from utils.storage import save_json, save_records

logger = get_logger("signals.crawler")

def load_collection_sources(path):
    with open(path, encoding="utf-8") as file:
        config = json.load(file)
    for category in ("news", "jobs"):
        rows = config[category]
        names = {item["name"] for item in rows}
        if not rows or len(names) != len(rows):
            raise ValueError(f"Collection source names must be unique for {category}.")
        for item in rows:
            address = urlsplit(item["url"])
            if address.scheme != "https" or not address.hostname or address.username or address.password:
                raise ValueError("Collection sources must use HTTPS without embedded user credentials.")
        if category == "jobs" and any(item.get("type") not in {"rss", "api_json"} for item in rows):
            raise ValueError("Unsupported job source type.")
    if {r["name"] for r in config["news"]} & {r["name"] for r in config["jobs"]}:
        raise ValueError("Source names must be unique across collection domains.")
    return config["news"], config["jobs"]


NEWS_SOURCES, JOB_SOURCES = load_collection_sources(
    os.environ.get("NEWSLENS_SOURCE_CONFIG")
    or os.path.join(os.path.dirname(_SRC_DIR), "config", "collection_sources.json")
)

# AI Keywords for filtering generic job listings
AI_KEYWORDS = [
    "ai", "artificial intelligence", "machine learning", "deep learning",
    "ml", "data scientist", "data science", "nlp", "natural language",
    "computer vision", "llm", "neural network", "openai", "pytorch", "tensorflow",
    "generative ai", "genai", "mlops", "robotics", "agentic", "ai engineer",
    "machine learning engineer",
]

def clean_company_name(name):
    if not name:
        return "Unknown"
    # Remove common extra words or clean spaces
    return name.strip()

def is_ai_job(title, description):
    text = f"{(title or '')} {(description or '')}".lower()
    for kw in AI_KEYWORDS:
        # Use word boundaries for short keywords like "ai" and "ml"
        if kw in ["ai", "ml"]:
            if re.search(r'\b' + re.escape(kw) + r'\b', text):
                return True
        else:
            if kw in text:
                return True
    return False

def parse_date(date_string):
    if not date_string:
        return None

    s = str(date_string).lower().strip()
    now = datetime.now(timezone.utc)
    
    # Handle relative dates
    if "ago" in s or "yesterday" in s:
        if "yesterday" in s:
            return now - timedelta(days=1)
        match = re.search(r"(\d+)\s*(hour|hr|h|minute|min|m|day|d)\b", s)
        if match:
            val = int(match.group(1))
            unit = match.group(2)
            if unit in ["hour", "hr", "h"]:
                return now - timedelta(hours=val)
            elif unit in ["minute", "min", "m"]:
                return now - timedelta(minutes=val)
            elif unit in ["day", "d"]:
                return now - timedelta(days=val)

    # Parse standard email parsed date (RFC 822)
    try:
        dt = parsedate_to_datetime(date_string)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass

    # Parse ISO dates
    try:
        clean_ds = str(date_string).replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean_ds)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass

    return None

def is_fresh(date_string, hours=24):
    published = parse_date(date_string)
    if not published:
        return False
    now = datetime.now(timezone.utc)
    age = now - published
    return timedelta(0) <= age <= timedelta(hours=hours)

async def fetch(session, url, timeout=30):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/rss+xml, application/xml, application/json, text/html;q=0.9, */*;q=0.8",
    }
    for attempt in range(3):
        try:
            async with session.get(url, headers=headers, timeout=timeout, allow_redirects=True) as response:
                logger.info("Source fetch status: %s", response.status)
                if response.status == 200:
                    return await response.text()
                if response.status not in {408, 429, 500, 502, 503, 504}:
                    return None
        except (aiohttp.ClientError, TimeoutError) as error:
            logger.warning("Source request failed (%s), attempt %s", type(error).__name__, attempt + 1)
        if attempt < 2:
            await asyncio.sleep(2 ** attempt)
    return None


def parse_news_feed(
    source_name,
    source_url,
    xml_data,
    require_fresh=True,
    lookback_days=None,
    fallback_to_feed_url=True,
    robust_fields=False,
    return_diagnostics=False,
):
    feed = feedparser.parse(xml_data)
    records = []
    seen_urls = set()
    diagnostics = {
        "entries_seen": len(feed.entries), "accepted": 0, "missing_content": 0,
        "missing_article_url": 0, "duplicate_url": 0, "missing_date": 0,
        "stale_or_invalid_date": 0, "outside_lookback": 0,
    }

    def text_value(value):
        if isinstance(value, dict):
            value = value.get("value", "")
        if value is None:
            return ""
        return str(value).strip()

    def robust_entry_fields(entry):
        title = text_value(entry.get("title"))
        summary = text_value(entry.get("summary") or entry.get("description") or entry.get("summary_detail"))
        if not summary:
            content_blocks = entry.get("content") or []
            if content_blocks:
                summary = text_value(content_blocks[0])
        summary = html.unescape(re.sub(r"<[^>]+>", " ", summary)).strip()
        link = text_value(entry.get("link"))
        if not link:
            links = entry.get("links") or []
            link = next((text_value(item.get("href")) for item in links
                         if isinstance(item, dict) and item.get("href")
                         and item.get("rel", "alternate") == "alternate"), "")
        if not link:
            candidate = text_value(entry.get("id") or entry.get("guid"))
            if candidate.startswith(("http://", "https://")):
                link = candidate
        if link and not link.startswith(("http://", "https://")):
            link = ""
        return title, summary, link

    def normalized_identity(url):
        return re.sub(r"[?#].*$", "", (url or "").strip()).rstrip("/").lower()

    for entry in feed.entries:
        published = entry.get("published") or entry.get("updated")
        parsed_published = parse_date(published) if published else None
        if require_fresh:
            if not published:
                diagnostics["missing_date"] += 1
                continue
            if not is_fresh(published):
                diagnostics["stale_or_invalid_date"] += 1
                continue
        if lookback_days is not None and parsed_published is not None:
            age = datetime.now(timezone.utc) - parsed_published
            if age < timedelta(0) or age > timedelta(days=lookback_days):
                diagnostics["outside_lookback"] += 1
                continue

        if robust_fields:
            title, summary, article_url = robust_entry_fields(entry)
            url = article_url or (source_url if fallback_to_feed_url else "")
        else:
            title = entry.get("title", "").strip()
            url = (entry.get("link") or (source_url if fallback_to_feed_url else "") or "").strip()
            summary = entry.get("summary", "").strip()
            summary = re.sub(r'<[^>]+>', '', summary)

        if not title and not summary:
            diagnostics["missing_content"] += 1
            continue
        if not url or url in seen_urls:
            if not url:
                diagnostics["missing_article_url"] += 1
            else:
                diagnostics["duplicate_url"] += 1
            continue
        identity = normalized_identity(url) if robust_fields else url
        if identity in seen_urls:
            diagnostics["duplicate_url"] += 1
            continue
        seen_urls.add(identity)

        normalized_pub_date = parsed_published.isoformat() if parsed_published else ""

        records.append({
            "schemaVersion": "1.0",
            "recordType": "NEWS",
            "source": {
                "name": source_name,
                "url": url
            },
            "content": {
                "title": title,
                "text": summary,
                "published_date": normalized_pub_date
            },
            "collectedAt": datetime.now(timezone.utc).isoformat()
        })
        diagnostics["accepted"] += 1

    return (records, diagnostics) if return_diagnostics else records

async def crawl_news(return_report=False):
    logger.info("===== NEWS CRAWLER =====")
    connector = aiohttp.TCPConnector(limit=5)
    all_news = []
    seen_urls = set()
    source_report = {}

    async with aiohttp.ClientSession(connector=connector) as session:
        tasks = [fetch(session, source["url"]) for source in NEWS_SOURCES]
        results = await asyncio.gather(*tasks)

        for source, xml_data in zip(NEWS_SOURCES, results):
            report = {"status": "FETCH_FAILED", "fresh": 0, "duplicates_removed": 0}
            if not xml_data:
                source_report[source["name"]] = report
                continue

            try:
                records, diagnostics = parse_news_feed(
                    source["name"],
                    source["url"],
                    xml_data,
                    return_diagnostics=True,
                )
                report["status"] = "OK"
                report["fresh"] = len(records)
                report["duplicates_removed"] += diagnostics.get("duplicate_url", 0)
                for r in records:
                    url = r["source"]["url"]
                    identity = url.strip().lower().rstrip("/")
                    if identity in seen_urls:
                        report["duplicates_removed"] += 1
                        continue
                    seen_urls.add(identity)
                    all_news.append(r)
                source_report[source["name"]] = report
                logger.info(
                    "%s: fresh=%d duplicates=%d",
                    source["name"],
                    report["fresh"],
                    report["duplicates_removed"],
                )
            except Exception as e:
                report["status"] = f"PARSE_FAILED: {e}"
                source_report[source["name"]] = report
                logger.exception("Failed parsing news feed %s: %s", source["name"], e)

    return (all_news, source_report) if return_report else all_news


def job_fingerprint(company, title, url):
    if url:
        return "url:" + url.strip().lower().rstrip("/")
    return "job:" + re.sub(r"\W+", " ", f"{company} {title}").strip().lower()


def extract_jobs_for_source(source, data):
    if source["type"] == "api_json":
        parsed = json.loads(data)
        return parsed.get("data", []) if source["name"] == "Arbeitnow" else parsed.get("jobs", [])
    return feedparser.parse(data).entries


def normalize_job(source, job):
    title = company = url = description = date_str = ""
    is_remote = True
    if source["name"] == "Arbeitnow":
        title = job.get("title") or ""
        company = job.get("company_name") or ""
        url = job.get("url") or ""
        description = job.get("description") or ""
        created = job.get("created_at")
        date_str = datetime.fromtimestamp(created, timezone.utc).isoformat() if created else ""
        is_remote = bool(job.get("remote", False))
    elif source["name"] == "Remotive":
        title = job.get("title") or ""
        company = job.get("company_name") or ""
        url = job.get("url") or ""
        description = job.get("description") or ""
        date_str = job.get("publication_date") or ""
        location = str(job.get("candidate_required_location") or "")
        is_remote = "remote" in location.lower() or location.lower() in {"anywhere", "worldwide"}
    else:
        title = job.get("title") or ""
        url = job.get("link") or ""
        description = (job.get("summary") or "") or (job.get("description") or "")
        date_str = job.get("published") or job.get("updated") or ""
        if " at " in title:
            title, company = title.split(" at ", 1)
        elif ", " in title:
            title, company = title.split(", ", 1)
        else:
            company = source["name"]
    return title.strip(), clean_company_name(company), url.strip(), description, date_str, is_remote


async def crawl_jobs(return_report=False):
    logger.info("===== JOB CRAWLER =====")
    connector = aiohttp.TCPConnector(limit=5)
    all_jobs = []
    seen = set()
    source_report = {}

    async with aiohttp.ClientSession(connector=connector) as session:
        for source in JOB_SOURCES:
            report = {"status": "FETCH_FAILED", "fresh": 0, "ai": 0, "unique": 0, "duplicates_removed": 0}
            data = await fetch(session, source["url"])
            if not data:
                source_report[source["name"]] = report
                continue

            try:
                jobs_list = extract_jobs_for_source(source, data)
                report["status"] = "OK"

                for job in jobs_list:
                    title, company, url, description, date_str, is_remote = normalize_job(source, job)

                    if not date_str or not is_fresh(date_str):
                        continue
                    report["fresh"] += 1

                    if not is_ai_job(title, description):
                        continue
                    report["ai"] += 1

                    fingerprint = job_fingerprint(company, title, url)
                    if fingerprint in seen:
                        report["duplicates_removed"] += 1
                        continue

                    parsed_date = parse_date(date_str)
                    if not parsed_date or not url:
                        continue

                    seen.add(fingerprint)
                    all_jobs.append({
                        "schemaVersion": "1.0",
                        "recordType": "JOB",
                        "source": {
                            "name": source["name"],
                            "url": url
                        },
                        "content": {
                            "company": company,
                            "date": parsed_date.isoformat(),
                            "is_remote": bool(is_remote),
                            "role_family": "Engineering"
                        },
                        "collectedAt": datetime.now(timezone.utc).isoformat()
                    })
                    report["unique"] += 1

                source_report[source["name"]] = report
                logger.info(
                    "%s: fresh=%d ai=%d unique=%d duplicates=%d",
                    source["name"],
                    report["fresh"],
                    report["ai"],
                    report["unique"],
                    report["duplicates_removed"],
                )
            except Exception as error:
                report["status"] = f"PARSE_FAILED: {error}"
                source_report[source["name"]] = report
                logger.warning("%s: %s", source["name"], report["status"])

    return (all_jobs, source_report) if return_report else all_jobs

def apply_optional_news_ml(news):
    """NewsLens ML hook. Default NEWSLENS_ML_MODE=disabled leaves records unchanged."""
    try:
        from ml.integrate import apply_news_ml
        filtered, report = apply_news_ml(news)
    except Exception as error:
        logger.warning("NewsLens ML hook skipped: %s", error)
        return news
    logger.info(
        "NewsLens ML mode=%s model=%s in=%s out=%s loaded=%s",
        report.get("mode"),
        report.get("model_name"),
        report.get("input_count"),
        report.get("output_count"),
        report.get("model_loaded"),
    )
    if report.get("error"):
        logger.warning("NewsLens ML warning: %s", report["error"])
    if report.get("note"):
        logger.info("%s", report["note"])
    return filtered


def build_signal_source_report(news, news_report, jobs, jobs_report):
    return {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "freshnessWindowHours": 24,
        "news": {
            "total_unique": len(news),
            "source_count": len(NEWS_SOURCES),
            "sources": news_report,
            "sources_with_fresh_records": sum(
                1 for v in news_report.values() if v.get("fresh", 0) > 0
            ),
        },
        "jobs": {
            "total_unique": len(jobs),
            "source_count": len(JOB_SOURCES),
            "sources": jobs_report,
            "sources_with_fresh_ai_records": sum(
                1 for v in jobs_report.values() if v.get("unique", 0) > 0
            ),
        },
        "validation": {
            "strict_24_hour_filter": True,
            "job_duplicates_removed": True,
            "news_duplicates_removed": True,
            "no_records_are_synthesized": True,
        },
    }


def save_signal_outputs(news, jobs, report):
    save_records(news, "data/news.json")
    save_records(jobs, "data/jobs.json")
    save_json(report, "data/signal_source_report.json")


async def run_signal_pipeline(*, save_outputs=True, return_report=False):
    news, news_report = await crawl_news(return_report=True)
    news = apply_optional_news_ml(news)
    jobs, jobs_report = await crawl_jobs(return_report=True)
    report = build_signal_source_report(news, news_report, jobs, jobs_report)
    if save_outputs:
        save_signal_outputs(news, jobs, report)

    logger.info("===== SOURCE COVERAGE REPORT =====")
    logger.info(
        "News: %d unique | %d/%d sources produced fresh records",
        len(news),
        report["news"]["sources_with_fresh_records"],
        len(NEWS_SOURCES),
    )
    logger.info(
        "Jobs: %d unique | %d/%d sources produced fresh AI records",
        len(jobs),
        report["jobs"]["sources_with_fresh_ai_records"],
        len(JOB_SOURCES),
    )
    logger.info("Report saved to data/signal_source_report.json")
    return (news, jobs, report) if return_report else (news, jobs)

if __name__ == "__main__":
    asyncio.run(run_signal_pipeline())
