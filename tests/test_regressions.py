"""Regression tests for bugs found in review (each one failed before the fix)."""
from __future__ import annotations

import unittest

import scrapy
from scrapy.http import Request, TextResponse
from scrapy.utils.test import get_crawler

from croma_scrapy.config import PARENT_LED_TV_TARGET, LED_TV_SUBCATEGORY_TARGETS, get_targets_for_mode
from croma_scrapy.items import CromaLedTvItem
from croma_scrapy.middlewares import CromaHeadersMiddleware
from croma_scrapy.parsers import parse_catalog_product
from croma_scrapy.pipelines import MongoDBPipeline
from croma_scrapy.spiders.croma_led_tvs import CromaLedTvSpider
from tests.test_scraper import FakeCollection, SAMPLE_CATALOG_PRODUCT_1


class TestRegressions(unittest.TestCase):
    def test_cookie_is_passed_via_request_cookies(self) -> None:
        mw = CromaHeadersMiddleware(cookie="_abck=A=B; bm_sz=C")
        req = Request("https://api.croma.com/x")
        mw.process_request(req)
        self.assertEqual(req.cookies, {"_abck": "A=B", "bm_sz": "C"})

    def test_all_urls_mode_includes_parent_first(self) -> None:
        targets = get_targets_for_mode("all_urls")
        self.assertEqual(targets[0], PARENT_LED_TV_TARGET)
        self.assertEqual(len(targets), 1 + len(LED_TV_SUBCATEGORY_TARGETS))

    def test_catalog_ranking_only_from_parent_category(self) -> None:
        sub = parse_catalog_product(SAMPLE_CATALOG_PRODUCT_1, LED_TV_SUBCATEGORY_TARGETS[0], 7)
        par = parse_catalog_product(SAMPLE_CATALOG_PRODUCT_1, PARENT_LED_TV_TARGET, 7)
        self.assertIsNone(sub["catalog_ranking"])
        self.assertEqual(par["catalog_ranking"], 7)
        self.assertEqual(sub["category_rankings"][LED_TV_SUBCATEGORY_TARGETS[0].category_id]["rank"], 7)
        self.assertTrue(par["image_url"])

    def test_rank_update_arriving_before_full_item_is_not_lost(self) -> None:
        pipe = MongoDBPipeline("x", "d", "c")
        pipe.collection = FakeCollection()
        pipe.process_item(CromaLedTvItem(
            product_id="1", category_rankings={"897": {"rank": 3}}, catalog_ranking=None,
            other_details={"source_categories": ["897"]}, _rank_update_only=True))
        pipe.process_item(CromaLedTvItem(
            product_id="1", product_name="TV", catalog_ranking=5,
            category_rankings={"392": {"rank": 5}}, other_details={"source_categories": ["392"]},
            scraped_at="t"))
        doc = pipe.collection.docs["1"] if hasattr(pipe.collection, "docs") else None
        self.assertIsNotNone(doc)
        self.assertEqual(set(doc["category_rankings"]), {"897", "392"})
        self.assertEqual(doc["catalog_ranking"], 5)

    def test_pagination_fans_out_from_first_page(self) -> None:
        crawler = get_crawler(CromaLedTvSpider)
        spider = CromaLedTvSpider.from_crawler(crawler, mode="parent", scrape_pdp="false",
                                               scrape_review_counts="false")
        body = ('{"products": [], "pagination": {"totalPages": 5, "pageSize": 21, "totalResults": 100}}'
                .replace('"products": []', '"products": [{"code": "1", "name": "t", "url": "/t/p/1"}]'))
        req = spider._make_catalog_request(PARENT_LED_TV_TARGET, 0)
        resp = TextResponse(req.url, body=body.encode(), request=req, encoding="utf-8")
        out = list(spider.parse_catalog_page(resp))
        pages = sorted(r.meta["page"] for r in out if isinstance(r, scrapy.Request))
        self.assertEqual(pages, [1, 2, 3, 4])


if __name__ == "__main__":
    unittest.main()
