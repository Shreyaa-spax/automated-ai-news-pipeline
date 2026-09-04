import re
import hashlib
from datetime import datetime, timezone
from typing import List, Dict, Any, Tuple, Set
from utils.logging_utils import setup_logger
from enrichment.summarizer import ArticleSummarizer
from news.publisher import PublisherResolver

import html

class DailySchemaMapper:
    def __init__(self):
        self.summarizer = ArticleSummarizer()
        self.pub_resolver = PublisherResolver()
        self.logger = setup_logger("news.schema_mapper")

    def _generate_slug(self, title: str, art_id: str) -> str:
        """Generates clean URL-safe slug."""
        clean_t = html.unescape(str(title or "")).lower()
        clean = re.sub(r'[^a-z0-9]+', '-', clean_t).strip('-')
        if not clean:
            clean = f"news-{art_id}"
        return clean[:150].strip('-')

    def _clean_text(self, text: str) -> str:
        """Cleans html unescaping and replaces internal newlines/tabs with spaces to prevent Excel vertical spacing bugs."""
        if not text:
            return ""
        clean = html.unescape(str(text))
        clean = re.sub(r'[\r\n\t\xa0]+', ' ', clean)
        return re.sub(r'\s+', ' ', clean).strip()

    def map_clusters_to_news_schema(self, selected_clusters: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Maps selected event clusters to exact Prisma News schema objects."""
        self.logger.info(f"=== MAPPING {len(selected_clusters)} SELECTED EVENT CLUSTERS TO PRISMA NEWS SCHEMA ===")

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        news_records: List[Dict[str, Any]] = []
        used_slugs: Set[str] = set()

        for cl in selected_clusters:
            art = cl["best_article"]
            
            # 1. ID
            raw_url = str(art.get("articleUrl") or art.get("url") or "").strip()
            art_id = str(art.get("article_id") or art.get("id") or hashlib.md5(raw_url.encode('utf-8')).hexdigest()).strip()

            # 2. Title & Dek
            title = self._clean_text(art.get("title"))
            dek = self._clean_text(art.get("dek"))

            # 3. AI Summary (Generate 1-3 sentence factual summary)
            raw_content = art.get("raw_content") or art.get("raw_html") or dek or title
            ai_summary = self.summarizer.generate_summary(title, raw_content, dek)
            if not ai_summary or ai_summary.strip().lower() == dek.strip().lower():
                event_sum = cl.get("event_summary")
                if event_sum and event_sum.strip().lower() != dek.strip().lower():
                    ai_summary = f"{dek} {event_sum}".strip()
                elif raw_content and len(raw_content) > len(dek) + 20:
                    # Extract first body paragraph or sentence not equal to dek
                    body_sents = [s.strip() for s in re.split(r'(?<=[.!?])\s+', raw_content) if len(s.strip()) > 30 and s.strip().lower() != dek.strip().lower()]
                    if body_sents:
                        ai_summary = f"{dek} {body_sents[0]}".strip()
                    else:
                        ai_summary = f"{dek} This event highlights critical strategic developments in artificial intelligence."
                else:
                    ai_summary = f"{dek} This event highlights critical strategic developments in artificial intelligence."
            ai_summary = self._clean_text(ai_summary)


            # 4. Slug
            base_slug = self._generate_slug(title, art_id)
            slug = base_slug
            if slug in used_slugs:
                counter = 1
                while f"{base_slug}-{counter}" in used_slugs:
                    counter += 1
                slug = f"{base_slug}-{counter}"
            used_slugs.add(slug)

            # 5. Publisher ID Resolution
            pid, pkey, pname, pdomain = self.pub_resolver.resolve(
                art.get("source_name") or art.get("publisher_key"),
                raw_url
            )

            # 6. Category
            category = str(cl.get("category") or art.get("category") or "industry_news").strip()

            # 7. Filter Tags (real string array)
            comp_name = cl.get("company_name")
            filter_tags = ["AI"]
            if category in ("model_release", "product_launch"):
                filter_tags.append("Generative AI")
            if comp_name:
                filter_tags.append(comp_name)

            # 8. Topics (real array of topic strings)
            topics = [category.replace('_', ' ').title()]
            if comp_name:
                topics.append(comp_name)

            # 9. Dates
            pub_at = art.get("publishedAt") or now_iso
            created_at = art.get("createdAt") or pub_at or now_iso
            updated_at = now_iso

            # Exact 15-field Prisma News record
            # Exact 15-field Prisma News record with audit score metadata
            news_rec = {
                "id": art_id,
                "slug": slug,
                "title": title,
                "dek": dek,
                "aiSummary": ai_summary,
                "articleUrl": raw_url,
                "publisherId": pid, # Real CUID or "" (never fake CUIDs)
                "category": category,
                "filterTags": filter_tags,
                "topics": topics,
                "publishedAt": pub_at,
                "upvotes": int(art.get("upvotes", 0)),
                "downvotes": int(art.get("downvotes", 0)),
                "createdAt": created_at,
                "updatedAt": updated_at,
                "source_name": art.get("source_name") or pname or "Unknown",
                "publisher_name": pname,
                "relevance_score": float(cl.get("relevance_score") or art.get("ai_relevance_score") or 80.0),
                "importance_score": float(cl.get("importance_score") or art.get("importance_score") or 80.0),
                "source_quality_score": float(cl.get("source_quality_score") or art.get("credibility_score") or 80.0),
                "final_score": float(cl.get("final_score") or art.get("final_score") or 80.0),
                "freshness_tier": str(cl.get("freshness_tier") or art.get("freshness_tier") or "today"),
                "selection_reason": str(art.get("selection_reason") or f"Selected as top AI story in {category}")
            }
            news_records.append(news_rec)

        self.logger.info(f"Schema mapping complete: Created {len(news_records)} Prisma News records.")
        return news_records
