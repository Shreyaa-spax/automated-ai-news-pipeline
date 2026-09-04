from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Tuple, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

from utils.logging_utils import setup_logger
from ingestion.fast_fetcher import FastArticleFetcher
from crawler.source_runner import SourceRunner

class CrawlerManager:
    """Coordinator for discovering fresh AI/business news across configured news sources."""

    def __init__(self, lookback_hours: int = 48, max_workers: int = 10):
        self.lookback_hours = lookback_hours
        self.max_workers = max_workers
        self.logger = setup_logger("crawler.crawler_manager")
        self.fetcher = FastArticleFetcher(timeout=12, max_retries=2)
        self.source_runner = SourceRunner(self.fetcher)

    def discover_candidates(self, sources: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        Discovers candidates across multiple sources concurrently.
        Returns: (all_candidates, crawl_stats)
        """
        now_utc = datetime.now(timezone.utc)
        cutoff_utc = now_utc - timedelta(hours=self.lookback_hours)

        self.logger.info("============================================================")
        self.logger.info(f"CRAWLER MANAGER: DISCOVERING CANDIDATES ACROSS {len(sources)} SOURCES")
        self.logger.info(f"Lookback Threshold: {cutoff_utc.strftime('%Y-%m-%dT%H:%M:%SZ')} ({self.lookback_hours} hours)")
        self.logger.info("============================================================")

        all_candidates: List[Dict[str, Any]] = []
        successful_sources = set()
        failed_sources = set()
        source_details = []

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_src = {
                executor.submit(self.source_runner.run_source, src, cutoff_utc): src
                for src in sources
            }

            for future in as_completed(future_to_src):
                src = future_to_src[future]
                src_name = src.get('source_name', 'Unknown')
                try:
                    candidates, method_used, is_success = future.result()
                    if is_success and candidates:
                        all_candidates.extend(candidates)
                        successful_sources.add(src_name)
                        source_details.append({
                            "source_name": src_name,
                            "status": "success",
                            "candidates_found": len(candidates),
                            "method": method_used
                        })
                    else:
                        failed_sources.add(src_name)
                        source_details.append({
                            "source_name": src_name,
                            "status": "failed",
                            "candidates_found": 0,
                            "method": method_used
                        })
                except Exception as e:
                    self.logger.error(f"Unhandled error crawling source '{src_name}': {e}")
                    failed_sources.add(src_name)
                    source_details.append({
                        "source_name": src_name,
                        "status": "error",
                        "error": str(e),
                        "candidates_found": 0
                    })

        crawl_stats = {
            "sources_configured": len(sources),
            "sources_checked": len(sources),
            "sources_successful": len(successful_sources),
            "sources_failed": len(failed_sources),
            "articles_discovered": len(all_candidates),
            "lookback_hours": self.lookback_hours,
            "source_details": source_details
        }

        self.logger.info(
            f"Candidate Discovery Complete: Discovered {len(all_candidates)} candidates across {len(successful_sources)} successful sources "
            f"({len(failed_sources)} failed/empty)."
        )

        return all_candidates, crawl_stats
