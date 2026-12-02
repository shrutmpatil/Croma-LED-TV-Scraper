"""Comprehensive unit and Scrapy component tests for the Croma LED TV scraper."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock

import scrapy
from scrapy.http import HtmlResponse, Request, TextResponse
from scrapy.utils.test import get_crawler
from twisted.python.failure import Failure

from croma_scrapy.config import (
    LED_TV_SUBCATEGORY_TARGETS,
    CategoryTarget,
    get_targets_for_mode,
    parse_category_url,
)
from croma_scrapy.items import CromaLedTvItem
from croma_scrapy.middlewares import CromaHeadersMiddleware, PlaywrightFallbackMiddleware
from croma_scrapy.parsers import parse_catalog_product, parse_pdp_html
from croma_scrapy.pipelines import MongoDBPipeline
from croma_scrapy.spiders.croma_led_tvs import CromaLedTvSpider

SAMPLE_CATALOG_PRODUCT_1 = {
    "code": "323555",
    "name": "Croma 140 cm (55 inch) 4 Star QLED 4K Ultra HD Smart Google TV 5.0 (2026 model)",
    "manufacturer": "Croma",
    "manufacturerAID": "b-0082",
    "price": {"formattedValue": "₹35,990", "priceType": "BUY", "value": 35990},
    "mrp": {"formattedValue": "₹50,000", "priceType": "FROM", "value": 50000},
    "discountValue": "28%",
    "averageRating": 4.8095238095,
    "finalReviewRating": 4.9,
    "numberOfRatings": 21,
    "numberOfReviews": 16,
    "url": "/croma-140-cm-55-inch-4-star-qled-4k-ultra-hd-smart-google-tv-5-0/p/323555",
    "summary": "E-Croma QLED 140cm 55UGQ024651 GTV UHD",
    "quickViewDesc": (
        "<ul><li>QLED 4K Ultra HD, 3840 x 2160 pixels</li>"
        "<li>Google TV 5.0</li></ul>"
    ),
    "standardWarranty": ["12"],
    "categoryL0": "997",
    "categoryL1": "392",
    "categoryL2": "897",
    "plpImage": "https://media.tatacroma.com/example.png",
    "productLiveDate": "2026-08-04T03:53:06",
    "productMessage": "5% off on No Cost EMI",
    "rankingScore": 140,
    "relevancyScore": 30,
    "plmStatus": "ZA",
    "stockFlag": ["LA-E009"],
}

SAMPLE_CATALOG_PRODUCT_2 = {
    "code": "323781",
    "name": "Croma 80 cm (32 inch) 1 Star HD Ready LED TV (2026 model)",
    "manufacturer": "Croma",
    "price": {"formattedValue": "₹9,490", "priceType": "BUY", "value": 9490},
    "mrp": {"formattedValue": "₹13,000", "priceType": "FROM", "value": 13000},
    "discountValue": "27%",
    "averageRating": 4.7,
    "numberOfRatings": 25,
    "numberOfReviews": 10,
    "url": "/croma-80-cm-32-inch-1-star-hd-ready-led-tv/p/323781",
    "summary": "HD Ready LED TV",
    "quickViewDesc": "<ul><li>HD Ready 1366 x 768</li></ul>",
}

SAMPLE_PDP_HTML = """
<!DOCTYPE html>
<html>
<head>
  <script type="application/ld+json">
  {
    "@context": "https://schema.org/",
    "@type": "Product",
    "name": "Croma 140 cm (55 inch) 4 Star QLED 4K Ultra HD Smart Google TV 5.0 (2026 model)",
    "description": "<p>Fallback JSON-LD</p>
<p>With unescaped newline</p>",
    "brand": { "@type": "Brand", "name": "Croma" },
    "sku": "323555"
  }
  </script>
