import time
import re
import json
from datetime import datetime
from typing import List, Dict, Any
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from scraper.base_scraper import BaseScraper
from processing.article_validator import ArticleValidator
from utils.text_utils import clean_title, clean_html, parse_date, normalize_whitespace
from utils.url_utils import normalize_url, generate_article_id

class TheresAnAIForThatScraper(BaseScraper):
    def run(self, max_pages: int = None, max_articles: int = None) -> List[Dict[str, Any]]:
        self.logger.info(f"Starting TheresAnAIForThat scraper (max_pages={max_pages}, max_articles={max_articles})")
        scraped_articles = []
        page_num = 1
        
        user_agent = self.settings.get('scraping', {}).get('user_agent', 'Mozilla/5.0')
        headless = self.settings.get('scraping', {}).get('playwright_headless', True)
        
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=headless,
                args=['--disable-blink-features=AutomationControlled', '--no-sandbox']
            )
            context = browser.new_context(
                user_agent=user_agent,
                viewport={'width': 1280, 'height': 800}
            )
            context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            page = context.new_page()

            while True:
                if max_pages and page_num > max_pages:
                    self.logger.info(f"Reached page limit ({max_pages}). Stopping.")
                    break
                if max_articles and len(scraped_articles) >= max_articles:
                    self.logger.info(f"Reached article limit ({max_articles}). Stopping.")
                    break

                listing_url = f"https://theresanaiforthat.com/news/?page={page_num}" if page_num > 1 else "https://theresanaiforthat.com/news/"
                self.logger.info(f"Fetching listing page {page_num}: {listing_url}")

                try:
                    page.goto(listing_url, wait_until='domcontentloaded', timeout=20000)
                    time.sleep(1.0)
                    html_content = page.content()
                except Exception as e:
                    self.logger.error(f"Failed to fetch listing page {listing_url}: {e}")
                    self.log_failed_url(listing_url, str(e))
                    break

                soup = BeautifulSoup(html_content, 'html.parser')
                article_links = set()
                for a in soup.find_all('a', href=True):
                    href = a['href']
                    if href.startswith('/'):
                        href = 'https://theresanaiforthat.com' + href
                    norm = normalize_url(href)
                    if re.search(r'/news/\d{4}/\d{2}/[^/]+', norm) or re.search(r'/news/20\d{2}/', norm):
                        article_links.add(norm)

                self.logger.info(f"Found {len(article_links)} article links on page {page_num}")
                if not article_links:
                    self.logger.warning(f"No news links found on page {page_num}. Ending pagination.")
                    break

                for url in article_links:
                    if max_articles and len(scraped_articles) >= max_articles:
                        break

                    if self.is_scraped(url):
                        self.logger.debug(f"Skipping already scraped URL: {url}")
                        continue

                    try:
                        self.logger.info(f"Scraping article: {url}")
                        page.goto(url, wait_until='domcontentloaded', timeout=15000)
                        
                        for _ in range(6):
                            title_now = page.title()
                            if "Just a moment" in title_now or "Attention Required" in title_now:
                                time.sleep(0.5)
                            else:
                                break

                        art_html = page.content()
                        art_soup = BeautifulSoup(art_html, 'html.parser')

                        title = ""
                        date_str = ""
                        description = ""

                        # 1. Try structured JSON-LD metadata first
                        for script in art_soup.find_all('script', type='application/ld+json'):
                            try:
                                data = json.loads(script.string or '{}')
                                items = data if isinstance(data, list) else [data]
                                for item in items:
                                    if isinstance(item, dict) and item.get('@type') in ['NewsArticle', 'Article', 'BlogPosting']:
                                        if not title and item.get('headline'):
                                            title = clean_title(item.get('headline'))
                                        if not date_str and item.get('datePublished'):
                                            date_str = str(item.get('datePublished'))
                                        if not description and item.get('description'):
                                            description = clean_html(item.get('description'))
                            except Exception:
                                pass

                        # 2. Try OpenGraph metadata fallback
                        if not title:
                            og_title = art_soup.find('meta', property='og:title')
                            if og_title and og_title.get('content'):
                                title = clean_title(og_title['content'])

                        if not description:
                            og_desc = art_soup.find('meta', property='og:description')
                            if og_desc and og_desc.get('content'):
                                description = clean_html(og_desc['content'])

                        # 3. Try standard h1 / article title tags
                        if not title:
                            h1 = art_soup.find('h1')
                            if h1 and "Just a moment" not in h1.text:
                                title = clean_title(h1.text)

                        if not title and art_soup.title and "Just a moment" not in art_soup.title.text:
                            title = clean_title(art_soup.title.text)

                        # Extract main content container
                        container = art_soup.find(class_=re.compile(r'news-detail-(main|container|content)'))
                        if not container:
                            container = art_soup.find('article') or art_soup.find('main')
                        
                        raw_content = clean_html(str(container)) if container else ""
                        if not description:
                            description = raw_content[:300]

                        # Extract publication date
                        if not date_str:
                            date_elem = art_soup.find('time') or art_soup.find(class_=re.compile(r'date|time|published'))
                            if date_elem:
                                date_str = date_elem.text.strip()
                        if not date_str:
                            date_match = re.search(r'/news/(\d{4})/(\d{2})/', url)
                            if date_match:
                                date_str = f"{date_match.group(1)}-{date_match.group(2)}-01"
                        pub_date = parse_date(date_str)

                        # 4. Strict Article Quality Validation
                        is_valid, reason = ArticleValidator.is_valid_article(title, url, raw_content, description)
                        if not is_valid:
                            self.logger.warning(f"Rejected invalid article {url}: {reason} (title: '{title}')")
                            continue

                        article_record = {
                            'article_id': generate_article_id(url),
                            'source_name': self.source_name,
                            'source_url': self.source_url,
                            'article_url': url,
                            'title': title,
                            'published_date': pub_date,
                            'author': 'There\'s An AI For That',
                            'raw_content': raw_content,
                            'description': description,
                            'scraped_at': datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                            'category': 'AI Company News',
                            'image_url': ''
                        }

                        scraped_articles.append(article_record)
                        self.save_articles([article_record])
                        time.sleep(self.settings.get('scraping', {}).get('rate_limit_delay', 1.0))

                    except Exception as e:
                        self.logger.error(f"Error scraping article {url}: {e}")
                        self.log_failed_url(url, str(e))

                self.save_progress(page_num, len(scraped_articles))
                page_num += 1

            browser.close()

        self.logger.info(f"Finished TheresAnAIForThat scrape. Total articles saved: {len(scraped_articles)}")
        return scraped_articles
