"""Parsers for Croma catalog search JSON payloads and Product Detail Page (PDP) SSR HTML."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from .config import BASE_WEB_URL, PARENT_CATEGORY_ID, CategoryTarget

_WHITESPACE_RE = re.compile(r"\s+")


def _clean_text(value: Optional[str]) -> str:
    """Normalize whitespace in extracted text."""
    if not value:
        return ""
    return _WHITESPACE_RE.sub(" ", value).strip()


def _strip_html(html_fragment: Optional[str]) -> List[str]:
    """Extract clean non-empty text lines from an HTML snippet."""
    if not html_fragment:
        return []
    soup = BeautifulSoup(html_fragment, "lxml")
    items = [
        _clean_text(li.get_text(" ", strip=True))
        for li in soup.find_all("li")
    ]
    items = [item for item in items if item]
    if items:
        return items
    text = _clean_text(soup.get_text(" ", strip=True))
    return [text] if text else []


def parse_catalog_product(
    raw: Dict[str, Any],
    target: CategoryTarget,
    rank: int,
) -> Dict[str, Any]:
    """Convert a single product object from `searchservices/v1/category/...` into normalized dict."""
    product_id = str(raw.get("code") or "").strip()
    if not product_id:
        raise ValueError("Catalog product record is missing required 'code' identifier.")

    relative_url = str(raw.get("url") or "").strip()
    product_url = urljoin(BASE_WEB_URL, relative_url) if relative_url else ""

    price_obj = raw.get("price") or raw.get("pincodePrice") or {}
    mrp_obj = raw.get("mrp") or {}

    selling_price = price_obj.get("value")
    mrp_value = mrp_obj.get("value")
    highlights = _strip_html(raw.get("quickViewDesc"))
    summary = _clean_text(raw.get("summary"))

    avg_rating = raw.get("averageRating")
    if avg_rating is None:
        avg_rating = raw.get("finalReviewRating")
    if isinstance(avg_rating, (int, float)):
        avg_rating = round(float(avg_rating), 2)

    description_parts = []
    if summary:
        description_parts.append(summary)
    if highlights:
        description_parts.append("; ".join(highlights))

    return {
        "product_id": product_id,
        "product_name": _clean_text(raw.get("name")),
        "brand": _clean_text(raw.get("manufacturer")),
        "price": {
            "selling_price": selling_price,
            "formatted_price": _clean_text(price_obj.get("formattedValue")),
            "mrp": mrp_value,
            "formatted_mrp": _clean_text(mrp_obj.get("formattedValue")),
            "discount": _clean_text(raw.get("discountValue")),
            "currency": "INR",
        },
        # Only the parent LED-TV listing defines the global catalog ranking; a rank inside
        # a sub-category is stored separately under category_rankings.
        "catalog_ranking": rank if target.category_id == PARENT_CATEGORY_ID else None,
        "image_url": raw.get("plpImage"),
        "category_rankings": {
            target.category_id: {
                "category_name": target.name,
                "rank": rank,
                "category_url": target.web_url,
            }
        },
        "product_rating": {
            "average_rating": avg_rating,
            "review_rating": raw.get("finalReviewRating"),
            "number_of_ratings": raw.get("numberOfRatings", 0),
            "number_of_reviews": raw.get("numberOfReviews", 0),
        },
        "product_description": " | ".join(description_parts),
        "product_url": product_url,
        "other_details": {
            "summary": summary,
            "quick_highlights": highlights,
            "standard_warranty_months": raw.get("standardWarranty") or [],
            "manufacturer_id": raw.get("manufacturerAID"),
            "category_hierarchy": {
                "categoryL0": raw.get("categoryL0"),
                "categoryL1": raw.get("categoryL1"),
                "categoryL2": raw.get("categoryL2"),
            },
            "image_url": raw.get("plpImage"),
            "product_live_date": raw.get("productLiveDate"),
            "product_message": _clean_text(raw.get("productMessage")),
            "ranking_score": raw.get("rankingScore"),
            "relevancy_score": raw.get("relevancyScore"),
            "plm_status": raw.get("plmStatus"),
            "stock_locations": raw.get("stockFlag") or [],
            "source_categories": [target.category_id],
        },
        "scraped_at": datetime.now(timezone.utc).isoformat(),
    }


def parse_json_ld_blocks(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    """Extract all JSON-LD blocks; uses strict=False because Croma embeds literal newlines."""
    blocks: List[Dict[str, Any]] = []
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw_text = script.string or script.get_text()
        if not raw_text or not raw_text.strip():
            continue
        try:
            parsed = json.loads(raw_text, strict=False)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            blocks.append(parsed)
        elif isinstance(parsed, list):
            blocks.extend(item for item in parsed if isinstance(item, dict))
    return blocks


def _extract_croma_spec_groups(spec_container: Tag) -> Dict[str, Dict[str, str]]:
    """Parse Croma's `<ul class='cp-specification-info'>` grouped specification lists."""
    specs: Dict[str, Dict[str, str]] = {}
    for group_ul in spec_container.select("ul.cp-specification-info"):
        heading = group_ul.find("h3")
        group_name = _clean_text(heading.get_text(" ", strip=True)) if heading else ""
        if not group_name:
            continue

        group_fields: Dict[str, str] = {}
        for row in group_ul.select("ul.cp-specification-spec-info"):
            title_el = row.select_one("li.cp-specification-spec-title")
            detail_el = row.select_one("li.cp-specification-spec-details")
            if title_el and detail_el:
                key = _clean_text(title_el.get_text(" ", strip=True))
                val = _clean_text(detail_el.get_text(" ", strip=True))
                if key and val:
                    group_fields[key] = val

        if group_fields:
            specs[group_name] = group_fields
    return specs


