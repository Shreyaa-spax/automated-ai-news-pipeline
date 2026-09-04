import os
import time
from typing import List, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed

from utils.logging_utils import setup_logger
from ingestion.fast_fetcher import FastArticleFetcher

class ArticleFetcher:
    def __init__(self, max_workers: int = 15, timeout: int = 15):
        self.max_workers = max_workers
        self.fetcher = FastArticleFetcher(timeout=timeout, max_retries=3)
        self.logger = setup_logger("news.article_fetcher")

    def fetch_single_article(self, candidate: Dict[str, Any]) -> Dict[str, Any]:
        """Fetches full page content for a candidate article URL."""
        url = candidate.get("articleUrl") or candidate.get("url")
        res = self.fetcher.fetch_url(url)

        item = dict(candidate)
        item["final_url"] = res.get("final_url", url)
        item["http_status"] = res.get("status_code", 0)
        item["raw_html"] = res.get("html_content") or res.get("content", "")
        item["fetch_timestamp"] = time.time()
        return item

    def fetch_all(self, candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Concurrently fetches page contents for candidates."""
        self.logger.info(f"=== FETCHING PAGE CONTENTS FOR {len(candidates)} CANDIDATES ===")
        results = []

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            futures = [executor.submit(self.fetch_single_article, cand) for cand in candidates]
            for future in as_completed(futures):
                try:
                    res = future.result()
                    results.append(res)
                except Exception as e:
                    self.logger.error(f"Error fetching candidate page: {e}")

        self.logger.info(f"Fetched {len(results)} article pages.")
        return results
