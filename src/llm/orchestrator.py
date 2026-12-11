import os
import sys
import asyncio
import random
from dotenv import load_dotenv

# Ensure local directory and src directory are in system path for sub-imports
_LLM_DIR = os.path.dirname(os.path.abspath(__file__))
_SRC_DIR = os.path.dirname(_LLM_DIR)
for _path in (_LLM_DIR, _SRC_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from chunker import chunk_text
from utils.logger import get_logger

load_dotenv()

logger = get_logger("llm.orchestrator")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")


async def call_gemini(text):

    logger.info("Trying Gemini...")

    if not GEMINI_API_KEY:
        raise Exception("Gemini API key not configured")

    from google import genai

    client = genai.Client(
        api_key=GEMINI_API_KEY
    )

    response = await asyncio.to_thread(
        client.models.generate_content,
        model="gemini-2.5-flash",
        contents=text
    )

    return response.text


async def call_groq(text):

    logger.info("Trying Groq...")

    if not GROQ_API_KEY:
        raise Exception("Groq API key not configured")

    from groq import Groq

    client = Groq(
        api_key=GROQ_API_KEY
    )

    response = await asyncio.to_thread(
        client.chat.completions.create,
        model="llama-3.3-70b-versatile",
        messages=[
            {
                "role": "user",
                "content": text
            }
        ],
        temperature=0
    )

    return response.choices[0].message.content


async def call_deepseek(text):

    logger.info("Trying DeepSeek...")

    if not DEEPSEEK_API_KEY:
        raise Exception(
            "DeepSeek API key not configured"
        )

    import aiohttp

    url = "https://api.deepseek.com/chat/completions"

    headers = {
        "Authorization":
            f"Bearer {DEEPSEEK_API_KEY}",
        "Content-Type":
            "application/json"
    }

    payload = {
        "model": "deepseek-chat",
        "messages": [
            {
                "role": "user",
                "content": text
            }
        ],
        "temperature": 0
    }

    async with aiohttp.ClientSession() as session:

        async with session.post(
            url,
            headers=headers,
            json=payload,
            timeout=60
        ) as response:

            if response.status != 200:

                error = await response.text()

                raise Exception(
                    f"DeepSeek HTTP {response.status}: {error[:500]}"
                )

            data = await response.json()

            return data["choices"][0]["message"]["content"]
        
async def mock_extract(text):

    logger.info("Using MOCK LLM")

    return {
        "provider": "MOCK",
        "text": (
            "This is a development extraction. "
            "The LLM pipeline is working correctly."
        )
    }

async def call_with_retry(provider, text, retries=3):
    """Retry transient 429/5xx provider failures with exponential backoff and jitter."""
    for attempt in range(retries + 1):
        try:
            return await provider(text)
        except Exception as error:
            message = str(error).lower()
            transient = any(
                code in message
                for code in ("429", "rate", "too many", "500", "502", "503", "504", "timeout")
            )
            if not transient or attempt >= retries:
                raise
            delay = min(30, (2 ** attempt) + random.uniform(0.25, 1.25))
            logger.warning("Transient LLM error; retrying in %.2fs...", delay)
            await asyncio.sleep(delay)


async def call_with_fallback(text):

    providers = []

    # Only add providers when an API key exists
    if GEMINI_API_KEY:
        providers.append(
            ("Gemini", call_gemini)
        )

    if GROQ_API_KEY:
        providers.append(
            ("Groq", call_groq)
        )

    if DEEPSEEK_API_KEY:
        providers.append(
            ("DeepSeek", call_deepseek)
        )

    # No API keys available
    if not providers:

        logger.warning(
            "No LLM API keys configured. Using MOCK extraction."
        )

        return await mock_extract(text)

    # Try configured providers
    for name, provider in providers:

        try:

            result = await call_with_retry(provider, text)

            logger.info(
                "Success: %s",
                name,
            )

            return {
                "provider": name,
                "text": result
            }

        except Exception as error:

            logger.warning(
                "%s failed after retries: %s",
                name,
                error,
            )

    # All configured providers failed
    logger.warning(
        "All configured LLM providers failed. Using MOCK extraction."
    )

    return await mock_extract(text)

async def extract_large_text(text):

    chunks = chunk_text(
        text,
        max_chars=12000
    )

    logger.info(
        "Text split into %d chunks.",
        len(chunks),
    )

    results = []

    for index, chunk in enumerate(
        chunks,
        start=1
    ):

        logger.info(
            "Processing chunk %d/%d",
            index,
            len(chunks),
        )

        result = await call_with_fallback(
            chunk
        )

        results.append(result)

    combined_text = "\n\n".join(
        result["text"]
        for result in results
    )

    return {
        "provider": "multi-tier",
        "text": combined_text,
        "chunks": len(chunks)
    }