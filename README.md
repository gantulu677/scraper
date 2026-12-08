# Machines Product Scraper

Python scraper for Shopify product data from [Machines Malaysia](https://www.machines.com.my).

## What it does

- Reads Shopify collection JSON pages for the configured collection handles.
- Fetches each product's `/products/{handle}.js` detail endpoint.
- Deduplicates products by product ID while preserving all collection sources.
- Retries transient HTTP errors, including rate limits and common server errors.
- Exports product data to JSON and CSV.
- Continues processing other products when an individual product request fails.
- Automatically commits the generated JSON data to this repository after a successful GitHub Actions run.

## Configuration

Edit `COLLECTIONS` in `scraper/machines_scraper.py` to add or remove collection handles.

Current collections:

- `iphone-duo`
- `iphone-18-pro`

Optional environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `OUTPUT_DIR` | `output` | Output directory |
| `MAX_WORKERS` | `3` | Concurrent product-detail requests |
| `LOG_LEVEL` | `INFO` | Logging verbosity |

## Run locally

```bash
python -m pip install -r requirements.txt
python scraper/machines_scraper.py
```

Generated files:

- `output/machines_products.json`
- `output/machines_products.csv`

## GitHub Actions

The **Machines Product Scraper** workflow can be started manually from the repository's **Actions** tab. It is also scheduled daily at 02:00 UTC.

After scraping, the workflow validates that the JSON contains a non-empty product list, then commits changes to `output/machines_products.json` on the default branch. If the JSON has not changed, no commit is created. The CSV remains available as a downloadable workflow artifact but is not committed.

To view the data, open:

`output/machines_products.json`

The workflow also uploads JSON and CSV as artifacts retained for 14 days.

## Notes

- The scraper uses the public Shopify-style collection and product JSON endpoints exposed by the target storefront.
- Respect the website's terms and request limits.
- Inspect workflow logs and the exported product count to assess source coverage.
