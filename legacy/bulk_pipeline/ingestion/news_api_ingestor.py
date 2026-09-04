import os
import csv
import json
import time
import requests
import pandas as pd
import yaml
from datetime import datetime
from typing import Dict, Any, List
from dotenv import load_dotenv
from utils.logging_utils import setup_logger
from utils.text_utils import clean_title, clean_html, parse_date
from utils.url_utils import normalize_url, generate_article_id, extract_domain

load_dotenv()

class NewsAPIIngestor:
    def __init__(self, settings_path: str = "config/settings.yaml", queries_path: str = "config/news_api_queries.csv"):
        with open(settings_path, 'r', encoding='utf-8') as f:
            self.settings = yaml.safe_load(f)

        self.api_key = os.environ.get("NEWS_API_KEY", "").strip()
        self.queries_path = queries_path
        self.raw_file = self.settings['paths'].get('news_api_raw_file', 'data/raw/news_api_articles.csv')
        self.progress_file = self.settings['paths'].get('news_api_progress_file', 'data/raw/news_api_progress.json')
        self.logger = setup_logger("ingestion.news_api", os.path.join(self.settings['paths']['logs_dir'], "news_api.log"))
        
        os.makedirs(os.path.dirname(self.raw_file), exist_ok=True)
        self.progress = self._load_progress()
        self.saved_urls = self._load_saved_urls()

    def _load_progress(self) -> Dict[str, Any]:
        if os.path.exists(self.progress_file):
            try:
                with open(self.progress_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def _save_progress(self, query: str, page: int, total_collected: int):
        self.progress[query] = {
            'last_page': page,
            'total_collected': total_collected,
            'last_run': datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        }
        with open(self.progress_file, 'w', encoding='utf-8') as f:
            json.dump(self.progress, f, indent=2)

    def _load_saved_urls(self) -> set:
        urls = set()
        if os.path.exists(self.raw_file):
            try:
                df = pd.read_csv(self.raw_file, usecols=['article_url'], dtype=str)
                urls = set(df['article_url'].dropna().map(normalize_url))
            except Exception:
                pass
        return urls

    def load_queries(self) -> List[Dict[str, Any]]:
        if not os.path.exists(self.queries_path):
            self.logger.error(f"Queries config not found at {self.queries_path}")
            return []
        df = pd.read_csv(self.queries_path)
        df['enabled'] = df['enabled'].astype(str).str.lower().isin(['true', '1', 'yes'])
        enabled_df = df[df['enabled']].sort_values(by='priority')
        return enabled_df.to_dict(orient='records')

    def run(self, limit_queries: int = None, limit_pages: int = None, limit_articles: int = None) -> List[Dict[str, Any]]:
        self.logger.info("=== STARTING NEWS API INGESTION ===")
        if not self.api_key or self.api_key == "your_news_api_key_here":
            self.logger.warning("No valid NEWS_API_KEY found in .env or environment! Skipping live API call.")
            return []

        queries = self.load_queries()
        if limit_queries and limit_queries > 0:
            queries = queries[:limit_queries]
            self.logger.info(f"Limiting to first {limit_queries} query/queries")

        cfg = self.settings.get('news_api', {})
        api_url = cfg.get('api_url', "https://newsapi.org/v2/everything")
        start_date = cfg.get('start_date', "2024-01-01")
        end_date = cfg.get('end_date', datetime.utcnow().strftime("%Y-%m-%d"))
        max_articles_cfg = cfg.get('max_articles', 50000)

        if limit_articles and limit_articles > 0:
            max_articles_target = min(limit_articles, max_articles_cfg)
        else:
            max_articles_target = max_articles_cfg

        fieldnames = [
            'article_id', 'source_name', 'source_domain', 'article_url',
            'title', 'description', 'published_date', 'author',
            'content', 'raw_content', 'api_query', 'api_source',
            'ingestion_source', 'scraped_at'
        ]

        file_exists = os.path.exists(self.raw_file)
        session_articles = []
        total_session_saved = 0

        with open(self.raw_file, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            if not file_exists:
                writer.writeheader()

            for q_obj in queries:
                if total_session_saved >= max_articles_target:
                    self.logger.info(f"Reached session article limit: {max_articles_target}")
                    break

                query_str = q_obj['query']
                self.logger.info(f"Processing News API query: '{query_str}'")

                start_page = 1
                if query_str in self.progress and not limit_pages:
                    start_page = self.progress[query_str].get('last_page', 1) + 1

                max_p = limit_pages if limit_pages else 10 # NewsAPI developer tier allows 100 results (page 1)

                page = start_page
                while page <= max_p:
                    if total_session_saved >= max_articles_target:
                        break

                    params = {
                        'q': query_str,
                        'from': start_date,
                        'to': end_date,
                        'language': 'en',
                        'sortBy': 'publishedAt',
                        'pageSize': cfg.get('page_size', 100),
                        'page': page,
                        'apiKey': self.api_key
                    }

                    try:
                        resp = requests.get(api_url, params=params, timeout=20)
                        data = resp.json()

                        if resp.status_code != 200 or data.get('status') != 'ok':
                            err_msg = data.get('message', f'HTTP status {resp.status_code}')
                            self.logger.error(f"News API error for query '{query_str}' page {page}: {err_msg}")
                            if 'maximumResults' in err_msg or 'rateLimited' in err_msg or resp.status_code in [429, 426]:
                                self.logger.warning("Reached News API tier limit or rate limit. Stopping pagination for query.")
                                break
                            break

                        articles = data.get('articles', [])
                        if not articles:
                            self.logger.info(f"No more articles found for query '{query_str}' on page {page}")
                            break

                        self.logger.info(f"Retrieved {len(articles)} articles from News API for query '{query_str}' (page {page})")

                        for art in articles:
                            if total_session_saved >= max_articles_target:
                                break

                            url = art.get('url')
                            if not url or not isinstance(url, str):
                                continue

                            norm_url = normalize_url(url)
                            if norm_url in self.saved_urls:
                                continue

                            title = clean_title(art.get('title', ''))
                            if not title or title.lower() == "[removed]":
                                continue

                            desc = clean_html(art.get('description') or '')
                            content_snippet = clean_html(art.get('content') or '')

                            # Combine description and snippet as raw_content
                            raw_content = f"{desc}\n\n{content_snippet}".strip()
                            if len(raw_content) < 30:
                                raw_content = title

                            pub_date = parse_date(art.get('publishedAt', ''))
                            src_name = art.get('source', {}).get('name', 'NewsAPI')
                            domain = extract_domain(url)

                            record = {
                                'article_id': generate_article_id(norm_url),
                                'source_name': src_name,
                                'source_domain': domain,
                                'article_url': norm_url,
                                'title': title,
                                'description': desc[:500],
                                'published_date': pub_date,
                                'author': art.get('author') or src_name,
                                'content': content_snippet,
                                'raw_content': raw_content,
                                'api_query': query_str,
                                'api_source': 'news_api',
                                'ingestion_source': 'news_api',
                                'scraped_at': datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
                            }

                            writer.writerow(record)
                            f.flush()
                            self.saved_urls.add(norm_url)
                            session_articles.append(record)
                            total_session_saved += 1

                        self._save_progress(query_str, page, total_session_saved)
                        page += 1
                        time.sleep(1.0 / cfg.get('requests_per_minute', 30))

                    except Exception as e:
                        self.logger.error(f"Error making News API request for '{query_str}' page {page}: {e}")
                        break

        self.logger.info(f"=== NEWS API INGESTION COMPLETE. Saved {total_session_saved} articles in session ===")
        return session_articles
