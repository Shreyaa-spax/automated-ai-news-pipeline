from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
import requests

def create_retry_decorator(max_attempts: int = 3, min_backoff: int = 2, max_backoff: int = 10):
    """Returns tenacity retry decorator for transient network failures."""
    return retry(
        stop=stop_after_attempt(max_attempts),
        wait=wait_exponential(multiplier=1, min=min_backoff, max=max_backoff),
        retry=retry_if_exception_type((requests.RequestException, TimeoutError, Exception)),
        reraise=True
    )
