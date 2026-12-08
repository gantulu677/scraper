from __future__ import annotations

import csv
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://www.machines.com.my"
COLLECTIONS = [
    "iphone-duo",
    "iphone-18-pro",
]
OUTPUT_DIR = os.getenv("OUTPUT_DIR", "output")
JSON_PATH = os.path.join(OUTPUT_DIR, "machines_products.json")
CSV_PATH = os.path.join(OUTPUT_DIR, "machines_products.csv")
MAX_WORKERS = int(os.getenv("MAX_WORKERS", "3"))
REQUEST_TIMEOUT = (10, 45)
USER_AGENT = "Mozilla/5.0 (compatible; MachinesProductResearchBot/1.0)"

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("machines_scraper")


def create_session() -> requests.Session:
    """Create an independent retry-enabled session for each worker."""
    session = requests.Session()
    retry = Retry(
        total=5,
        connect=3,
        read=3,
        backoff_factor=1,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=5, pool_maxsize=5)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    return session


def get_json(session: requests.Session, url: str) -> dict[str, Any]:
    response = session.get(url, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    return response.json()


def get_collection_products(
    session: requests.Session, collection: str
) -> list[dict[str, Any]]:
    """Read every page from a Shopify collection JSON endpoint."""
    products: list[dict[str, Any]] = []
    page = 1

    while True:
        url = f"{BASE_URL}/collections/{collection}/products.json?limit=250&page={page}"
        payload = get_json(session, url)
        page_products = payload.get("products") or []
        if not page_products:
            break

        for product in page_products:
            product = dict(product)
            product["_collection_source"] = collection
            products.append(product)

        logger.info("Collection %s page %s: %s products", collection, page, len(page_products))
        if len(page_products) < 250:
            break
        page += 1
        time.sleep(0.25)

    return products


def get_product_detail(session: requests.Session, handle: str) -> dict[str, Any]:
    url = urljoin(BASE_URL, f"/products/{handle}.js")
    return get_json(session, url)


def normalize_product(
    product: dict[str, Any], collection_sources: set[str]
) -> dict[str, Any]:
    """Normalize the Shopify product detail response for JSON/CSV export."""
    images = product.get("images") or []
    variants = product.get("variants") or []
    options = product.get("options") or []

    return {
        "id": product.get("id"),
        "title": product.get("title"),
        "handle": product.get("handle"),
        "vendor": product.get("vendor"),
        "type": product.get("type"),
        "description": product.get("description"),
        "price": product.get("price"),
        "price_min": product.get("price_min"),
        "price_max": product.get("price_max"),
        "available": product.get("available"),
        "tags": product.get("tags") or [],
        "images": images,
        "variants": variants,
        "options": options,
        "product_url": urljoin(BASE_URL, f"/products/{product.get('handle', '')}"),
        "collection_sources": sorted(collection_sources),
    }


def scrape_one(
    product_stub: dict[str, Any], collection_sources: set[str]
) -> dict[str, Any] | None:
    handle = product_stub.get("handle")
    if not handle:
        logger.warning("Skipping product without handle: %s", product_stub.get("id"))
        return None

    session = create_session()
    try:
        detail = get_product_detail(session, handle)
        if not detail.get("id"):
            detail.setdefault("id", product_stub.get("id"))
        return normalize_product(detail, collection_sources)
    except requests.RequestException:
        logger.exception("Failed to fetch product %s", handle)
        return None
    except (ValueError, TypeError):
        logger.exception("Invalid product response for %s", handle)
        return None
    finally:
        session.close()


def collect_products() -> list[dict[str, Any]]:
    """Collect collection listings, deduplicate by product ID, then enrich details."""
    listing_session = create_session()
    product_stubs: dict[str, dict[str, Any]] = {}
    sources_by_id: dict[str, set[str]] = {}

    try:
        for collection in COLLECTIONS:
            try:
                for product in get_collection_products(listing_session, collection):
                    product_id = str(product.get("id") or product.get("handle") or "")
                    if not product_id:
                        continue
                    product_stubs.setdefault(product_id, product)
                    sources_by_id.setdefault(product_id, set()).add(collection)
            except requests.RequestException:
                logger.exception("Collection scrape failed: %s", collection)
    finally:
        listing_session.close()

    logger.info("Unique products discovered: %s", len(product_stubs))
    results: list[dict[str, Any]] = []

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {
            executor.submit(
                scrape_one,
                stub,
                sources_by_id[product_id],
            ): product_id
            for product_id, stub in product_stubs.items()
        }
        for future in as_completed(futures):
            product_id = futures[future]
            try:
                product = future.result()
                if product is not None:
                    results.append(product)
            except Exception:
                logger.exception("Unexpected error for product ID %s", product_id)

    results.sort(key=lambda item: str(item.get("title") or "").casefold())
    return results


def export_products(products: list[dict[str, Any]]) -> None:
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    with open(JSON_PATH, "w", encoding="utf-8") as file:
        json.dump(products, file, ensure_ascii=False, indent=2)

    fieldnames = [
        "id", "title", "handle", "vendor", "type", "description",
        "price", "price_min", "price_max", "available", "tags",
        "images", "variants", "options", "product_url", "collection_sources",
    ]
    with open(CSV_PATH, "w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for product in products:
            row = dict(product)
            for field in ("tags", "images", "variants", "options", "collection_sources"):
                row[field] = json.dumps(row.get(field, []), ensure_ascii=False)
            writer.writerow(row)

    logger.info("Exported %s products to %s and %s", len(products), JSON_PATH, CSV_PATH)


def main() -> int:
    products = collect_products()
    export_products(products)
    logger.info("Scrape finished: %s products exported", len(products))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
