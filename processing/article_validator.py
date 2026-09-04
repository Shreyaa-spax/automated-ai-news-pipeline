import re
from typing import Tuple
from utils.url_utils import is_valid_url, classify_url_type

BOT_PROTECTION_PATTERNS = [
    r"performing\s+security\s+verification",
    r"security\s+service\s+to\s+protect\s+against\s+malicious\s+bots",
    r"this\s+page\s+is\s+displayed\s+while\s+the\s+website\s+verifies",
    r"verifi(es|cation)?\s+(you\s+are\s+)?not\s+a\s+bot",
    r"enable\s+javascript\s+(and|&)\s+cookies",
    r"verify\s+you\s+are\s+human",
    r"just\s+a\s+moment",
    r"attention\s+required",
    r"cloudflare",
    r"incapsula",
    r"akamai\s+bot",
    r"ddos-guard",
    r"security\s+check\s+to\s+access",
    r"ray\s+id:",
    r"checking\s+your\s+browser"
]

COOKIE_CONSENT_PATTERNS = [
    r"your\s+choice\s+regarding\s+cookies",
    r"cookie\s*policy",
    r"privacy\s*settings",
    r"privacy\s*policy",
    r"terms\s*of\s*(service|use)",
    r"manage\s*preferences",
    r"accept\s*(all\s*)?cookies",
    r"we\s*use\s*cookies",
    r"gdpr\s*consent",
    r"site\s*cookie\s*notice"
]

AUTH_ERROR_PATTERNS = [
    r"\bsign\s*in\b",
    r"\blog\s*in\b",
    r"\bsubscribe\s*to\b",
    r"\baccess\s*denied\b",
    r"\bforbidden\b",
    r"\bcaptcha\b",
    r"\b404\s*not\s*found\b",
    r"\bpage\s*not\s*found\b",
    r"\berror\s*404\b",
    r"\bserver\s*error\b"
]

GENERIC_NAV_TITLES = {
    "home", "news", "blog", "articles", "about us", "contact us",
    "search", "tag", "category", "index", "privacy", "terms",
    "help", "support", "faq", "sitemap", "google deepmind", "facebook (ai at meta)",
    "databricks", "microsoft"
}

URL_BLACKLIST_PATTERNS = [
    r"/privacy(-policy)?/?$",
    r"/terms(-of-service)?/?$",
    r"/cookie(-policy)?/?$",
    r"/login/?$",
    r"/signin/?$",
    r"/signup/?$",
    r"/subscribe/?$",
    r"/auth/?$",
    r"/search/?$",
    r"/category/",
    r"/topic/",
    r"/tag/",
    r"/courses/",
    r"/specializations/",
    r"/products/",
    r"/products$",
    r"/customers/",
    r"/industry/",
    r"/ai-definitions/",
    r"/events/",
    r"/innovation-and-ai/",
    r"/models/",
    r"/models$",
    r"huggingface\.co/spaces",
    r"huggingface\.co/datasets",
    r"news\.google\.com/rss/articles/",
    r"cdn-cgi",
    r"challenge-platform",
    r"bot-verification",
    r"security-check"
]

EDITORIAL_OPINION_PATTERNS = [
    r"\bop-ed\b",
    r"\bopinion\b",
    r"\beditorial\b",
    r"\bcommentary\b",
    r"\bessay\b",
    r"\bperspective\b",
    r"\bcould\s+ai\s+revive\b",
    r"\bwhat\s+is\b",
    r"\bhow\s+to\b",
    r"\btutorial\b",
    r"\ba\s+brief\s+overview\s+of\b",
    r"\bwhy\s+doesn'?t\b",
    r"\bvirtue-ethical\b",
    r"\bpositive\s+visions\s+for\s+ai\b",
    r"what'?s\s+missing\s+from\s+llm",
    r"sam\s+altman\s+and\s+meta\s+admitted",
    r"financial\s+market\s+applications\s+of\s+llms"
]

class ArticleValidator:
    @staticmethod
    def is_valid_article(
        title: str,
        url: str,
        content: str = "",
        dek: str = "",
        publication_date_verified: bool = True
    ) -> Tuple[bool, str]:
        """Validates if a record is a genuine news article, checking title, url, dek, publication date verification, and raw_content."""
        clean_title = str(title or "").strip()
        clean_url = str(url or "").strip()
        clean_content = str(content or "").strip()
        clean_dek = str(dek or "").strip()

        # 0. Check Publication Date Verification (Rule 1 & Rule 6)
        if not publication_date_verified:
            return False, "unverified_publication_date: Publication date is missing or unverified"

        # 1. Title Existence & Basic Length
        if not clean_title:
            return False, "Missing title"
        
        if len(clean_title) < 10:
            return False, f"Title too short ({len(clean_title)} chars)"

        word_count = len(clean_title.split())
        if word_count < 2:
            return False, f"Title has too few words ({word_count} words)"

        if clean_title.lower() in GENERIC_NAV_TITLES:
            return False, f"invalid_article_page: Title is generic navigation name: '{clean_title}'"

        # 2. URL Classification & Identity (Rule 2)
        if not clean_url or not is_valid_url(clean_url):
            return False, f"Invalid URL: '{clean_url}'"

        url_type, is_article_url = classify_url_type(clean_url)
        if not is_article_url:
            return False, f"invalid_article_page: URL is not an article (classified as '{url_type}')"

        for pat in URL_BLACKLIST_PATTERNS:
            if re.search(pat, clean_url, re.IGNORECASE):
                return False, f"invalid_article_page: URL matches blacklisted path: '{clean_url}'"

        # Combine full body text across entire article for detection
        full_text = f"{clean_title} {clean_dek} {clean_content}".strip()

        # 3. Bot Protection & Anti-Scrape Challenge Check (Searches ENTIRE body text)
        for pat in BOT_PROTECTION_PATTERNS:
            if re.search(pat, clean_title, re.IGNORECASE):
                return False, f"bot_protection: Title matches bot protection pattern: '{clean_title}'"
            if re.search(pat, full_text, re.IGNORECASE):
                return False, f"bot_protection: Content matches bot protection pattern: '{pat}'"

        # 4. Cookie & Privacy Consent Check (Title & Content)
        for pat in COOKIE_CONSENT_PATTERNS:
            if re.search(pat, clean_title, re.IGNORECASE):
                return False, f"cookie_consent: Title matches cookie/consent pattern: '{clean_title}'"
            if re.search(pat, full_text[:300], re.IGNORECASE) and len(full_text) < 400:
                return False, f"cookie_consent: Content is primarily cookie/consent text"

        # 5. Auth & Server Error Check (Title & Content)
        for pat in AUTH_ERROR_PATTERNS:
            if re.search(pat, clean_title, re.IGNORECASE):
                return False, f"auth_error: Title matches error/login pattern: '{clean_title}'"

        # 6. Op-Ed, Opinion, Explainer & Commentary Check (Title & Content)
        for pat in EDITORIAL_OPINION_PATTERNS:
            if re.search(pat, clean_title, re.IGNORECASE):
                return False, f"editorial_opinion: Title matches op-ed/explainer pattern: '{clean_title}'"

        # 7. Content Length & Quality Check
        if len(full_text) < 80:
            return False, f"Article content too short ({len(full_text)} chars)"

        return True, "Valid"

