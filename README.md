# Web2Brochure AI

Turn any company website URL into a polished, print-ready company brochure using **Playwright**, **local Ollama (`qwen3.5:4b`)**, **FastAPI**, and **Streamlit** — 100% locally with zero paid LLM APIs.

---

## Why This Project Stands Out

Instead of wrapping a single LLM prompt around raw homepage text, Web2Brochure AI pairs a **two-pass scraping/generation pipeline** with a minimal client-server architecture:

1. **Concurrent Multi-Page Deep Scraping:** Scrapes the homepage, uses a local LLM to select up to 5 high-value sub-pages (About, Products, Solutions, Investors, Careers), and scrapes them concurrently inside one shared Chromium instance via `asyncio.gather` while blocking images, media, and fonts.
2. **Structured Outputs + Hallucination Guardrails:** Enforces Pydantic v2 JSON schemas during link selection and validates every URL returned by the LLM against the originally scraped candidate list so invented links cannot slip through.
3. **Minimal Client-Server Architecture:** Exposes the pipeline through a clean 2-endpoint FastAPI backend (`POST /generate`, `GET /download/{job_id}`) with per-job UUID folder isolation so concurrent requests never overwrite files. The Streamlit UI communicates strictly over HTTP via `httpx`.
4. **Local Inference Optimization:** Shares a single `OLLAMA_NUM_CTX` (`16384`) across pipeline calls to prevent mid-run VRAM reloads, and disables hidden reasoning loops (`think=False`) for faster responses.
5. **Zero-Dependency PDF Export:** Renders styled HTML directly to an A4 print-ready PDF using Playwright's headless Chromium engine (`java_script_enabled=False`).

---

## Architecture

```text
  Streamlit UI (app.py)
      │  HTTP (httpx) → POST /generate  |  GET /download/{job_id}
      ▼
  FastAPI Backend (api.py)  ──► per-job UUID folder (outputs/jobs/<job_id>/)
      │
      ▼
 [1] src/scraper.py            Playwright + BeautifulSoup (asset blocking, 2.5s idle cap)
      │
      ▼
 [2] src/link_selector.py      Pre-filter + ranking → Ollama (Pydantic JSON) → URL guardrail
      │
      ▼
 [3] src/deep_scraper.py       Shared Chromium + asyncio.gather (up to 5 sub-pages)
      │
      ▼
 [4] src/brochure_generator.py Grounded Markdown brochure via local Ollama
      │
      ▼
 [5] src/exporter.py           Styled HTML → A4 PDF via Playwright
```

Both **`api.py`** (used by `app.py`) and **`main.py`** (standalone CLI) run the exact same `src/` pipeline.

---

## Project Structure

```text
WEB2BROCHURE/
├── config.py                  # Central paths, API URL, model names & scraping limits
├── api.py                     # Minimal 2-endpoint FastAPI backend (UUID job isolation)
├── app.py                     # Streamlit client (HTTP via httpx, preview + PDF download)
├── main.py                    # Standalone CLI entry point (Steps 1 → 5 with streaming)
├── requirements.txt           # Project dependencies
├── README.md
├── .gitignore
├── src/
│   ├── __init__.py
│   ├── scraper.py             # Step 1: Homepage & reusable page scraper
│   ├── link_selector.py       # Step 2: Pre-filtering + Ollama structured link picker
│   ├── deep_scraper.py        # Step 3: Concurrent multi-page enrichment & text cleanup
│   ├── brochure_generator.py  # Step 4: Grounded Markdown brochure generator
│   └── exporter.py            # Step 5: Styled HTML & A4 PDF renderer
├── data/                      # Auto-generated (gitignored)
└── outputs/                   # Auto-generated (gitignored, includes outputs/jobs/<id>/)
```

---

## Tech Stack

- **Backend & Client:** FastAPI, Uvicorn, HTTPX, Streamlit
- **Scraping & PDF Rendering:** Playwright (Chromium), BeautifulSoup4
- **Local LLM Inference:** Ollama (`qwen3.5:4b` default, configurable via env vars)
- **Schema Validation & Formatting:** Pydantic v2, Python-Markdown

---

## Quick Start

### Prerequisites
- **Python 3.10+**
- **Ollama** installed and running locally
- Pull the default model (recommended for 6GB+ GPUs):
  ```bash
  ollama pull qwen3.5:4b
  ```

### Installation

```bash
git clone <your-repo-url>
cd "Web2Brochure AI"

python -m venv .venv
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# macOS / Linux:
source .venv/bin/activate

pip install -r requirements.txt
playwright install chromium
```

### Usage

