"""CLI entrypoint that configures and runs the Scrapy Croma LED TV spider."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
from typing import List, Optional

PROJECT_DIR = Path(__file__).resolve().parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))
os.environ.setdefault("SCRAPY_SETTINGS_MODULE", "croma_scrapy.settings")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the Scrapy Croma LED TV catalog & PDP scraper into MongoDB."
    )
    parser.add_argument(
        "--mode",
        choices=["parent", "all_urls", "both"],
        help="Category target mode: 'parent' (392), 'all_urls' (13 URLs), or 'both'.",
    )
    parser.add_argument(
        "--url",
        action="append",
        dest="urls",
        help="Optional custom Croma /c/<id> URL to scrape (can be passed multiple times).",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        help="Limit pages scraped per category (0 = unlimited).",
    )
    parser.add_argument(
        "--max-products",
        type=int,
        help="Limit unique products scraped across the run (0 = unlimited).",
    )
    parser.add_argument(
        "--no-pdp",
        action="store_true",
        help="Skip individual Product Detail Page scraping (catalog API only).",
    )
    parser.add_argument(
        "--skip-mongo",
        action="store_true",
        help="Run without MongoDB and export scraped JSON directly to --export-json.",
    )
    parser.add_argument(
        "--browser-fallback",
        action="store_true",
        help="Enable optional Playwright Chromium fallback when Scrapy receives HTTP 403.",
    )
    parser.add_argument(
        "--no-tls-impersonation",
        action="store_true",
        help="Disable the curl_cffi Chrome-TLS fallback used when Croma returns HTTP 403.",
    )
    parser.add_argument(
        "--export-json",
        type=str,
        help="Output JSON file path for exported collection.",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    settings = get_project_settings()

    if args.skip_mongo:
        settings.set("SKIP_MONGO", True, priority="cmdline")
    if args.browser_fallback:
        settings.set("USE_BROWSER_FALLBACK", True, priority="cmdline")
    if args.no_tls_impersonation:
        settings.set("USE_TLS_IMPERSONATION", False, priority="cmdline")
    if args.export_json:
        settings.set("EXPORT_JSON_PATH", args.export_json, priority="cmdline")

    spider_kwargs = {}
    if args.mode:
        spider_kwargs["mode"] = args.mode
    if args.urls:
        spider_kwargs["urls"] = ",".join(args.urls)
    if args.max_pages is not None:
        spider_kwargs["max_pages"] = args.max_pages
    if args.max_products is not None:
        spider_kwargs["max_products"] = args.max_products
    if args.no_pdp:
        spider_kwargs["scrape_pdp"] = "false"

    process = CrawlerProcess(settings)
    crawler = process.create_crawler(CromaLedTvSpider)
    process.crawl(crawler, **spider_kwargs)
    process.start()

    stats = crawler.stats.get_stats() if crawler.stats else {}
    unique_count = int(stats.get("croma/unique_products", 0))
    http_403_count = int(stats.get("downloader/response_status_count/403", 0))
    if unique_count == 0 and http_403_count > 0:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
