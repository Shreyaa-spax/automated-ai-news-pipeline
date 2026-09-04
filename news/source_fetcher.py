import re
import time
import feedparser
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Tuple, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse

from utils.logging_utils import setup_logger
from utils.url_utils import normalize_url, extract_domain
from utils.text_utils import parse_date
from ingestion.fast_fetcher import FastArticleFetcher

class SourceFetcher:
    def __init__(self, lookback_hours: int = 48, max_workers: int = 10):
        self.lookback_hours = lookback_hours
        self.max_workers = max_workers
        self.logger = setup_logger("news.source_fetcher")
        self.fetcher = FastArticleFetcher(timeout=12, max_retries=2)
        
        # Calculate current lookback threshold
        self.now_utc = datetime.now(timezone.utc)
        self.cutoff_utc = self.now_utc - timedelta(hours=lookback_hours)

    def _parse_entry_date(self, entry: Dict[str, Any]) -> Tuple[Optional[datetime], str]:
        """Extracts and parses publication date from feed entry into UTC datetime."""
        date_str = ""
        for field in ['published', 'updated', 'created', 'pubDate']:
            if field in entry and entry[field]:
                date_str = str(entry[field]).strip()
                break

        if not date_str and 'published_parsed' in entry and entry['published_parsed']:
            try:
                dt = datetime.fromtimestamp(time.mktime(entry['published_parsed']), tz=timezone.utc)
                return dt, dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            except Exception:
                pass

        if date_str:
            parsed_str = parse_date(date_str)
            if parsed_str:
                try:
                    dt = datetime.strptime(parsed_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                    return dt, parsed_str
                except Exception:
                    pass

        return None, ""

    def _fetch_rss_source(self, source: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Fetches and parses candidates from RSS feeds."""
        rss_url = source.get('rss_url')
        if not rss_url:
            return []

        # Fetch feed content using FastArticleFetcher (Chrome impersonation bypasses Cloudflare)
        res = self.fetcher.fetch_url(rss_url)
        content = res.get("html_content") or res.get("content", "")
        if not content:
            return []

        parsed = feedparser.parse(content)
        candidates = []

        for entry in parsed.entries:
            link = str(entry.get('link') or '').strip()
            title = str(entry.get('title') or '').strip()
            if not link or not title:
                continue

            dt_utc, iso_date_str = self._parse_entry_date(entry)

            # Strict Lookback Check: Discard articles published before cutoff_utc
            if dt_utc and dt_utc < self.cutoff_utc:
                continue

            # Summary / dek fallback from feed entry
            summary = str(entry.get('summary') or entry.get('description') or '').strip()
            summary_clean = re.sub(r'<[^>]+>', ' ', summary).strip()

            candidate = {
                "title": title,
                "articleUrl": link,
                "dek": summary_clean[:300] if summary_clean else "",
                "publishedAt": iso_date_str or self.now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "pub_datetime": dt_utc or self.now_utc,
                "source_name": source.get('source_name'),
                "publisher_domain": extract_domain(link) or source.get('base_url'),
                "credibility_score": float(source.get('credibility_score', 80)),
                "category": source.get('category'),
                "crawl_method": "rss"
            }
            candidates.append(candidate)

        return candidates

    def fetch_candidates_from_source(self, source: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Discovers recent candidates for a single source."""
        method = str(source.get('crawl_method', 'rss')).lower()
        if method == 'rss' or source.get('rss_url'):
            return self._fetch_rss_source(source)
        return []

    def fetch_all_sources(self, sources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Fetches candidates across all active sources concurrently."""
        self.logger.info(f"=== DISCOVERING CANDIDATES ACROSS {len(sources)} SOURCES (LOOKBACK: {self.lookback_hours}h) ===")
        all_candidates = []

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_src = {executor.submit(self.fetch_candidates_from_source, src): src for src in sources}
            for future in as_completed(future_to_src):
                src = future_to_src[future]
                try:
                    res = future.result()
                    all_candidates.extend(res)
                except Exception as e:
                    self.logger.error(f"Error fetching source {src.get('source_name')}: {e}")

        self.logger.info(f"Discovered {len(all_candidates)} candidates within the last {self.lookback_hours} hours.")
        return all_candidates
