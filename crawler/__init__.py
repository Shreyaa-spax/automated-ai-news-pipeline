"""
Crawler Package for AI News Pipeline
Provides multi-strategy candidate discovery across RSS, API, Sitemap, and Web listing sources.
"""

from crawler.crawler_manager import CrawlerManager
from crawler.source_runner import SourceRunner
from crawler.rss_fetcher import RSSFetcher
from crawler.api_fetcher import APIFetcher
from crawler.sitemap_fetcher import SitemapFetcher
from crawler.web_fetcher import WebFetcher

__all__ = [
    "CrawlerManager",
    "SourceRunner",
    "RSSFetcher",
    "APIFetcher",
    "SitemapFetcher",
    "WebFetcher"
]
