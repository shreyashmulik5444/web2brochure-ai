"""Web2Brochure CLI - run the full 5-step pipeline from a single URL."""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from config import (
    BROCHURE_MD_PATH,
    COMPANY_JSON_PATH,
    ENRICHED_DATA_PATH,
    SELECTED_LINKS_PATH,
    ensure_directories,
)
from src.brochure_generator import generate_brochure
from src.deep_scraper import deep_scrape
from src.exporter import export_brochure
from src.link_selector import select_links
from src.scraper import scrape_website, validate_url


def _write_json(path: Path, payload: dict) -> None:
    """Persist intermediate pipeline artifacts as formatted UTF-8 JSON."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


def _cli_deep_scrape_progress(idx: int, total: int, label: str, status: str) -> None:
    """Print live per-page progress during deep scraping."""
    if status == "scraping":
        print(f"    [{idx}/{total}] Scraping {label}...")
    else:
        print(f"    [{idx}/{total}] {status.upper()} - {label}")


def run_pipeline(url: str, create_pdf: bool = True, stream_output: bool = True) -> dict:
    """Execute Steps 1 -> 5 and return a summary of generated outputs."""
    ensure_directories()
    normalized_url = validate_url(url)
    pipeline_start = time.perf_counter()

    # Step 1: Scrape homepage
    step_start = time.perf_counter()
    print(f"\n[1/5] Scraping homepage: {normalized_url}")
    company_data = asyncio.run(scrape_website(normalized_url))
    _write_json(COMPANY_JSON_PATH, company_data)
    display_name = company_data.get("company_name") or company_data.get("title") or normalized_url
    link_count = len(company_data.get("link_items") or company_data.get("footer_links") or [])
    print(
        f"    Done in {time.perf_counter() - step_start:.1f}s | "
        f"Company: {display_name} | Discovered links: {link_count} -> {COMPANY_JSON_PATH}"
    )

    # Step 2: Select essential brochure links with Ollama
    step_start = time.perf_counter()
    print("\n[2/5] Selecting essential links with local Ollama...")
    selected_links_data = select_links(company_data)
    _write_json(SELECTED_LINKS_PATH, selected_links_data)
    chosen = selected_links_data.get("selected_links") or []
    print(
        f"    Done in {time.perf_counter() - step_start:.1f}s | "
        f"Selected {len(chosen)} links -> {SELECTED_LINKS_PATH}"
    )
    for idx, item in enumerate(chosen, start=1):
        print(f"    - {idx}. {item['label']}: {item['url']}")

    # Step 3: Deep-scrape selected sub-pages
    step_start = time.perf_counter()
    print("\n[3/5] Deep-scraping selected sub-pages...")
    enriched_data = asyncio.run(
        deep_scrape(
            company_data,
            selected_links_data,
            on_progress=_cli_deep_scrape_progress,
        )
    )
    _write_json(ENRICHED_DATA_PATH, enriched_data)
    summary = enriched_data["scrape_summary"]
    print(
        f"    Done in {time.perf_counter() - step_start:.1f}s | "
        f"{summary['succeeded']}/{summary['requested']} succeeded, "
        f"{summary['failed']} failed -> {ENRICHED_DATA_PATH}"
    )

    # Step 4: Generate Markdown brochure with Ollama
    step_start = time.perf_counter()
    print("\n[4/5] Generating brochure with local Ollama...\n")
    on_chunk = (lambda piece: print(piece, end="", flush=True)) if stream_output else None
    brochure_result = generate_brochure(enriched_data, on_chunk=on_chunk)
    BROCHURE_MD_PATH.write_text(
        brochure_result["markdown"].rstrip() + "\n", encoding="utf-8"
    )
    stats = brochure_result["stats"]
    prefix = "\n\n" if stream_output else ""
    print(
        f"{prefix}    Done in {time.perf_counter() - step_start:.1f}s | "
        f"{stats['output_tokens']} tokens ({stats['tokens_per_sec']} tok/s) "
        f"-> {BROCHURE_MD_PATH}"
    )

    # Step 5: Export styled HTML and optional PDF
    step_start = time.perf_counter()
    label = "HTML and PDF" if create_pdf else "HTML"
    print(f"\n[5/5] Exporting styled {label}...")
    export_result = export_brochure(
        brochure_result["markdown"],
        company_name=brochure_result["company_name"],
        source_url=enriched_data.get("url"),
        create_pdf=create_pdf,
    )
    print(f"    Done in {time.perf_counter() - step_start:.1f}s | HTML -> {export_result['html_path']}")
    if export_result["pdf_path"]:
        print(f"    PDF  -> {export_result['pdf_path']}")

    total_time = round(time.perf_counter() - pipeline_start, 1)
    print(f"\nFinished in {total_time}s!")

    return {
        "company_name": brochure_result["company_name"],
        "url": normalized_url,
        "selected_links_count": len(chosen),
        "scrape_summary": summary,
        "generation_stats": stats,
        "md_path": str(BROCHURE_MD_PATH),
        "html_path": export_result["html_path"],
        "pdf_path": export_result["pdf_path"],
        "total_duration_s": total_time,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="Web2Brochure AI: Turn any company website into a styled brochure using local Ollama.",
    )
    parser.add_argument(
        "url",
        help="Website URL to scrape (e.g., https://www.microsoft.com/en-in or openai.com)",
    )
    parser.add_argument(
        "--no-pdf",
        action="store_true",
        help="Skip PDF export and generate only Markdown and HTML.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Do not stream the generated brochure text to the terminal.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    try:
        run_pipeline(
            url=args.url,
            create_pdf=not args.no_pdf,
            stream_output=not args.quiet,
        )
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f"\n[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()