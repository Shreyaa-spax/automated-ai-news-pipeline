import json
from abc import ABC, abstractmethod
from typing import Dict, Any, Optional

EXTRACTION_PROMPT = """You are extracting structured information from an AI-related company news article.

ARTICLE TITLE: {title}
ARTICLE URL: {url}
ARTICLE CONTENT: {content}

Determine:
1. company: The main company involved (or null if none).
2. company_domain: The primary domain of the company if clearly available/inferable (e.g. openai.com), or null.
3. company_type: One of ["AI startup", "Technology company", "AI research company", "Cloud company", "Chip company", "Enterprise software company", "Other"].
4. ai_topic: Short main topic of the AI news (e.g., "LLM Fine-tuning", "Autonomous Agents", "Chip Infrastructure").
5. news_type: One of ["product_launch", "funding", "acquisition", "partnership", "research", "model_release", "company_announcement", "regulation", "investment", "other"].
6. summary: Concise factual summary in 2-3 sentences.
7. key_entities: List of key entities mentioned (people, technologies, products).
8. location: Location if explicitly mentioned, or null.
9. importance: Score from 0 to 100 on significance.

Return STRICT JSON only matching this format:
{{
  "company": "string or null",
  "company_domain": "string or null",
  "company_type": "string",
  "ai_topic": "string",
  "news_type": "string",
  "summary": "string",
  "key_entities": ["string"],
  "location": "string or null",
  "importance": 85
}}
"""

class BaseLLMClient(ABC):
    @abstractmethod
    def extract_structured_news(self, title: str, content: str, url: str) -> Optional[Dict[str, Any]]:
        """Extracts structured JSON dictionary from news article."""
        pass

    def validate_and_clean_json(self, raw_response: str) -> Optional[Dict[str, Any]]:
        """Parses and validates strict JSON response from LLM."""
        if not raw_response:
            return None
        text = raw_response.strip()
        # Clean markdown codeblocks if wrapped in ```json ... ```
        if text.startswith("```"):
            lines = text.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            text = "\n".join(lines).strip()
            
        try:
            data = json.loads(text)
            required_keys = ['company', 'company_type', 'news_type', 'summary']
            if all(k in data for k in required_keys):
                return data
        except Exception:
            pass
        return None
