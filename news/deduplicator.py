import os
import json
import re
from difflib import SequenceMatcher
from typing import List, Dict, Any, Tuple, Set
from utils.logging_utils import setup_logger
from utils.url_utils import normalize_url
from utils.text_utils import clean_title

class MultiLevelDeduplicator:
    def __init__(self, historical_path: str = "data/historical/NEWS_SCHEMA_READY.json"):
        self.historical_path = historical_path
        self.logger = setup_logger("news.deduplicator")
        
        # Load historical article URLs and titles to prevent re-publishing
        self.historical_urls: Set[str] = set()
        self.historical_titles: Set[str] = set()
        self._load_historical_data()

    def _load_historical_data(self):
        """Loads historical published article URLs and titles into set lookup."""
        if os.path.exists(self.historical_path):
            try:
                records = json.load(open(self.historical_path, encoding='utf-8'))
                for r in records:
                    url = normalize_url(r.get("articleUrl") or "")
                    title = clean_title(r.get("title") or "").lower()
                    if url:
                        self.historical_urls.add(url)
                    if title:
                        self.historical_titles.add(title)
                self.logger.info(f"Loaded {len(self.historical_urls)} historical URLs for Level 6 deduplication.")
            except Exception as e:
                self.logger.warning(f"Could not load historical data for deduplication: {e}")

    def _headline_similarity(self, t1: str, t2: str) -> float:
        """Calculates normalized SequenceMatcher similarity ratio between two titles."""
        return SequenceMatcher(None, t1.lower(), t2.lower()).ratio()

    def deduplicate(self, articles: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Runs 6-level multi-stage deduplication pipeline."""
        self.logger.info(f"=== RUNNING MULTI-LEVEL DEDUPLICATION ON {len(articles)} ARTICLES ===")

        unique_articles: List[Dict[str, Any]] = []
        duplicate_articles: List[Dict[str, Any]] = []

        seen_exact_urls: Set[str] = set()
        seen_norm_urls: Set[str] = set()
        seen_exact_titles: Set[str] = set()
        seen_title_list: List[Tuple[str, Dict[str, Any]]] = []

        for art in articles:
            raw_url = str(art.get("articleUrl") or art.get("url") or "").strip()
            norm_url = normalize_url(raw_url)
            raw_title = str(art.get("title") or "").strip()
            clean_t = clean_title(raw_title).lower()

            # LEVEL 1: Exact URL
            if raw_url in seen_exact_urls:
                art["dedup_reason"] = "Level 1: Exact URL Duplicate"
                duplicate_articles.append(art)
                continue

            # LEVEL 2: Normalized URL
            if norm_url in seen_norm_urls:
                art["dedup_reason"] = "Level 2: Normalized URL Duplicate"
                duplicate_articles.append(art)
                continue

            # LEVEL 3: Exact Normalized Title
            if clean_t in seen_exact_titles:
                art["dedup_reason"] = "Level 3: Exact Title Duplicate"
                duplicate_articles.append(art)
                continue

            # LEVEL 6: Historical Published Dataset Match
            if norm_url in self.historical_urls or clean_t in self.historical_titles:
                art["dedup_reason"] = "Level 6: Previously Published Event/URL Match"
                duplicate_articles.append(art)
                continue

            # LEVEL 4: Near-duplicate Headline Similarity (>0.85)
            is_near_dup = False
            for prev_t, prev_art in seen_title_list:
                sim = self._headline_similarity(clean_t, prev_t)
                if sim >= 0.85:
                    art["dedup_reason"] = f"Level 4: Near-Duplicate Headline ({sim:.2f})"
                    duplicate_articles.append(art)
                    is_near_dup = True
                    break

            if is_near_dup:
                continue

            # Mark as unique candidate
            seen_exact_urls.add(raw_url)
            seen_norm_urls.add(norm_url)
            seen_exact_titles.add(clean_t)
            seen_title_list.append((clean_t, art))
            unique_articles.append(art)

        self.logger.info(f"Deduplication complete: {len(unique_articles)} unique candidates, {len(duplicate_articles)} duplicates removed.")
        return unique_articles, duplicate_articles
