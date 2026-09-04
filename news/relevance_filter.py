from typing import List, Dict, Any, Tuple
from utils.logging_utils import setup_logger
from processing.relevance import RelevanceEvaluator

class DailyRelevanceFilter:
    def __init__(self):
        self.evaluator = RelevanceEvaluator()
        self.logger = setup_logger("news.relevance_filter")

    def filter_articles(self, articles: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Filters articles for strong AI/business relevance."""
        self.logger.info(f"=== EVALUATING AI & BUSINESS RELEVANCE FOR {len(articles)} ARTICLES ===")
        relevant = []
        irrelevant = []

        for art in articles:
            title = art.get("title", "")
            content = art.get("dek") or art.get("raw_content") or ""
            res = self.evaluator.evaluate(title, content)
            
            if len(res) == 4:
                ai_score, comp_score, is_rel, reason = res
            else:
                ai_score, comp_score, is_rel = res[:3]
                reason = "Passed" if is_rel else "Rejected"

            art["ai_relevance_score"] = ai_score
            art["company_relevance_score"] = comp_score
            art["audience_relevance_score"] = max(0.5, round((ai_score + comp_score) / 200.0, 2))
            art["rejection_reason"] = reason

            if is_rel:
                relevant.append(art)
            else:
                self.logger.info(f"Rejected: '{title[:50]}...' -> Reason: {reason}")
                irrelevant.append(art)

        self.logger.info(f"Relevance filter complete: {len(relevant)} relevant, {len(irrelevant)} rejected.")
        return relevant, irrelevant
