"""Category targets, URL parsing, and environment loading for Croma Scrapy project."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import List
from urllib.parse import parse_qs, urlparse

PROJECT_ROOT = Path(__file__).resolve().parent.parent

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(dotenv_path: str | Path = ".env") -> bool:
        """Minimal fallback `.env` loader when python-dotenv is not installed."""
        env_file = Path(dotenv_path)
        if not env_file.is_file():
            return False
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            os.environ.setdefault(key, val)
        return True

load_dotenv(PROJECT_ROOT / ".env")

BASE_WEB_URL = "https://www.croma.com"
BASE_API_URL = "https://api.croma.com"


@dataclass(frozen=True)
class CategoryTarget:
    """Represents a Croma catalog category or filtered listing target."""

    name: str
    category_id: str
    web_url: str
    query: str = ":relevance"


PARENT_CATEGORY_ID = "392"

PARENT_LED_TV_TARGET = CategoryTarget(
    name="LED TVs (All)",
    category_id="392",
    web_url=f"{BASE_WEB_URL}/televisions-accessories/led-tvs/c/392",
    query=":relevance",
)

LED_TV_SUBCATEGORY_TARGETS: List[CategoryTarget] = [
    CategoryTarget(
        name="QLED TVs",
        category_id="897",
        web_url=f"{BASE_WEB_URL}/televisions-accessories/led-tvs/qled-tvs/c/897",
    ),
    CategoryTarget(
        name="OLED TVs",
        category_id="1000",
        web_url=f"{BASE_WEB_URL}/televisions-accessories/led-tvs/oled-tvs/c/1000",
    ),
    CategoryTarget(
        name="QNED TVs",
        category_id="205",
        web_url=f"{BASE_WEB_URL}/televisions-accessories/led-tvs/qned-tvs/c/205",
    ),
    CategoryTarget(
        name="4K Ultra HD TVs",
        category_id="999",
        web_url=f"{BASE_WEB_URL}/televisions-accessories/led-tvs/4k-ultra-hd-tvs/c/999",
    ),
    CategoryTarget(
        name="8K Ultra HD TVs",
        category_id="6",
        web_url=f"{BASE_WEB_URL}/televisions-accessories/led-tvs/8k-ultra-hd-tvs/c/6",
    ),
    CategoryTarget(
        name="Smart TVs",
        category_id="998",
        web_url=f"{BASE_WEB_URL}/televisions-accessories/led-tvs/smart-tvs/c/998",
    ),
    CategoryTarget(
        name="Full HD TVs",
        category_id="739",
        web_url=f"{BASE_WEB_URL}/televisions-accessories/led-tvs/full-hd-tvs/c/739",
    ),
    CategoryTarget(
        name="HD Ready TVs",
        category_id="297",
        web_url=f"{BASE_WEB_URL}/televisions-accessories/led-tvs/hd-ready-tvs/c/297",
    ),
    CategoryTarget(
        name="Android Smart TVs",
        category_id="797",
        web_url=f"{BASE_WEB_URL}/televisions-accessories/led-tvs/android-smart-tvs/c/797",
    ),
    CategoryTarget(
        name="Large Screen TVs",
        category_id="34",
        web_url=f"{BASE_WEB_URL}/televisions-accessories/led-tvs/large-screen-tvs/c/34",
    ),
    CategoryTarget(
        name="Medium Screen TVs",
        category_id="871",
        web_url=f"{BASE_WEB_URL}/televisions-accessories/led-tvs/medium-screen-tvs/c/871",
    ),
    CategoryTarget(
        name="Small Screen TVs",
        category_id="1041",
        web_url=f"{BASE_WEB_URL}/televisions-accessories/led-tvs/small-screen-tvs/c/1041",
    ),
    CategoryTarget(
        name="Croma Home Delivery Filtered TVs",
        category_id="997",
        web_url=(
            f"{BASE_WEB_URL}/televisions-accessories/c/997"
            "?q=%3Arelevance%3Alower_categories%3A999%3Alower_categories%3A998"
            "%3Alower_categories%3A297%3Alower_categories%3A739"
            "%3Alower_categories%3A871%3ASG-ManufacturerDetails-Brand%3ACroma"
            "%3Adelivery_mode%3AHome+Delivery"
        ),
        query=(
            ":relevance:lower_categories:999:lower_categories:998"
            ":lower_categories:297:lower_categories:739:lower_categories:871"
            ":SG-ManufacturerDetails-Brand:Croma:delivery_mode:Home Delivery"
        ),
    ),
]


def parse_category_url(url: str, name: str | None = None) -> CategoryTarget:
    """Parse an arbitrary Croma `/c/<id>` URL (with optional `?q=`) into a CategoryTarget."""
    parsed = urlparse(url.strip())
    parts = [p for p in parsed.path.split("/") if p]
    if "c" not in parts:
        raise ValueError(f"Expected '/c/<category_id>' in Croma URL: {url}")
    c_idx = parts.index("c")
    if c_idx + 1 >= len(parts):
        raise ValueError(f"Missing category ID after '/c/' in URL: {url}")

    category_id = parts[c_idx + 1]
    qs = parse_qs(parsed.query)
    query = qs.get("q", [":relevance"])[0]
    slug_name = parts[c_idx - 1].replace("-", " ").title() if c_idx > 0 else f"Category {category_id}"
    return CategoryTarget(
        name=name or slug_name,
        category_id=category_id,
        web_url=url.strip(),
        query=query,
    )


def get_targets_for_mode(mode: str) -> List[CategoryTarget]:
    """Return ordered CategoryTarget list for 'parent', 'all_urls', or 'both'."""
    normalized = mode.strip().lower()
    if normalized == "parent":
        return [PARENT_LED_TV_TARGET]
    if normalized == "both":
        return [PARENT_LED_TV_TARGET, *LED_TV_SUBCATEGORY_TARGETS]
    if normalized == "all_urls":
        # Parent is always included first: it is the only listing whose ordering is the
        # real "catalog ranking", and it guarantees products missing from every
        # sub-category are still covered.
        return [PARENT_LED_TV_TARGET, *LED_TV_SUBCATEGORY_TARGETS]
    raise ValueError(
        f"Unsupported CATEGORY_MODE '{mode}'. Use 'parent', 'all_urls', or 'both'."
    )


def env_bool(key: str, default: bool) -> bool:
    """Parse boolean environment variables consistently."""
    val = os.getenv(key)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}
