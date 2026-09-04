import os
import csv
import time
import requests
import feedparser
import pandas as pd
import yaml
from datetime import datetime
from bs4 import BeautifulSoup
from typing import Dict, Any, List
from utils.logging_utils import setup_logger
from utils.url_utils import normalize_url, is_valid_url

class SourceHealthChecker:
    def __init__(self, settings_path: str = "config/settings.yaml", sources_path: str = "config/sources.csv"):
        with open(settings_path, 'r', encoding='utf-8') as f:
            self.settings = yaml.safe_load(f)
            
        self.sources_df = pd.read_csv(sources_path)
        self.report_path = self.settings['paths']['health_report_file']
        os.makedirs(os.path.dirname(self.report_path), exist_ok=True)
        
        self.logger = setup_logger("health.checker", os.path.join(self.settings['paths']['logs_dir'], "scraper.log"))
        self.headers = {'User-Agent': self.settings.get('scraping', {}).get('user_agent', 'Mozilla/5.0')}
        self.timeout = 10

    def check_source(self, source: Dict[str, Any]) -> Dict[str, Any]:
        source_name = source['source_name']
        source_type = str(source.get('source_type', 'rss')).lower()
        base_url = str(source.get('base_url', ''))
        rss_url = str(source.get('rss_url', '')) if pd.notna(source.get('rss_url')) else ""
        listing_url = str(source.get('listing_url', '')) if pd.notna(source.get('listing_url')) else base_url

        self.logger.info(f"Health checking source: {source_name} ({source_type})")

        url_working = False
        rss_working = False
        articles_discovered = 0
        title_extracted = False
        date_extracted = False
        content_extracted = False
        status = "FAIL"

        # 1. Base URL connectivity
        try:
            resp = requests.get(listing_url or base_url, headers=self.headers, timeout=self.timeout)
            if resp.status_code < 400:
                url_working = True
        except Exception as e:
            self.logger.debug(f"{source_name} URL check failed: {e}")

        # 2. Check RSS if rss_url present or source_type == 'rss'
        if rss_url and is_valid_url(rss_url):
            try:
                r_resp = requests.get(rss_url, headers=self.headers, timeout=self.timeout)
                if r_resp.status_code == 200:
                    feed = feedparser.parse(r_resp.content)
                    if feed.entries:
                        rss_working = True
                        articles_discovered = len(feed.entries)
                        sample = feed.entries[0]
                        if sample.get('title'):
                            title_extracted = True
                        if sample.get('published') or sample.get('updated'):
                            date_extracted = True
                        if sample.get('summary') or sample.get('content'):
                            content_extracted = True
            except Exception as e:
                self.logger.debug(f"{source_name} RSS check failed: {e}")

        # 3. HTML listing fallback check if RSS not working
        if not rss_working and url_working:
            try:
                soup = BeautifulSoup(resp.content, 'html.parser')
                links = [a['href'] for a in soup.find_all('a', href=True) if len(a['href']) > 10]
                articles_discovered = len(links)
                if articles_discovered > 0:
                    title_extracted = bool(soup.title or soup.find('h1'))
                    content_extracted = bool(soup.find('body'))
            except Exception:
                pass

        if rss_working or (url_working and articles_discovered > 0):
            status = "HEALTHY"
        elif url_working:
            status = "WARNING_NO_ARTICLES"
        else:
            status = "DOWN"

        return {
            'source_name': source_name,
            'source_type': source_type,
            'base_url': base_url,
            'rss_url': rss_url,
            'url_working': url_working,
            'rss_working': rss_working,
            'articles_discovered': articles_discovered,
            'title_extracted': title_extracted,
            'date_extracted': date_extracted,
            'content_extracted': content_extracted,
            'status': status,
            'last_checked': datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        }

    def run(self) -> pd.DataFrame:
        self.logger.info("=== STARTING AUTOMATIC SOURCE HEALTH CHECK ===")
        sources = self.sources_df.to_dict(orient='records')
        results = []

        for src in sources:
            res = self.check_source(src)
            results.append(res)
            time.sleep(0.2)

        df = pd.DataFrame(results)
        df.to_csv(self.report_path, index=False, encoding='utf-8')
        
        healthy_cnt = len(df[df['status'] == 'HEALTHY'])
        self.logger.info(f"Health Check complete. Healthy: {healthy_cnt}/{len(df)} sources. Saved report to {self.report_path}")
        return df
