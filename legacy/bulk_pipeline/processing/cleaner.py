import os
import pandas as pd
import yaml
from typing import Dict, Any
from utils.logging_utils import setup_logger
from utils.text_utils import clean_title, clean_html, normalize_whitespace, parse_date
from utils.url_utils import normalize_url, is_valid_url, extract_domain
from processing.publisher_mapper import PublisherMapper

class DataCleaner:
    def __init__(self, settings_path: str = "config/settings.yaml"):
        with open(settings_path, 'r', encoding='utf-8') as f:
            self.settings = yaml.safe_load(f)
        
        all_raw = self.settings['paths'].get('all_raw_file', os.path.join(self.settings['paths']['raw_dir'], "all_articles.csv"))
        scraped_raw = os.path.join(self.settings['paths']['raw_dir'], "raw_news.csv")
        self.raw_path = all_raw if os.path.exists(all_raw) else scraped_raw

        self.cleaned_dir = self.settings['paths']['cleaned_dir']
        self.output_path = os.path.join(self.cleaned_dir, "clean_news.csv")
        os.makedirs(self.cleaned_dir, exist_ok=True)

        self.logger = setup_logger("processing.cleaner", os.path.join(self.settings['paths']['logs_dir'], "cleaning.log"))
        self.pub_mapper = PublisherMapper()

    def run(self) -> pd.DataFrame:
        self.logger.info("=== STARTING STAGE 2: CLEANING ===")
        if not os.path.exists(self.raw_path):
            self.logger.error(f"Raw data file not found at {self.raw_path}")
            return pd.DataFrame()

        df = pd.read_csv(self.raw_path, dtype=str)
        initial_count = len(df)
        self.logger.info(f"Loaded {initial_count} raw articles")

        # 1. Remove empty titles or URLs
        df = df.dropna(subset=['title', 'article_url'])
        df = df[df['title'].astype(str).str.strip() != '']
        df = df[df['article_url'].astype(str).str.strip() != '']

        # 2. Validate & normalize URLs
        df['article_url'] = df['article_url'].astype(str).map(normalize_url)
        df = df[df['article_url'].map(is_valid_url)]

        # 3. Clean titles
        df['title'] = df['title'].astype(str).map(clean_title)

        # 4. Map description/excerpt/subtitle to dek
        desc = df['description'] if 'description' in df.columns else pd.Series([''] * len(df))
        df['dek'] = desc.fillna('').astype(str).map(clean_html).map(normalize_whitespace)

        # 5. Clean raw_content
        if 'raw_content' not in df.columns:
            df['raw_content'] = df['dek']
        else:
            df['raw_content'] = df['raw_content'].fillna('').astype(str).map(clean_html).map(normalize_whitespace)

        mask = (df['raw_content'] == '') | (df['raw_content'].str.len() < 20)
        df.loc[mask, 'raw_content'] = df.loc[mask, 'dek']

        # 6. Filter out non-article pages, cookie consent banners, login/error pages using ArticleValidator
        from processing.article_validator import ArticleValidator
        
        valid_mask = []
        for _, r in df.iterrows():
            is_valid, reason = ArticleValidator.is_valid_article(
                title=r['title'],
                url=r['article_url'],
                content=r['raw_content'],
                dek=r['dek']
            )
            valid_mask.append(is_valid)

        df = df[valid_mask]

        # 7. Map published_date to published_at
        pub_col = 'published_date' if 'published_date' in df.columns else 'published_at'
        df['published_at'] = df[pub_col].fillna('').astype(str).map(parse_date)

        # 8. Map source_name and source_domain to publisher_name and publisher_domain
        src_name_col = 'source_name' if 'source_name' in df.columns else 'publisher_name'
        df['source_name'] = df[src_name_col].fillna('Unknown').astype(str).str.strip()

        # Extract publisher info using PublisherMapper
        pub_names = []
        pub_domains = []
        for _, r in df.iterrows():
            _, pname, pdom = self.pub_mapper.resolve(r['source_name'], r['article_url'])
            pub_names.append(pname)
            pub_domains.append(pdom)

        df['publisher_name'] = pub_names
        df['publisher_domain'] = pub_domains

        # 9. Ingestion source & scraped_at
        if 'ingestion_source' not in df.columns:
            df['ingestion_source'] = 'rss'
        df['ingestion_source'] = df['ingestion_source'].fillna('rss').astype(str)

        if 'scraped_at' not in df.columns:
            df['scraped_at'] = ''

        # Select & order the clean schema
        clean_fields = [
            'article_id',
            'title',
            'dek',
            'article_url',
            'publisher_name',
            'publisher_domain',
            'published_at',
            'raw_content',
            'ingestion_source',
            'scraped_at'
        ]

        # Ensure all columns exist
        for col in clean_fields:
            if col not in df.columns:
                df[col] = ''

        clean_df = df[clean_fields]

        final_count = len(clean_df)
        removed_count = initial_count - final_count
        self.logger.info(f"Cleaning complete. Kept: {final_count}, Removed: {removed_count} invalid/short records.")

        clean_df.to_csv(self.output_path, index=False, encoding='utf-8')
        self.logger.info(f"Saved cleaned data to {self.output_path}")
        return clean_df
