import os
import pandas as pd
from typing import List, Dict, Any
from utils.logging_utils import setup_logger

class SourceRegistry:
    def __init__(self, registry_path: str = "config/news_sources.csv"):
        self.registry_path = registry_path
        self.logger = setup_logger("news.source_registry")

    def load_sources(self, enabled_only: bool = True) -> List[Dict[str, Any]]:
        """Loads and returns verified sources from the registry CSV."""
        if not os.path.exists(self.registry_path):
            self.logger.error(f"Source registry file not found at {self.registry_path}")
            return []

        df = pd.read_csv(self.registry_path)
        if enabled_only and 'enabled' in df.columns:
            df = df[df['enabled'] == True]

        sources = df.to_dict('records')
        self.logger.info(f"Loaded {len(sources)} active sources from {self.registry_path}.")
        return sources

    def get_test_sources(self, limit: int = 8) -> List[Dict[str, Any]]:
        """Returns a small subset of high-credibility sources for test mode."""
        sources = self.load_sources(enabled_only=True)
        # Sort by credibility score descending
        sorted_sources = sorted(sources, key=lambda x: float(x.get('credibility_score', 80)), reverse=True)
        return sorted_sources[:limit]