def _extract_specifications_fallback(soup: BeautifulSoup) -> Dict[str, Dict[str, str]]:
    """Fallback specification parser if Croma changes `.cp-specification` classes."""
    specs: Dict[str, Dict[str, str]] = {}
    spec_heading = soup.find(
        lambda tag: tag.name in {"h2", "h3"} and "specification" in _clean_text(tag.get_text()).lower()
    )
    if not spec_heading:
        return specs

    container = (
        spec_heading.find_parent(
            class_=lambda c: bool(c and ("accordian-item" in c or "MuiAccordion-root" in c))
        )
        or spec_heading.find_parent("section")
        or spec_heading.parent
    )
    if container is None:
        return specs

    for group_heading in container.find_all("h3"):
        group_name = _clean_text(group_heading.get_text(" ", strip=True))
        if not group_name:
            continue

        group_root = (
            group_heading.find_parent("ul")
            or group_heading.find_parent("section")
            or group_heading.parent
        )
        if group_root is None:
            continue

        group_fields: Dict[str, str] = {}
        for label_tag in group_root.find_all("h4"):
            field_name = _clean_text(label_tag.get_text(" ", strip=True))
            if not field_name:
                continue

            value_text = ""
            next_sib = label_tag.find_next_sibling()
            if next_sib is not None:
                value_text = _clean_text(next_sib.get_text(" ", strip=True))
            elif label_tag.parent is not None:
                parent_sib = label_tag.parent.find_next_sibling()
                if parent_sib is not None:
                    value_text = _clean_text(parent_sib.get_text(" ", strip=True))

            if value_text:
                group_fields[field_name] = value_text

        if group_fields:
            specs[group_name] = group_fields

    return specs


def _extract_specifications(soup: BeautifulSoup) -> Dict[str, Dict[str, str]]:
    """Extract grouped `Specifications` using Croma's `#specification_container` with fallback."""
    spec_container = soup.select_one("#specification_container, .cp-specification")
    if spec_container is not None:
        specs = _extract_croma_spec_groups(spec_container)
        if specs:
            return specs
    return _extract_specifications_fallback(soup)


