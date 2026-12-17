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
            continue  # drop repeated UI labels/headers
        cleaned_lines.append(line)
        prev_normalized = normalized

    joined = "\n".join(cleaned_lines)
    if len(joined) <= max_chars:
        return joined

    # Cut cleanly at the last newline or space before max_chars
    cut = joined.rfind("\n", 0, max_chars)
    if cut < int(max_chars * 0.7):
        cut = joined.rfind(" ", 0, max_chars)
    if cut <= 0:
        cut = max_chars

    return joined[:cut].rstrip() + "\n...[truncated]"


async def deep_scrape(
    company_data: dict,
    selected_links_data: dict,
    on_progress: Callable[[int, int, str, str], None] | None = None,
) -> dict:
    """Scrape all selected sub-pages using a single shared Chromium instance."""
    links = (selected_links_data.get("selected_links") or [])[:MAX_SELECTED_LINKS]
    pages: list[dict] = []
    succeeded = 0
    failed = 0

    if links:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                total = len(links)
                for idx, item in enumerate(links, start=1):
                    label = (item.get("label") or item.get("url") or "Page").strip()
                    url = (item.get("url") or "").strip()
                    reason = (item.get("reason") or "").strip()

                    if on_progress:
                        on_progress(idx, total, label, "scraping")

                    if not url:
                        failed += 1
                        pages.append(
                            {
                                "label": label,
                                "url": url,
                                "final_url": None,
                                "reason": reason,
                                "title": None,
                                "description": None,
                                "text": "",
                                "char_count": 0,
                                "status": "failed",
                                "error": "Missing URL",
                            }
                        )
                        continue

                    try:
                        scraped = await scrape_website(url, browser=browser)
                        cleaned_text = clean_and_trim(
                            scraped.get("text"), MAX_SUBPAGE_CHARS
                        )

                        if len(cleaned_text) < MIN_USEFUL_CHARS:
                            failed += 1
                            status = "empty"
                            error_msg = "Insufficient readable text extracted"
                        else:
                            succeeded += 1
                            status = "ok"
                            error_msg = None

                        pages.append(
                            {
                                "label": label,
                                "url": url,
                                "final_url": scraped.get("url"),
                                "reason": reason,
                                "title": scraped.get("title"),
                                "description": scraped.get("description"),
                                "text": cleaned_text,
                                "char_count": len(cleaned_text),
                                "status": status,
                                "error": error_msg,
                            }
                        )

                        if on_progress:
                            on_progress(idx, total, label, status)

                    except Exception as exc:
                        failed += 1
                        pages.append(
                            {
                                "label": label,
                                "url": url,
                                "final_url": None,
                                "reason": reason,
                                "title": None,
                                "description": None,
                                "text": "",
                                "char_count": 0,
                                "status": "failed",
                                "error": str(exc),
                            }
                        )
                        if on_progress:
                            on_progress(idx, total, label, "failed")
            finally:
                await browser.close()

    homepage_text = clean_and_trim(company_data.get("text"), MAX_HOMEPAGE_CHARS)

    return {
        "url": company_data.get("url"),
        "company_name": company_data.get("company_name"),
        "title": company_data.get("title"),
        "description": company_data.get("description"),
        "homepage_text": homepage_text,
        "selected_links": links,
        "pages": pages,
        "scrape_summary": {
            "requested": len(links),
            "succeeded": succeeded,
            "failed": failed,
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
    with open(COMPANY_JSON_PATH, "r", encoding="utf-8") as f:
        company_data = json.load(f)
    with open(SELECTED_LINKS_PATH, "r", encoding="utf-8") as f:
        selected_links_data = json.load(f)

    result = asyncio.run(
        deep_scrape(company_data, selected_links_data, on_progress=on_progress)
    )

    with open(ENRICHED_DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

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