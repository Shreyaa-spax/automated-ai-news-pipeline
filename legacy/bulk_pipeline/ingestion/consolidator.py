import os
import pandas as pd
import yaml
from typing import Dict, Any
from utils.logging_utils import setup_logger
from utils.url_utils import normalize_url

class DataConsolidator:
    def __init__(self, settings_path: str = "config/settings.yaml", sources_path: str = "config/sources.csv"):
        with open(settings_path, 'r', encoding='utf-8') as f:
            self.settings = yaml.safe_load(f)

        self.logger = setup_logger("ingestion.consolidator", os.path.join(self.settings['paths']['logs_dir'], "consolidator.log"))
        
        self.raw_dir = self.settings['paths']['raw_dir']
        self.scraped_raw_file = os.path.join(self.raw_dir, "raw_news.csv")
        self.news_api_raw_file = self.settings['paths'].get('news_api_raw_file', 'data/raw/news_api_articles.csv')
        self.all_raw_file = self.settings['paths'].get('all_raw_file', 'data/raw/all_articles.csv')

        # Load sources config to map source_type (website/rss)
        self.source_types = {}
        if os.path.exists(sources_path):
            try:
                sdf = pd.read_csv(sources_path)
                for _, r in sdf.iterrows():
                    name = str(r.get('source_name', ''))
                    stype = str(r.get('source_type', 'rss')).lower()
                    if stype in ['html', 'playwright']:
                        self.source_types[name] = 'website'
                    else:
                        self.source_types[name] = 'rss'
            except Exception:
                pass

    def run(self) -> pd.DataFrame:
        self.logger.info("=== STARTING DATA CONSOLIDATION ===")
        dfs = []

        # 1. Scraped raw file (Web + RSS)
        if os.path.exists(self.scraped_raw_file):
            try:
                scraped_df = pd.read_csv(self.scraped_raw_file, dtype=str)
                if 'ingestion_source' not in scraped_df.columns or scraped_df['ingestion_source'].isna().any():
                    # Infer source type
                    scraped_df['ingestion_source'] = scraped_df['source_name'].map(
                        lambda s: self.source_types.get(str(s), 'rss')
                    )
                if 'api_source' not in scraped_df.columns:
                    scraped_df['api_source'] = scraped_df['ingestion_source']
                
                dfs.append(scraped_df)
                self.logger.info(f"Loaded {len(scraped_df)} articles from {self.scraped_raw_file}")
            except Exception as e:
                self.logger.error(f"Error loading {self.scraped_raw_file}: {e}")

        # 2. News API raw file
        if os.path.exists(self.news_api_raw_file):
            try:
                news_api_df = pd.read_csv(self.news_api_raw_file, dtype=str)
                news_api_df['ingestion_source'] = 'news_api'
                news_api_df['api_source'] = 'news_api'
                dfs.append(news_api_df)
                self.logger.info(f"Loaded {len(news_api_df)} articles from {self.news_api_raw_file}")
            except Exception as e:
                self.logger.error(f"Error loading {self.news_api_raw_file}: {e}")

        if not dfs:
            self.logger.warning("No raw files found to consolidate.")
            return pd.DataFrame()

        combined_df = pd.concat(dfs, ignore_index=True)
        
        # Normalize article URLs for consistent indexing
        if 'article_url' in combined_df.columns:
            combined_df['norm_url'] = combined_df['article_url'].astype(str).map(normalize_url)
            combined_df = combined_df.drop_duplicates(subset=['norm_url'], keep='first').drop(columns=['norm_url'])

        os.makedirs(os.path.dirname(self.all_raw_file), exist_ok=True)
        combined_df.to_csv(self.all_raw_file, index=False, encoding='utf-8')
        self.logger.info(f"Consolidated total {len(combined_df)} raw articles into {self.all_raw_file}")
        return combined_df
