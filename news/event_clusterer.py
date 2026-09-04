import re
import hashlib
from difflib import SequenceMatcher
from typing import List, Dict, Any, Set
from utils.logging_utils import setup_logger
from processing.company_extractor import CompanyExtractor

class EventClusterer:
    def __init__(self, similarity_threshold: float = 0.65):
        self.similarity_threshold = similarity_threshold
        self.company_extractor = CompanyExtractor()
        self.logger = setup_logger("news.event_clusterer")

    def _event_similarity(self, a1: Dict[str, Any], a2: Dict[str, Any]) -> float:
        """Calculates combined title and entity similarity between two articles."""
        t1 = str(a1.get("title") or "").lower()
        t2 = str(a2.get("title") or "").lower()

        # Title similarity ratio
        ratio = SequenceMatcher(None, t1, t2).ratio()

        # Check overlapping key entity/company keywords
        c1, _, _ = self.company_extractor.identify_primary_company(t1, a1.get("dek") or "")
        c2, _, _ = self.company_extractor.identify_primary_company(t2, a2.get("dek") or "")

        # If both mention the exact same company and have strong word overlap, boost similarity
        words1 = set(re.findall(r'\w+', t1))
        words2 = set(re.findall(r'\w+', t2))
        common_words = words1.intersection(words2) - {'a', 'an', 'the', 'is', 'in', 'on', 'at', 'to', 'for', 'of', 'and', 'ai'}

        if c1 and c2 and c1 == c2 and len(common_words) >= 3:
            return max(ratio, 0.75)

        return ratio

    def cluster_articles(self, articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Groups candidate articles into event clusters representing underlying real-world stories."""
        self.logger.info(f"=== CLUSTERING {len(articles)} CANDIDATE ARTICLES INTO UNDERLYING EVENT CLUSTERS ===")

        clusters: List[List[Dict[str, Any]]] = []

        for art in articles:
            matched_cluster = None
            for cl in clusters:
                # Check similarity against the lead article in cluster
                sim = self._event_similarity(art, cl[0])
                if sim >= self.similarity_threshold:
                    matched_cluster = cl
                    break

            if matched_cluster:
                matched_cluster.append(art)
            else:
                clusters.append([art])

        # Transform raw article groups into structured Event Cluster objects
        event_clusters: List[Dict[str, Any]] = []

        for idx, cl_articles in enumerate(clusters, 1):
            # Sort articles within cluster by source credibility score (descending)
            cl_articles.sort(key=lambda a: float(a.get("credibility_score", 80)), reverse=True)
            primary_article = cl_articles[0]

            # Collect publisher domains & high-credibility count
            publisher_domains: Set[str] = set()
            credible_source_count = 0

            for a in cl_articles:
                domain = str(a.get("publisher_domain") or "").lower()
                if domain:
                    publisher_domains.add(domain)
                if float(a.get("credibility_score", 80)) >= 88:
                    credible_source_count += 1

            # Extract primary company entities
            comp_name, comp_domain, comp_type = self.company_extractor.identify_primary_company(
                primary_article.get("title", ""),
                primary_article.get("dek", "")
            )

            # Generate stable event ID
            title_hash = hashlib.md5(primary_article["title"].encode('utf-8')).hexdigest()[:8]
            event_id = f"evt_{title_hash}_{idx}"

            event_cluster = {
                "event_id": event_id,
                "event_title": primary_article["title"],
                "event_summary": primary_article.get("dek") or primary_article.get("aiSummary") or primary_article["title"],
                "category": primary_article.get("category") or "industry_news",
                "entities": [comp_name] if comp_name else [],
                "company_name": comp_name,
                "company_domain": comp_domain,
                "company_type": comp_type,
                "article_count": len(cl_articles),
                "credible_source_count": max(1, credible_source_count),
                "source_diversity": len(publisher_domains),
                "best_article": primary_article,
                "supporting_articles": cl_articles[1:] if len(cl_articles) > 1 else []
            }
            event_clusters.append(event_cluster)

        self.logger.info(f"Clustering complete: Created {len(event_clusters)} distinct event clusters.")
        return event_clusters
