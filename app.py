"""Minimal Streamlit frontend for Web2Brochure AI. Run: streamlit run app.py"""
import re

import httpx
import streamlit as st

from config import API_BASE_URL


def _slugify(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", name.strip().lower()).strip("_") or "company"


def _error_message(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        try:
            return exc.response.json().get("detail", exc.response.text)
        except ValueError:
            return exc.response.text
    if isinstance(exc, httpx.RequestError):
        return f"Cannot reach API at {API_BASE_URL}. Start it with: uvicorn api:app --reload"
    return str(exc)


def _generate_brochure(url: str) -> tuple[dict, bytes]:
    # High timeout because POST /generate runs scraping + Ollama + PDF before responding
    resp = httpx.post(f"{API_BASE_URL}/generate", json={"url": url}, timeout=300.0)
    resp.raise_for_status()
    data = resp.json()

    pdf_resp = httpx.get(f"{API_BASE_URL}{data['download_url']}", timeout=60.0)
    pdf_resp.raise_for_status()
    return data, pdf_resp.content


def _render_result(data: dict, pdf_bytes: bytes) -> None:
    st.divider()
    title = data.get("company_name") or "Company Brochure"
    st.subheader(title)
    st.caption(f"Source: {data.get('url', '')}  |  Job ID: `{data['job_id'][:8]}`")

    summary = data.get("scrape_summary") or {}
    stats = data.get("stats") or {}

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Selected Links", len(data.get("selected_links") or []))
    m2.metric(
        "Pages Scraped",
        f"{summary.get('succeeded', 0)}/{summary.get('requested', 0)}" if summary else "—",
    )
    m3.metric("Tokens / Sec", f"{stats['tokens_per_sec']}" if stats.get("tokens_per_sec") else "—")
    m4.metric("Total Time", f"{data['total_duration_s']}s")

    st.download_button(
        label="Download PDF",
        data=pdf_bytes,
        file_name=f"{_slugify(title)}_brochure.pdf",
        mime="application/pdf",
        type="primary",
        width="stretch",
    )

    tab_preview, tab_links = st.tabs(["Styled Brochure", "Selected Links"])
    with tab_preview:
        html_doc = data.get("html") or ""
        if hasattr(st, "iframe"):
            st.iframe(html_doc, height=780, alt="Styled company brochure preview")
        else:
            st.components.v1.html(html_doc, height=780, scrolling=True)

    with tab_links:
        for idx, link in enumerate(data.get("selected_links") or [], start=1):
            st.markdown(f"**{idx}. [{link.get('label', 'Link')}]({link.get('url', '')})**")
            if link.get("reason"):
                st.caption(link["reason"])


def main() -> None:
    st.set_page_config(page_title="Web2Brochure AI", page_icon="📘", layout="wide")
    st.title("Web2Brochure AI")
    st.caption("Enter a company URL to generate a brochure and download the PDF.")

    with st.form("brochure_form"):
        col_input, col_btn = st.columns([4, 1])
        url_input = col_input.text_input(
            "Company website URL",
            placeholder="https://stripe.com/in",
            label_visibility="collapsed",
        )
        submitted = col_btn.form_submit_button("Generate Brochure", type="primary", width="stretch")

    if submitted:
        if not url_input.strip():
            st.warning("Please enter a website URL first.")
        else:
            try:
                with st.spinner("Generating brochure (scraping, writing with Ollama, exporting PDF)..."):
                    data, pdf_bytes = _generate_brochure(url_input.strip())
                st.session_state["result"] = data
                st.session_state["pdf_bytes"] = pdf_bytes
            except Exception as exc:
                st.error(_error_message(exc))

    if st.session_state.get("result"):
        _render_result(st.session_state["result"], st.session_state["pdf_bytes"])


if __name__ == "__main__":
    main()