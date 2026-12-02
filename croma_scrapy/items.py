"""Scrapy Item definitions for Croma LED TV products."""

from __future__ import annotations

import scrapy


class CromaLedTvItem(scrapy.Item):
    """Structured LED TV item containing all required assignment fields and bonus PDP data."""

    product_id = scrapy.Field()
    product_name = scrapy.Field()
    brand = scrapy.Field()
    price = scrapy.Field()
    catalog_ranking = scrapy.Field()
    category_rankings = scrapy.Field()
    product_rating = scrapy.Field()
    product_description = scrapy.Field()
    product_url = scrapy.Field()
    image_url = scrapy.Field()
    other_details = scrapy.Field()
    scraped_at = scrapy.Field()

    # Internal pipeline control flag when merging duplicate category rank/source onto existing doc
    _rank_update_only = scrapy.Field()
