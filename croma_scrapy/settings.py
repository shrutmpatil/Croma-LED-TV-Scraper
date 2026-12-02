"""Scrapy settings for Croma LED TV catalog scraping."""

from __future__ import annotations

import os
from pathlib import Path

from .config import PROJECT_ROOT, env_bool

BOT_NAME = "croma_scrapy"

SPIDER_MODULES = ["croma_scrapy.spiders"]
NEWSPIDER_MODULE = "croma_scrapy.spiders"

# Respectful crawl & concurrency settings
ROBOTSTXT_OBEY = False
CONCURRENT_REQUESTS = 4
CONCURRENT_REQUESTS_PER_DOMAIN = 4
DOWNLOAD_DELAY = float(os.getenv("REQUEST_DELAY_MAX", "1.0"))
DOWNLOAD_DELAY_JITTER = 0.5
DOWNLOAD_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "20"))

AUTOTHROTTLE_ENABLED = True
AUTOTHROTTLE_START_DELAY = 0.75
AUTOTHROTTLE_MAX_DELAY = 5.0
AUTOTHROTTLE_TARGET_CONCURRENCY = 2.0

# Retries & Error Handling (Bonus 2)
RETRY_ENABLED = True
RETRY_TIMES = int(os.getenv("MAX_RETRIES", "3"))
RETRY_HTTP_CODES = [429, 500, 502, 503, 504]

# Default browser-like headers
DEFAULT_REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://www.croma.com",
    "Referer": "https://www.croma.com/",
}

# Middlewares
DOWNLOADER_MIDDLEWARES = {
    "croma_scrapy.middlewares.CromaHeadersMiddleware": 400,
    "croma_scrapy.middlewares.PlaywrightFallbackMiddleware": 585,
    # Higher number => sees the response first: TLS fallback runs before the heavier browser.
    "croma_scrapy.middlewares.TlsImpersonationFallbackMiddleware": 590,
}

# Pipelines
ITEM_PIPELINES = {
    "croma_scrapy.pipelines.MongoDBPipeline": 300,
}

# Logging (Bonus 3): keep console logging enabled and also write rotating file logs via SCRAPER_LOG_FILE
LOG_LEVEL = "INFO"
LOG_FILE = None
_log_path = Path(os.getenv("LOG_FILE", "logs/scraper.log"))
if not _log_path.is_absolute():
    _log_path = PROJECT_ROOT / _log_path
_log_path.parent.mkdir(parents=True, exist_ok=True)
SCRAPER_LOG_FILE = str(_log_path)
LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
LOG_DATEFORMAT = "%Y-%m-%d %H:%M:%S"

# Custom runtime & storage settings loaded from .env
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "croma_catalog")
MONGO_COLLECTION_NAME = os.getenv("MONGO_COLLECTION_NAME", "led_tvs")
MONGO_TIMEOUT_MS = int(os.getenv("MONGO_TIMEOUT_MS", "10000"))
SKIP_MONGO = env_bool("SKIP_MONGO", False)

_export_path = Path(os.getenv("EXPORT_JSON_PATH", "output/croma_led_tvs.json"))
if not _export_path.is_absolute():
    _export_path = PROJECT_ROOT / _export_path
EXPORT_JSON_PATH = str(_export_path)

CHANNEL_CODE = os.getenv("CHANNEL_CODE", "400049")
CATEGORY_MODE = os.getenv("CATEGORY_MODE", "all_urls")
MAX_PAGES_PER_CATEGORY = int(os.getenv("MAX_PAGES_PER_CATEGORY", "0"))
MAX_PRODUCTS = int(os.getenv("MAX_PRODUCTS", "0"))
SCRAPE_PDP_DETAILS = env_bool("SCRAPE_PDP_DETAILS", True)
SCRAPE_REVIEW_COUNTS = env_bool("SCRAPE_REVIEW_COUNTS", True)
CROMA_COOKIE = os.getenv("CROMA_COOKIE", "")
USE_BROWSER_FALLBACK = env_bool("USE_BROWSER_FALLBACK", False)
USE_TLS_IMPERSONATION = env_bool("USE_TLS_IMPERSONATION", True)

REQUEST_FINGERPRINTER_IMPLEMENTATION = "2.7"
FEED_EXPORT_ENCODING = "utf-8"
