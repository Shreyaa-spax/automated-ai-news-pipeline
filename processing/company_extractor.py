import re
from typing import Dict, Any, Tuple, Optional

KNOWN_COMPANIES = {
    "openai": {
        "company": "OpenAI",
        "domain": "openai.com",
        "type": "AI model provider",
        "patterns": [r"\bopenai\b", r"\bgpt-?[45]?\b", r"\bchatgpt\b", r"\bsam altman\b"]
    },
    "anthropic": {
        "company": "Anthropic",
        "domain": "anthropic.com",
        "type": "AI startup",
        "patterns": [r"\banthropic\b", r"\bclaude\b", r"\bdario amodei\b"]
    },
    "google": {
        "company": "Google",
        "domain": "blog.google",
        "type": "Technology company",
        "patterns": [r"\bgoogle\b", r"\bgemini\b", r"\bsundar pichai\b"]
    },
    "google-deepmind": {
        "company": "Google DeepMind",
        "domain": "deepmind.google",
        "type": "AI research organization",
        "patterns": [r"\bdeepmind\b", r"\bdemis hassabis\b", r"\balphafold\b"]
    },
    "microsoft": {
        "company": "Microsoft",
        "domain": "microsoft.com",
        "type": "Cloud company",
        "patterns": [r"\bmicrosoft\b", r"\bcopilot\b", r"\bsatya nadella\b"]
    },
    "nvidia": {
        "company": "NVIDIA",
        "domain": "nvidia.com",
        "type": "Semiconductor company",
        "patterns": [r"\bnvidia\b", r"\bjensen huang\b", r"\bh100\b", r"\bblackwell\b"]
    },
    "meta": {
        "company": "Meta",
        "domain": "ai.meta.com",
        "type": "Technology company",
        "patterns": [r"\bmeta\b", r"\bllama\b", r"\bmark zuckerberg\b"]
    },
    "apple": {
        "company": "Apple",
        "domain": "apple.com",
        "type": "Technology company",
        "patterns": [r"\bapple intelligence\b", r"\bapple\b", r"\btim cook\b"]
    },
    "amazon": {
        "company": "Amazon AWS",
        "domain": "aws.amazon.com",
        "type": "Cloud company",
        "patterns": [r"\bamazon\b", r"\baws\b", r"\bbedrock\b"]
    },
    "huggingface": {
        "company": "Hugging Face",
        "domain": "huggingface.co",
        "type": "AI platform",
        "patterns": [r"\bhugging face\b", r"\bhuggingface\b"]
    },
    "perplexity": {
        "company": "Perplexity AI",
        "domain": "perplexity.ai",
        "type": "AI startup",
        "patterns": [r"\bperplexity\b", r"\baravind srinivas\b"]
    },
    "mistral": {
        "company": "Mistral AI",
        "domain": "mistral.ai",
        "type": "AI model provider",
        "patterns": [r"\bmistral\b", r"\barthur mensch\b"]
    },
    "cohere": {
        "company": "Cohere",
        "domain": "cohere.com",
        "type": "AI platform",
        "patterns": [r"\bcohere\b", r"\baidan gomez\b"]
    },
    "midjourney": {
        "company": "Midjourney",
        "domain": "midjourney.com",
        "type": "AI startup",
        "patterns": [r"\bmidjourney\b", r"\bdavid holz\b"]
    },
    "xai": {
        "company": "xAI",
        "domain": "x.ai",
        "type": "AI startup",
        "patterns": [r"\bxai\b", r"\bgrok\b", r"\belon musk\b"]
    },
    "scale-ai": {
        "company": "Scale AI",
        "domain": "scale.com",
        "type": "AI platform",
        "patterns": [r"\bscale ai\b", r"\balexandr wang\b"]
    },
    "databricks": {
        "company": "Databricks",
        "domain": "databricks.com",
        "type": "AI platform",
        "patterns": [r"\bdatabricks\b", r"\bdolly\b"]
    },
    "stability-ai": {
        "company": "Stability AI",
        "domain": "stability.ai",
        "type": "AI startup",
        "patterns": [r"\bstability ai\b", r"\bstable diffusion\b"]
    },
    "runway": {
        "company": "Runway",
        "domain": "runwayml.com",
        "type": "AI startup",
        "patterns": [r"\brunwayml\b", r"\brunway ai\b", r"\bgen-2\b", r"\bgen-3\b"]
    },
    "elevenlabs": {
        "company": "ElevenLabs",
        "domain": "elevenlabs.io",
        "type": "AI startup",
        "patterns": [r"\belevenlabs\b"]
    }
}

class CompanyExtractor:
    @staticmethod
    def identify_primary_company(title: str, dek: str = "", main_text: str = "") -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """Identifies the primary company, verified official domain, and controlled company type."""
        title_txt = str(title or "").lower()
        dek_txt = str(dek or "").lower()
        body_txt = str(main_text or "").lower()

        scores = {}

        # 1. Title matching has highest weight (10 pts per match)
        for key, info in KNOWN_COMPANIES.items():
            score = 0
            for pat in info["patterns"]:
                if re.search(pat, title_txt):
                    score += 10
                if re.search(pat, dek_txt):
                    score += 4
                if re.search(pat, body_txt[:500]):
                    score += 2

            if score > 0:
                scores[key] = score

        if not scores:
            return None, None, None

        # Get highest scoring company
        best_key = max(scores, key=scores.get)
        if scores[best_key] < 3:
            return None, None, None

        comp_info = KNOWN_COMPANIES[best_key]
        return comp_info["company"], comp_info["domain"], comp_info["type"]
