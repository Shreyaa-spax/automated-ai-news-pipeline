import time
import requests
from datetime import datetime
from typing import List, Dict, Any
from bs4 import BeautifulSoup
from urllib.parse import urljoin
from scraper.base_scraper import BaseScraper
from utils.text_utils import clean_title, clean_html, parse_date
from utils.url_utils import normalize_url, generate_article_id

class GenericScraper(BaseScraper):
    def run(self, max_pages: int = None, max_articles: int = None) -> List[Dict[str, Any]]:
        self.logger.info(f"Starting Generic HTML scraper for {self.source_name}")
        scraped_articles = []
        page_num = 1
        
        headers = {'User-Agent': self.settings.get('scraping', {}).get('user_agent', 'Mozilla/5.0')}
        timeout = self.settings.get('scraping', {}).get('request_timeout', 20)
        
        listing_base = self.source_config['listing_url']
        pagination_pattern = self.source_config.get('pagination_pattern', '')
        
        while True:
            if max_pages and page_num > max_pages:
                break
            if max_articles and len(scraped_articles) >= max_articles:
                break
                
            if page_num == 1:
                listing_url = listing_base
            else:
                if not pagination_pattern:
                    break
                listing_url = pagination_pattern.format(page=page_num)

            self.logger.info(f"Fetching page {page_num}: {listing_url}")
            try:
                resp = requests.get(listing_url, headers=headers, timeout=timeout)
                if resp.status_code != 200:
                    self.logger.warning(f"Got status code {resp.status_code} for {listing_url}")
                    break
                soup = BeautifulSoup(resp.content, 'html.parser')
            except Exception as e:
                self.logger.error(f"Error fetching {listing_url}: {e}")
                self.log_failed_url(listing_url, str(e))
                break

            article_selector = self.source_config.get('article_selector') or 'article'
            url_selector = self.source_config.get('url_selector') or 'a'

            items = soup.select(article_selector)
            if not items:
                # Fallback: search all links
                items = soup.find_all('a', href=True)

            found_urls = []
            for item in items:
                if item.name == 'a' and item.get('href'):
                    href = item['href']
                else:
                    a_tag = item.select_one(url_selector) if url_selector else item.find('a', href=True)
                    href = a_tag['href'] if a_tag and a_tag.get('href') else None

                if href:
                    full_url = normalize_url(urljoin(listing_url, href))
                    if full_url and full_url not in found_urls:
                        found_urls.append(full_url)

            self.logger.info(f"Found {len(found_urls)} URLs on page {page_num}")
            if not found_urls:
                break

            for url in found_urls:
                if max_articles and len(scraped_articles) >= max_articles:
                    break
                if self.is_scraped(url):
                    continue

                try:
                    art_resp = requests.get(url, headers=headers, timeout=timeout)
                    if art_resp.status_code != 200:
                        continue
                    art_soup = BeautifulSoup(art_resp.content, 'html.parser')

                    t_sel = self.source_config.get('title_selector') or 'h1'
                    t_elem = art_soup.select_one(t_sel)
                    title = clean_title(t_elem.text) if t_elem else clean_title(art_soup.title.text if art_soup.title else '')

                    if not title:
                        continue

                    c_sel = self.source_config.get('content_selector') or 'article'
                    c_elem = art_soup.select_one(c_sel) or art_soup.find('main') or art_soup.body
                    raw_content = clean_html(str(c_elem))

                    d_sel = self.source_config.get('date_selector') or 'time'
                    d_elem = art_soup.select_one(d_sel)
                    pub_date = parse_date(d_elem.text.strip() if d_elem else '')

                    article_record = {
                        'article_id': generate_article_id(url),
                        'source_name': self.source_name,
                        'source_url': self.source_url,
                        'article_url': url,
                        'title': title,
                        'published_date': pub_date,
                        'author': self.source_name,
                        'raw_content': raw_content,
                        'description': raw_content[:300],
                        'scraped_at': datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                        'category': '',
                        'image_url': ''
                    }

                    scraped_articles.append(article_record)
                    self.save_articles([article_record])
                    time.sleep(self.settings.get('scraping', {}).get('rate_limit_delay', 0.5))

                except Exception as e:
                    self.logger.error(f"Error scraping {url}: {e}")
                    self.log_failed_url(url, str(e))

            self.save_progress(page_num, len(scraped_articles))
            page_num += 1

        self.logger.info(f"Finished Generic scrape for {self.source_name}. Total: {len(scraped_articles)}")
        return scraped_articles
