"""FastAPI backend for Web2Brochure AI. Run: uvicorn api:app --reload"""
import asyncio
import json
import re
import shutil
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from config import (
    BROCHURE_MODEL,
    MAX_CONCURRENT_JOBS,
    ensure_directories,
    ensure_job_directories,
    get_job_paths,
)
from database import (
    BrochureJob,
    JobStatus,
    SessionLocal,
    engine,
    get_db,
    init_db,
    mark_stale_jobs_failed,
    utc_now,
)
from src.brochure_generator import generate_brochure
from src.deep_scraper import deep_scrape
from src.exporter import build_html_document, render_pdf_async
from src.link_selector import select_links
from src.scraper import scrape_website, validate_url


class BrochureRequest(BaseModel):
    url: str


def _run_async(coro):
    # Dedicated Proactor loop avoids Playwright subprocess errors on Windows
    if sys.platform == "win32":
        loop = asyncio.ProactorEventLoop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()
    return asyncio.run(coro)


def _write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _update_job(job_id: str, **fields):
    with SessionLocal() as db:
        job = db.get(BrochureJob, job_id)
        if not job:
            return
        for key, value in fields.items():
            setattr(job, key, value)
        job.updated_at = utc_now()
        db.commit()


def _parse_job_id(job_id: str) -> str:
    try:
        return str(uuid.UUID(job_id))
    except ValueError:
        raise HTTPException(400, "Invalid job_id (expected UUID).")


def _serialize(job: BrochureJob, include_content: bool = False) -> dict:
    paths = get_job_paths(job.id)
    done = job.status == JobStatus.COMPLETED.value
    data = {
        "id": job.id,
        "url": job.url,
        "company_name": job.company_name,
        "status": job.status,
        "current_step": job.current_step,
        "progress_pct": job.progress_pct,
        "model_name": job.model_name,
        "selected_links_count": job.selected_links_count,
        "pages_requested": job.pages_requested,
        "pages_succeeded": job.pages_succeeded,
        "output_tokens": job.output_tokens,
        "tokens_per_sec": job.tokens_per_sec,
        "total_duration_s": job.total_duration_s,
        "error_message": job.error_message,
        "created_at": job.created_at,
        "completed_at": job.completed_at,
        "download_url": (
            f"/api/v1/brochures/{job.id}/download"
            if done and paths["brochure_pdf"].exists()
            else None
        ),
    }
    if include_content and done:
        data["html"] = (
            paths["brochure_html"].read_text(encoding="utf-8")
            if paths["brochure_html"].exists()
            else None
        )
        data["selected_links"] = (
            json.loads(paths["selected_links_json"].read_text(encoding="utf-8")).get("selected_links", [])
            if paths["selected_links_json"].exists()
            else []
        )
    return data


