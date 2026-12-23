"""Web2Brochure deep scraper - Step 3: enrich homepage data with selected sub-pages."""
import asyncio
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path

from playwright.async_api import async_playwright

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import (
    COMPANY_JSON_PATH,
    ENRICHED_DATA_PATH,
    MAX_HOMEPAGE_CHARS,
    MAX_SELECTED_LINKS,
    MAX_SUBPAGE_CHARS,
    SELECTED_LINKS_PATH,
    ensure_directories,
)
from src.scraper import scrape_website

MIN_USEFUL_CHARS = 40  # Skip pages that only return boilerplate/empty walls


def clean_and_trim(text: str | None, max_chars: int) -> str:
    """Normalize whitespace, drop consecutive duplicate lines, and cap length."""
    if not text:
        return ""

    cleaned_lines: list[str] = []
    prev_normalized = ""

    for raw_line in text.splitlines():
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if not line:
            continue
        normalized = line.lower()
        if normalized == prev_normalized:
            continue
        cleaned_lines.append(line)
        prev_normalized = normalized

    joined = "\n".join(cleaned_lines)
    if len(joined) <= max_chars:
        return joined

    cut = joined.rfind("\n", 0, max_chars)
    if cut < int(max_chars * 0.7):
        cut = joined.rfind(" ", 0, max_chars)
    if cut <= 0:
        cut = max_chars

    return joined[:cut].rstrip() + "\n...[truncated]"


def _page_record(
    item: dict,
    status: str,
    *,
    final_url: str | None = None,
    title: str | None = None,
    description: str | None = None,
    text: str = "",
    error: str | None = None,
) -> dict:
    """Build a consistent result dict for each scraped sub-page."""
    return {
        "label": (item.get("label") or item.get("url") or "Page").strip(),
        "url": (item.get("url") or "").strip(),
        "final_url": final_url,
        "reason": (item.get("reason") or "").strip(),
        "title": title,
        "description": description,
        "text": text,
        "char_count": len(text),
        "status": status,
        "error": error,
    }


async def _scrape_one(
    browser,
    idx: int,
    total: int,
    item: dict,
    on_progress: Callable[[int, int, str, str], None] | None,
) -> dict:
    """Scrape a single sub-page inside the shared browser."""
    label = (item.get("label") or item.get("url") or "Page").strip()
    url = (item.get("url") or "").strip()

    if on_progress:
        on_progress(idx, total, label, "scraping")

    if not url:
        return _page_record(item, "failed", error="Missing URL")

    try:
        scraped = await scrape_website(url, browser=browser)
        cleaned_text = clean_and_trim(scraped.get("text"), MAX_SUBPAGE_CHARS)
        is_ok = len(cleaned_text) >= MIN_USEFUL_CHARS
        status = "ok" if is_ok else "empty"
        error_msg = None if is_ok else "Insufficient readable text extracted"

        if on_progress:
            on_progress(idx, total, label, status)

        return _page_record(
            item,
            status,
            final_url=scraped.get("url"),
            title=scraped.get("title"),
            description=scraped.get("description"),
            text=cleaned_text,
            error=error_msg,
        )
    except Exception as exc:
        if on_progress:
            on_progress(idx, total, label, "failed")
        return _page_record(item, "failed", error=str(exc))


async def deep_scrape(
    company_data: dict,
    selected_links_data: dict,
    on_progress: Callable[[int, int, str, str], None] | None = None,
) -> dict:
    """Scrape all selected sub-pages concurrently in one shared Chromium browser."""
    links = (selected_links_data.get("selected_links") or [])[:MAX_SELECTED_LINKS]
    pages: list[dict] = []

    if links:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                total = len(links)
                pages = list(
                    await asyncio.gather(
                        *(
                            _scrape_one(browser, idx, total, item, on_progress)
                            for idx, item in enumerate(links, start=1)
                        )
                    )
                )
            finally:
                await browser.close()

    succeeded = sum(1 for page in pages if page["status"] == "ok")

    return {
        "url": company_data.get("url"),
        "company_name": company_data.get("company_name"),
        "title": company_data.get("title"),
        "description": company_data.get("description"),
        "homepage_text": clean_and_trim(company_data.get("text"), MAX_HOMEPAGE_CHARS),
        "selected_links": links,
        "pages": pages,
        "scrape_summary": {
            "requested": len(links),
            "succeeded": succeeded,
            "failed": len(pages) - succeeded,
        },
    }


def run(on_progress: Callable[[int, int, str, str], None] | None = None) -> dict:
    """Load scraped inputs, deep-scrape selected links, and write company_enriched.json."""
    if not COMPANY_JSON_PATH.exists():
        raise FileNotFoundError(
            f"{COMPANY_JSON_PATH} not found. Run `python src/scraper.py <url>` first."
        )
    if not SELECTED_LINKS_PATH.exists():
        raise FileNotFoundError(
            f"{SELECTED_LINKS_PATH} not found. Run `python src/link_selector.py` first."
        )

    ensure_directories()
    company_data = json.loads(COMPANY_JSON_PATH.read_text(encoding="utf-8"))
    selected_links_data = json.loads(SELECTED_LINKS_PATH.read_text(encoding="utf-8"))

    result = asyncio.run(
        deep_scrape(company_data, selected_links_data, on_progress=on_progress)
    )
    ENRICHED_DATA_PATH.write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    def _cli_progress(idx: int, total: int, label: str, status: str) -> None:
        if status == "scraping":
            print(f"  [{idx}/{total}] Scraping {label}...")
        else:
            print(f"  [{idx}/{total}] {status.upper()} - {label}")

    print("Deep-scraping selected pages...")
    output = run(on_progress=_cli_progress)
    summary = output["scrape_summary"]
    print(
        f"\nSaved to {ENRICHED_DATA_PATH} "
        f"({summary['succeeded']}/{summary['requested']} succeeded, "
        f"{summary['failed']} failed)"
    )
    for page in output["pages"]:
        if page["error"]:
            print(f"  ! {page['label']}: {page['error']}")