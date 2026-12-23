"""Minimal FastAPI backend for Web2Brochure AI. Run: uvicorn api:app --reload"""
import asyncio
import sys
import time
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from config import ensure_job_directories, get_job_paths
from src.brochure_generator import generate_brochure
from src.deep_scraper import deep_scrape
from src.exporter import build_html_document, render_pdf_async
from src.link_selector import select_links
from src.scraper import scrape_website, validate_url

app = FastAPI(title="Web2Brochure AI")


class UrlRequest(BaseModel):
    url: str


def run_async(coro):
    # Windows needs ProactorEventLoop so Playwright can spawn Chromium
    if sys.platform == "win32":
        loop = asyncio.ProactorEventLoop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()
    return asyncio.run(coro)


@app.post("/generate")
def generate(body: UrlRequest):
    t0 = time.perf_counter()
    try:
        url = validate_url(body.url)
    except ValueError as e:
        raise HTTPException(400, str(e))

    job_id = str(uuid.uuid4())
    paths = ensure_job_directories(job_id)

    try:
        company = run_async(scrape_website(url))
        links = select_links(company)
        enriched = run_async(deep_scrape(company, links))
        result = generate_brochure(enriched)
        source_url = enriched.get("url") or url
        title, html_doc = build_html_document(
            result["markdown"],
            company_name=result["company_name"],
            source_url=source_url,
        )
        run_async(render_pdf_async(html_doc, paths["brochure_pdf"], title))
    except Exception as e:
        raise HTTPException(500, f"Pipeline failed: {e}")

    return {
        "job_id": job_id,
        "company_name": title,
        "url": source_url,
        "html": html_doc,
        "selected_links": links.get("selected_links", []),
        "scrape_summary": enriched.get("scrape_summary", {}),
        "stats": result.get("stats", {}),
        "total_duration_s": round(time.perf_counter() - t0, 1),
        "download_url": f"/download/{job_id}",
    }


@app.get("/download/{job_id}")
def download_pdf(job_id: str):
    try:
        pdf_path = get_job_paths(job_id)["brochure_pdf"]
    except ValueError:
        raise HTTPException(400, "Invalid job ID")
    if not pdf_path.exists():
        raise HTTPException(404, "PDF not found")
    return FileResponse(pdf_path, media_type="application/pdf", filename="brochure.pdf")