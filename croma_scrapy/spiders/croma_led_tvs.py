"""Scrapy spider for Croma LED TV catalog pagination, PDP enrichment, and error handling."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urlencode

import scrapy
from scrapy.http import Response
from twisted.python.failure import Failure

from ..config import BASE_API_URL, CategoryTarget, get_targets_for_mode, parse_category_url
from ..items import CromaLedTvItem
from ..parsers import merge_pdp_into_item, parse_catalog_product, parse_pdp_html


class CromaLedTvSpider(scrapy.Spider):
    """Scrapes Croma LED TV categories with pagination, PDP detail scraping, and retries."""

    name = "croma_led_tvs"
    allowed_domains = ["croma.com", "www.croma.com", "api.croma.com"]

    def __init__(
        self,
        mode: Optional[str] = None,
        urls: Optional[str] = None,
        max_pages: Optional[int] = None,
        max_products: Optional[int] = None,
        scrape_pdp: Optional[str] = None,
        scrape_review_counts: Optional[str] = None,
        *args,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._cli_mode = mode
        self._cli_urls = [u.strip() for u in urls.split(",") if u.strip()] if urls else []
        self._cli_max_pages = int(max_pages) if max_pages is not None else None
        self._cli_max_products = int(max_products) if max_products is not None else None
        self._cli_scrape_pdp = scrape_pdp
        self._cli_scrape_reviews = scrape_review_counts

        self.seen_product_ids: Set[str] = set()
        self.failed_pages: List[tuple] = []
        self.targets: List[CategoryTarget] = []
        self.channel_code: str = "400049"
        self.max_pages_per_category: int = 0
        self.max_products: int = 0
        self.scrape_pdp_details: bool = True
        self.scrape_review_counts_enabled: bool = True
        self._stop_scheduling: bool = False

    @classmethod
    def from_crawler(cls, crawler, *args, **kwargs):
        spider = super().from_crawler(crawler, *args, **kwargs)
        settings = crawler.settings

        spider.channel_code = settings.get("CHANNEL_CODE", "400049")
        spider.max_pages_per_category = (
            spider._cli_max_pages
            if spider._cli_max_pages is not None
            else int(settings.getint("MAX_PAGES_PER_CATEGORY", 0))
        )
        spider.max_products = (
            spider._cli_max_products
            if spider._cli_max_products is not None
            else int(settings.getint("MAX_PRODUCTS", 0))
        )
        spider.scrape_pdp_details = (
            spider._parse_bool(spider._cli_scrape_pdp)
            if spider._cli_scrape_pdp is not None
            else bool(settings.getbool("SCRAPE_PDP_DETAILS", True))
        )
        spider.scrape_review_counts_enabled = (
            spider._parse_bool(spider._cli_scrape_reviews)
            if spider._cli_scrape_reviews is not None
            else bool(settings.getbool("SCRAPE_REVIEW_COUNTS", True))
        )

        if spider._cli_urls:
            spider.targets = [parse_category_url(u) for u in spider._cli_urls]
        else:
            mode = spider._cli_mode or settings.get("CATEGORY_MODE", "all_urls")
            spider.targets = get_targets_for_mode(mode)

        spider._attach_rotating_file_logger(settings.get("SCRAPER_LOG_FILE", ""))
        return spider

    @staticmethod
    def _parse_bool(value: str) -> bool:
        return value.strip().lower() in {"1", "true", "yes", "on"}

    def _attach_rotating_file_logger(self, log_file: str) -> None:
        if not log_file:
            return
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        root_logger = logging.getLogger()
        resolved = str(log_path.resolve())
        for existing in root_logger.handlers:
            if isinstance(existing, RotatingFileHandler) and existing.baseFilename == resolved:
                return
        handler = RotatingFileHandler(
            log_path,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        handler.setLevel(logging.INFO)
        handler.setFormatter(
            logging.Formatter(
                fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        root_logger.addHandler(handler)

    def _build_category_api_url(self, target: CategoryTarget, page: int) -> str:
        params = urlencode(
            {
                "currentPage": page,
                "query": target.query,
                "fields": "FULL",
                "channel": "WEB",
                "channelCode": self.channel_code,
            }
        )
        return f"{BASE_API_URL}/searchservices/v1/category/{target.category_id}?{params}"

    def _make_catalog_request(self, target: CategoryTarget, page: int) -> scrapy.Request:
        return scrapy.Request(
            url=self._build_category_api_url(target, page),
            callback=self.parse_catalog_page,
            errback=self.handle_catalog_error,
            meta={
                "target": target,
                "page": page,
                "handle_httpstatus_all": True,
            },
            dont_filter=True,
        )

    async def start(self):
        """Yield initial Scrapy requests for all configured Croma LED TV targets (Scrapy 2.13+ async API)."""
        self.logger.info(
            "Starting Scrapy crawl | targets=%d | pdp=%s | max_pages=%d | max_products=%d",
            len(self.targets),
            self.scrape_pdp_details,
            self.max_pages_per_category,
            self.max_products,
        )
        for target in self.targets:
            yield self._make_catalog_request(target, page=0)

    def parse_catalog_page(self, response: Response):
        target: CategoryTarget = response.meta["target"]
        page: int = response.meta["page"]

        if response.status != 200:
            self.crawler.stats.inc_value("croma/catalog_http_errors")
            self._record_failed_page(target, page)
            self.logger.error(
                "Catalog HTTP %d | category=%s | page=%d | url=%s",
                response.status,
                target.category_id,
                page,
                response.url,
            )
            return

        try:
            payload = response.json()
        except ValueError as exc:
            self.crawler.stats.inc_value("croma/catalog_json_errors")
            self._record_failed_page(target, page)
            self.logger.error(
                "Invalid JSON in catalog response | category=%s | page=%d | error=%s",
                target.category_id,
                page,
                exc,
            )
            return

        pagination = payload.get("pagination") or {}
        total_pages = int(pagination.get("totalPages") or 1)
        page_size = int(pagination.get("pageSize") or 21)
        total_results = int(pagination.get("totalResults") or 0)
        products = payload.get("products") or []

        self.crawler.stats.inc_value("croma/catalog_pages_scraped")
        self.logger.info(
            "Category '%s' (%s) | page=%d/%d | items=%d | totalResults=%d",
            target.name,
            target.category_id,
            page + 1,
            total_pages,
            len(products),
            total_results,
        )

        if not products:
            return

        for idx, raw_product in enumerate(products):
            rank = page * page_size + idx + 1
            try:
                item_dict = parse_catalog_product(raw_product, target, rank)
            except ValueError as exc:
                self.logger.warning(
                    "Skipping malformed product | category=%s | page=%d | reason=%s",
                    target.category_id,
                    page,
                    exc,
                )
                continue

            pid = item_dict["product_id"]
            self.crawler.stats.inc_value("croma/catalog_items_seen")

            if pid in self.seen_product_ids:
                # Duplicate across overlapping subcategories -> merge rank/category without re-scraping PDP
                yield CromaLedTvItem(
                    product_id=pid,
                    category_rankings=item_dict["category_rankings"],
                    catalog_ranking=item_dict["catalog_ranking"],
                    other_details={"source_categories": [target.category_id]},
                    _rank_update_only=True,
                )
                continue

            if self.max_products > 0 and len(self.seen_product_ids) >= self.max_products:
                self._stop_scheduling = True
                self.logger.info("Reached MAX_PRODUCTS=%d", self.max_products)
                break

            self.seen_product_ids.add(pid)
            self.crawler.stats.inc_value("croma/unique_products")

            if self.scrape_pdp_details and item_dict.get("product_url"):
                yield scrapy.Request(
                    url=item_dict["product_url"],
                    callback=self.parse_pdp,
                    errback=self.handle_pdp_error,
                    meta={
                        "item": item_dict,
                        "is_html_pdp": True,
                        "handle_httpstatus_all": True,
                    },
                    dont_filter=True,
                )
            elif self.scrape_review_counts_enabled:
                yield self._make_review_count_request(item_dict)
            else:
                yield CromaLedTvItem(**item_dict)

        # Fan out the remaining pages from page 0 only. Chaining page N -> N+1 meant a single
        # failed page silently truncated the rest of the category.
        if page == 0:
            last_page = total_pages
            if self.max_pages_per_category > 0:
                last_page = min(last_page, self.max_pages_per_category)
            for next_page in range(1, last_page):
                if self._stop_scheduling:
                    break
                yield self._make_catalog_request(target, page=next_page)

    def _record_failed_page(self, target: CategoryTarget, page: int) -> None:
        self.failed_pages.append((target.category_id, page))
        self.crawler.stats.inc_value("croma/catalog_pages_failed")

    def closed(self, reason: str) -> None:
        """Make an incomplete crawl impossible to miss in the logs."""
        if self.failed_pages:
            self.logger.error(
                "INCOMPLETE CRAWL: %d catalog page(s) failed after retries: %s",
                len(self.failed_pages),
                sorted(self.failed_pages),
            )

    def _make_review_count_request(self, item_dict: Dict[str, Any]) -> scrapy.Request:
        pid = item_dict["product_id"]
        rc_url = f"{BASE_API_URL}/productdetails/allchannels/v1/reviewcount/{pid}"
        return scrapy.Request(
            url=rc_url,
            callback=self.parse_review_counts,
            errback=self.handle_review_error,
            meta={"item": item_dict, "handle_httpstatus_all": True},
            dont_filter=True,
        )

    def parse_pdp(self, response: Response):
        item_dict: Dict[str, Any] = response.meta["item"]
        pid = item_dict["product_id"]

        if response.status != 200:
            self.crawler.stats.inc_value("croma/pdp_http_errors")
            self.logger.warning(
                "PDP HTTP %d (continuing with catalog data) | product_id=%s | url=%s",
                response.status,
                pid,
                response.url,
            )
            yield CromaLedTvItem(**item_dict)
            return

        try:
            pdp_data = parse_pdp_html(response.text)
            merge_pdp_into_item(item_dict, pdp_data)
            self.crawler.stats.inc_value("croma/pdp_enriched")
        except Exception as exc:
            self.crawler.stats.inc_value("croma/pdp_parse_errors")
            self.logger.warning(
                "PDP parse error (continuing with catalog data) | product_id=%s | error=%s",
                pid,
                exc,
            )

        if self.scrape_review_counts_enabled:
            yield self._make_review_count_request(item_dict)
        else:
            yield CromaLedTvItem(**item_dict)

    def parse_review_counts(self, response: Response):
        item_dict: Dict[str, Any] = response.meta["item"]
        pid = item_dict["product_id"]

        if response.status == 200:
            try:
                breakdown = response.json()
                if isinstance(breakdown, dict):
                    item_dict.setdefault("product_rating", {})["star_breakdown"] = breakdown
            except ValueError:
                self.logger.warning("Invalid reviewcount JSON | product_id=%s", pid)
        else:
            self.logger.warning(
                "Reviewcount HTTP %d | product_id=%s",
                response.status,
                pid,
            )

        yield CromaLedTvItem(**item_dict)

    def handle_catalog_error(self, failure: Failure) -> None:
        req = failure.request
        target: Optional[CategoryTarget] = req.meta.get("target")
        self.crawler.stats.inc_value("croma/catalog_network_errors")
        if target is not None:
            self._record_failed_page(target, req.meta.get("page", -1))
        self.logger.error(
            "Catalog request failed | category=%s | url=%s | error=%s",
            target.category_id if target else "unknown",
            req.url,
            failure.getErrorMessage(),
        )

    def handle_pdp_error(self, failure: Failure):
        item_dict: Dict[str, Any] = failure.request.meta["item"]
        self.crawler.stats.inc_value("croma/pdp_network_errors")
        self.logger.warning(
            "PDP network error (yielding catalog data) | product_id=%s | error=%s",
            item_dict.get("product_id"),
            failure.getErrorMessage(),
        )
        yield CromaLedTvItem(**item_dict)

    def handle_review_error(self, failure: Failure):
        item_dict: Dict[str, Any] = failure.request.meta["item"]
        self.logger.warning(
            "Reviewcount request failed | product_id=%s | error=%s",
            item_dict.get("product_id"),
            failure.getErrorMessage(),
        )
        yield CromaLedTvItem(**item_dict)
