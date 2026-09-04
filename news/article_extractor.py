from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Any, List
from utils.logging_utils import setup_logger
from utils.url_utils import classify_url_type
from processing.deep_extractor import DeepArticleExtractor


class ArticleExtractor:
    def __init__(self, max_workers: int = 16):
        self.max_workers = max_workers
        self.deep_extractor = DeepArticleExtractor()
        self.logger = setup_logger("news.article_extractor")

    def extract_article(self, article: Dict[str, Any]) -> Dict[str, Any]:
        """Extracts structured metadata and body text using JSON-LD -> OpenGraph -> microdata -> Trafilatura hierarchy."""
        html = article.get("raw_html", "")
        url = article.get("final_url") or article.get("articleUrl", "")

        extracted = {}
        if html:
            extracted = self.deep_extractor.extract_article_data(html, url)

        item = dict(article)
        item["title"] = extracted.get("title") or item.get("title") or ""
        item["dek"] = extracted.get("dek") or item.get("dek") or ""
        item["author"] = extracted.get("author") or item.get("author") or ""
        item["raw_content"] = extracted.get("main_text") or html
        canonical_url = extracted.get("canonical_url") or url
        item["canonical_url"] = canonical_url

        url_type, is_article = classify_url_type(canonical_url)
        item["url_type"] = url_type
        item["is_article"] = is_article

        # Update date verification
        if extracted.get("publishedAt"):
            item["publishedAt"] = extracted["publishedAt"]
            item["date_source"] = extracted.get("date_source") or "html_meta"
            item["publication_date_verified"] = True
        elif item.get("publishedAt") and item.get("publication_date_verified"):
            pass # Keep existing verified feed date
        else:
            item["publishedAt"] = None
            item["pub_datetime"] = None
            item["date_source"] = "unverified"
            item["publication_date_verified"] = False

        return item

    def extract_all(self, articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Extracts structured content for all articles concurrently."""
        self.logger.info(f"=== EXTRACTING STRUCTURED CONTENT FOR {len(articles)} ARTICLES ===")
        results = [None] * len(articles)
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_idx = {executor.submit(self.extract_article, art): idx for idx, art in enumerate(articles)}
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                try:
                    results[idx] = future.result()
                except Exception as e:
                    self.logger.error(f"Extraction error for article index {idx}: {e}")
                    results[idx] = articles[idx]

        results = [r for r in results if r is not None]
        self.logger.info(f"Structured extraction completed for {len(results)} articles.")
        return results

