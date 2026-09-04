import os
import re
import json
import logging
from datetime import datetime, timezone
from urllib.parse import urlparse
from typing import Dict, Any, List, Tuple, Set, Optional

from utils.logging_utils import setup_logger
from utils.url_utils import extract_domain

class NewsSchemaConverter:
    def __init__(self,
                 input_path: str = "data/final/AI_NEWS_6200_COMPLETED.json",
                 output_path: str = "data/final/NEWS_SCHEMA_READY.json",
                 report_path: str = "data/final/NEWS_SCHEMA_VALIDATION_REPORT.json"):
        self.input_path = input_path
        self.output_path = output_path
        self.report_path = report_path
        self.logger = setup_logger("processing.news_schema_converter")

        # Database Publisher and Topic map lookup if live DB is connected
        self.publisher_db_map: Dict[str, str] = {}
        self.topic_db_map: Dict[str, str] = {}
        self._init_database_lookups()

    def _init_database_lookups(self):
        """Attempts to load live Publisher and Topic database IDs from PostgreSQL if DATABASE_URL is set."""
        db_url = os.getenv("DATABASE_URL")
        if not db_url:
            self.logger.info("DATABASE_URL is not set. Using strict local Publisher/Topic mapping rules without fabricating fake IDs.")
            return

        try:
            import psycopg2
            conn = psycopg2.connect(db_url)
            cursor = conn.cursor()
            
            # Fetch Publishers
            try:
                cursor.execute('SELECT id, domain, name FROM "Publisher";')
                for pid, domain, name in cursor.fetchall():
                    if domain:
                        self.publisher_db_map[domain.lower().strip()] = pid
                    if name:
                        self.publisher_db_map[name.lower().strip()] = pid
                self.logger.info(f"Loaded {len(self.publisher_db_map)} Publisher lookup mappings from PostgreSQL.")
            except Exception as e:
                self.logger.warning(f"Could not load Publisher records from DB: {e}")
                conn.rollback()

            # Fetch Topics
            try:
                cursor.execute('SELECT id, name FROM "Topic";')
                for tid, name in cursor.fetchall():
                    if name:
                        self.topic_db_map[name.lower().strip()] = name
                self.logger.info(f"Loaded {len(self.topic_db_map)} Topic lookup mappings from PostgreSQL.")
            except Exception as e:
                self.logger.warning(f"Could not load Topic records from DB: {e}")
                conn.rollback()

            conn.close()
        except Exception as e:
            self.logger.warning(f"PostgreSQL connection skipped: {e}")

    def _parse_json_list(self, val: Any) -> Tuple[List[str], bool]:
        """Safely parses JSON-stringified lists or list objects into clean string arrays."""
        if val is None:
            return [], True
        if isinstance(val, list):
            return [str(x).strip() for x in val if x and str(x).strip()], True
        if isinstance(val, str):
            sval = val.strip()
            if not sval:
                return [], True
            try:
                parsed = json.loads(sval)
                if isinstance(parsed, list):
                    return [str(x).strip() for x in parsed if x and str(x).strip()], True
                elif isinstance(parsed, str):
                    return [parsed.strip()], True
            except Exception:
                # Handle comma-separated fallback
                parts = [p.strip() for p in sval.split(',') if p.strip()]
                return parts, False
        return [], False

    def _generate_slug(self, title: str, article_id: str) -> str:
        """Generates a clean URL-safe slug from title."""
        title_clean = str(title or "").lower().strip()
        slug = re.sub(r'[^a-z0-9]+', '-', title_clean).strip('-')
        if not slug:
            slug = f"news-id-{article_id}"
        return slug[:150].strip('-')

    def _validate_url(self, url: str) -> bool:
        """Validates HTTP/HTTPS URL string."""
        if not url or not isinstance(url, str):
            return False
        try:
            parsed = urlparse(url)
            return parsed.scheme in ('http', 'https') and bool(parsed.netloc)
        except Exception:
            return False

    def _parse_iso_date(self, dt_val: Any) -> Tuple[Optional[str], bool]:
        """Parses date into valid ISO DateTime string (e.g. YYYY-MM-DDTHH:MM:SSZ)."""
        if not dt_val:
            return None, False
        s_val = str(dt_val).strip()
        
        # Standard formats
        formats = [
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S.%fZ",
            "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d",
        ]
        
        for fmt in formats:
            try:
                dt = datetime.strptime(s_val.replace("+00:00", "Z"), fmt)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.strftime("%Y-%m-%dT%H:%M:%SZ"), True
            except ValueError:
                pass

        try:
            # Fallback to dateutil if available
            from dateutil import parser
            dt = parser.parse(s_val)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ"), True
        except Exception:
            return None, False

    def convert_records(self, records: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Converts raw records into exact News schema objects and computes validation report."""
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        converted_list: List[Dict[str, Any]] = []
        used_ids: Set[str] = set()
        used_slugs: Set[str] = set()

        # Metrics for report
        total_records = len(records)
        valid_records = 0
        invalid_records = 0
        missing_publisher_ids = 0
        missing_topics = 0
        duplicate_ids_count = 0
        duplicate_slugs_count = 0
        missing_required_fields_count = 0
        invalid_dates_count = 0
        invalid_filter_tags_count = 0
        invalid_article_urls_count = 0

        unresolved_publishers: List[str] = []

        for rec in records:
            has_error = False

            # 1. ID
            art_id = str(rec.get("article_id") or rec.get("id") or "").strip()
            if not art_id:
                missing_required_fields_count += 1
                has_error = True
            elif art_id in used_ids:
                duplicate_ids_count += 1
                has_error = True
            else:
                used_ids.add(art_id)

            # 2. Title
            title = str(rec.get("title") or "").strip()
            if not title:
                missing_required_fields_count += 1
                has_error = True

            # 3. Slug
            base_slug = self._generate_slug(title, art_id)
            slug = base_slug
            if slug in used_slugs:
                duplicate_slugs_count += 1
                counter = 1
                while f"{base_slug}-{counter}" in used_slugs:
                    counter += 1
                slug = f"{base_slug}-{counter}"
            used_slugs.add(slug)

            # 4. Dek & aiSummary
            dek = str(rec.get("dek") or "").strip()
            ai_summary = str(rec.get("aiSummary") or rec.get("ai_summary") or "").strip()
            if not ai_summary:
                ai_summary = dek or title

            # 5. Article URL
            article_url = str(rec.get("articleUrl") or rec.get("article_url") or "").strip()
            if not self._validate_url(article_url):
                invalid_article_urls_count += 1
                has_error = True

            # 6. Publisher ID Resolution (NEVER fabricate fake IDs)
            pub_domain = str(rec.get("publisher_domain") or extract_domain(article_url) or "").lower().strip()
            source_name = str(rec.get("source_name") or rec.get("publisher_key") or "").lower().strip()
            
            publisher_id = ""
            if pub_domain and pub_domain in self.publisher_db_map:
                publisher_id = self.publisher_db_map[pub_domain]
            elif source_name and source_name in self.publisher_db_map:
                publisher_id = self.publisher_db_map[source_name]

            if not publisher_id:
                missing_publisher_ids += 1
                unresolved_key = pub_domain or source_name or "unknown"
                if unresolved_key not in unresolved_publishers:
                    unresolved_publishers.append(unresolved_key)

            # 7. Category
            category = str(rec.get("category") or "industry_news").strip()

            # 8. Filter Tags
            filter_tags, ft_valid = self._parse_json_list(rec.get("filterTags"))
            if not ft_valid:
                invalid_filter_tags_count += 1

            # 9. Topics
            topics_list, top_valid = self._parse_json_list(rec.get("topics"))
            if not topics_list:
                missing_topics += 1
            
            # 10. Published At Date
            pub_at_raw = rec.get("publishedAt") or rec.get("published_at")
            published_at_iso, dt_valid = self._parse_iso_date(pub_at_raw)
            if not dt_valid:
                invalid_dates_count += 1
                published_at_iso = now_iso
                has_error = True

            # 11. Upvotes & Downvotes
            try:
                upvotes = int(rec.get("upvotes", 0))
            except Exception:
                upvotes = 0

            try:
                downvotes = int(rec.get("downvotes", 0))
            except Exception:
                downvotes = 0

            # 12. Timestamps
            created_at_raw = rec.get("createdAt") or rec.get("created_at")
            created_at_iso, _ = self._parse_iso_date(created_at_raw)
            if not created_at_iso:
                created_at_iso = published_at_iso or now_iso

            updated_at_raw = rec.get("updatedAt") or rec.get("updated_at")
            updated_at_iso, _ = self._parse_iso_date(updated_at_raw)
            if not updated_at_iso:
                updated_at_iso = now_iso

            # Track valid vs invalid
            if has_error:
                invalid_records += 1
            else:
                valid_records += 1

            # Construct exact 15-field News schema record
            news_record = {
                "id": art_id,
                "slug": slug,
                "title": title,
                "dek": dek,
                "aiSummary": ai_summary,
                "articleUrl": article_url,
                "publisherId": publisher_id,
                "category": category,
                "filterTags": filter_tags,
                "topics": topics_list,
                "publishedAt": published_at_iso,
                "upvotes": upvotes,
                "downvotes": downvotes,
                "createdAt": created_at_iso,
                "updatedAt": updated_at_iso
            }
            converted_list.append(news_record)

        report = {
            "dataset_summary": {
                "total_records": total_records,
                "valid_records": valid_records,
                "invalid_records": invalid_records,
                "missing_publisher_ids": missing_publisher_ids,
                "missing_topics": missing_topics,
                "duplicate_ids": duplicate_ids_count,
                "duplicate_slugs": duplicate_slugs_count,
                "missing_required_fields": missing_required_fields_count,
                "invalid_dates": invalid_dates_count,
                "invalid_filterTags": invalid_filter_tags_count,
                "invalid_article_urls": invalid_article_urls_count
            },
            "unresolved_publishers_sample": unresolved_publishers[:20]
        }

        return converted_list, report

    def run(self, max_records: Optional[int] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Executes full conversion pipeline and exports JSON and report."""
        self.logger.info("=== STARTING NEWS SCHEMA CONVERSION PIPELINE ===")

        if not os.path.exists(self.input_path):
            alt_jsonl = self.input_path + "l"
            if os.path.exists(alt_jsonl):
                self.input_path = alt_jsonl

        raw_records = []
        with open(self.input_path, 'r', encoding='utf-8') as f:
            content = f.read().strip()
            if content.startswith('['):
                raw_records = json.loads(content)
            else:
                for line in content.splitlines():
                    if line.strip():
                        raw_records.append(json.loads(line))

        self.logger.info(f"Loaded {len(raw_records)} records from {self.input_path}.")

        if max_records:
            self.logger.info(f"Limiting conversion run to first {max_records} records for testing.")
            raw_records = raw_records[:max_records]

        converted_records, report = self.convert_records(raw_records)

        # Write output JSON
        os.makedirs(os.path.dirname(self.output_path), exist_ok=True)
        with open(self.output_path, 'w', encoding='utf-8') as f:
            json.dump(converted_records, f, indent=2, ensure_ascii=False)
        self.logger.info(f"Saved {len(converted_records)} schema-ready records to {self.output_path}.")

        # Write validation report
        os.makedirs(os.path.dirname(self.report_path), exist_ok=True)
        with open(self.report_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
        self.logger.info(f"Saved validation report to {self.report_path}.")

        return converted_records, report
