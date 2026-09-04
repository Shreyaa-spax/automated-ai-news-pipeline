import os
import math
import pandas as pd
import yaml
from datetime import datetime
from utils.logging_utils import setup_logger
from processing.relevance import RelevanceEvaluator

class ArticleScorer:
    def __init__(self, settings_path: str = "config/settings.yaml"):
        with open(settings_path, 'r', encoding='utf-8') as f:
            self.settings = yaml.safe_load(f)
            
        self.dedup_path = os.path.join(self.settings['paths']['deduplicated_dir'], "deduplicated_news.csv")
        self.scored_dir = self.settings['paths']['scored_dir']
        self.output_path = os.path.join(self.scored_dir, "top_10k_news.csv")
        os.makedirs(self.scored_dir, exist_ok=True)

        self.logger = setup_logger("processing.scorer", os.path.join(self.settings['paths']['logs_dir'], "cleaning.log"))
        self.relevance_eval = RelevanceEvaluator(self.settings)
        
        self.weights = self.settings.get('scoring_weights', {
            'ai_relevance': 0.40,
            'company_relevance': 0.30,
            'freshness': 0.20,
            'source_quality': 0.10
        })
        self.quality_scores = self.settings.get('source_quality_scores', {})
        self.target_count = self.settings.get('target_count', 10000)

    def _calculate_freshness_score(self, pub_date_str: str) -> float:
        """Calculates freshness score (0-100) using exponential decay based on days since publication."""
        try:
            dt = datetime.strptime(pub_date_str, "%Y-%m-%dT%H:%M:%SZ")
            days_old = (datetime.utcnow() - dt).days
            if days_old <= 0:
                return 100.0
            # Decay formula: score = 100 * (0.95 ^ days_old)
            score = 100.0 * (0.95 ** min(days_old, 365))
            return max(10.0, score)
        except Exception:
            return 50.0

    def run(self) -> pd.DataFrame:
        self.logger.info("=== STARTING STAGE 4 & 5: RELEVANCE & SCORING ===")
        if not os.path.exists(self.dedup_path):
            self.logger.error(f"Deduplicated data file not found at {self.dedup_path}")
            return pd.DataFrame()

        df = pd.read_csv(self.dedup_path, dtype=str)
        self.logger.info(f"Loaded {len(df)} deduplicated articles for scoring")

        ai_scores = []
        company_scores = []
        freshness_scores = []
        source_quality_scores = []
        final_scores = []

        for _, row in df.iterrows():
            title = str(row.get('title', ''))
            content = str(row.get('raw_content', ''))
            pub_date = str(row.get('published_date', row.get('published_at', '')))
            source_name = str(row.get('source_name', row.get('publisher_name', '')))

            # Relevance scores
            ai_score, company_score, _ = self.relevance_eval.evaluate(title, content)
            
            # Freshness score
            fresh_score = self._calculate_freshness_score(pub_date)

            # Source quality score
            src_score = float(self.quality_scores.get(source_name, self.quality_scores.get('default', 75)))

            # Final Weighted Score
            final_s = (
                (ai_score * self.weights['ai_relevance']) +
                (company_score * self.weights['company_relevance']) +
                (fresh_score * self.weights['freshness']) +
                (src_score * self.weights['source_quality'])
            )

            ai_scores.append(round(ai_score, 2))
            company_scores.append(round(company_score, 2))
            freshness_scores.append(round(fresh_score, 2))
            source_quality_scores.append(round(src_score, 2))
            final_scores.append(round(final_s, 2))

        df['ai_relevance_score'] = ai_scores
        df['company_relevance_score'] = company_scores
        df['freshness_score'] = freshness_scores
        df['source_quality_score'] = source_quality_scores
        df['final_score'] = final_scores

        # Filter minimum relevance threshold
        df = df[(df['ai_relevance_score'] >= 15.0) & (df['company_relevance_score'] >= 5.0)]

        # Sort by final_score DESC
        df = df.sort_values(by='final_score', ascending=False).reset_index(drop=True)

        # Select top N articles
        top_df = df.head(self.target_count)

        self.logger.info(f"Scoring complete. Selected top {len(top_df)} articles out of {len(df)} candidate articles.")
        top_df.to_csv(self.output_path, index=False, encoding='utf-8')
        self.logger.info(f"Saved scored top articles to {self.output_path}")
        return top_df
