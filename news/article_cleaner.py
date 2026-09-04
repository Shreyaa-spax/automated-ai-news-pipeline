from typing import List, Dict, Any, Tuple
from utils.logging_utils import setup_logger
from processing.article_validator import ArticleValidator

class ArticleCleaner:
    def __init__(self):
        self.validator = ArticleValidator()
        self.logger = setup_logger("news.article_cleaner")

    def clean_articles(self, articles: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Validates pages and filters out bot challenges, CAPTCHAs, 404s, and non-article pages."""
        self.logger.info(f"=== RUNNING ARTICLE QUALITY CHECK ON {len(articles)} ARTICLES ===")
        valid_articles = []
        rejected_articles = []

        for art in articles:
            title = art.get("title", "")
            url = art.get("final_url") or art.get("articleUrl", "")
            content = art.get("raw_content") or art.get("raw_html") or ""
            dek = art.get("dek", "")

            is_date_verified = bool(art.get("publication_date_verified") and art.get("publishedAt"))
            is_valid, reason = self.validator.is_valid_article(
                title=title,
                url=url,
                content=content,
                dek=dek,
                publication_date_verified=is_date_verified
            )
            
            art["is_article"] = not ("invalid_article_page" in reason or art.get("url_type") == "homepage")
            art["publication_date_verified"] = is_date_verified
            art["content_verified"] = is_valid
            art["verification_status"] = "VALID" if is_valid else "REJECTED"
            art["verification_reason"] = reason

            if is_valid:
                valid_articles.append(art)
            else:
                rejected_articles.append(art)

        self.logger.info(f"Quality check complete: {len(valid_articles)} valid, {len(rejected_articles)} rejected.")
        return valid_articles, rejected_articles

