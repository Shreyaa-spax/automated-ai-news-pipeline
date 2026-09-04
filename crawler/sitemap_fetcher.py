import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

from utils.logging_utils import setup_logger
from utils.url_utils import normalize_url, extract_domain, classify_url_type
from utils.text_utils import parse_date
from ingestion.fast_fetcher import FastArticleFetcher

class SitemapFetcher:
    """Fetches candidate articles from XML / News sitemaps."""

    def __init__(self, fetcher: Optional[FastArticleFetcher] = None):
        self.logger = setup_logger("crawler.sitemap_fetcher")
        self.fetcher = fetcher or FastArticleFetcher(timeout=12, max_retries=2)

    def fetch(self, source: Dict[str, Any], cutoff_utc: datetime) -> List[Dict[str, Any]]:
        """Fetches sitemap XML for a source and returns candidate article URLs published after cutoff_utc."""
        sitemap_url = str(source.get('sitemap_url') or '').strip()
        if not sitemap_url:
            base = str(source.get('base_url') or '').rstrip('/')
            sitemap_url = f"{base}/sitemap.xml" if base else ""

        if not sitemap_url:
            return []

        res = self.fetcher.fetch_url(sitemap_url)
        content = res.get("html_content") or ""
        if not content or res.get("status_code") != 200:
            return []

        candidates = []

        try:
            # Clean XML content and parse
            root = ET.fromstring(content.encode('utf-8'))
            namespaces = {
                'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9',
                'news': 'http://www.google.com/schemas/sitemap-news/0.9'
            }

            for url_elem in root.findall('.//sm:url', namespaces) or root.findall('.//url'):
                loc = url_elem.find('sm:loc', namespaces) or url_elem.find('loc')
                if loc is None or not loc.text:
                    continue

                link = str(loc.text).strip()
                norm_link = normalize_url(link)
                url_type, is_article = classify_url_type(norm_link)
                if not is_article:
                    continue

                lastmod_elem = url_elem.find('sm:lastmod', namespaces) or url_elem.find('lastmod')
                date_str = lastmod_elem.text.strip() if (lastmod_elem is not None and lastmod_elem.text) else ""

                # Look for news title and date if present
                title_elem = url_elem.find('.//news:title', namespaces)
                title = title_elem.text.strip() if (title_elem is not None and title_elem.text) else ""

                parsed_iso = parse_date(date_str) if date_str else ""
                dt_utc = None
                if parsed_iso:
                    try:
                        dt_utc = datetime.strptime(parsed_iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                    except Exception:
                        pass

                if dt_utc and dt_utc < cutoff_utc:
                    continue

                if not title:
                    # Fallback title from slug
                    slug = link.rstrip('/').split('/')[-1].replace('-', ' ').title()
                    title = slug if len(slug) > 5 else source.get('source_name', 'Article')

                date_verified = bool(dt_utc and parsed_iso)

                candidate = {
                    "title": title,
                    "articleUrl": norm_link,
                    "dek": "",
                    "publishedAt": parsed_iso if date_verified else None,
                    "pub_datetime": dt_utc if date_verified else None,
                    "date_source": "sitemap" if date_verified else "unverified",
                    "publication_date_verified": date_verified,
                    "url_type": url_type,
                    "is_article": is_article,
                    "source_name": source.get('source_name'),
                    "publisher_domain": extract_domain(link) or source.get('base_url'),
                    "credibility_score": float(source.get('credibility_score', 80)),
                    "category": source.get('category'),
                    "crawl_method": "sitemap"
                }
                candidates.append(candidate)

        except Exception as e:
            self.logger.debug(f"XML parse error for sitemap {sitemap_url}: {e}")

        return candidates

