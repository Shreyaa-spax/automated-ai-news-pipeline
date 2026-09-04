from datetime import datetime, timezone
from typing import List, Dict, Any, Optional, Tuple

from utils.logging_utils import setup_logger
from ingestion.fast_fetcher import FastArticleFetcher
from crawler.rss_fetcher import RSSFetcher
from crawler.api_fetcher import APIFetcher
from crawler.sitemap_fetcher import SitemapFetcher
from crawler.web_fetcher import WebFetcher

class SourceRunner:
    """Discovers candidate articles for a single news source using fallback fetch strategies."""

    def __init__(self, fetcher: Optional[FastArticleFetcher] = None):
        self.logger = setup_logger("crawler.source_runner")
        self.fetcher = fetcher or FastArticleFetcher(timeout=12, max_retries=2)
        
        self.rss_fetcher = RSSFetcher(self.fetcher)
        self.api_fetcher = APIFetcher(self.fetcher)
        self.sitemap_fetcher = SitemapFetcher(self.fetcher)
        self.web_fetcher = WebFetcher(self.fetcher)

    def run_source(self, source: Dict[str, Any], cutoff_utc: datetime) -> Tuple[List[Dict[str, Any]], str, bool]:
        """
        Executes candidate discovery for a single source.
        Returns: (candidates, crawl_method_used, is_success)
        """
        source_name = str(source.get('source_name') or 'Unknown Source')
        configured_method = str(source.get('crawl_method') or 'rss').lower()

        # Order of preference based on available config fields and method
        strategies = []
        if configured_method == 'rss' or source.get('rss_url'):
            strategies.append(('rss', self.rss_fetcher.fetch))
        if configured_method == 'api' or source.get('api_url'):
            strategies.append(('api', self.api_fetcher.fetch))
        if configured_method == 'sitemap' or source.get('sitemap_url'):
            strategies.append(('sitemap', self.sitemap_fetcher.fetch))
        if configured_method == 'web' or source.get('base_url'):
            strategies.append(('web', self.web_fetcher.fetch))

        for method_name, fetch_fn in strategies:
            try:
                candidates = fetch_fn(source, cutoff_utc)
                if candidates:
                    self.logger.info(f"Source '{source_name}' succeeded via {method_name.upper()} ({len(candidates)} candidates)")
                    return candidates, method_name, True
            except Exception as e:
                self.logger.warning(f"Strategy {method_name.upper()} failed for '{source_name}': {e}")

        # If all attempted strategies returned 0 candidates or failed
        self.logger.warning(f"Source '{source_name}' produced 0 candidates (All methods failed or empty)")
        return [], configured_method, False