def _extract_key_features(soup: BeautifulSoup) -> List[str]:
    """Extract Key Features bullet items from `.cp-keyfeature` / `.key-features-box` or `h2` fallback."""
    container = soup.select_one(".cp-keyfeature, .key-features-box")
    if container is None:
        heading = soup.find(
            lambda tag: tag.name in {"h2", "h3"} and "key features" in _clean_text(tag.get_text()).lower()
        )
        if heading is not None:
            container = heading.find_parent("section") or heading.parent

    if container is None:
        return []

    items = [_clean_text(li.get_text(" ", strip=True)) for li in container.find_all("li")]
    return [item for item in items if item]


def _extract_overview(soup: BeautifulSoup) -> List[str]:
    """Extract Overview paragraphs from `#overview_inner_container` / `.cp-overview` or accordion fallback."""
    container = soup.select_one("#overview_inner_container, .cp-overview")
    if container is None:
        heading = soup.find(
            lambda tag: tag.name in {"h2", "h3"} and "overview" in _clean_text(tag.get_text()).lower()
        )
        if heading is not None:
            container = (
                heading.find_parent(
                    class_=lambda c: bool(c and ("accordian-item" in c or "MuiAccordion-root" in c))
                )
                or heading.find_parent("section")
                or heading.parent
            )

    if container is None:
        return []

    seen = set()
    lines: List[str] = []
    for el in container.find_all(["p", "li"]):
        text = _clean_text(el.get_text(" ", strip=True))
        if text and text not in {"Overview", "\xa0"} and text not in seen:
            seen.add(text)
            lines.append(text)
    return lines


def parse_pdp_html(html: str) -> Dict[str, Any]:
    """Parse Croma Product Detail Page SSR HTML for description, key features, brand, price, and specs."""
    soup = BeautifulSoup(html, "lxml")

    json_ld_blocks = parse_json_ld_blocks(soup)
    product_ld = next(
        (block for block in json_ld_blocks if block.get("@type") == "Product"),
        {},
    )

    ld_description_lines = _strip_html(product_ld.get("description"))
    overview_lines = _extract_overview(soup)
    key_features = _extract_key_features(soup)
    specifications = _extract_specifications(soup)

    detailed_description = "\n".join(overview_lines or ld_description_lines)

    brand_from_specs = specifications.get("Manufacturer Details", {}).get("Brand", "")
    if "|" in brand_from_specs:
        brand_from_specs = _clean_text(brand_from_specs.split("|")[0])
    if not brand_from_specs and isinstance(product_ld.get("brand"), dict):
        brand_from_specs = _clean_text(product_ld["brand"].get("name"))

    h1 = soup.select_one("h1.pd-title, h1")
    title = _clean_text(h1.get_text(" ", strip=True)) if h1 else _clean_text(product_ld.get("name"))

    pdp_price = None
    price_el = soup.select_one("#pdp-product-price, [data-testid='new-price']")
    if price_el and price_el.get("value"):
        try:
            pdp_price = float(price_el["value"])
        except ValueError:
            pdp_price = None

    return {
        "pdp_title": title,
        "pdp_brand": brand_from_specs,
        "pdp_price": pdp_price,
        "detailed_description": detailed_description,
        "key_features": key_features,
        "specifications": specifications,
    }


def merge_pdp_into_item(
    item: Dict[str, Any],
    pdp_data: Dict[str, Any],
    rating_breakdown: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Enrich a catalog product item with parsed PDP details and optional star breakdown."""
    if pdp_data.get("detailed_description"):
        item["product_description"] = pdp_data["detailed_description"]

    if not item.get("brand") and pdp_data.get("pdp_brand"):
        item["brand"] = pdp_data["pdp_brand"]

    other = item.setdefault("other_details", {})
    if pdp_data.get("key_features"):
        other["key_features"] = pdp_data["key_features"]
    if pdp_data.get("specifications"):
        other["specifications"] = pdp_data["specifications"]
    other["pdp_enriched"] = True

    if rating_breakdown and isinstance(rating_breakdown, dict):
        item.setdefault("product_rating", {})["star_breakdown"] = rating_breakdown

    return item