def _run_pipeline(job_id: str, url: str):
    t0 = time.perf_counter()
    try:
        paths = ensure_job_directories(job_id)

        _update_job(job_id, status=JobStatus.RUNNING.value, started_at=utc_now(),
                    current_step="1/5 Scraping homepage", progress_pct=10)
        company_data = _run_async(scrape_website(url))
        _write_json(paths["company_json"], company_data)
        name = (company_data.get("company_name") or company_data.get("title") or "").strip()[:255] or None

        _update_job(job_id, company_name=name,
                    current_step="2/5 Selecting links", progress_pct=25)
        links_data = select_links(company_data)
        _write_json(paths["selected_links_json"], links_data)

        _update_job(job_id, selected_links_count=len(links_data.get("selected_links", [])),
                    current_step="3/5 Deep-scraping pages", progress_pct=40)
        enriched = _run_async(deep_scrape(
            company_data,
            links_data,
            on_progress=lambda i, total, label, st: _update_job(
                job_id,
                current_step=f"3/5 {st.upper()} ({i}/{total}): {label}"[:100],
                progress_pct=min(40 + int((i / max(total, 1)) * 30), 70),
            ),
        ))
        _write_json(paths["enriched_data_json"], enriched)
        summary = enriched.get("scrape_summary") or {}

        _update_job(job_id, pages_requested=summary.get("requested", 0),
                    pages_succeeded=summary.get("succeeded", 0),
                    current_step="4/5 Generating brochure", progress_pct=75)
        result = generate_brochure(enriched)
        paths["brochure_md"].write_text(result["markdown"].rstrip() + "\n", encoding="utf-8")
        stats = result.get("stats") or {}

        _update_job(job_id, company_name=(result.get("company_name") or "").strip()[:255] or name,
                    output_tokens=stats.get("output_tokens"),
                    tokens_per_sec=stats.get("tokens_per_sec"),
                    current_step="5/5 Exporting PDF", progress_pct=90)
        title, html_doc = build_html_document(
            result["markdown"],
            company_name=result["company_name"],
            source_url=enriched.get("url") or url,
        )
        paths["brochure_html"].write_text(html_doc, encoding="utf-8")
        _run_async(render_pdf_async(html_doc, paths["brochure_pdf"], title))

        _update_job(job_id, company_name=(title or "").strip()[:255] or name,
                    status=JobStatus.COMPLETED.value, current_step="Completed",
                    progress_pct=100, total_duration_s=round(time.perf_counter() - t0, 1),
                    completed_at=utc_now())
    except Exception as exc:
        _update_job(job_id, status=JobStatus.FAILED.value, current_step="Failed",
                    error_message=str(exc)[:1000],
                    total_duration_s=round(time.perf_counter() - t0, 1),
                    completed_at=utc_now())


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_directories()
    init_db()
    mark_stale_jobs_failed()
    app.state.executor = ThreadPoolExecutor(max_workers=MAX_CONCURRENT_JOBS)
    yield
    app.state.executor.shutdown(wait=False, cancel_futures=True)


app = FastAPI(title="Web2Brochure AI API", version="1.0.0", lifespan=lifespan)


@app.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": engine.dialect.name}


@app.post("/api/v1/brochures", status_code=202)
def create_job(body: BrochureRequest, db: Session = Depends(get_db)):
    try:
        url = validate_url(body.url)
    except ValueError as exc:
        raise HTTPException(400, str(exc))

    job = BrochureJob(
        id=str(uuid.uuid4()),
        url=url,
        status=JobStatus.QUEUED.value,
        current_step="Queued",
        create_pdf=True,
        model_name=BROCHURE_MODEL,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    app.state.executor.submit(_run_pipeline, job.id, url)
    return _serialize(job)


@app.get("/api/v1/brochures")
def list_jobs(limit: int = 20, db: Session = Depends(get_db)):
    jobs = db.scalars(
        select(BrochureJob).order_by(BrochureJob.created_at.desc()).limit(min(limit, 100))
    ).all()
    return [_serialize(j) for j in jobs]


@app.get("/api/v1/brochures/{job_id}")
def get_job(job_id: str, include_content: bool = True, db: Session = Depends(get_db)):
    job = db.get(BrochureJob, _parse_job_id(job_id))
    if not job:
        raise HTTPException(404, "Job not found.")
    return _serialize(job, include_content=include_content)


@app.get("/api/v1/brochures/{job_id}/download")
def download_pdf(job_id: str, db: Session = Depends(get_db)):
    job = db.get(BrochureJob, _parse_job_id(job_id))
    if not job:
        raise HTTPException(404, "Job not found.")
    if job.status != JobStatus.COMPLETED.value:
        raise HTTPException(409, f"Job not finished (status: {job.status}).")

    pdf_path = get_job_paths(job.id)["brochure_pdf"]
    if not pdf_path.exists():
        raise HTTPException(404, "PDF file not found.")

    slug = re.sub(r"[^a-z0-9]+", "_", (job.company_name or "company").lower()).strip("_") or "company"
    return FileResponse(pdf_path, media_type="application/pdf", filename=f"{slug}_brochure.pdf")


@app.delete("/api/v1/brochures/{job_id}", status_code=204)
def delete_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(BrochureJob, _parse_job_id(job_id))
    if not job:
        raise HTTPException(404, "Job not found.")
    if job.status in (JobStatus.QUEUED.value, JobStatus.RUNNING.value):
        raise HTTPException(409, "Cannot delete a running job.")

    paths = get_job_paths(job.id)
    shutil.rmtree(paths["data_dir"], ignore_errors=True)
    shutil.rmtree(paths["outputs_dir"], ignore_errors=True)
    db.delete(job)
    db.commit()