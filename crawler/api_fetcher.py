import json
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

from utils.logging_utils import setup_logger
from utils.url_utils import normalize_url, extract_domain, classify_url_type
from utils.text_utils import parse_date
from ingestion.fast_fetcher import FastArticleFetcher

class APIFetcher:
    """Fetches candidate articles from official JSON API endpoints."""

    def __init__(self, fetcher: Optional[FastArticleFetcher] = None):
        self.logger = setup_logger("crawler.api_fetcher")
        self.fetcher = fetcher or FastArticleFetcher(timeout=12, max_retries=2)

    def fetch(self, source: Dict[str, Any], cutoff_utc: datetime) -> List[Dict[str, Any]]:
        """Fetches API feed for a source and returns candidate articles published after cutoff_utc."""
        api_url = str(source.get('api_url') or '').strip()
        if not api_url:
            return []

        res = self.fetcher.fetch_url(api_url)
        content = res.get("html_content") or ""
        if not content or res.get("status_code") != 200:
            self.logger.warning(f"Failed API fetch for {source.get('source_name')} ({api_url})")
            return []

        try:
            data = json.loads(content)
        except Exception as e:
            self.logger.error(f"Error parsing API JSON for {source.get('source_name')}: {e}")
            return []

        # Find items list inside JSON payload
        items = []
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            for key in ['articles', 'data', 'items', 'posts', 'results', 'news']:
                if key in data and isinstance(data[key], list):
                    items = data[key]
                    break

        candidates = []

        for item in items:
            if not isinstance(item, dict):
                continue

            title = str(item.get('title') or item.get('headline') or '').strip()
            link = str(item.get('url') or item.get('link') or item.get('article_url') or '').strip()
            if not title or not link:
                continue

            norm_link = normalize_url(link)
            url_type, is_article = classify_url_type(norm_link)
            if not is_article:
                continue

            raw_date = str(item.get('publishedAt') or item.get('pub_date') or item.get('created_at') or '').strip()
            parsed_iso = parse_date(raw_date) if raw_date else ""

            dt_utc = None
            if parsed_iso:
                try:
                    dt_utc = datetime.strptime(parsed_iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                except Exception:
                    pass

            if dt_utc and dt_utc < cutoff_utc:
                continue

            date_verified = bool(dt_utc and parsed_iso)

            candidate = {
                "title": title,
                "articleUrl": norm_link,
                "dek": str(item.get('description') or item.get('dek') or item.get('summary') or '')[:300],
                "publishedAt": parsed_iso if date_verified else None,
                "pub_datetime": dt_utc if date_verified else None,
                "date_source": "api" if date_verified else "unverified",
                "publication_date_verified": date_verified,
                "url_type": url_type,
                "is_article": is_article,
                "source_name": source.get('source_name'),
                "publisher_domain": extract_domain(link) or source.get('base_url'),
                "credibility_score": float(source.get('credibility_score', 80)),
                "category": source.get('category'),
                "crawl_method": "api"
            }
            candidates.append(candidate)

        return candidates

