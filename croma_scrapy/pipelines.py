"""Scrapy item pipelines for MongoDB (local or Atlas) persistence and JSON export."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from itemadapter import ItemAdapter
from pymongo import ASCENDING, MongoClient
from pymongo.errors import PyMongoError
from scrapy.exceptions import DropItem

logger = logging.getLogger("croma_scrapy.pipelines")


class MongoDBPipeline:
    """Stores deduplicated LED TV records in MongoDB using unique `product_id` upserts."""

    def __init__(
        self,
        mongo_uri: str,
        db_name: str,
        collection_name: str,
        timeout_ms: int = 10000,
        export_json_path: str = "",
        skip_mongo: bool = False,
        client: Optional[MongoClient] = None,
        crawler=None,
    ) -> None:
        self.mongo_uri = mongo_uri
        self.db_name = db_name
        self.collection_name = collection_name
        self.timeout_ms = timeout_ms
        self.export_json_path = export_json_path
        self.skip_mongo = skip_mongo
        self.client: Optional[MongoClient] = client
        self.crawler = crawler
        self.collection = None
        self._fallback_items: Dict[str, Dict[str, Any]] = {}

    @classmethod
    def from_crawler(cls, crawler):
        return cls(
            mongo_uri=crawler.settings.get("MONGO_URI", "mongodb://localhost:27017"),
            db_name=crawler.settings.get("MONGO_DB_NAME", "croma_catalog"),
            collection_name=crawler.settings.get("MONGO_COLLECTION_NAME", "led_tvs"),
            timeout_ms=int(crawler.settings.getint("MONGO_TIMEOUT_MS", 10000)),
            export_json_path=crawler.settings.get("EXPORT_JSON_PATH", ""),
            skip_mongo=bool(crawler.settings.getbool("SKIP_MONGO", False)),
            crawler=crawler,
        )

    def _inc_stat(self, key: str) -> None:
        if self.crawler and self.crawler.stats:
            self.crawler.stats.inc_value(key)

    def open_spider(self) -> None:
        if self.skip_mongo:
            logger.info("SKIP_MONGO=true; skipping MongoDB connection and writing JSON only.")
            return

        if self.client is None:
            self.client = MongoClient(
                self.mongo_uri,
                serverSelectionTimeoutMS=self.timeout_ms,
            )

        try:
            self.client.admin.command("ping")
            db = self.client[self.db_name]
            self.collection = db[self.collection_name]
            self.collection.create_index(
                [("product_id", ASCENDING)],
                unique=True,
                name="uniq_product_id",
            )
            self.collection.create_index([("brand", ASCENDING)], name="idx_brand")
            self.collection.create_index(
                [("price.selling_price", ASCENDING)],
                name="idx_selling_price",
            )
            self.collection.create_index(
                [("catalog_ranking", ASCENDING)],
                name="idx_catalog_ranking",
            )
            logger.info(
                "MongoDB ready | db=%s | collection=%s",
                self.db_name,
                self.collection_name,
            )
        except PyMongoError as exc:
            logger.error("MongoDB connection/index setup failed: %s", exc)
            raise

    def process_item(self, item):
        doc = ItemAdapter(item).asdict()
        product_id = doc.get("product_id")
        if not product_id:
            raise DropItem("Item missing required 'product_id'.")

        rank_update_only = bool(doc.pop("_rank_update_only", False))
        category_rankings = doc.get("category_rankings") or {}
        source_categories = (doc.get("other_details") or {}).get("source_categories") or []

        if self.skip_mongo:
            self._merge_in_memory(product_id, doc, rank_update_only)
            return item

        assert self.collection is not None
        set_fields: Dict[str, Any] = {}
        if not rank_update_only:
            set_fields.update(
                {
                    "product_id": product_id,
                    "product_name": doc.get("product_name"),
                    "brand": doc.get("brand"),
                    "price": doc.get("price"),
                    "image_url": doc.get("image_url"),
                    "product_rating": doc.get("product_rating"),
                    "product_description": doc.get("product_description"),
                    "product_url": doc.get("product_url"),
                    "scraped_at": doc.get("scraped_at"),
                }
            )
            other_details = dict(doc.get("other_details") or {})
            other_details.pop("source_categories", None)
            for key, value in other_details.items():
                set_fields[f"other_details.{key}"] = value

        # Only the parent listing supplies a catalog_ranking; never overwrite it with None.
        if doc.get("catalog_ranking") is not None:
            set_fields["catalog_ranking"] = doc["catalog_ranking"]

        for cat_id, rank_info in category_rankings.items():
            set_fields[f"category_rankings.{cat_id}"] = rank_info

        update_doc: Dict[str, Any] = {}
        if set_fields:
            update_doc["$set"] = set_fields
        if not rank_update_only:
            update_doc["$setOnInsert"] = {"first_scraped_at": doc.get("scraped_at")}
        # NOTE: rank-only updates must upsert too. The full item may still be waiting on its
        # PDP request, so the rank update can arrive first; with upsert=False it was lost.
        if source_categories:
            update_doc["$addToSet"] = {
                "other_details.source_categories": {"$each": source_categories}
            }

        try:
            result = self.collection.update_one(
                {"product_id": product_id},
                update_doc,
                upsert=True,
            )
            if result.upserted_id is not None:
                self._inc_stat("mongodb/inserted")
            else:
                self._inc_stat("mongodb/updated")
        except PyMongoError as exc:
            self._inc_stat("mongodb/errors")
            logger.error("MongoDB upsert failed for product_id=%s: %s", product_id, exc)

        return item

    def _merge_in_memory(
        self,
        product_id: str,
        doc: Dict[str, Any],
        rank_update_only: bool,
    ) -> None:
        if product_id not in self._fallback_items:
            if not rank_update_only:
                self._fallback_items[product_id] = doc
            return
        existing = self._fallback_items[product_id]
        existing.setdefault("category_rankings", {}).update(doc.get("category_rankings") or {})
        cats = existing.setdefault("other_details", {}).setdefault("source_categories", [])
        for cat in (doc.get("other_details") or {}).get("source_categories") or []:
            if cat not in cats:
                cats.append(cat)

    def close_spider(self) -> None:
        try:
            if self.export_json_path:
                out_path = Path(self.export_json_path)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                if self.skip_mongo:
                    docs: List[Dict[str, Any]] = list(self._fallback_items.values())
                elif self.collection is not None:
                    docs = list(
                        self.collection.find({}, {"_id": 0}).sort("catalog_ranking", ASCENDING)
                    )
                else:
                    docs = []
                out_path.write_text(
                    json.dumps(docs, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                logger.info("Exported %d records to %s", len(docs), out_path)
        except PyMongoError as exc:
            logger.error("Failed exporting MongoDB collection to JSON: %s", exc)
        finally:
            if self.client is not None:
                self.client.close()
