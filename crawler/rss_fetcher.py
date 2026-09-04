import re
import time
import feedparser
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Tuple, Optional

from utils.logging_utils import setup_logger
from utils.url_utils import normalize_url, extract_domain, classify_url_type
from utils.text_utils import parse_date
from ingestion.fast_fetcher import FastArticleFetcher

class RSSFetcher:
    """Fetches candidate articles from RSS and Atom XML feeds."""

    def __init__(self, fetcher: Optional[FastArticleFetcher] = None):
        self.logger = setup_logger("crawler.rss_fetcher")
        self.fetcher = fetcher or FastArticleFetcher(timeout=12, max_retries=2)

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

    def fetch(self, source: Dict[str, Any], cutoff_utc: datetime) -> List[Dict[str, Any]]:
        """Fetches RSS feed for a source and returns candidates published after cutoff_utc."""
        rss_url = str(source.get('rss_url') or '').strip()
        if not rss_url:
            return []

        res = self.fetcher.fetch_url(rss_url)
        content = res.get("html_content") or ""
        status = res.get("status_code", 0)

        if not content or status != 200:
            self.logger.warning(f"Failed RSS fetch for {source.get('source_name')} ({rss_url}): HTTP {status}")
            # Try Google News RSS syndication fallback
            domain = extract_domain(source.get('base_url') or rss_url)
            if domain:
                fallback_rss = f"https://news.google.com/rss/search?q=site:{domain}+technology&hl=en-US&gl=US&ceid=US:en"
                self.logger.info(f"Attempting RSS fallback feed for {source.get('source_name')}: {fallback_rss}")
                fb_res = self.fetcher.fetch_url(fallback_rss)
                if fb_res.get("status_code") == 200 and fb_res.get("html_content"):
                    content = fb_res.get("html_content")
                else:
                    return []
            else:
                return []

        parsed = feedparser.parse(content)
        candidates = []

        for entry in parsed.entries:
            link = str(entry.get('link') or '').strip()
            title = str(entry.get('title') or '').strip()
            if not link or not title:
                continue

            norm_link = normalize_url(link)
            url_type, is_article = classify_url_type(norm_link)
            if not is_article:
                continue

            dt_utc, iso_date_str = self._parse_entry_date(entry)

            # Lookback Check: Discard articles published before cutoff_utc if date is known
            if dt_utc and dt_utc < cutoff_utc:
                continue

            summary = str(entry.get('summary') or entry.get('description') or '').strip()
            summary_clean = re.sub(r'<[^>]+>', ' ', summary).strip()

            date_verified = bool(dt_utc and iso_date_str)

            candidate = {
                "title": title,
                "articleUrl": norm_link,
                "dek": summary_clean[:300] if summary_clean else "",
                "publishedAt": iso_date_str if date_verified else None,
                "pub_datetime": dt_utc if date_verified else None,
                "date_source": "rss" if date_verified else "unverified",
                "publication_date_verified": date_verified,
                "url_type": url_type,
                "is_article": is_article,
                "source_name": source.get('source_name'),
                "publisher_domain": extract_domain(link) or source.get('base_url'),
                "credibility_score": float(source.get('credibility_score', 80)),
                "category": source.get('category'),
                "crawl_method": "rss"
            }
            candidates.append(candidate)

        return candidates

