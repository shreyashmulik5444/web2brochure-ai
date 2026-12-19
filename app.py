"""Web2Brochure AI - Streamlit UI with live progress and one-click exports."""
import asyncio
import json
import re
import sys
import time
from pathlib import Path

import streamlit as st

from config import (
    BROCHURE_HTML_PATH,
    BROCHURE_MD_PATH,
    BROCHURE_MODEL,
    BROCHURE_PDF_PATH,
    COMPANY_JSON_PATH,
    ENRICHED_DATA_PATH,
    LINK_SELECTOR_MODEL,
    MAX_SELECTED_LINKS,
    OLLAMA_NUM_CTX,
    SELECTED_LINKS_PATH,
    ensure_directories,
)
from src.brochure_generator import generate_brochure
from src.deep_scraper import deep_scrape
from src.exporter import build_html_document, render_pdf_async
from src.link_selector import select_links
from src.scraper import scrape_website, validate_url


def _run_async(coro):
    """Run Playwright coroutines safely inside Streamlit, including on Windows."""
    if sys.platform == "win32" and hasattr(asyncio, "Runner"):
        with asyncio.Runner(loop_factory=asyncio.ProactorEventLoop) as runner:
            return runner.run(coro)
    if sys.platform == "win32":
        loop = asyncio.ProactorEventLoop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()
    return asyncio.run(coro)


