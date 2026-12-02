# Croma LED TV Data Scraper (Scrapy + MongoDB)

A modular **Scrapy** web scraper (`Scrapy` + `BeautifulSoup`/`lxml` + `PyMongo`) that extracts Croma's LED TV product catalog with full pagination, enriches records from individual product detail pages (PDP), handles failures and retries gracefully, maintains structured logs, and stores deduplicated product documents in **MongoDB** (Atlas or local).

---

## Features & Bonus Enhancements Implemented

- **Scrapy Spider (`CromaLedTvSpider`) with Complete Pagination**: Automatically paginates `api.croma.com/searchservices/v1/category/<id>` (`currentPage=0 .. totalPages-1`, `pageSize=21`) across:
  - `parent`: Main LED TV category (`392`, 352 products across 17 pages),
  - `all_urls`: All 13 LED TV subcategory & filter URLs (`897`, `1000`, `205`, `999`, `6`, `998`, `739`, `297`, `797`, `34`, `871`, `1041`, and filtered `997`), or
  - `both`: Parent + all 13 URLs combined.
- **All Required Fields Extracted (`CromaLedTvItem`)**:
  - `product_id` (unique SKU code, e.g. `"323555"`)
  - `product_name`
  - `brand`
  - `price` (`selling_price`, `formatted_price`, `mrp`, `formatted_mrp`, `discount`, `currency`)
  - `catalog_ranking` (1-based rank + per-category `category_rankings` map)
  - `product_rating` (`average_rating`, `review_rating`, `number_of_ratings`, `number_of_reviews`, plus PDP `star_breakdown`)
  - `product_description` (PDP `Overview` / JSON-LD description, falling back to catalog summary + highlights)
  - `product_url` (full `https://www.croma.com/.../p/<id>` link)
  - `other_details` (grouped PDP `Specifications`, `Key Features`, `quick_highlights`, `standard_warranty_months`, category hierarchy, stock flags, `source_categories`, etc.)
- **MongoDB Pipeline (`MongoDBPipeline`) & Deduplication**:
  - Supports **MongoDB Atlas** (`mongodb+srv://...`) and local MongoDB (`mongodb://localhost:27017`).
  - Enforces a **unique index** on `product_id` (`uniq_product_id`) plus secondary indexes on `brand`, `price.selling_price`, and `catalog_ranking`.
  - Uses idempotent `update_one(..., upsert=True)` and `$addToSet` on `other_details.source_categories` so products appearing across overlapping subcategories are never duplicated and PDP pages are scraped only once per product.
  - Exports the final collection to `output/croma_led_tvs.json` when the spider closes.
- **Bonus 1 — Product-Level Scraping (PDP)**:
  - Visits each unique `product_url` once to parse SSR HTML (`#overview_inner_container`, `.cp-keyfeature`, JSON-LD `Product` metadata with `strict=False`, and grouped `#specification_container` `h3`/`h4` attributes) and queries `api.croma.com/productdetails/allchannels/v1/reviewcount/<id>`.
- **Bonus 2 — Failure Handling**:
  - Scrapy `RetryMiddleware` (`RETRY_TIMES=3`, `RETRY_HTTP_CODES=[429, 500, 502, 503, 504]`), `AutoThrottle`, `DOWNLOAD_TIMEOUT=20`, plus spider `errback` handlers (`handle_catalog_error`, `handle_pdp_error`, `handle_review_error`) so unavailable PDPs yield catalog data cleanly without crashing the crawl.
- **Bonus 3 — Structured Logging**:
  - Logs successful requests, HTTP errors/retries, pagination progress, PDP enrichment stats, and MongoDB counts to both console and rotating `logs/scraper.log`.

---

## Project Structure

