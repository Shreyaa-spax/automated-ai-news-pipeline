import os
import sys
import asyncio
import aiohttp
import xml.etree.ElementTree as ET
import json
import ssl
from datetime import datetime, timezone

# Ensure local directory and src directory are in system path for sub-imports
_SCRAPERS_DIR = os.path.dirname(os.path.abspath(__file__))
_SRC_DIR = os.path.dirname(_SCRAPERS_DIR)
for _path in (_SCRAPERS_DIR, _SRC_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from utils.logger import get_logger
from utils.storage import save_records

logger = get_logger("scrapers.papers")


ARXIV_URL = "https://export.arxiv.org/api/query"


# --------------------------------------------------
# Save papers
# --------------------------------------------------

def save_papers(papers):

    save_records(papers, "data/research_papers.json")

    logger.info(
        "Saved %d papers to data/research_papers.json",
        len(papers),
    )


# --------------------------------------------------
# Fetch ONE batch of papers
# --------------------------------------------------

async def fetch_papers(
    session,
    start=0,
    max_results=100,
    max_retries=5
):

    params = {
        "search_query": "cat:cs.AI",
        "start": start,
        "max_results": max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending"
    }

    import random

    for attempt in range(max_retries):
        try:
            async with session.get(
                ARXIV_URL,
                params=params,
                timeout=60
            ) as response:

                logger.info(
                    "ArXiv batch %d-%d | Status: %s",
                    start + 1,
                    start + max_results,
                    response.status,
                )

                if response.status == 200:
                    xml_data = await response.text()
                    break

                if response.status == 429:
                    retry_after = response.headers.get("Retry-After")
                    if retry_after:
                        wait = int(retry_after)
                    else:
                        wait = (2 ** attempt) + random.uniform(0.5, 1.5)
                    logger.warning("ArXiv rate limit (429). Retrying in %.2f seconds...", wait)
                    await asyncio.sleep(wait)
                    continue

                # Handle other non-200 responses
                logger.warning("ArXiv returned unexpected status: %s", response.status)
                if attempt == max_retries - 1:
                    raise Exception(f"Failed to fetch papers after {max_retries} attempts.")
                await asyncio.sleep((2 ** attempt) + random.uniform(0.5, 1.5))
        except Exception as error:
            logger.warning("Fetch papers connection attempt %d failed: %s", attempt + 1, error)
            if attempt == max_retries - 1:
                raise error
            await asyncio.sleep((2 ** attempt) + random.uniform(0.5, 1.5))

    else:
        raise RuntimeError("ArXiv returned no payload after retries.")

    root = ET.fromstring(xml_data)

    namespace = {
        "atom": "http://www.w3.org/2005/Atom"
    }

    papers = []

    for entry in root.findall(
        "atom:entry",
        namespace
    ):

        title = entry.find(
            "atom:title",
            namespace
        )

        published = entry.find(
            "atom:published",
            namespace
        )

        summary = entry.find(
            "atom:summary",
            namespace
        )

        paper_id = entry.find(
            "atom:id",
            namespace
        )

        authors = []

        for author in entry.findall(
            "atom:author",
            namespace
        ):

            name = author.find(
                "atom:name",
                namespace
            )

            if name is not None and name.text:
                authors.append(
                    name.text.strip()
                )

        if title is None or not title.text:
            continue

        paper_url = (
            paper_id.text.strip()
            if paper_id is not None
            else None
        )

        paper = {

            "schemaVersion": "1.0",

            "recordType": "RESEARCH_PAPER",

            "source": {
                "name": "ArXiv",
                "url": paper_url
            },

            "content": {

                "title": title.text.strip(),

                "authors": authors,

                "paper_url": paper_url,

                "github_url": None,

                "github_stars": None,

                "published_date": (
                    published.text.strip()
                    if published is not None
                    and published.text
                    else None
                ),

                "summary": (
                    summary.text.strip()
                    if summary is not None
                    and summary.text
                    else None
                )
            },

            "collectedAt":
                datetime.now(
                    timezone.utc
                ).isoformat()
        }

        papers.append(paper)

    return papers


# --------------------------------------------------
# Fetch 1,000 papers using pagination
# --------------------------------------------------

def create_ssl_context() -> ssl.SSLContext:
    """Create a verified TLS context using OS trust store (truststore) or certifi."""
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())


