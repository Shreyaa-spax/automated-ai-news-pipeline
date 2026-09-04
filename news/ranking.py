import math
from datetime import datetime, timezone, timedelta

from typing import List, Dict, Any, Tuple
from utils.logging_utils import setup_logger

class EventRanker:
    def __init__(self,
                 target_stories: int = 25,
                 min_stories: int = 20,
                 max_stories: int = 30,
                 weights: Dict[str, float] = None):
        self.target_stories = target_stories
        self.min_stories = min_stories
        self.max_stories = max_stories
        self.logger = setup_logger("news.ranking")

        self.weights = weights or {
            "source_credibility": 0.20,
            "coverage_strength": 0.15,
            "source_diversity": 0.10,
            "company_importance": 0.15,
            "event_impact": 0.15,
            "trending_signal": 0.10,
            "recency": 0.05,
            "audience_relevance": 0.10
        }

        # Major company importance scores
        self.major_companies = {
            "openai": 1.0,
            "google": 1.0,
            "google deepmind": 1.0,
            "microsoft": 1.0,
            "nvidia": 1.0,
            "anthropic": 1.0,
            "meta": 1.0,
            "amazon": 0.9,
            "aws": 0.9,
            "apple": 0.9,
            "xai": 0.9,
            "mistral": 0.85,
            "cohere": 0.85,
            "hugging face": 0.85,
            "databricks": 0.85,
            "perplexit": 0.85,
            "groq": 0.80
        }

        # High impact categories
        self.high_impact_categories = {
            "model_release": 1.0,
            "product_launch": 0.95,
            "research": 0.90,
            "funding": 0.85,
            "acquisition": 0.85,
            "partnership": 0.80,
            "regulation": 0.85,
            "investment": 0.80,
            "company_announcement": 0.75,
            "industry_news": 0.70
        }

    def _calculate_scores(self, cluster: Dict[str, Any]) -> float:
        """Computes the 8-factor weighted importance score (0-100) for an event cluster."""
        best_art = cluster["best_article"]

        # 1. Source Credibility (0-100)
        source_cred = float(best_art.get("credibility_score", 80))

        # 2. Coverage Strength (0-100) based on weighted credible source count
        cov_strength = min(100.0, (cluster["article_count"] * 15.0) + (cluster["credible_source_count"] * 25.0))

        # 3. Source Diversity (0-100)
        div_score = min(100.0, cluster["source_diversity"] * 30.0)

        # 4. Company Importance (0-100)
        comp_name = str(cluster.get("company_name") or "").lower()
        comp_score = 70.0
        for major_c, mult in self.major_companies.items():
            if major_c in comp_name:
                comp_score = mult * 100.0
                break

        # 5. Event Impact (0-100)
        cat = str(cluster.get("category") or "").lower()
        impact_mult = self.high_impact_categories.get(cat, 0.70)
        impact_score = impact_mult * 100.0

        # 6. Trending Signal (0-100) based on multi-source coverage velocity
        trending = min(100.0, (cluster["source_diversity"] * 25.0) + (cluster["article_count"] * 10.0))

        # 7. Recency Score (0-100) based on publishedAt
        pub_dt = best_art.get("pub_datetime") or best_art.get("publishedAt")
        recency_score = 80.0
        if pub_dt:
            if isinstance(pub_dt, str):
                try:
                    pub_dt = datetime.strptime(pub_dt, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                except Exception:
                    pub_dt = None
            if isinstance(pub_dt, datetime):
                now_utc = datetime.now(timezone.utc)
                hours_old = max(0, (now_utc - pub_dt).total_seconds() / 3600.0)
                recency_score = max(0.0, 100.0 - (hours_old * 2.0))

        # 8. Genuine AI Relevance Score (0-100)
        ai_rel_score = float(best_art.get("ai_relevance_score", 80.0))

        # Weighted Sum
        importance_raw = (
            self.weights["source_credibility"] * source_cred +
            self.weights["coverage_strength"] * cov_strength +
            self.weights["source_diversity"] * div_score +
            self.weights["company_importance"] * comp_score +
            self.weights["event_impact"] * impact_score +
            self.weights["trending_signal"] * trending +
            self.weights["recency"] * recency_score +
            self.weights["audience_relevance"] * ai_rel_score
        )

        # Check if article is opinion/analysis
        rej_reason = str(best_art.get("rejection_reason") or "")
        is_opinion = "Opinion" in rej_reason or any(k in str(best_art.get("title") or "").lower() for k in ["why the next wave", "opinion", "essay", "commentary"])

        if is_opinion:
            importance_raw *= 0.60 # Heavy penalty for opinion/analysis articles

        final_importance = round(min(100.0, max(0.0, importance_raw)), 2)

        # Save score metrics on cluster and best_article
        cluster["importance_score"] = final_importance
        cluster["relevance_score"] = ai_rel_score
        cluster["source_quality_score"] = source_cred
        cluster["final_score"] = final_importance

        best_art["importance_score"] = final_importance
        best_art["source_quality_score"] = source_cred
        best_art["final_score"] = final_importance
        best_art["selection_reason"] = f"Top Ranked Story (Score: {final_importance:.1f}, Category: {cat})"

        return final_importance

    def rank_and_select(self, clusters: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Ranks event clusters prioritizing the LATEST 24 HOURS (latest_24h),
        falling back to previous 24-48h stories (fallback_24_48h) ONLY if fewer than min_stories are available.
        """
        self.logger.info(f"=== SCORING & RANKING {len(clusters)} EVENT CLUSTERS (LATEST 24H PRIORITIZED) ===")
        now_utc = datetime.now(timezone.utc)
        cutoff_24h = now_utc - timedelta(hours=24)

        for cl in clusters:
            self._calculate_scores(cl)
            best_art = cl["best_article"]
            pub_dt = best_art.get("pub_datetime") or best_art.get("publishedAt")
            if pub_dt:
                if isinstance(pub_dt, str):
                    try:
                        pub_dt = datetime.strptime(pub_dt, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                    except Exception:
                        pub_dt = None

            if isinstance(pub_dt, datetime) and pub_dt >= cutoff_24h:
                cl["freshness_tier"] = "latest_24h"
                best_art["freshness_tier"] = "latest_24h"
            else:
                cl["freshness_tier"] = "fallback_24_48h"
                best_art["freshness_tier"] = "fallback_24_48h"

        # Sort all clusters by importance score descending
        ranked_clusters = sorted(clusters, key=lambda c: c["importance_score"], reverse=True)

        latest_24h_clusters = [c for c in ranked_clusters if c.get("freshness_tier") == "latest_24h"]
        fallback_clusters = [c for c in ranked_clusters if c.get("freshness_tier") == "fallback_24_48h"]

        selected_clusters: List[Dict[str, Any]] = []
        company_counts: Dict[str, int] = {}
        category_counts: Dict[str, int] = {}

        max_per_company = 4
        max_per_category = 8

        # 1. Primary Pass: Select top stories from LATEST 24H pool
        for cl in latest_24h_clusters:
            if len(selected_clusters) >= self.max_stories:
                break

            if cl.get("importance_score", 0) < 50.0:
                continue

            comp = str(cl.get("company_name") or "other").lower()
            cat = str(cl.get("category") or "other").lower()

            c_count = company_counts.get(comp, 0)
            cat_count = category_counts.get(cat, 0)

            if c_count >= max_per_company and len(selected_clusters) >= 15:
                continue
            if cat_count >= max_per_category and len(selected_clusters) >= 15:
                continue

            selected_clusters.append(cl)
            company_counts[comp] = c_count + 1
            category_counts[cat] = cat_count + 1

        latest_24h_selected_count = len(selected_clusters)
        self.logger.info(f"Primary Pass (Latest 24h): Selected {latest_24h_selected_count} stories from 24h pool.")

        # 2. Fallback Pass: ONLY if fewer than min_stories high-quality stories from 24h pool, top up with 24-48h fallback stories
        if len(selected_clusters) < self.min_stories:
            self.logger.info(f"Fallback Pass: Selected {latest_24h_selected_count} 24h stories (< {self.min_stories}). Topping up with fallback 24-48h stories...")

            for cl in fallback_clusters:
                if len(selected_clusters) >= self.max_stories:
                    break

                if cl.get("importance_score", 0) < 50.0:
                    continue

                comp = str(cl.get("company_name") or "other").lower()
                cat = str(cl.get("category") or "other").lower()

                c_count = company_counts.get(comp, 0)
                cat_count = category_counts.get(cat, 0)

                if c_count >= max_per_company and len(selected_clusters) >= 15:
                    continue
                if cat_count >= max_per_category and len(selected_clusters) >= 15:
                    continue

                selected_clusters.append(cl)
                company_counts[comp] = c_count + 1
                category_counts[cat] = cat_count + 1

        fallback_selected_count = len(selected_clusters) - latest_24h_selected_count
        self.logger.info(f"Selection complete: {latest_24h_selected_count} Latest 24h, {fallback_selected_count} Fallback 24-48h (Total: {len(selected_clusters)}).")

        return selected_clusters, ranked_clusters

