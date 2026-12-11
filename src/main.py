"""Run all collection domains with explicit file or PostgreSQL storage."""

import asyncio
from datetime import datetime, timezone
import os
from pathlib import Path
import sys

from dotenv import dotenv_values

sys.path.append(os.path.dirname(__file__))

from scrapers.papers import run_paper_pipeline, save_paper_outputs
from scrapers.startups import scrape_startups
from scrapers.products import scrape_products
from signals.crawler import run_signal_pipeline, save_signal_outputs
from resolver.apply_resolver import resolve_startups, save_resolution
from export import main as run_csv_export
from db.pipeline_storage import persist_collection, storage_mode
from utils.logger import get_logger
from utils.storage import save_records

logger = get_logger("main")


def load_local_storage_config(path):
    """Load only storage keys, keeping process-level overrides authoritative."""
    config = dotenv_values(path, interpolate=False)
    for key in ("PIPELINE_STORAGE_MODE", "DATABASE_URL", "DB_ECHO", "NEWSLENS_VALIDATED_MANIFEST"):
        if value := config.get(key):
            os.environ.setdefault(key, value)


def signal_attempts(report):
    for section, kind in (("news", "NEWS"), ("jobs", "JOB")):
        for name, result in report[section]["sources"].items():
            status = result["status"]
            if status == "OK":
                outcome = "ok" if result.get("fresh") else "empty_feed"
            elif status == "FETCH_FAILED":
                outcome = "request_error"
            else:
                outcome = "partial_parse" if result.get("unique") else "parse_error"
            yield kind, name, {
                "status": outcome, "seen": result.get("fresh", 0),
                "duplicates": result.get("duplicates_removed", 0),
            }


async def main():
    mode = storage_mode()
    postgres = mode == "postgresql"
    if postgres:
        from db.connection import get_database_url
        get_database_url()
    logger.info("Starting NewsLens collection with storage mode: %s", mode)
    started_at = datetime.now(timezone.utc)
    startups, startup_status = await scrape_startups(return_status=True)
    products, product_status = await scrape_products(return_status=True)
    papers, paper_status = await run_paper_pipeline(save_outputs=not postgres, return_status=True)
    news, jobs, report = await run_signal_pipeline(save_outputs=False, return_report=True)
    resolved, resolution_log = resolve_startups(startups)

    if postgres:
        attempts = [
            ("STARTUP", "Y Combinator", {"status": startup_status}),
            ("PRODUCT", "AI Tools List", {"status": product_status}),
            *signal_attempts(report),
        ]
        if paper_status is not None:
            attempts.append(("RESEARCH_PAPER", "ArXiv", {"status": paper_status}))
        run_id, statistics = await asyncio.to_thread(
            persist_collection,
            {"STARTUP": resolved, "PRODUCT": products, "RESEARCH_PAPER": papers, "NEWS": news, "JOB": jobs},
            attempts, started_at,
        )
        logger.info("Committed PostgreSQL collection %s", run_id)
        for kind, stats in statistics.items():
            logger.info("%s: %d upserted, %d rejected and %d duplicates",
                        kind, stats["ready"], stats["rejected"], stats["duplicates"])
        if paper_status is not None:
            save_paper_outputs(papers)

    save_records(startups, "data/startups.json")
    save_records(products, "data/products.json")
    save_signal_outputs(news, jobs, report)
    save_resolution(resolved, resolution_log)
    run_csv_export()
    logger.info("Collection completed successfully")


if __name__ == "__main__":
    load_local_storage_config(Path(__file__).resolve().parents[1] / ".env")
    asyncio.run(main())
