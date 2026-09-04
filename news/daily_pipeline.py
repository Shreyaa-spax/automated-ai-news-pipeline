import os
import sys
import json
import time
import yaml
import argparse
import pandas as pd
from datetime import datetime, timezone, timedelta

from typing import List, Dict, Any

from utils.logging_utils import setup_logger
from news.source_registry import SourceRegistry
from news.source_fetcher import SourceFetcher
from news.article_fetcher import ArticleFetcher
from news.article_extractor import ArticleExtractor
from news.article_cleaner import ArticleCleaner
from news.relevance_filter import DailyRelevanceFilter
from news.deduplicator import MultiLevelDeduplicator
from news.event_clusterer import EventClusterer
from news.ranking import EventRanker
from news.schema_mapper import DailySchemaMapper
from crawler.crawler_manager import CrawlerManager
from processing.models.news_model import validate_news_batch

class DailyNewsPipeline:
    def __init__(self, config_path: str = "config/news_settings.yaml", is_test_mode: bool = False, is_dry_run: bool = False):
        self.is_test_mode = is_test_mode
        self.is_dry_run = is_dry_run
        self.logger = setup_logger("news.daily_pipeline")

        # Load configuration
        if os.path.exists(config_path):
            with open(config_path, 'r', encoding='utf-8') as f:
                self.config = yaml.safe_load(f)
        else:
            self.config = {
                "lookback": {"lookback_hours": 48, "min_stories": 20, "max_stories": 30, "target_stories": 25},
                "paths": {
                    "daily_base_dir": "data/daily",
                    "raw_candidates_dir": "data/daily/raw_candidates",
                    "processed_dir": "data/daily/processed",
                    "clusters_dir": "data/daily/clusters",
                    "ranked_dir": "data/daily/ranked",
                    "final_dir": "data/daily/final"
                }
            }

        # Setup paths
        self.paths = self.config.get("paths", {})
        for key, p in self.paths.items():
            if "dir" in key:
                os.makedirs(p, exist_ok=True)

        lookback_cfg = self.config.get("lookback", {})
        self.lookback_hours = lookback_cfg.get("lookback_hours", 48)
        self.target_stories = lookback_cfg.get("target_stories", 25)
        self.min_stories = lookback_cfg.get("min_stories", 20)
        self.max_stories = lookback_cfg.get("max_stories", 30)

        # Initialize sub-modules
        self.registry = SourceRegistry(self.paths.get("sources_registry", "config/news_sources.csv"))
        self.crawler_manager = CrawlerManager(lookback_hours=self.lookback_hours)
        self.source_fetcher = SourceFetcher(lookback_hours=self.lookback_hours)
        self.article_fetcher = ArticleFetcher()
        self.article_extractor = ArticleExtractor()
        self.article_cleaner = ArticleCleaner()
        self.relevance_filter = DailyRelevanceFilter()
        self.deduplicator = MultiLevelDeduplicator()
        self.event_clusterer = EventClusterer()
        self.event_ranker = EventRanker(
            target_stories=self.target_stories,
            min_stories=self.min_stories,
            max_stories=self.max_stories,
            weights=self.config.get("scoring_weights")
        )
        self.schema_mapper = DailySchemaMapper()

    def run(self) -> Dict[str, Any]:
        """Executes the daily news ingestion, event clustering, ranking, Pydantic validation, and publication selection pipeline."""
        run_start = datetime.now(timezone.utc)
        start_time_str = run_start.strftime("%Y-%m-%dT%H:%M:%SZ")

        self.logger.info("============================================================")
        self.logger.info(f"STARTING DAILY AI NEWS INGESTION PIPELINE (TEST_MODE={self.is_test_mode}, DRY_RUN={self.is_dry_run})")
        self.logger.info(f"Run Timestamp: {start_time_str} | Lookback: {self.lookback_hours} hours")
        self.logger.info("============================================================")

        errors: List[str] = []

        # 1. Source Selection
        if self.is_test_mode:
            sources = self.registry.get_test_sources(limit=8)
            self.logger.info(f"[TEST MODE] Loaded {len(sources)} test sources.")
        else:
            sources = self.registry.load_sources(enabled_only=True)
            self.logger.info(f"Loaded {len(sources)} enabled sources.")

        # 2. Candidate Discovery & Date Filtering (24-48 hours)
        self.logger.info("--- Stage 1: Candidate Discovery & Date Lookback Filter ---")
        raw_candidates, crawl_stats = self.crawler_manager.discover_candidates(sources)

        # Checkpoint raw candidates
        raw_path = os.path.join(self.paths.get("raw_candidates_dir", "data/daily/raw_candidates"), "raw_candidates.json")
        with open(raw_path, 'w', encoding='utf-8') as f:
            json.dump(raw_candidates, f, indent=2, ensure_ascii=False, default=str)

        if not raw_candidates:
            self.logger.warning("No candidate articles discovered within the lookback window!")
            return self._generate_report(start_time_str, sources, [], [], [], [], [], errors, crawl_stats=crawl_stats)

        # 3. Article Fetching & Extraction
        self.logger.info("--- Stage 2: Page Fetching & Structured Article Extraction ---")
        if self.is_test_mode:
            raw_candidates = raw_candidates[:20]

        fetched_candidates = self.article_fetcher.fetch_all(raw_candidates)
        extracted_candidates = self.article_extractor.extract_all(fetched_candidates)

        # Checkpoint processed articles
        proc_path = os.path.join(self.paths.get("processed_dir", "data/daily/processed"), "processed_articles.json")
        with open(proc_path, 'w', encoding='utf-8') as f:
            json.dump(extracted_candidates, f, indent=2, ensure_ascii=False, default=str)

        # 4. Quality & Contextual Bot Page Filter
        self.logger.info("--- Stage 3: Quality & Bot/Challenge Page Filter ---")
        valid_articles, rejected_articles = self.article_cleaner.clean_articles(extracted_candidates)

        # 5. AI & Business Relevance Filter
        self.logger.info("--- Stage 4: AI & Business Relevance Filter ---")
        relevant_articles, irrelevant_articles = self.relevance_filter.filter_articles(valid_articles)

        # 6. Multi-Level Deduplication
        self.logger.info("--- Stage 5: Multi-Level Deduplication ---")
        unique_articles, duplicate_articles = self.deduplicator.deduplicate(relevant_articles)

        # 7. Event Clustering (Group into underlying real-world stories)
        self.logger.info("--- Stage 6: Event Clustering ---")
        event_clusters = self.event_clusterer.cluster_articles(unique_articles)

        # Checkpoint clusters
        cluster_path = os.path.join(self.paths.get("clusters_dir", "data/daily/clusters"), "event_clusters.json")
        with open(cluster_path, 'w', encoding='utf-8') as f:
            json.dump(event_clusters, f, indent=2, ensure_ascii=False, default=str)

        # 8. Scoring, Ranking & Diversity-Balanced Selection (Top 20-30 stories)
        self.logger.info("--- Stage 7: Event Importance Scoring & Diversity Ranking ---")
        selected_clusters, ranked_clusters = self.event_ranker.rank_and_select(event_clusters)

        # Checkpoint ranked
        ranked_path = os.path.join(self.paths.get("ranked_dir", "data/daily/ranked"), "ranked_events.json")
        with open(ranked_path, 'w', encoding='utf-8') as f:
            json.dump(ranked_clusters, f, indent=2, ensure_ascii=False, default=str)

        # 9. Prisma News Schema Mapping
        self.logger.info("--- Stage 8: Prisma News Schema Mapping ---")
        unvalidated_stories = self.schema_mapper.map_clusters_to_news_schema(selected_clusters)

        # 10. Pydantic Automated Data Validation Layer
        self.logger.info("--- Stage 9: Pydantic Automated Data Validation Layer ---")
        val_res = validate_news_batch(unvalidated_stories, check_publisher_db=False)
        selected_stories = val_res["valid_records"]
        pydantic_valid_cnt = val_res["pydantic_valid_count"]
        pydantic_invalid_cnt = val_res["pydantic_invalid_count"]
        rejected_pydantic_records = val_res["rejected_records"]

        final_dir = self.paths.get("final_dir", "data/daily/final")
        os.makedirs(final_dir, exist_ok=True)
        val_report_out = os.path.join(final_dir, "validation_report.json")
        with open(val_report_out, 'w', encoding='utf-8') as f:
            json.dump({
                "run_timestamp": start_time_str,
                "total_final_candidates": len(unvalidated_stories),
                "pydantic_valid": pydantic_valid_cnt,
                "pydantic_invalid": pydantic_invalid_cnt,
                "rejected_records": rejected_pydantic_records
            }, f, indent=2, ensure_ascii=False)

        self.logger.info(f"Pydantic Validation Complete: {pydantic_valid_cnt} valid, {pydantic_invalid_cnt} invalid.")

        # 11. Dual Database Sync (News DB & Analytics DB)
        db_inserted = 0
        db_updated = 0
        db_skipped = 0

        db_news_url = os.getenv("DATABASE_URL_NEWS") or os.getenv("DATABASE_URL")
        db_analytics_url = os.getenv("DATABASE_URL_ANALYTICS") or os.getenv("DATABASE_URL")

        if self.is_dry_run:
            self.logger.info("--- Stage 10: Dual PostgreSQL Database Sync [SKIPPED (DRY RUN)] ---")
        else:
            # 10A. Sync Database 1: News Database
            if db_news_url:
                self.logger.info("--- Stage 10A: Database 1 (News DB) Sync ---")
                try:
                    import psycopg2
                    conn1 = psycopg2.connect(db_news_url)
                    cursor1 = conn1.cursor()

                    for story in selected_stories:
                        cursor1.execute('SELECT id FROM "News" WHERE id = %s OR "articleUrl" = %s;', (story["id"], story["articleUrl"]))
                        existing = cursor1.fetchone()
                        if existing:
                            db_skipped += 1
                        else:
                            cursor1.execute('''
                                INSERT INTO "News" (
                                    id, slug, title, dek, "aiSummary", "articleUrl", "publisherId",
                                    category, "filterTags", topics, "publishedAt", upvotes, downvotes, "createdAt", "updatedAt"
                                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                            ''', (
                                story["id"], story["slug"], story["title"], story["dek"], story["aiSummary"],
                                story["articleUrl"], story["publisherId"] or None, story["category"],
                                story["filterTags"], story["topics"], story["publishedAt"],
                                story["upvotes"], story["downvotes"], story["createdAt"], story["updatedAt"]
                            ))
                            db_inserted += 1

                    conn1.commit()
                    conn1.close()
                    self.logger.info(f"Database 1 (News DB) Sync Complete: {db_inserted} inserted, {db_skipped} skipped.")
                except Exception as e:
                    err_msg = f"Database 1 (News DB) Sync Failed: {e}"
                    self.logger.error(err_msg)
                    errors.append(err_msg)

            # 10B. Sync Database 2: Analytics Database
            if db_analytics_url:
                self.logger.info("--- Stage 10B: Database 2 (Analytics DB) Sync ---")
                try:
                    import psycopg2
                    import uuid
                    conn2 = psycopg2.connect(db_analytics_url)
                    cursor2 = conn2.cursor()

                    run_id = f"run_{run_start.strftime('%Y%m%d_%H%M%S')}_{str(uuid.uuid4())[:8]}"

                    cursor2.execute('''
                        INSERT INTO "DailyPipelineRun" (
                            id, "runTimestamp", "lookbackHours", "sourcesConfigured", "sourcesSuccessful",
                            "sourcesFailed", "articlesDiscovered", "articlesExtracted", "validArticles",
                            "articlesRejected", "articlesDeduplicated", "eventClustersCount", "selectedStoryCount",
                            "pydanticValid", "pydanticInvalid", "dbInsertedNews", "dbSkippedNews", errors
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    ''', (
                        run_id, start_time_str, self.lookback_hours, len(sources),
                        crawl_stats.get("sources_successful", 0), crawl_stats.get("sources_failed", 0),
                        len(raw_candidates), len(extracted_candidates), len(valid_articles),
                        len(rejected_articles), len(duplicate_articles), len(event_clusters),
                        len(selected_stories), pydantic_valid_cnt, pydantic_invalid_cnt,
                        db_inserted, db_skipped, errors
                    ))

                    for art in rejected_articles:
                        audit_id = f"audit_{str(uuid.uuid4())[:12]}"
                        cursor2.execute('''
                            INSERT INTO "RejectedArticleAudit" (id, "runTimestamp", title, source, "rejectionReason")
                            VALUES (%s, %s, %s, %s, %s);
                        ''', (
                            audit_id, start_time_str, str(art.get("title", ""))[:255],
                            str(art.get("source_name", "Unknown")),
                            str(art.get("rejection_reason") or "Quality Check Failed")
                        ))

                    conn2.commit()
                    conn2.close()
                    self.logger.info("Database 2 (Analytics DB) Sync Complete.")
                except Exception as e:
                    err_msg = f"Database 2 (Analytics DB) Sync Failed: {e}"
                    self.logger.error(err_msg)
                    errors.append(err_msg)



        # 11. Save Final Daily Outputs & Audits
        final_dir = self.paths.get("final_dir", "data/daily/final")
        os.makedirs(final_dir, exist_ok=True)

        json_out = os.path.join(final_dir, "selected_stories.json")
        csv_out = os.path.join(final_dir, "selected_stories.csv")
        clusters_out = os.path.join(final_dir, "event_clusters.json")
        selection_audit_out = os.path.join(final_dir, "selection_audit.json")
        rejected_audit_out = os.path.join(final_dir, "rejected_audit.json")

        with open(json_out, 'w', encoding='utf-8') as f:
            json.dump(selected_stories, f, indent=2, ensure_ascii=False)

        try:
            df_out = pd.DataFrame(selected_stories)
            if not df_out.empty:
                df_out.to_csv(csv_out, index=False, encoding='utf-8')
        except Exception as e:
            self.logger.warning(f"Could not write CSV output to {csv_out} (file locked or open): {e}")

        with open(clusters_out, 'w', encoding='utf-8') as f:
            json.dump(selected_clusters, f, indent=2, ensure_ascii=False, default=str)

        # Build selection_audit.json
        selection_audit = [
            {
                "title": s.get("title", ""),
                "source": s.get("source_name") or s.get("publisher_name") or "Unknown",
                "publishedAt": s.get("publishedAt", ""),
                "relevance_score": float(s.get("relevance_score", 80.0)),
                "importance_score": float(s.get("importance_score", 80.0)),
                "source_quality_score": float(s.get("source_quality_score", 80.0)),
                "final_score": float(s.get("final_score", 80.0)),
                "selection_reason": str(s.get("selection_reason") or "Top Selected AI Story")
            }
            for s in selected_stories
        ]
        with open(selection_audit_out, 'w', encoding='utf-8') as f:
            json.dump(selection_audit, f, indent=2, ensure_ascii=False)

        # Build rejected_audit.json
        rejected_audit = []
        for art in rejected_articles:
            rejected_audit.append({
                "title": art.get("title", ""),
                "source": art.get("source_name", "Unknown"),
                "rejection_reason": art.get("rejection_reason") or "Rejected: Article Quality Check Failed"
            })
        for art in irrelevant_articles:
            rejected_audit.append({
                "title": art.get("title", ""),
                "source": art.get("source_name", "Unknown"),
                "rejection_reason": art.get("rejection_reason") or "Rejected: Non-AI or irrelevant content"
            })
        for art in duplicate_articles:
            rejected_audit.append({
                "title": art.get("title", ""),
                "source": art.get("source_name", "Unknown"),
                "rejection_reason": art.get("dedup_reason") or "Rejected: Duplicate Story"
            })

        with open(rejected_audit_out, 'w', encoding='utf-8') as f:
            json.dump(rejected_audit, f, indent=2, ensure_ascii=False)

        self.logger.info(f"Saved final outputs & audits to {final_dir}")

        # Compute 24h vs Fallback and Date Validation metrics
        now_utc = datetime.now(timezone.utc)
        cutoff_24h = now_utc - timedelta(hours=24)

        def is_within_24h(item):
            if not isinstance(item, dict):
                return False
            pub_str = (
                item.get("published_at") or 
                item.get("publishedAt") or 
                item.get("pub_datetime") or 
                item.get("published") or 
                item.get("pubDate") or 
                item.get("date")
            )
            if not pub_str:
                return False
            if isinstance(pub_str, datetime):
                dt = pub_str
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt >= cutoff_24h

            pub_str_s = str(pub_str).strip()
            try:
                cleaned = pub_str_s.replace("Z", "+00:00")
                dt = datetime.fromisoformat(cleaned)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt >= cutoff_24h
            except Exception:
                pass

            for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    dt = datetime.strptime(pub_str_s.split(".")[0], fmt)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    return dt >= cutoff_24h
                except Exception:
                    pass
            return False

        # Date source distribution across extracted candidates
        date_source_distribution: Dict[str, int] = {}
        for art in extracted_candidates:
            d_src = str(art.get("date_source") or "unverified")
            date_source_distribution[d_src] = date_source_distribution.get(d_src, 0) + 1

        # Validation failure breakdowns
        invalid_article_pages = sum(
            1 for a in rejected_articles
            if "invalid_article_page" in str(a.get("verification_reason", "")) or not a.get("is_article", True)
        )
        unverified_publication_dates = sum(
            1 for a in rejected_articles
            if "unverified_publication_date" in str(a.get("verification_reason", "")) or not a.get("publication_date_verified", True)
        )
        publication_dates_rejected = unverified_publication_dates

        candidates_24h_cnt = sum(1 for c in raw_candidates if is_within_24h(c))
        fallback_candidates_cnt = len(raw_candidates) - candidates_24h_cnt

        valid_24h_cnt = sum(1 for a in valid_articles if is_within_24h(a))
        fallback_articles_verified = len(valid_articles) - valid_24h_cnt

        relevant_24h_cnt = sum(1 for a in relevant_articles if is_within_24h(a))
        clusters_24h_cnt = sum(1 for cl in event_clusters if cl.get("freshness_tier") == "latest_24h" or is_within_24h(cl.get("best_article", {})))

        selected_24h_cnt = sum(1 for s in selected_stories if s.get("freshness_tier") == "latest_24h" or is_within_24h(s))
        fallback_selected_cnt = len(selected_stories) - selected_24h_cnt

        succ_count = crawl_stats.get("sources_successful", len(sources)) if isinstance(crawl_stats, dict) else len({c.get("source_name") for c in raw_candidates if c.get("source_name")})
        fail_count = crawl_stats.get("sources_failed", max(0, len(sources) - succ_count)) if isinstance(crawl_stats, dict) else max(0, len(sources) - succ_count)

        # 12. Print Metric Summary to Console
        print("\n============================================================")
        print("=== DAILY AI NEWS PIPELINE METRIC SUMMARY (24H LOOKBACK) ===")
        print(f"Sources configured: {len(sources)}")
        print(f"Sources enabled: {len(sources)}")
        print(f"Sources successfully fetched: {succ_count}")
        print(f"Sources failed: {fail_count}")
        print(f"Articles discovered: {len(raw_candidates)}")
        print(f"Articles extracted: {len(extracted_candidates)}")
        print(f"Valid articles: {len(valid_articles)}")
        print(f"AI/business relevant: {len(relevant_articles)}")
        print(f"Duplicates removed: {len(duplicate_articles)}")
        print(f"Event clusters: {len(event_clusters)}")
        print(f"Final selected: {len(selected_stories)}")
        print("------------------------------------------------------------")
        print(f"24h candidates: {candidates_24h_cnt}")
        print(f"24h valid: {valid_24h_cnt}")
        print(f"24h relevant: {relevant_24h_cnt}")
        print(f"24h relevant event clusters: {clusters_24h_cnt}")
        print(f"24h selected: {selected_24h_cnt}")
        print(f"Fallback candidates: {fallback_candidates_cnt}")
        print(f"Fallback selected: {fallback_selected_cnt}")
        print(f"Pydantic valid: {pydantic_valid_cnt}")
        print(f"Pydantic invalid: {pydantic_invalid_cnt}")
        print("------------------------------------------------------------")
        print(f"Invalid article pages rejected: {invalid_article_pages}")
        print(f"Unverified publication dates rejected: {unverified_publication_dates}")
        print(f"Date source distribution: {json.dumps(date_source_distribution)}")
        print("============================================================\n")

        # 13. Generate Daily Summary Report
        report = self._generate_report(
            start_time_str, sources, raw_candidates, extracted_candidates,
            valid_articles, rejected_articles, duplicate_articles, selected_stories, errors,
            db_inserted=db_inserted, db_updated=db_updated, db_skipped=db_skipped,
            event_clusters_count=len(event_clusters), crawl_stats=crawl_stats,
            candidates_24h=candidates_24h_cnt,
            valid_24h=valid_24h_cnt,
            relevant_24h=relevant_24h_cnt,
            clusters_24h=clusters_24h_cnt,
            selected_24h=selected_24h_cnt,
            fallback_candidates=fallback_candidates_cnt,
            fallback_selected=fallback_selected_cnt,
            invalid_article_pages=invalid_article_pages,
            unverified_publication_dates=unverified_publication_dates,
            publication_dates_rejected=publication_dates_rejected,
            date_source_distribution=date_source_distribution,
            pydantic_valid=pydantic_valid_cnt,
            pydantic_invalid=pydantic_invalid_cnt
        )

        return report

    def _generate_report(self, start_time: str, sources: List[Dict[str, Any]],
                         raw_candidates: List[Dict[str, Any]], extracted_candidates: List[Dict[str, Any]],
                         valid_articles: List[Dict[str, Any]], rejected_articles: List[Dict[str, Any]],
                         duplicate_articles: List[Dict[str, Any]], selected_stories: List[Dict[str, Any]],
                         errors: List[str], db_inserted: int = 0, db_updated: int = 0, db_skipped: int = 0,
                         event_clusters_count: int = 0, crawl_stats: Dict[str, Any] = None,
                         candidates_24h: int = 0, valid_24h: int = 0, relevant_24h: int = 0,
                         clusters_24h: int = 0, selected_24h: int = 0,
                         fallback_candidates: int = 0, fallback_selected: int = 0,
                         invalid_article_pages: int = 0, unverified_publication_dates: int = 0,
                         publication_dates_rejected: int = 0,
                         date_source_distribution: Dict[str, int] = None,
                         pydantic_valid: int = 0, pydantic_invalid: int = 0) -> Dict[str, Any]:
        """Generates comprehensive daily report JSON."""
        report_path = os.path.join(self.paths.get("final_dir", "data/daily/final"), "daily_report.json")
        crawl_stats = crawl_stats or {}
        date_source_distribution = date_source_distribution or {}

        report = {
            "run_timestamp": start_time,
            "test_mode": self.is_test_mode,
            "dry_run": self.is_dry_run,
            "lookback_hours": self.lookback_hours,
            "primary_lookback_hours": 24,
            "sources_configured": len(sources),
            "sources_enabled": len(sources),
            "sources_checked": len(sources),
            "sources_successful": crawl_stats.get("sources_successful", len({c.get("source_name") for c in raw_candidates if c.get("source_name")})),
            "sources_failed": crawl_stats.get("sources_failed", max(0, len(sources) - len({c.get("source_name") for c in raw_candidates if c.get("source_name")}))),
            "articles_discovered": len(raw_candidates),
            "candidates_24h": candidates_24h,
            "valid_24h": valid_24h,
            "relevant_24h": relevant_24h,
            "clusters_24h": clusters_24h,
            "selected_24h": selected_24h,
            "fallback_candidates": fallback_candidates,
            "fallback_selected": fallback_selected,
            "invalid_article_pages": invalid_article_pages,
            "unverified_publication_dates": unverified_publication_dates,
            "publication_dates_rejected": publication_dates_rejected,
            "date_source_distribution": date_source_distribution,
            "pydantic_valid": pydantic_valid,
            "pydantic_invalid": pydantic_invalid,
            "articles_extracted": len(extracted_candidates),
            "valid_articles": len(valid_articles),
            "articles_rejected": len(rejected_articles),
            "articles_deduplicated": len(duplicate_articles),
            "event_clusters_count": event_clusters_count,
            "selected_story_count": len(selected_stories),
            "selected_story_ids": [s["id"] for s in selected_stories],
            "database_sync": {
                "inserted": db_inserted,
                "updated": db_updated,
                "skipped": db_skipped
            },
            "errors": errors,
            "source_details": crawl_stats.get("source_details", [])
        }



        with open(report_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=2, ensure_ascii=False)

        self.logger.info(f"Saved daily report to {report_path}")
        return report

def main():
    parser = argparse.ArgumentParser(description="Automated Daily AI/Business News Ingestion Pipeline")
    parser.add_argument("--test", action="store_true", help="Run test mode on a small subset of sources")
    parser.add_argument("--config", type=str, default="config/news_settings.yaml", help="Path to config settings YAML")
    args = parser.parse_args()

    pipeline = DailyNewsPipeline(config_path=args.config, is_test_mode=args.test)
    pipeline.run()

if __name__ == "__main__":
    main()
