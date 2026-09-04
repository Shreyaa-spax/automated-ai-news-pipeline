import re
import html
from bs4 import BeautifulSoup
from datetime import datetime

def clean_html(text: str) -> str:
    """Strips HTML tags and unescapes HTML entities from text."""
    if not text or not isinstance(text, str):
        return ""
    # Use BeautifulSoup to strip HTML tags cleanly
    soup = BeautifulSoup(text, "html.parser")
    # Remove script and style tags
    for element in soup(["script", "style", "nav", "footer", "header", "aside"]):
        element.extract()
    cleaned = soup.get_text(separator=" ")
    cleaned = html.unescape(cleaned)
    return normalize_whitespace(cleaned)

def normalize_whitespace(text: str) -> str:
    """Replaces multiple whitespace characters and newlines with single space."""
    if not text or not isinstance(text, str):
        return ""
    return re.sub(r'\s+', ' ', text).strip()

def clean_title(title: str) -> str:
    """Cleans article titles by removing extra spaces and site name suffixes."""
    if not title or not isinstance(title, str):
        return ""
    t = normalize_whitespace(title)
    # Remove common title trailing branding like " - TechCrunch" or " | TheresAnAIForThat"
    t = re.sub(r'\s+[-|–—]\s+[A-Za-z0-9\s\.\']+$', '', t)
    return t.strip()

def parse_date(date_str: str) -> str:
    """Attempts to parse string date into ISO format (YYYY-MM-DDTHH:MM:SSZ). Defaults to current ISO date if parsing fails."""
    if not date_str or not isinstance(date_str, str):
        return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    
    date_str = date_str.strip()
    
    # Try common ISO & RSS date formats
    formats = [
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S%z",
        "%a, %d %b %Y %H:%M:%S %z",
        "%a, %d %b %Y %H:%M:%S GMT",
        "%Y-%m-%d",
        "%b %d, %Y",
        "%B %d, %Y",
        "%d %b %Y",
        "%d %B %Y",
    ]
    for fmt in formats:
        try:
            dt = datetime.strptime(date_str, fmt)
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            continue

    # Try regex match for YYYY/MM/DD or YYYY-MM-DD
    match = re.search(r'(\d{4})[-/](\d{2})[-/](\d{2})', date_str)
    if match:
        year, month, day = match.groups()
        return f"{year}-{month}-{day}T00:00:00Z"
        
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