async def collect_papers(
    total=1000,
    batch_size=100,
    *, return_status=False
):

    all_papers = []
    load_failed = False

    ssl_context = create_ssl_context()

    connector = aiohttp.TCPConnector(
        ssl=ssl_context
    )

    async with aiohttp.ClientSession(
        connector=connector
    ) as session:

        for start in range(
            0,
            total,
            batch_size
        ):

            logger.info(
                "Downloading papers %d-%d",
                start + 1,
                min(start + batch_size, total),
            )

            try:

                papers = await fetch_papers(
                    session=session,
                    start=start,
                    max_results=batch_size
                )

            except Exception as error:

                logger.warning(
                    "ArXiv request failed: %s",
                    error,
                )

                load_failed = True
                continue

            all_papers.extend(papers)

            logger.info(
                "Collected so far: %d",
                len(all_papers),
            )

            # If ArXiv returns fewer papers,
            # we have reached the end.
            if len(papers) < batch_size:
                break

            # Small delay between ArXiv requests
            await asyncio.sleep(2)

    records = all_papers[:total]
    status = ("partial_parse" if records else "request_error") if load_failed else (
        "ok" if records else "empty_feed"
    )
    return (records, status) if return_status else records


# --------------------------------------------------
# Main paper pipeline
# --------------------------------------------------

async def run_paper_pipeline(*, save_outputs=True, return_status=False):

    logger.info("=" * 60)
    logger.info("STARTING ARXIV PAPER PIPELINE")
    logger.info("=" * 60)

    # Check if we already have a valid dataset of 1,000 papers
    if os.path.exists("data/papers.json"):
        try:
            with open("data/papers.json", "r", encoding="utf-8") as f:
                existing_papers = json.load(f)
            if len(existing_papers) >= 1000:
                logger.info("Found existing dataset with >= 1000 papers. Reusing to avoid ArXiv/GitHub rate limits.")
                return (existing_papers, None) if return_status else existing_papers
        except Exception as e:
            logger.warning("Failed to load existing papers: %s. Re-running download...", e)

    # ----------------------------------------------
    # STEP 1: Collect papers
    # ----------------------------------------------

    papers, status = await collect_papers(total=1000, batch_size=100, return_status=True)

    logger.info(
        "Collected %d papers.",
        len(papers),
    )

    # ----------------------------------------------
    # STEP 2: Save raw papers
    # ----------------------------------------------

    if save_outputs:
        save_papers(papers)

    # ----------------------------------------------
    # STEP 3: GitHub enrichment
    # ----------------------------------------------

    logger.info(
        "Finding GitHub repositories..."
    )

    from github_matcher import enrich_papers

    papers = await enrich_papers(
        papers
    )

    # ----------------------------------------------
    # STEP 4: Save enriched papers
    # ----------------------------------------------

    if save_outputs:
        save_paper_outputs(papers)

    # ----------------------------------------------
    # STEP 5: Count GitHub repositories
    # ----------------------------------------------

    github_count = sum(
        1
        for paper in papers
        if paper["content"].get(
            "github_url"
        )
    )

    logger.info("=" * 60)

    logger.info(
        "Saved %d papers.",
        len(papers),
    )

    logger.info(
        "GitHub repositories found: %d",
        github_count,
    )

    logger.info("=" * 60)

    return (papers, status) if return_status else papers


def save_paper_outputs(papers):
    save_papers(papers)
    save_records(papers, "data/papers.json")


# --------------------------------------------------
# Run directly
# --------------------------------------------------

if __name__ == "__main__":

    asyncio.run(
        run_paper_pipeline()
    )