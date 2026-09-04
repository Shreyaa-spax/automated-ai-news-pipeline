import os
import json
import pandas as pd
import yaml
from typing import Dict, Any
from utils.logging_utils import setup_logger
from utils.url_utils import is_valid_url
from processing.article_validator import ArticleValidator
from processing.topic_mapper import ALLOWED_CATEGORIES

class SchemaValidator:
    def __init__(self, settings_path: str = "config/settings.yaml"):
        with open(settings_path, 'r', encoding='utf-8') as f:
            self.settings = yaml.safe_load(f)

        self.final_dir = self.settings['paths']['final_dir']
        self.prisma_csv = os.path.join(self.final_dir, "news_prisma_import.csv")
        self.report_path = os.path.join(self.final_dir, "schema_validation_report.json")
        self.logger = setup_logger("processing.validator", os.path.join(self.settings['paths']['logs_dir'], "validation.log"))

    def run(self) -> Dict[str, Any]:
        self.logger.info("=== STARTING SCHEMA VALIDATION ===")
        if not os.path.exists(self.prisma_csv):
            self.logger.error(f"Prisma CSV file not found at {self.prisma_csv}")
            return {}

        df = pd.read_csv(self.prisma_csv, dtype=str)
        total_records = len(df)
        
        valid_records = 0
        invalid_records = 0
        bot_pages_detected = 0
        cookie_pages_detected = 0
        duplicate_urls = 0
        invalid_publisher_ids = 0
        missing_titles = 0
        missing_urls = 0
        invalid_urls = 0
        category_violations = 0
        published_at_violations = 0
        missing_summaries = 0

        category_distribution = {cat: 0 for cat in ALLOWED_CATEGORIES}
        seen_urls = set()

        for idx, row in df.iterrows():
            is_valid = True

            title = str(row.get('title', '') or '').strip()
            url = str(row.get('articleUrl', '') or '').strip()
            summary = str(row.get('aiSummary', '') or '').strip()
            dek = str(row.get('dek', '') or '').strip()
            pub_id = str(row.get('publisherId', '') or '').strip()

            # Check if publisherId was wrongfully assumed to be a CUID when it's not
            if pub_id and not (len(pub_id) >= 20 or pub_id.startswith('c')):
                invalid_publisher_ids += 1
                # Note: publisherId should be empty string "" if DB CUID is unresolved

            if not title:
                missing_titles += 1
                is_valid = False

            if not url:
                missing_urls += 1
                is_valid = False
            elif url in seen_urls:
                duplicate_urls += 1
                is_valid = False
            elif not is_valid_url(url):
                invalid_urls += 1
                is_valid = False
            else:
                seen_urls.add(url)

            # Strict article quality check
            art_valid, reason = ArticleValidator.is_valid_article(title, url, summary, dek)
            if not art_valid:
                if "bot_protection" in reason:
                    bot_pages_detected += 1
                elif "cookie_consent" in reason:
                    cookie_pages_detected += 1
                is_valid = False

            category = str(row.get('category', '') or '').strip()
            if category not in ALLOWED_CATEGORIES:
                category_violations += 1
                is_valid = False
            else:
                category_distribution[category] += 1

            if not summary:
                missing_summaries += 1
                is_valid = False

            pub_at = str(row.get('publishedAt', '') or '').strip()
            if pub_at and len(pub_at) < 4:
                published_at_violations += 1
                is_valid = False

            if is_valid:
                valid_records += 1
            else:
                invalid_records += 1

        report = {
            "total_records": total_records,
            "valid_records": valid_records,
            "invalid_records": invalid_records,
            "bot_pages_detected": bot_pages_detected,
            "cookie_pages_detected": cookie_pages_detected,
            "duplicate_urls": duplicate_urls,
            "invalid_publisher_ids": invalid_publisher_ids,
            "category_distribution": category_distribution,
            "missing_titles": missing_titles,
            "missing_urls": missing_urls,
            "invalid_urls": invalid_urls,
            "category_violations": category_violations,
            "published_at_violations": published_at_violations,
            "missing_summaries": missing_summaries
        }

        with open(self.report_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=2)

        self.logger.info(f"Schema Validation Complete: {valid_records}/{total_records} valid records. Saved report to {self.report_path}")
        return report
