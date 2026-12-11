import asyncio
import aiohttp
import json
import os
import re
import sys
from datetime import datetime, timezone

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from utils.logger import get_logger
from utils.storage import save_records

logger = get_logger("scrapers.products")

# We use the community-curated AI tools list main file containing 19,000+ products
BASE_URL = "https://raw.githubusercontent.com/lakey009/AI-Tools-List/main/AIToolsList.json"

def clean_name(handle):
    # E.g. "scrip-ai" -> "Scrip AI"
    if not handle:
        return "Unknown"
    # Replace dashes/underscores with space and title case
    cleaned = handle.replace("-", " ").replace("_", " ")
    return cleaned.title()

def infer_startup_name(product_name, website):
    # Fallback/inferred startup name from domain or product name
    if website:
        # Extract domain name without www. and extension
        match = re.search(r"https?://(?:www\.)?([^/.]+)", website)
        if match:
            return match.group(1).title()
    return clean_name(product_name)

def infer_pricing_model(description):
    desc = (description or "").lower()
    if "freemium" in desc or "free trial" in desc or "free tier" in desc or "free version" in desc:
        return "FREEMIUM"
    elif "free" in desc:
        return "FREE"
    elif "enterprise" in desc or "corporate" in desc:
        return "ENTERPRISE"
    elif "paid" in desc or "subscription" in desc or "pricing" in desc or "price" in desc or "dollar" in desc or "$" in desc:
        return "PAID"
    else:
        return "FREEMIUM"  # Consistent fallback handling strategy

def make_product_record(name, website, startup_name, pricing_model):
    return {
        "schemaVersion": "1.0",
        "recordType": "PRODUCT",
        "source": {
            "name": "AI Tools List",
            "url": website if website else "https://github.com/lakey009/AI-Tools-List"
        },
        "content": {
            "productName": name,
            "startupName": startup_name,
            "pricingModel": pricing_model
        },
        "collectedAt": datetime.now(timezone.utc).isoformat()
    }

async def scrape_products(*, return_status=False):
    logger.info("Starting product scraper (AI Tools List)...")
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    connector = aiohttp.TCPConnector(limit=5)
    async with aiohttp.ClientSession(headers=headers, connector=connector) as session:
        try:
            async with session.get(BASE_URL, timeout=30) as response:
                logger.info("Status: %s", response.status)
                if response.status != 200:
                    logger.error("Failed to download products dataset (status=%s)", response.status)
                    return ([], "request_error") if return_status else []
                text_data = await response.text()
                products_data = json.loads(text_data)
        except Exception as error:
            logger.exception("Request failed: %s", error)
            return ([], "request_error") if return_status else []

    records = []
    seen = set()

    for item in products_data:
        handle = item.get("handle")
        website = item.get("website")
        description = item.get("description")

        # Fallback to handle if handle is missing but website is present
        if not handle and website:
            handle = website.split("//")[-1].split(".")[0]

        if not handle:
            continue

        # Standardize product url/name for deduping
        url_key = (website or "").strip().lower()
        if url_key and url_key in seen:
            continue
        if url_key:
            seen.add(url_key)

        p_name = clean_name(handle)
        startup_name = infer_startup_name(handle, website)
        pricing = infer_pricing_model(description)

        record = make_product_record(
            name=p_name,
            website=website,
            startup_name=startup_name,
            pricing_model=pricing
        )
        records.append(record)
        
        if len(records) >= 1100:
            break

    logger.info("Ingested %d unique products.", len(records))
    output = records
    status = "ok" if output else "empty_feed"
    return (output, status) if return_status else output

async def main():
    records = await scrape_products()
    save_records(records, "data/products.json")
    logger.info("Saved %d products to data/products.json.", len(records))

if __name__ == "__main__":
    asyncio.run(main())