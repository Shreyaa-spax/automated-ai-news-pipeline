import hashlib
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode
import tldextract

def normalize_url(url: str) -> str:
    """Normalizes URL by lowercasing scheme/host, removing tracking parameters (utm_*, ref, etc.), and removing trailing slashes."""
    if not url or not isinstance(url, str):
        return ""
    
    url = url.strip()
    try:
        parsed = urlparse(url)
        if not parsed.scheme or not parsed.netloc:
            return url
        
        scheme = parsed.scheme.lower()
        netloc = parsed.netloc.lower()
        
        # Remove default ports
        if netloc.endswith(':80'):
            netloc = netloc[:-3]
        elif netloc.endswith(':443'):
            netloc = netloc[:-4]

        # Strip query params like utm_*, ref, fbclid, etc.
        filtered_query = []
        if parsed.query:
            query_pairs = parse_qsl(parsed.query, keep_blank_values=False)
            ignored_params = {'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content', 'ref', 'fbclid', 'gclid', 'rss'}
            filtered_query = [(k, v) for k, v in query_pairs if k.lower() not in ignored_params]
        
        query = urlencode(filtered_query) if filtered_query else ""
        
        path = parsed.path
        if path != '/' and path.endswith('/'):
            path = path.rstrip('/')
            
        return urlunparse((scheme, netloc, path, parsed.params, query, parsed.fragment))
    except Exception:
        return url

def is_valid_url(url: str) -> bool:
    """Validates if string is a proper HTTP/HTTPS URL."""
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url)
    return parsed.scheme in ('http', 'https') and bool(parsed.netloc)

def extract_domain(url: str) -> str:
    """Extracts registered domain (e.g., example.com) using tldextract."""
    if not url:
        return ""
    extracted = tldextract.extract(url)
    if extracted.registered_domain:
        return extracted.registered_domain
    return urlparse(url).netloc

def generate_article_id(url: str) -> str:
    """Generates deterministic MD5 hash article ID from normalized URL."""
    norm_url = normalize_url(url)
    return hashlib.md5(norm_url.encode('utf-8')).hexdigest()

import re

NON_ARTICLE_PATHS = {
    "", "/", "/index.html", "/index.php", "/home", "/default.aspx",
    "/news", "/news/", "/blog", "/blog/", "/articles", "/articles/",
    "/software-development-companies", "/products", "/solutions",
    "/pricing", "/about", "/contact", "/careers", "/privacy", "/terms"
}

CATEGORY_PATTERNS = [
    r"^/(category|categories|tag|tags|topic|topics|search|archive|page)/",
    r"/(category|categories|tag|tags|topic|topics|search|archive|page)/?$",
    r"^/newsroom/?$",
    r"^/blogs/?$",
    r"^/posts/?$",
    r"^/research/?$",
    r"^/publications/?$",
    r"^/press/?$",
    r"^/media/?$",
    r"^/resources/?$",
    r"^/learn/?$",
    r"^/events/?$"
]

ORG_PROFILE_PATTERNS = [
    r"^huggingface\.co/[a-zA-Z0-9_-]+/?$",
    r"^github\.com/[a-zA-Z0-9_-]+/?$",
    r"^twitter\.com/[a-zA-Z0-9_-]+/?$",
    r"^x\.com/[a-zA-Z0-9_-]+/?$"
]

def classify_url_type(url: str) -> tuple[str, bool]:
    """Classifies a URL into URL type ('article', 'homepage', 'profile', 'category', 'landing') and boolean is_article flag.
    
    Fail-closed: Returns ('article', True) ONLY if URL has strong evidence of being a single article/post.
    """
    if not url or not isinstance(url, str):
        return "invalid", False

    clean_url = url.strip().split('#')[0]
    try:
        parsed = urlparse(clean_url)
        if not parsed.scheme or not parsed.netloc:
            return "invalid", False

        netloc = parsed.netloc.lower()
        path = parsed.path.rstrip('/')
        full_netloc_path = f"{netloc}{path}"

        # 1. Check Homepage
        if path == "" or path in NON_ARTICLE_PATHS:
            return "homepage", False

        # 2. Check Org / User Profile (e.g. huggingface.co/facebook)
        for pat in ORG_PROFILE_PATTERNS:
            if re.search(pat, full_netloc_path, re.IGNORECASE):
                # Exception: huggingface.co/blog/slug or huggingface.co/papers/id
                if not any(sub in path for sub in ['/blog', '/papers', '/models', '/datasets', '/spaces']):
                    return "profile", False

        # 3. Check Category / Tag / Search / List Pages
        for pat in CATEGORY_PATTERNS:
            if re.search(pat, path, re.IGNORECASE):
                return "category", False

        # 4. Check Non-Article Landing & Product Pages
        landing_keywords = [
            'software-development-companies', 'privacy-policy', 'terms-of-service',
            '/product/', '/products/', '/solutions/', '/partners/', '/partner-program',
            '/accelerators', '/pricing', '/services/', '/platform', '/company/'
        ]
        if any(seg in path.lower() for seg in landing_keywords):
            # Exception: if it contains an actual blog post path like /blog/
            if '/blog/' not in path.lower() and '/news/' not in path.lower():
                return "landing", False


        # 5. Article Path Validation: Require at least a non-trivial slug or path structure
        path_segments = [s for s in path.split('/') if s]
        if not path_segments:
            return "homepage", False

        last_seg = path_segments[-1]

        # Single-segment generic paths (e.g. /facebook, /google, /microsoft, /ai)
        if len(path_segments) == 1:
            if len(last_seg) < 15 and not any(char.isdigit() for char in last_seg) and '-' not in last_seg:
                return "landing", False

        # Strong article indicator: contains date in path, .html extension, or long hyphenated slug or ID
        has_date_in_path = bool(re.search(r'/\d{4}/\d{2}/', path) or re.search(r'/\d{4}-\d{2}-\d{2}', path))
        has_article_slug = '-' in last_seg or '_' in last_seg or len(last_seg) >= 15 or bool(re.search(r'\d+', last_seg))
        has_article_ext = last_seg.endswith('.html') or last_seg.endswith('.htm') or last_seg.endswith('.php')

        if has_date_in_path or has_article_slug or has_article_ext or len(path_segments) >= 2:
            return "article", True

        return "unknown", False

    except Exception:
        return "invalid", False