</head>
<body>
  <h1 class="pd-title pd-title-normal">Croma 140 cm (55 inch) 4 Star QLED 4K Ultra HD Smart Google TV 5.0 (2026 model) </h1>
  <span class="amount" id="pdp-product-price" data-testid="new-price" value="35990.00"> ₹35,990.00 </span>
  <section>
    <div class="key-features-box">
      <h2 class="feature-text">Key Features</h2>
      <div class="cp-keyfeature pd-eligibility-wrap">
        <ul>
          <li>55 inch QLED 4K Ultra HD Display</li>
          <li>Google TV 5.0 with Dolby Digital</li>
        </ul>
      </div>
    </div>
  </section>
  <div class="MuiPaper-root MuiAccordion-root accordian-item Mui-expanded" id="panel1">
    <div id="panel1bh-header">
      <div class="MuiAccordionSummary-content">
        <h2 class="MuiTypography-root accorian-title">Overview</h2>
      </div>
    </div>
    <div id="panel1bh-content" role="region">
      <div class="cp-overview pd-eligibility-wrap" id="overview_inner_container">
        <p><strong>Ultra HD 4K QLED Display</strong></p>
        <p>Ultra HD 4K QLED Display delivers crisp visuals with HDR10 support.</p>
        <p>&nbsp;</p>
        <p>120Hz Game Mode and MEMC ensure smooth motion handling.</p>
      </div>
    </div>
  </div>
  <div class="cp-accordian">
    <div class="MuiPaper-root MuiAccordion-root accordian-item Mui-expanded" id="panel2">
      <div id="panel2bh-header">
        <div class="MuiAccordionSummary-content">
          <h2 class="MuiTypography-root accorian-title">Specifications</h2>
        </div>
      </div>
      <div id="panel2bh-content" role="region">
        <div class="cp-specification" id="specification_container">
          <ul class="cp-specification-info">
            <li><h3 class="title">Television Category</h3></li>
            <li>
              <ul class="cp-specification-spec-info">
                <div>
                  <li class="cp-specification-spec-title"><h4>Television Type</h4></li>
                  <li class="cp-specification-spec-details">QLED TV </li>
                </div>
              </ul>
              <ul class="cp-specification-spec-info">
                <div>
                  <li class="cp-specification-spec-title"><h4>Display Resolution</h4></li>
                  <li class="cp-specification-spec-details">3840 x 2160 </li>
                </div>
              </ul>
            </li>
          </ul>
          <ul class="cp-specification-info">
            <li><h3 class="title">Manufacturer Details</h3></li>
            <li>
              <ul class="cp-specification-spec-info">
                <div>
                  <li class="cp-specification-spec-title"><h4>Brand</h4></li>
                  <li class="cp-specification-spec-details">
                    <a href="/croma-store/b/b-0082" class="brand-url-pdp">Croma  | Croma </a>
                  </li>
                </div>
              </ul>
              <ul class="cp-specification-spec-info">
                <div>
                  <li class="cp-specification-spec-title"><h4>Model Number</h4></li>
                  <li class="cp-specification-spec-details">CREL055UGQ024651 </li>
                </div>
              </ul>
            </li>
          </ul>
        </div>
      </div>
    </div>
  </div>