def _write_json(path: Path, payload: dict) -> None:
    """Save intermediate pipeline artifacts as formatted UTF-8 JSON."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


def _slugify(name: str) -> str:
    """Build a safe filename stem for downloaded brochures."""
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", name.strip().lower()).strip("_")
    return slug or "company"


def _render_html_preview(html_doc: str, height: int = 780) -> None:
    """Render the styled brochure inside an isolated iframe."""
    if hasattr(st, "iframe"):
        st.iframe(html_doc, height=height, alt="Styled company brochure preview")
    else:
        st.components.v1.html(html_doc, height=height, scrolling=True)


def _load_existing_result() -> dict | None:
    """Load the most recent brochure from disk if outputs already exist."""
    if not (BROCHURE_MD_PATH.exists() and BROCHURE_HTML_PATH.exists()):
        return None

    try:
        md_text = BROCHURE_MD_PATH.read_text(encoding="utf-8")
        html_doc = BROCHURE_HTML_PATH.read_text(encoding="utf-8")
    except OSError:
        return None

    pdf_bytes = BROCHURE_PDF_PATH.read_bytes() if BROCHURE_PDF_PATH.exists() else None
    enriched = {}
    if ENRICHED_DATA_PATH.exists():
        try:
            enriched = json.loads(ENRICHED_DATA_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            enriched = {}

    return {
        "company_name": enriched.get("company_name") or "Company Brochure",
        "source_url": enriched.get("url") or "",
        "markdown": md_text,
        "html": html_doc,
        "pdf_bytes": pdf_bytes,
        "selected_links": enriched.get("selected_links") or [],
        "pages": enriched.get("pages") or [],
        "scrape_summary": enriched.get("scrape_summary") or {},
        "generation_stats": {},
        "total_duration_s": None,
        "from_disk": True,
    }


def _execute_pipeline(url: str, create_pdf: bool) -> dict:
    """Run Steps 1 -> 5 with live Streamlit status updates and token streaming."""
    ensure_directories()
    normalized_url = validate_url(url)
    started_at = time.perf_counter()

    stream_box = st.empty()

    with st.status("Running Web2Brochure pipeline...", expanded=True) as status:
        try:
            # Step 1: Scrape homepage
            t0 = time.perf_counter()
            st.write(f"**1/5** Scraping homepage: `{normalized_url}`")
            company_data = _run_async(scrape_website(normalized_url))
            _write_json(COMPANY_JSON_PATH, company_data)
            link_count = len(
                company_data.get("link_items") or company_data.get("footer_links") or []
            )
            st.write(
                f"Done in {time.perf_counter() - t0:.1f}s — discovered **{link_count}** links."
            )

            # Step 2: Select essential brochure links
            t0 = time.perf_counter()
            st.write(f"**2/5** Selecting essential links with `{LINK_SELECTOR_MODEL}`...")
            selected_links_data = select_links(company_data)
            _write_json(SELECTED_LINKS_PATH, selected_links_data)
            chosen = selected_links_data.get("selected_links") or []
            st.write(
                f"Done in {time.perf_counter() - t0:.1f}s — selected **{len(chosen)}** key pages."
            )

            # Step 3: Deep-scrape selected sub-pages
            t0 = time.perf_counter()
            st.write("**3/5** Deep-scraping selected sub-pages...")
            progress_line = st.empty()

            def _on_scrape_progress(idx: int, total: int, label: str, state: str) -> None:
                if state == "scraping":
                    progress_line.caption(f"[{idx}/{total}] Scraping **{label}**...")
                else:
                    progress_line.caption(
                        f"[{idx}/{total}] `{state.upper()}` — {label}"
                    )

            enriched_data = _run_async(
                deep_scrape(
                    company_data,
                    selected_links_data,
                    on_progress=_on_scrape_progress,
                )
            )
            progress_line.empty()
            _write_json(ENRICHED_DATA_PATH, enriched_data)
            summary = enriched_data["scrape_summary"]
            st.write(
                f"Done in {time.perf_counter() - t0:.1f}s — "
                f"**{summary['succeeded']}/{summary['requested']}** sub-pages scraped."
            )

            # Step 4: Generate brochure with live token streaming
            t0 = time.perf_counter()
            st.write(f"**4/5** Writing brochure with `{BROCHURE_MODEL}` (streaming below)...")
            streamed_parts: list[str] = []

            def _on_chunk(piece: str) -> None:
                streamed_parts.append(piece)
                stream_box.markdown("".join(streamed_parts) + " ▌")

            brochure_result = generate_brochure(enriched_data, on_chunk=_on_chunk)
            BROCHURE_MD_PATH.write_text(
                brochure_result["markdown"].rstrip() + "\n", encoding="utf-8"
            )
            stats = brochure_result["stats"]
            st.write(
                f"Done in {time.perf_counter() - t0:.1f}s — "
                f"**{stats['output_tokens']}** tokens ({stats['tokens_per_sec']} tok/s)."
            )

            # Step 5: Export styled HTML and optional PDF
            t0 = time.perf_counter()
            export_label = "HTML & PDF" if create_pdf else "HTML"
            st.write(f"**5/5** Exporting styled {export_label}...")
            title, html_doc = build_html_document(
                brochure_result["markdown"],
                company_name=brochure_result["company_name"],
                source_url=enriched_data.get("url"),
            )
            BROCHURE_HTML_PATH.write_text(html_doc, encoding="utf-8")

            pdf_bytes = None
            if create_pdf:
                _run_async(render_pdf_async(html_doc, BROCHURE_PDF_PATH, title))
                pdf_bytes = BROCHURE_PDF_PATH.read_bytes()

            st.write(f"Done in {time.perf_counter() - t0:.1f}s.")
            total_s = round(time.perf_counter() - started_at, 1)
            status.update(
                label=f"Brochure ready for {title} ({total_s}s)",
                state="complete",
                expanded=False,
            )
        except Exception:
            stream_box.empty()
            status.update(label="Pipeline failed", state="error", expanded=True)
            raise

    stream_box.empty()
    return {
        "company_name": title,
        "source_url": enriched_data.get("url") or normalized_url,
        "markdown": brochure_result["markdown"],
        "html": html_doc,
        "pdf_bytes": pdf_bytes,
        "selected_links": chosen,
        "pages": enriched_data.get("pages") or [],
        "scrape_summary": summary,
        "generation_stats": stats,
        "total_duration_s": total_s,
        "from_disk": False,
    }


def _render_result(result: dict) -> None:
    """Display metrics, download buttons, and tabbed previews for a generated brochure."""
    st.divider()
    header_col, note_col = st.columns([3, 1])
    with header_col:
        st.subheader(result["company_name"])
        if result["source_url"]:
            st.caption(f"Source: {result['source_url']}")
    with note_col:
        if result.get("from_disk"):
            st.caption("Loaded from last run")

    summary = result.get("scrape_summary") or {}
    stats = result.get("generation_stats") or {}

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Selected Links", len(result.get("selected_links") or []))
    if summary:
        m2.metric("Pages Scraped", f"{summary.get('succeeded', 0)}/{summary.get('requested', 0)}")
    else:
        m2.metric("Pages Scraped", "—")
    m3.metric(
        "Tokens / Sec",
        f"{stats['tokens_per_sec']}" if stats.get("tokens_per_sec") else "—",
    )
    m4.metric(
        "Total Time",
        f"{result['total_duration_s']}s" if result.get("total_duration_s") is not None else "—",
    )

    stem = _slugify(result["company_name"])
    dl_pdf, dl_html, dl_md = st.columns(3)
    with dl_pdf:
        st.download_button(
            label="Download PDF",
            data=result["pdf_bytes"] or b"",
            file_name=f"{stem}_brochure.pdf",
            mime="application/pdf",
            type="primary",
            disabled=result["pdf_bytes"] is None,
            width="stretch",
        )
    with dl_html:
        st.download_button(
            label="Download HTML",
            data=result["html"].encode("utf-8"),
            file_name=f"{stem}_brochure.html",
            mime="text/html",
            width="stretch",
        )
    with dl_md:
        st.download_button(
            label="Download Markdown",
            data=result["markdown"].encode("utf-8"),
            file_name=f"{stem}_brochure.md",
            mime="text/markdown",
            width="stretch",
        )

    if result["pdf_bytes"] is None:
        st.caption("PDF export was skipped for this run. Enable 'Export PDF' in the sidebar to generate one.")

    tab_preview, tab_md, tab_sources = st.tabs(
        ["Styled Brochure", "Markdown", "Selected Links & Sources"]
    )

    with tab_preview:
        _render_html_preview(result["html"], height=780)

    with tab_md:
        st.markdown(result["markdown"])
        with st.expander("Raw Markdown"):
            st.code(result["markdown"], language="markdown")

    with tab_sources:
        pages = result.get("pages") or []
        links = result.get("selected_links") or []
        if not links and not pages:
            st.info("No sub-page details recorded for this run.")
        elif pages:
            for idx, page in enumerate(pages, start=1):
                badge = "OK" if page.get("status") == "ok" else page.get("status", "failed").upper()
                url_text = page.get("final_url") or page.get("url") or ""
                with st.expander(f"{idx}. {page.get('label', 'Page')} — {badge}"):
                    if url_text:
                        st.markdown(f"**URL:** [{url_text}]({url_text})")
                    if page.get("reason"):
                        st.write(f"**Why selected:** {page['reason']}")
                    if page.get("error"):
                        st.warning(page["error"])
                    else:
                        st.caption(f"Extracted {page.get('char_count', 0):,} characters")
        else:
            for idx, link in enumerate(links, start=1):
                st.markdown(f"**{idx}. [{link.get('label', 'Link')}]({link.get('url', '')})**")
                if link.get("reason"):
                    st.caption(link["reason"])


def main() -> None:
    st.set_page_config(
        page_title="Web2Brochure AI",
        page_icon="📘",
        layout="wide",
    )

    st.title("Web2Brochure AI")
    st.caption(
        "Enter any company URL to scrape key pages, select essential links with a local "
        "Ollama model, and export a polished company brochure."
    )

    with st.sidebar:
        st.header("Settings")
        create_pdf = st.toggle(
            "Export PDF",
            value=True,
            help="Render an A4 print-ready PDF via Playwright Chromium.",
        )
        st.divider()
        st.subheader("Active Config")
        st.markdown(
            f"- **Link selector:** `{LINK_SELECTOR_MODEL}`\n"
            f"- **Brochure writer:** `{BROCHURE_MODEL}`\n"
            f"- **Context window:** `{OLLAMA_NUM_CTX}`\n"
            f"- **Max sub-pages:** `{MAX_SELECTED_LINKS}`"
        )
        st.caption("Edit `config.py` or set environment variables to swap models.")

    with st.form("brochure_form"):
        col_input, col_btn = st.columns([4, 1])
        with col_input:
            url_input = st.text_input(
                "Company website URL",
                placeholder="https://www.microsoft.com/en-in",
                label_visibility="collapsed",
            )
        with col_btn:
            submitted = st.form_submit_button(
                "Generate Brochure",
                type="primary",
                width="stretch",
            )

    if "last_result" not in st.session_state:
        st.session_state["last_result"] = _load_existing_result()

    if submitted:
        if not url_input.strip():
            st.warning("Please enter a website URL first.")
        else:
            try:
                st.session_state["last_result"] = _execute_pipeline(
                    url_input, create_pdf=create_pdf
                )
            except Exception as exc:
                st.error(f"Could not generate brochure: {exc}")

    if st.session_state.get("last_result"):
        _render_result(st.session_state["last_result"])


if __name__ == "__main__":
    main()