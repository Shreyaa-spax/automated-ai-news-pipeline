import os
import pandas as pd
import yaml
from typing import Dict, Any, List
from utils.logging_utils import setup_logger
from scraper.theresanaiforthat_scraper import TheresAnAIForThatScraper
from scraper.rss_scraper import RSSScraper
from scraper.generic_scraper import GenericScraper

def load_settings(settings_path: str = "config/settings.yaml") -> Dict[str, Any]:
    with open(settings_path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)

def load_sources(sources_path: str = "config/sources.csv") -> List[Dict[str, Any]]:
    df = pd.read_csv(sources_path)
    df['enabled'] = df['enabled'].astype(str).str.lower().isin(['true', '1', 'yes'])
    enabled_df = df[df['enabled']]
    return enabled_df.to_dict(orient='records')

class ScraperRunner:
    def __init__(self, settings_path: str = "config/settings.yaml", sources_path: str = "config/sources.csv"):
        self.settings = load_settings(settings_path)
        self.sources = load_sources(sources_path)
        self.logger = setup_logger("scraper.runner", os.path.join(self.settings['paths']['logs_dir'], "scraper.log"))

    def run(self, limit_sources: int = None, limit_pages: int = None, limit_articles: int = None):
        self.logger.info("=== STARTING BULK SCRAPING STAGE 1 ===")
        sources_to_run = self.sources
        if limit_sources and limit_sources > 0:
            sources_to_run = sources_to_run[:limit_sources]
            self.logger.info(f"Limiting to first {limit_sources} source(s)")

        total_scraped_session = 0
        for source in sources_to_run:
            source_name = source['source_name']
            source_type = str(source.get('source_type', 'rss')).lower()
            self.logger.info(f"Processing source: {source_name} (type: {source_type})")

            # Ingestion Hierarchy: RSS first, then HTML, then Playwright
            scraper_instance = None
            if source.get('rss_url') and pd.notna(source['rss_url']) and str(source['rss_url']).strip():
                # Prefer RSS
                scraper_instance = RSSScraper(source, self.settings)
            elif source_name == "TheresAnAIForThat" or source_type == "playwright":
                scraper_instance = TheresAnAIForThatScraper(source, self.settings)
            else:
                scraper_instance = GenericScraper(source, self.settings)

            try:
                articles = scraper_instance.run(max_pages=limit_pages, max_articles=limit_articles)
                total_scraped_session += len(articles)
            except Exception as e:
                self.logger.error(f"Scraper error on source {source_name}: {e}")

        self.logger.info(f"=== SCRAPING COMPLETE. Total articles scraped in session: {total_scraped_session} ===")
