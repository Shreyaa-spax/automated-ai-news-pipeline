import os
import json
import csv
from datetime import datetime
from abc import ABC, abstractmethod
from typing import List, Dict, Any, Set
import pandas as pd
from utils.logging_utils import setup_logger
from utils.url_utils import normalize_url, generate_article_id

class BaseScraper(ABC):
    def __init__(self, source_config: Dict[str, Any], settings: Dict[str, Any]):
        self.source_config = source_config
        self.settings = settings
        self.source_name = source_config['source_name']
        self.source_url = source_config.get('source_url', source_config.get('base_url', ''))
        
        self.raw_dir = settings['paths']['raw_dir']
        self.progress_file = settings['paths']['progress_file']
        self.failed_urls_file = settings['paths']['failed_urls_file']
        self.raw_csv = os.path.join(self.raw_dir, "raw_news.csv")
        
        os.makedirs(self.raw_dir, exist_ok=True)
        self.logger = setup_logger(f"scraper.{self.source_name}", os.path.join(settings['paths']['logs_dir'], "scraper.log"))
        
        self.scraped_urls: Set[str] = self._load_scraped_urls()
        self.progress_data: Dict[str, Any] = self._load_progress()

    def _load_scraped_urls(self) -> Set[str]:
        """Loads previously scraped URLs from raw CSV to ensure resumability."""
        urls = set()
        if os.path.exists(self.raw_csv):
            try:
                df = pd.read_csv(self.raw_csv, usecols=['article_url'], dtype=str)
                urls = set(df['article_url'].dropna().str.strip().map(normalize_url))
                self.logger.info(f"Loaded {len(urls)} existing scraped URLs from {self.raw_csv}")
            except Exception as e:
                self.logger.warning(f"Could not load existing URLs: {e}")
        return urls

    def _load_progress(self) -> Dict[str, Any]:
        """Loads progress state from scrape_progress.json."""
        if os.path.exists(self.progress_file):
            try:
                with open(self.progress_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def save_progress(self, page: int, total_scraped: int):
        """Saves scraping progress to JSON file."""
        self.progress_data[self.source_name] = {
            "last_page": page,
            "total_articles": total_scraped,
            "last_updated": datetime.utcnow().isoformat()
        }
        os.makedirs(os.path.dirname(self.progress_file), exist_ok=True)
        with open(self.progress_file, 'w', encoding='utf-8') as f:
            json.dump(self.progress_data, f, indent=2)

    def log_failed_url(self, url: str, error_msg: str):
        """Logs failed article URLs to failed_urls.csv."""
        os.makedirs(os.path.dirname(self.failed_urls_file), exist_ok=True)
        file_exists = os.path.exists(self.failed_urls_file)
        with open(self.failed_urls_file, 'a', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            if not file_exists:
                writer.writerow(['timestamp', 'source_name', 'article_url', 'error'])
            writer.writerow([datetime.utcnow().isoformat(), self.source_name, url, error_msg])

    def save_articles(self, articles: List[Dict[str, Any]]):
        """Appends newly scraped articles to data/raw/raw_news.csv."""
        if not articles:
            return
        
        file_exists = os.path.exists(self.raw_csv)
        fieldnames = [
            'article_id', 'source_name', 'source_url', 'article_url',
            'title', 'published_date', 'author', 'raw_content',
            'description', 'scraped_at', 'category', 'image_url'
        ]
        
        with open(self.raw_csv, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            if not file_exists:
                writer.writeheader()
            for art in articles:
                # Standardize record dictionary keys
                row = {k: art.get(k, '') for k in fieldnames}
                writer.writerow(row)
                self.scraped_urls.add(normalize_url(art['article_url']))

    def is_scraped(self, url: str) -> bool:
        """Returns True if the URL has already been saved."""
        return normalize_url(url) in self.scraped_urls

    def update_coverage_report(self, discovered: int, scraped: int, successful: int, failed: int, duplicates: int):
        """Updates or appends metrics for this source in source_coverage_report.csv."""
        coverage_file = self.settings['paths']['coverage_report_file']
        os.makedirs(os.path.dirname(coverage_file), exist_ok=True)
        
        fieldnames = [
            'source_name', 'source_type', 'articles_discovered',
            'articles_scraped', 'successful', 'failed', 'duplicates',
            'relevant', 'last_successful_run', 'status'
        ]
        
        records = []
        if os.path.exists(coverage_file):
            try:
                df = pd.read_csv(coverage_file, dtype=str)
                records = df.to_dict(orient='records')
            except Exception:
                records = []

        source_type = str(self.source_config.get('source_type', 'rss'))
        updated = False
        new_rec = {
            'source_name': self.source_name,
            'source_type': source_type,
            'articles_discovered': str(discovered),
            'articles_scraped': str(scraped),
            'successful': str(successful),
            'failed': str(failed),
            'duplicates': str(duplicates),
            'relevant': str(successful),
            'last_successful_run': datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
            'status': 'ACTIVE' if successful > 0 else 'EMPTY'
        }

        for i, rec in enumerate(records):
            if rec.get('source_name') == self.source_name:
                records[i] = new_rec
                updated = True
                break

        if not updated:
            records.append(new_rec)

        pd.DataFrame(records)[fieldnames].to_csv(coverage_file, index=False, encoding='utf-8')
        self.logger.info(f"Updated coverage report for {self.source_name} in {coverage_file}")

    @abstractmethod
    def run(self, max_pages: int = None, max_articles: int = None) -> List[Dict[str, Any]]:
        """Abstract method to run the scraper."""
        pass
