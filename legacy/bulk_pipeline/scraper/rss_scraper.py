import time
import requests
import feedparser
import pandas as pd
from datetime import datetime
from typing import List, Dict, Any
from bs4 import BeautifulSoup
from scraper.base_scraper import BaseScraper
from processing.article_validator import ArticleValidator
from utils.text_utils import clean_title, clean_html, parse_date, normalize_whitespace
from utils.url_utils import normalize_url, generate_article_id

class RSSScraper(BaseScraper):
    def run(self, max_pages: int = None, max_articles: int = None) -> List[Dict[str, Any]]:
        scraped_articles = []
        entries = []
        discovered_count = 0
        duplicate_count = 0
        failed_count = 0

        rss_url = self.source_config.get('rss_url')
        if pd.isna(rss_url) or not str(rss_url).strip():
            rss_url = self.source_config.get('listing_url')

        rss_url = str(rss_url).strip()
        self.logger.info(f"Starting RSS scraper for {self.source_name} feed: {rss_url}")
        
        headers = {'User-Agent': self.settings.get('scraping', {}).get('user_agent', 'Mozilla/5.0')}
        timeout = self.settings.get('scraping', {}).get('request_timeout', 20)

        try:
            resp = requests.get(rss_url, headers=headers, timeout=timeout)
            if resp.status_code == 200:
                feed = feedparser.parse(resp.content)
                entries = feed.entries if hasattr(feed, 'entries') and feed.entries else []
            else:
                self.logger.warning(f"Got status code {resp.status_code} for RSS feed {rss_url}")
        except Exception as e:
            self.logger.error(f"Failed to fetch RSS feed {rss_url}: {e}")
            self.log_failed_url(rss_url, str(e))
            self.update_coverage_report(0, 0, 0, 1, 0)
            return []

        discovered_count = len(entries)
        self.logger.info(f"Found {discovered_count} entries in RSS feed {self.source_name}")

        for entry in entries:
            if max_articles and len(scraped_articles) >= max_articles:
                break

            url = entry.get('link') or entry.get('id')
            if not url or not isinstance(url, str):
                continue

            url = normalize_url(url)
            if self.is_scraped(url):
                duplicate_count += 1
                self.logger.debug(f"Skipping existing URL: {url}")
                continue

            try:
                title = clean_title(entry.get('title', ''))
                if not title:
                    continue

                pub_date_str = entry.get('published') or entry.get('updated') or ""
                pub_date = parse_date(pub_date_str)
                author = entry.get('author', self.source_name)

                # Summary / content
                summary_raw = entry.get('summary') or entry.get('description') or ""
                content_list = entry.get('content', [])
                full_raw = content_list[0].value if content_list and hasattr(content_list[0], 'value') else summary_raw

                description = clean_html(summary_raw)[:500]
                raw_content = clean_html(full_raw)
                if not raw_content or len(raw_content) < 30:
                    raw_content = description

                # Strict Article Quality Validation
                is_valid, reason = ArticleValidator.is_valid_article(title, url, raw_content, description)
                if not is_valid:
                    failed_count += 1
                    self.logger.warning(f"Rejected invalid RSS article {url}: {reason} (title: '{title}')")
                    continue

                category = str(self.source_config.get('category', 'AI')).strip()
                article_record = {
                    'article_id': generate_article_id(url),
                    'source_name': self.source_name,
                    'source_url': self.source_url,
                    'article_url': url,
                    'title': title,
                    'published_date': pub_date,
                    'author': author,
                    'raw_content': raw_content,
                    'description': description,
                    'scraped_at': datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                    'category': category,
                    'image_url': ''
                }

                scraped_articles.append(article_record)
                self.save_articles([article_record])
                self.logger.info(f"Saved RSS article: {title[:60]}")
                time.sleep(self.settings.get('scraping', {}).get('rate_limit_delay', 0.1))

            except Exception as e:
                failed_count += 1
                self.logger.error(f"Error parsing RSS entry {url}: {e}")
                self.log_failed_url(url, str(e))

        self.save_progress(1, len(scraped_articles))
        self.update_coverage_report(
            discovered=discovered_count,
            scraped=len(scraped_articles) + duplicate_count,
            successful=len(scraped_articles),
            failed=failed_count,
            duplicates=duplicate_count
        )
        self.logger.info(f"Finished RSS scrape for {self.source_name}. Total scraped: {len(scraped_articles)}")
        return scraped_articles
