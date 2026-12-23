"""Web2Brochure AI - Streamlit frontend powered strictly by the FastAPI backend."""
import re
import time

import httpx
import streamlit as st

from config import API_BASE_URL


def _api(method: str, path: str, **kwargs):
    resp = httpx.request(method, f"{API_BASE_URL}{path}", timeout=20.0, **kwargs)
    resp.raise_for_status()
    return resp.json() if resp.content else None


def _api_error(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        try:
            return exc.response.json().get("detail", exc.response.text)
        except ValueError:
            return exc.response.text
    if isinstance(exc, httpx.RequestError):
        return f"Cannot reach backend at {API_BASE_URL}. Start it with: uvicorn api:app --reload"
    return str(exc)


def _slugify(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", name.strip().lower()).strip("_") or "company"


def _render_html_preview(html_doc: str, height: int = 780) -> None:
    if hasattr(st, "iframe"):
        st.iframe(html_doc, height=height, alt="Styled company brochure preview")
    else:
        st.components.v1.html(html_doc, height=height, scrolling=True)


def _load_job(job_id: str) -> tuple[dict, bytes | None]:
    job = _api("GET", f"/api/v1/brochures/{job_id}", params={"include_content": True})
    pdf_bytes = None
    if job.get("status") == "completed" and job.get("download_url"):
        resp = httpx.get(f"{API_BASE_URL}{job['download_url']}", timeout=20.0)
        resp.raise_for_status()
        pdf_bytes = resp.content
    return job, pdf_bytes


def _poll_job(job_id: str) -> dict:
    bar = st.progress(0, text="Queued...")
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        job = _api("GET", f"/api/v1/brochures/{job_id}", params={"include_content": False})
        pct = max(0, min(100, int(job.get("progress_pct") or 0)))
        step = job.get("current_step") or job["status"]
        bar.progress(pct, text=f"{step} ({pct}%)")
        if job["status"] in ("completed", "failed"):
            bar.empty()
            return job
        time.sleep(1.5)
    bar.empty()
    raise TimeoutError("Timed out waiting for job. Check Recent Brochures in the sidebar.")


def _render_result(job: dict, pdf_bytes: bytes | None) -> None:
    st.divider()
    title = job.get("company_name") or job.get("url") or "Company Brochure"
    st.subheader(title)
    st.caption(f"Source: {job.get('url', '')}  |  Job ID: `{job['id'][:8]}`")

    if job.get("status") == "failed":
        st.error(f"Generation failed: {job.get('error_message') or 'Unknown error'}")
        return
    if job.get("status") != "completed":
        st.info(f"Status: **{job.get('status')}** — {job.get('current_step') or ''}")
        return

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Selected Links", job.get("selected_links_count", 0))
    m2.metric(
        "Pages Scraped",
        f"{job.get('pages_succeeded', 0)}/{job.get('pages_requested', 0)}"
        if job.get("pages_requested")
        else "—",
    )
    m3.metric("Tokens / Sec", f"{job['tokens_per_sec']}" if job.get("tokens_per_sec") else "—")
    m4.metric(
        "Total Time",
        f"{job['total_duration_s']}s" if job.get("total_duration_s") is not None else "—",
    )

    st.download_button(
        label="Download PDF",
        data=pdf_bytes or b"",
        file_name=f"{_slugify(title)}_brochure.pdf",
        mime="application/pdf",
        type="primary",
        disabled=pdf_bytes is None,
        width="stretch",
    )

    tab_preview, tab_links = st.tabs(["Styled Brochure", "Selected Links"])
    with tab_preview:
        if job.get("html"):
            _render_html_preview(job["html"], height=780)
        else:
            st.info("No preview available for this job.")

    with tab_links:
        links = job.get("selected_links") or []
        if not links:
            st.info("No selected links recorded for this job.")
        for idx, link in enumerate(links, start=1):
            st.markdown(f"**{idx}. [{link.get('label', 'Link')}]({link.get('url', '')})**")
            if link.get("reason"):
                st.caption(link["reason"])


def main() -> None:
    st.set_page_config(page_title="Web2Brochure AI", page_icon="📘", layout="wide")
    st.title("Web2Brochure AI")
    st.caption("Enter any company URL to scrape key pages, generate a brochure, and download the PDF.")

    health, jobs = None, []
    try:
        health = _api("GET", "/health")
        jobs = _api("GET", "/api/v1/brochures", params={"limit": 15})
    except Exception as exc:
        st.sidebar.error(_api_error(exc))

    if "current_job" not in st.session_state:
        st.session_state["current_job"] = None
        st.session_state["current_pdf"] = None
        latest_done = next((j for j in jobs if j["status"] == "completed"), None)
        if latest_done:
            try:
                job, pdf = _load_job(latest_done["id"])
                st.session_state["current_job"] = job
                st.session_state["current_pdf"] = pdf
            except Exception:
                pass

    with st.sidebar:
        st.header("Backend Status")
        if health:
            st.success(f"Online  |  DB: `{health.get('database', '?')}`")
        st.caption(f"`{API_BASE_URL}`")

        st.divider()
        st.subheader("Recent Brochures")
        if not jobs:
            st.caption("No jobs yet.")
        for j in jobs:
            raw_label = j.get("company_name") or re.sub(r"^https?://(www\.)?", "", j["url"])
            label = f"{raw_label[:22]} ({j['status']})"
            col_open, col_del = st.columns([4, 1])
            if col_open.button(label, key=f"open_{j['id']}", width="stretch"):
                try:
                    job, pdf = _load_job(j["id"])
                    st.session_state["current_job"] = job
                    st.session_state["current_pdf"] = pdf
                    st.rerun()
                except Exception as exc:
                    st.error(_api_error(exc))
            can_delete = j["status"] in ("completed", "failed")
            if col_del.button("X", key=f"del_{j['id']}", disabled=not can_delete, help="Delete job"):
                try:
                    _api("DELETE", f"/api/v1/brochures/{j['id']}")
                    if st.session_state["current_job"] and st.session_state["current_job"]["id"] == j["id"]:
                        st.session_state["current_job"] = None
                        st.session_state["current_pdf"] = None
                    st.rerun()
                except Exception as exc:
                    st.error(_api_error(exc))

    with st.form("brochure_form"):
        col_input, col_btn = st.columns([4, 1])
        url_input = col_input.text_input(
            "Company website URL",
            placeholder="https://www.microsoft.com/en-in",
            label_visibility="collapsed",
        )
        submitted = col_btn.form_submit_button("Generate Brochure", type="primary", width="stretch")

    if submitted:
        if not url_input.strip():
            st.warning("Please enter a website URL first.")
        else:
            try:
                created = _api("POST", "/api/v1/brochures", json={"url": url_input.strip()})
                finished = _poll_job(created["id"])
                if finished["status"] == "completed":
                    job, pdf = _load_job(finished["id"])
                else:
                    job, pdf = finished, None
                st.session_state["current_job"] = job
                st.session_state["current_pdf"] = pdf
                st.rerun()
            except Exception as exc:
                st.error(_api_error(exc))

    if st.session_state.get("current_job"):
        _render_result(st.session_state["current_job"], st.session_state.get("current_pdf"))


if __name__ == "__main__":
    main()