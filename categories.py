from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


BASE_DIR = Path(__file__).resolve().parent
COMMON_DIR = BASE_DIR.parent / "scraper-common"
sys.path.insert(0, str(COMMON_DIR))
os.environ.setdefault("SCRAPER_NETWORK_GUARD", "1")

import shared_network_guard  # noqa: E402,F401


SITEMAP_URL = "https://www.apollopharmacy.in/sitemap/sitemap-pharmacy-category-a-1.xml"
OUTPUT_DIR = BASE_DIR / "extracted_content"
OUTPUT_FILE = OUTPUT_DIR / "categories.json"
REQUEST_TIMEOUT = 30
_SITEMAP_URL_BLOCK = re.compile(r"<url\b[^>]*>(.*?)</url>", re.DOTALL | re.IGNORECASE)
_SITEMAP_LOC = re.compile(r"<loc\b[^>]*>(.*?)</loc>", re.DOTALL | re.IGNORECASE)
_SITEMAP_LASTMOD = re.compile(r"<lastmod\b[^>]*>(.*?)</lastmod>", re.DOTALL | re.IGNORECASE)
SITEMAP_HEADERS = {
    "Accept": "application/xml,text/xml,*/*;q=0.9",
    "Referer": "https://www.apollopharmacy.in/",
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
    ),
}


def fetch_sitemap(url: str, *, timeout: int = REQUEST_TIMEOUT) -> bytes:
    request = Request(url, headers=SITEMAP_HEADERS, method="GET")
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.read()
    except HTTPError as error:
        raise RuntimeError(f"Sitemap HTTP {error.code}: {error.reason}") from error
    except URLError as error:
        raise RuntimeError(f"Sitemap fetch failed: {error.reason}") from error


def _sitemap_tag_text(pattern: re.Pattern[str], block: str) -> str:
    match = pattern.search(block)
    if not match:
        return ""
    return re.sub(r"\s+", " ", match.group(1)).strip()


def extract_categories(xml_content: bytes) -> list[dict[str, str]]:
    # Regex parsing avoids xml.etree/pyexpat (often broken on partial Termux upgrades).
    text = xml_content.decode("utf-8", errors="replace")
    categories: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    for block_match in _SITEMAP_URL_BLOCK.finditer(text):
        block = block_match.group(1)
        location = _sitemap_tag_text(_SITEMAP_LOC, block)
        if not location or location in seen_urls:
            continue

        parsed = urlparse(location)
        if parsed.netloc.lower() not in {"www.apollopharmacy.in", "apollopharmacy.in"}:
            continue

        slug = parsed.path.rstrip("/").split("/")[-1]
        if not slug:
            continue

        category = {
            "name": slug.replace("-", " ").title(),
            "slug": slug,
            "url": location,
        }
        last_modified = _sitemap_tag_text(_SITEMAP_LASTMOD, block)
        if last_modified:
            category["lastmod"] = last_modified

        categories.append(category)
        seen_urls.add(location)

    return categories


def save_categories(categories: list[dict[str, str]]) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "source": SITEMAP_URL,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "category_count": len(categories),
        "categories": categories,
    }
    temporary_file = OUTPUT_FILE.with_suffix(".json.tmp")
    temporary_file.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary_file.replace(OUTPUT_FILE)


def main() -> int:
    categories = extract_categories(fetch_sitemap(SITEMAP_URL))
    if not categories:
        raise RuntimeError("The sitemap response did not contain any Apollo Pharmacy category URLs.")

    save_categories(categories)
    print(f"Extracted {len(categories)} categories.")
    print(f"Saved categories to: {OUTPUT_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
