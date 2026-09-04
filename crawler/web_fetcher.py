import re
from bs4 import BeautifulSoup
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

from utils.logging_utils import setup_logger
from utils.url_utils import normalize_url, extract_domain, is_valid_url, classify_url_type
from ingestion.fast_fetcher import FastArticleFetcher

class WebFetcher:
    """Fetches candidate article links directly from HTML news listing pages."""

    def __init__(self, fetcher: Optional[FastArticleFetcher] = None):
        self.logger = setup_logger("crawler.web_fetcher")
        self.fetcher = fetcher or FastArticleFetcher(timeout=12, max_retries=2)

    def fetch(self, source: Dict[str, Any], cutoff_utc: datetime) -> List[Dict[str, Any]]:
        """Scrapes web listing page for article links."""
        base_url = str(source.get('base_url') or '').strip()
        if not base_url:
            return []

        res = self.fetcher.fetch_url(base_url)
        content = res.get("html_content") or ""
        if not content or res.get("status_code") != 200:
            return []

        soup = BeautifulSoup(content, "html.parser")
        candidates = []
        seen_links = set()

        for a_tag in soup.find_all("a", href=True):
            href = str(a_tag["href"]).strip()
            title = str(a_tag.get_text() or "").strip()

            if len(title) < 15 or len(href) < 5 or href.startswith("#") or href.startswith("javascript:"):
                continue

            # Strip anchor fragment before building URL
            href_clean = href.split('#')[0].strip()
            if not href_clean:
                continue

            full_url = urljoin(base_url, href_clean)
            norm_url = normalize_url(full_url)

            if norm_url in seen_links or not is_valid_url(norm_url):
                continue
            if extract_domain(norm_url) != extract_domain(base_url):
                continue

            # Classify URL type to reject homepages, landing pages, and profile pages
            url_type, is_article = classify_url_type(norm_url)
            if not is_article:
                continue

            seen_links.add(norm_url)

            candidate = {
                "title": title,
                "articleUrl": norm_url,
                "dek": "",
                "publishedAt": None,
                "pub_datetime": None,
                "date_source": "unverified",
                "publication_date_verified": False,
                "url_type": url_type,
                "is_article": is_article,
                "source_name": source.get('source_name'),
                "publisher_domain": extract_domain(norm_url) or base_url,
                "credibility_score": float(source.get('credibility_score', 80)),
                "category": source.get('category'),
                "crawl_method": "web"
            }
            candidates.append(candidate)

        return candidates[:30] # Limit web listing crawl per page

