import time
import random
from typing import Dict, Any, Optional
from datetime import datetime
from utils.logging_utils import setup_logger

try:
    from curl_cffi import requests as curl_requests
    CURL_CFFI_AVAILABLE = True
except ImportError:
    CURL_CFFI_AVAILABLE = False
    import requests as std_requests

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:129.0) Gecko/20100101 Firefox/129.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36"
]

class FastArticleFetcher:
    def __init__(self, timeout: int = 15, max_retries: int = 2):
        self.timeout = timeout
        self.max_retries = max_retries
        self.logger = setup_logger("ingestion.fast_fetcher")

    def fetch_url(self, url: str) -> Dict[str, Any]:
        """Fetches webpage using curl_cffi Chrome impersonation or requests fallback."""
        if not url or not isinstance(url, str) or not url.startswith("http"):
            return {
                "success": False,
                "status_code": 0,
                "final_url": url or "",
                "html_content": "",
                "error": "Invalid URL string",
                "fetched_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
            }

        headers = {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1"
        }

        for attempt in range(1, self.max_retries + 2):
            try:
                if CURL_CFFI_AVAILABLE:
                    resp = curl_requests.get(
                        url,
                        headers=headers,
                        impersonate="chrome120",
                        timeout=self.timeout,
                        allow_redirects=True
                    )
                else:
                    resp = std_requests.get(
                        url,
                        headers=headers,
                        timeout=self.timeout,
                        allow_redirects=True
                    )

                status = resp.status_code
                final_url = str(resp.url) if resp.url else url
                html = resp.text or ""

                if status == 200 and len(html) > 100:
                    return {
                        "success": True,
                        "status_code": status,
                        "final_url": final_url,
                        "html_content": html,
                        "error": None,
                        "fetched_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
                    }

                if status in (404, 410, 403, 401):
                    # Permanent failure
                    return {
                        "success": False,
                        "status_code": status,
                        "final_url": final_url,
                        "html_content": html,
                        "error": f"HTTP {status}",
                        "fetched_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
                    }

            except Exception as e:
                if attempt > self.max_retries:
                    return {
                        "success": False,
                        "status_code": 0,
                        "final_url": url,
                        "html_content": "",
                        "error": str(e),
                        "fetched_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
                    }
                time.sleep(0.5 * attempt)

        return {
            "success": False,
            "status_code": 0,
            "final_url": url,
            "html_content": "",
            "error": "Max retries exceeded",
            "fetched_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        }