```text
croma_led_tv_scraper/
├── scrapy.cfg
├── main.py                        # CLI wrapper invoking Scrapy CrawlerProcess
├── croma_scrapy/
│   ├── __init__.py
│   ├── config.py                  # Category targets (392 + 13 URLs) & .env loader
│   ├── items.py                   # CromaLedTvItem Scrapy Item schema
│   ├── parsers.py                 # Catalog JSON & PDP SSR HTML/JSON-LD parsers
│   ├── middlewares.py             # Header/Cookie & optional Playwright 403 fallback
│   ├── pipelines.py               # MongoDBPipeline (Atlas/local upserts & JSON export)
│   ├── settings.py                # Scrapy settings (retries, autothrottle, logging)
│   └── spiders/
│       ├── __init__.py
│       └── croma_led_tvs.py       # CromaLedTvSpider
├── tests/
│   └── test_scraper.py            # Unit & Scrapy spider/pipeline/middleware tests
├── requirements.txt
├── docker-compose.yml             # Optional local MongoDB 7.0 container
├── .env                           # MongoDB Atlas & runtime settings (git-ignored)
├── .env.example
└── README.md
```

---

## Setup & Execution

### 1. Install Python Dependencies
```powershell
cd "C:\Users\shrut\Downloads\WhatsApp Unknown 2026-12-02 at 10.36.36\croma_led_tv_scraper"
pip install -r requirements.txt
```

### 2. Configure MongoDB Atlas (`.env`)
Edit `.env` and fill in your MongoDB Atlas credentials:
```env
MONGO_URI=mongodb+srv://<db_username>:<db_password>@<cluster-host>/?retryWrites=true&w=majority
```
Copy `.env.example` to `.env` first. Never commit or e-mail `.env` (it holds your DB password).
*(Or run `docker compose up -d` and set `MONGO_URI=mongodb://localhost:27017` for local MongoDB.)*

### 3. Run via Scrapy CLI or `main.py`
You can run **directly with Scrapy** or via `main.py`:

```powershell
# Scrapy CLI — all 13 LED TV URLs
scrapy crawl croma_led_tvs -a mode=all_urls

# Scrapy CLI — quick smoke test (1 page, max 10 products, with Playwright fallback)
scrapy crawl croma_led_tvs -a mode=all_urls -a max_pages=1 -a max_products=10 -s USE_BROWSER_FALLBACK=true

# Or via main.py wrapper
python -B main.py --mode all_urls --browser-fallback
python -B main.py --mode parent --browser-fallback
python -B main.py --mode all_urls --max-pages 1 --max-products 10 --browser-fallback
python -B main.py --mode all_urls --skip-mongo --browser-fallback
```

### 4. Verify Scrapy Contracts & Tests
```powershell
scrapy check
python -B -m unittest discover -s tests -v
```

---

## Note on Akamai CDN (`HTTP 403`) & Packaging Hygiene
- **Akamai CDN (`HTTP 403`)**: Croma's domains (`www.croma.com` and `api.croma.com`) sit behind Akamai EdgeSuite/Bot Manager. If plain Scrapy/HTTP requests hit `HTTP 403`, either set `CROMA_COOKIE` in `.env` or enable `PlaywrightFallbackMiddleware` via `--browser-fallback` / `-s USE_BROWSER_FALLBACK=true` (`pip install playwright && playwright install chromium`).
- **Packaging Hygiene**: Run tests with `python -B` (or remove `__pycache__` folders) before zipping.

---

## Troubleshooting: HTTP 403 / empty collection
Croma sits behind Akamai Bot Manager, which fingerprints the TLS handshake. Fallbacks, tried in order:
1. `CROMA_COOKIE` in `.env` (full `Cookie:` header copied from Chrome DevTools). It is injected through
   `request.cookies` (a hand-set header is silently deleted by Scrapy's CookiesMiddleware).
2. `curl_cffi` Chrome-TLS impersonation (`USE_TLS_IMPERSONATION=true`, default; `pip install curl_cffi`).
3. Playwright Chromium (`--browser-fallback`; `pip install playwright && playwright install chromium`).

Check `logs/scraper.log` for `INCOMPLETE CRAWL`, which lists every catalog page that still failed after retries.

## Design notes (challenges & fixes)
- **Pagination** fans out all pages from page 0, so one failed page cannot truncate the category.
- **Catalog ranking** comes only from parent category 392; sub-category ranks live in `category_rankings`.
  `all_urls` and `both` therefore always scrape 392 first.
- **Duplicates**: unique index on `product_id` + upserts; category merges upsert too, so they are order-independent.
