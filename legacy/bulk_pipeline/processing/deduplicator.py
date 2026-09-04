import os
import re
import pandas as pd
import yaml
from utils.logging_utils import setup_logger

class DataDeduplicator:
    def __init__(self, settings_path: str = "config/settings.yaml"):
        with open(settings_path, 'r', encoding='utf-8') as f:
            self.settings = yaml.safe_load(f)
        
        self.cleaned_path = os.path.join(self.settings['paths']['cleaned_dir'], "clean_news.csv")
        self.dedup_dir = self.settings['paths']['deduplicated_dir']
        self.output_path = os.path.join(self.dedup_dir, "deduplicated_news.csv")
        os.makedirs(self.dedup_dir, exist_ok=True)

        self.logger = setup_logger("processing.deduplicator", os.path.join(self.settings['paths']['logs_dir'], "deduplication.log"))

    def _normalize_title_key(self, title: str) -> str:
        """Strips punctuation and lowercases title for deduplication."""
        if not title:
            return ""
        # Lowercase and keep only alphanumeric chars
        cleaned = re.sub(r'[^a-zA-Z0-9\s]', '', title.lower())
        return re.sub(r'\s+', ' ', cleaned).strip()

    def run(self) -> pd.DataFrame:
        self.logger.info("=== STARTING STAGE 3: DEDUPLICATION ===")
        if not os.path.exists(self.cleaned_path):
            self.logger.error(f"Cleaned data file not found at {self.cleaned_path}")
            return pd.DataFrame()

        df = pd.read_csv(self.cleaned_path, dtype=str)
        initial_count = len(df)
        self.logger.info(f"Loaded {initial_count} cleaned articles for deduplication")

        # Primary Deduplication: by article_url
        df = df.drop_duplicates(subset=['article_url'], keep='first')
        url_dedup_count = len(df)

        # Secondary Deduplication: by normalized title
        df['norm_title_key'] = df['title'].astype(str).map(self._normalize_title_key)
        df = df.drop_duplicates(subset=['norm_title_key'], keep='first')
        df = df.drop(columns=['norm_title_key'])

        final_count = len(df)
        removed_count = initial_count - final_count

        self.logger.info(f"Deduplication complete. Kept: {final_count}, Removed: {removed_count} duplicate articles.")
        df.to_csv(self.output_path, index=False, encoding='utf-8')
        self.logger.info(f"Saved deduplicated dataset to {self.output_path}")
        return df