#### 1. Web App (FastAPI + Streamlit) — Recommended
Open two terminals (both with `.venv` activated and Ollama running):

**Terminal 1 — Backend API:**
```bash
uvicorn api:app --reload
```
Interactive API docs are available at `http://127.0.0.1:8000/docs`.

**Terminal 2 — Streamlit UI:**
```bash
streamlit run app.py
```
Enter any company URL, preview the styled brochure and selected source links, and download the generated PDF.

#### 2. Command Line Interface (CLI)
```bash
# Full pipeline with live terminal streaming (Markdown + HTML + PDF)
python main.py [https://www.microsoft.com/en-in](https://www.microsoft.com/en-in)

# Skip PDF export
python main.py [https://stripe.com](https://stripe.com) --no-pdf

# Disable live terminal streaming
python main.py [https://www.microsoft.com/en-in](https://www.microsoft.com/en-in) --quiet
```

#### 3. Run Individual Stages
Each module in `src/` can also be executed standalone:
```bash
python src/scraper.py [https://www.microsoft.com/en-in](https://www.microsoft.com/en-in)
python src/link_selector.py
python src/deep_scraper.py
python src/brochure_generator.py
python src/exporter.py
```

---

## API Endpoints

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `POST` | `/generate` | Accepts `{"url": "..."}`, runs the 5-step pipeline in an isolated UUID folder, and returns brochure HTML, metrics, selected links, and `download_url`. |
| `GET` | `/download/{job_id}` | Validates the UUID and streams the generated `brochure.pdf` via `FileResponse`. |

---

## Configuration

All tunable settings live in **`config.py`** and can be overridden with environment variables:

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `API_HOST` | `127.0.0.1` | FastAPI bind host |
| `API_PORT` | `8000` | FastAPI bind port |
| `API_BASE_URL` | `http://127.0.0.1:8000` | Backend base URL used by `app.py` |
| `LINK_SELECTOR_MODEL` | `qwen3.5:4b` | Local Ollama model used in Step 2 |
| `BROCHURE_MODEL` | `qwen3.5:4b` | Local Ollama model used in Step 4 |
| `OLLAMA_NUM_CTX` | `16384` | Shared context window across both LLM calls |

Example:
```powershell
$env:LINK_SELECTOR_MODEL="llama3.2:3b"
uvicorn api:app --reload
```

---

## Local Hardware Benchmarks

Tested on a **Windows laptop (RTX 4050 6GB VRAM · Ryzen 7 8845HS · 16GB RAM)** with `qwen3.5:4b` (`100% GPU`, `3.6 GB` VRAM at `16384` context):

**Scraping Optimization (`https://stripe.com/in`, 5/5 sub-pages):**

| Version | Total Pipeline Time | Notes |
| :--- | :--- | :--- |
| Before (sequential, 8s `networkidle`, all assets) | `170.1s` | `907` output tokens (`38.4 tok/s`) |
| After (`asyncio.gather`, asset blocking, 2.5s cap) | `51s` | **~70% faster (3.3× speedup)** |

**Baseline run (`microsoft.com/en-in`, pre-optimization):**
- **Deep Scraping (5 sub-pages):** `5/5 succeeded, 0 failed` (~43s with 8s `networkidle` timeout)
- **Brochure Generation:** `891 tokens` in `32.0s` (`38.3 tok/s`)

---

## Design Decisions & Edge Cases Handled

- **Windows + FastAPI + Playwright:** `api.py` uses `asyncio.ProactorEventLoop` inside `run_async()` and defines `POST /generate` as a regular `def` route so FastAPI runs it in a worker thread without event-loop conflicts.
- **Per-job UUID isolation & traversal safety:** `config.get_job_paths(job_id)` validates every ID with `uuid.UUID(...)` before touching disk, preventing both file collisions and path-traversal requests.
- **Safe HTML preview & PDF rendering:** Strips raw `<script>`, `<style>`, `<iframe>`, `<object>`, `<embed>`, and `<form>` elements before rendering HTML and runs Chromium PDF export with JavaScript disabled.
- **Fault-tolerant sub-page scraping:** Failures, timeouts, or empty JS gates on individual sub-pages are recorded cleanly without crashing the pipeline.
- **Deterministic link fallback:** If the LLM omits every curated URL from its brochure draft, `## Explore More` is appended automatically from the validated link list.

---

## Roadmap

- Optional async job queue + database tracking (SQLite/PostgreSQL) for multi-user scaling
- Selectable brochure visual themes (Executive Blue, Minimal Monochrome, Tech Dark)
- Side-by-side multi-model comparison logs (e.g., `llama3.2:3b` vs. `qwen3.5:4b` vs. `gemma3:4b`)