</body>
</html>
"""


class FakeCollection:
    """Minimal in-memory MongoDB Collection mock supporting indexes, upserts, and find."""

    def __init__(self) -> None:
        self.indexes: List[Dict[str, Any]] = []
        self.docs: Dict[str, Dict[str, Any]] = {}

    def create_index(self, keys: Any, unique: bool = False, name: str = "") -> str:
        self.indexes.append({"keys": keys, "unique": unique, "name": name})
        return name

    def update_one(self, filt: Dict[str, Any], update: Dict[str, Any], upsert: bool = False) -> Any:
        pid = filt["product_id"]
        is_new = pid not in self.docs
        if is_new and upsert:
            self.docs[pid] = {}
        doc = self.docs[pid]

        for k, v in (update.get("$set") or {}).items():
            self._set_nested(doc, k, v)
        if is_new:
            for k, v in (update.get("$setOnInsert") or {}).items():
                self._set_nested(doc, k, v)
        for k, op in (update.get("$addToSet") or {}).items():
            existing = self._get_nested(doc, k) or []
            for item in op.get("$each", []):
                if item not in existing:
                    existing.append(item)
            self._set_nested(doc, k, existing)

        res = MagicMock()
        res.upserted_id = pid if is_new else None
        return res

    @staticmethod
    def _set_nested(doc: Dict[str, Any], dotted_key: str, value: Any) -> None:
        parts = dotted_key.split(".")
        cur = doc
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        cur[parts[-1]] = value

    @staticmethod
    def _get_nested(doc: Dict[str, Any], dotted_key: str) -> Any:
        cur: Any = doc
        for part in dotted_key.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return None
            cur = cur[part]
        return cur

    def find(self, _filt: Dict[str, Any], _proj: Dict[str, Any]) -> Any:
        cursor = MagicMock()
        items = list(self.docs.values())
        cursor.sort.return_value = cursor
        cursor.__iter__ = lambda _self: iter(items)
        return cursor


class TestCromaScrapy(unittest.TestCase):
    def test_all_13_targets_and_url_parser(self) -> None:
        self.assertEqual(len(LED_TV_SUBCATEGORY_TARGETS), 13)
        filtered = LED_TV_SUBCATEGORY_TARGETS[-1]
        self.assertEqual(filtered.category_id, "997")
        self.assertTrue(filtered.query.endswith("delivery_mode:Home Delivery"))
        self.assertEqual(parse_category_url(filtered.web_url).query, filtered.query)
        self.assertEqual(len(get_targets_for_mode("parent")), 1)
        self.assertEqual(len(get_targets_for_mode("both")), 14)

    def test_catalog_and_pdp_parsing(self) -> None:
        target = CategoryTarget(
            "QLED TVs",
            "897",
            "https://www.croma.com/televisions-accessories/led-tvs/qled-tvs/c/897",
        )
        item = parse_catalog_product(SAMPLE_CATALOG_PRODUCT_1, target, rank=1)
        self.assertEqual(item["product_id"], "323555")
        self.assertEqual(item["brand"], "Croma")
        self.assertEqual(item["price"]["selling_price"], 35990)
        # Rank inside a sub-category is NOT the global catalog ranking.
        self.assertIsNone(item["catalog_ranking"])
        self.assertEqual(item["category_rankings"]["897"]["rank"], 1)
        self.assertEqual(item["product_rating"]["average_rating"], 4.81)

        pdp = parse_pdp_html(SAMPLE_PDP_HTML)
        self.assertIn("Ultra HD 4K QLED Display delivers crisp visuals", pdp["detailed_description"])
        self.assertEqual(pdp["pdp_brand"], "Croma")
        self.assertEqual(pdp["pdp_price"], 35990.0)
        self.assertEqual(len(pdp["key_features"]), 2)
        self.assertEqual(pdp["specifications"]["Television Category"]["Television Type"], "QLED TV")
        self.assertEqual(pdp["specifications"]["Manufacturer Details"]["Model Number"], "CREL055UGQ024651")

    def test_scrapy_spider_pagination_dedup_pdp_and_errbacks(self) -> None:
        crawler = get_crawler(CromaLedTvSpider, settings_dict={"SCRAPER_LOG_FILE": ""})
        spider = CromaLedTvSpider.from_crawler(crawler, mode="parent")

        target_897 = CategoryTarget("QLED TVs", "897", "https://www.croma.com/c/897")
        target_999 = CategoryTarget("4K TVs", "999", "https://www.croma.com/c/999")

        # Verify async start() yields initial Scrapy Request(s) in Scrapy 2.19+
        import asyncio
        async def _collect_start():
            return [req async for req in spider.start()]
        start_reqs = asyncio.run(_collect_start())
        self.assertEqual(len(start_reqs), 1)
        self.assertIn("/category/392?", start_reqs[0].url)

        # Page 0 of category 897 -> schedules PDP for 323555 + next page (page=1)
        req_p0 = Request(
            "https://api.croma.com/searchservices/v1/category/897?currentPage=0",
            meta={"target": target_897, "page": 0},
        )
        resp_p0 = TextResponse(
            url=req_p0.url,
            request=req_p0,
            status=200,
            body=json.dumps(
                {
                    "pagination": {"currentPage": 0, "pageSize": 1, "totalPages": 2, "totalResults": 2},
                    "products": [SAMPLE_CATALOG_PRODUCT_1],
                }
            ).encode("utf-8"),
        )
        out_p0 = list(spider.parse_catalog_page(resp_p0))
        self.assertEqual(len(out_p0), 2)
        pdp_req = out_p0[0]
        next_page_req = out_p0[1]
        self.assertIsInstance(pdp_req, scrapy.Request)
        self.assertTrue(pdp_req.meta["is_html_pdp"])
        self.assertEqual(next_page_req.meta["page"], 1)

        # Parse PDP for 323555 -> chains to reviewcount API
        pdp_resp = HtmlResponse(
            url=pdp_req.url,
            request=pdp_req,
            status=200,
            body=SAMPLE_PDP_HTML.encode("utf-8"),
        )
        out_pdp = list(spider.parse_pdp(pdp_resp))
        self.assertEqual(len(out_pdp), 1)
        rc_req = out_pdp[0]
        self.assertIn("/reviewcount/323555", rc_req.url)

        rc_resp = TextResponse(
            url=rc_req.url,
            request=rc_req,
            status=200,
            body=json.dumps({"1": 0, "2": 0, "3": 0, "4": 4, "5": 17}).encode("utf-8"),
        )
        items_323555 = list(spider.parse_review_counts(rc_resp))
        self.assertEqual(len(items_323555), 1)
        self.assertIsInstance(items_323555[0], CromaLedTvItem)
        self.assertEqual(items_323555[0]["product_rating"]["star_breakdown"]["5"], 17)
        self.assertTrue(items_323555[0]["other_details"]["pdp_enriched"])

        # Overlapping category 999 containing 323555 -> yields rank merge update without re-scraping PDP
        req_999 = Request(
            "https://api.croma.com/searchservices/v1/category/999?currentPage=0",
            meta={"target": target_999, "page": 0},
        )
        resp_999 = TextResponse(
            url=req_999.url,
            request=req_999,
            status=200,
            body=json.dumps(
                {
                    "pagination": {"currentPage": 0, "pageSize": 21, "totalPages": 1, "totalResults": 1},
                    "products": [SAMPLE_CATALOG_PRODUCT_1],
                }
            ).encode("utf-8"),
        )
        out_999 = list(spider.parse_catalog_page(resp_999))
        self.assertEqual(len(out_999), 1)
        self.assertIsInstance(out_999[0], CromaLedTvItem)
        self.assertTrue(out_999[0]["_rank_update_only"])

        # PDP network error fallback -> yields catalog item gracefully
        err_item = parse_catalog_product(SAMPLE_CATALOG_PRODUCT_2, target_897, rank=2)
        err_req = Request("https://www.croma.com/p/323781", meta={"item": err_item})
        fallback_items = list(spider.handle_pdp_error(Failure(TimeoutError("timed out")) if False else self._make_failure(err_req)))
        self.assertEqual(len(fallback_items), 1)
        self.assertEqual(fallback_items[0]["product_id"], "323781")

    @staticmethod
    def _make_failure(request: Request) -> Failure:
        try:
            raise TimeoutError("timed out")
        except TimeoutError as exc:
            f = Failure(exc)
            f.request = request  # type: ignore[attr-defined]
            return f

    def test_mongodb_pipeline_upsert_dedup_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            export_path = Path(tmpdir) / "export.json"
            fake_client = MagicMock()
            fake_col = FakeCollection()
            fake_db = MagicMock()
            fake_db.__getitem__.return_value = fake_col
            fake_client.__getitem__.return_value = fake_db
            fake_client.admin.command.return_value = {"ok": 1}

            crawler = get_crawler(CromaLedTvSpider, settings_dict={"SCRAPER_LOG_FILE": ""})
            spider = CromaLedTvSpider.from_crawler(crawler, mode="parent")

            pipeline = MongoDBPipeline(
                mongo_uri="mongodb+srv://user:pass@cluster.mongodb.net/",
                db_name="croma_catalog",
                collection_name="led_tvs",
                export_json_path=str(export_path),
                client=fake_client,
                crawler=crawler,
            )
            pipeline.open_spider()
            self.assertTrue(any(idx["unique"] for idx in fake_col.indexes))

            target_897 = CategoryTarget("QLED TVs", "897", "https://www.croma.com/c/897")
            full_item = CromaLedTvItem(**parse_catalog_product(SAMPLE_CATALOG_PRODUCT_1, target_897, rank=1))
            pipeline.process_item(full_item)

            rank_update = CromaLedTvItem(
                product_id="323555",
                category_rankings={"999": {"category_name": "4K TVs", "rank": 3, "category_url": "https://www.croma.com/c/999"}},
                other_details={"source_categories": ["999"]},
                _rank_update_only=True,
            )
            pipeline.process_item(rank_update)
            pipeline.close_spider()

            self.assertEqual(len(fake_col.docs), 1)
            doc = fake_col.docs["323555"]
            self.assertEqual(sorted(doc["other_details"]["source_categories"]), ["897", "999"])
            self.assertEqual(doc["category_rankings"]["999"]["rank"], 3)

            exported = json.loads(export_path.read_text(encoding="utf-8"))
            self.assertEqual(len(exported), 1)

    def test_middlewares_headers_and_playwright_fallback(self) -> None:
        crawler = get_crawler(
            CromaLedTvSpider,
            settings_dict={"CROMA_COOKIE": "AKA_A2=A", "USE_BROWSER_FALLBACK": True, "SCRAPER_LOG_FILE": ""},
        )
        spider = CromaLedTvSpider.from_crawler(crawler, mode="parent")

        hdr_mw = CromaHeadersMiddleware.from_crawler(crawler)
        req = Request("https://www.croma.com/p/323555", meta={"is_html_pdp": True})
        hdr_mw.process_request(req)
        self.assertEqual(req.cookies, {"AKA_A2": "A"})  # header would be stripped by CookiesMiddleware
        self.assertIn(b"text/html", req.headers[b"Accept"])

        import asyncio

        pw_mw = PlaywrightFallbackMiddleware.from_crawler(crawler)
        pw_mw._worker = MagicMock()
        pw_mw._worker.fetch.return_value = (200, '{"products": []}')
        resp_403 = HtmlResponse(url="https://api.croma.com/test", request=req, status=403, body=b"Access Denied")
        fb_resp = asyncio.run(pw_mw.process_response(req, resp_403))
        self.assertEqual(fb_resp.status, 200)
        self.assertEqual(fb_resp.body, b'{"products": []}')
        pw_mw.spider_closed()


if __name__ == "__main__":
    unittest.main()
