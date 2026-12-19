# Web2Brochure AI

Turn any company website URL into a polished, print-ready company brochure using **Playwright**, **local Ollama (`qwen3.5:4b`)**, and **Streamlit** — 100% locally with zero paid LLM APIs.

---

## Why This Project Stands Out

Instead of wrapping a single LLM prompt around raw homepage text, Web2Brochure AI uses a **two-pass agentic pipeline** with deterministic guardrails:

1. **Multi-Page Deep Scraping:** First scrapes the homepage, uses a local LLM to identify the most valuable pages (Overview, Products, Solutions, AI, Investors, Careers), and then *re-scrapes* those selected pages through a shared Chromium session for grounded, high-signal brochure copy.
2. **Structured Outputs + Hallucination Guardrails:** Enforces Pydantic v2 JSON schemas during link selection and validates every URL returned by the LLM against the originally scraped candidate list so broken or invented links can never slip through.
3. **Production-Style Local Inference:** Disables hidden reasoning loops (`think=False`) for fast execution, shares a single `OLLAMA_NUM_CTX` (`16384`) across pipeline stages to avoid mid-run VRAM reloads, and streams brochure generation live.
4. **Zero-Dependency PDF Export:** Renders styled, responsive HTML directly to an A4 print-ready PDF using Playwright's headless Chromium engine (`java_script_enabled=False`)—no external C-libraries required.

---

## Pipeline Architecture

```text
  Website URL
      │
      ▼
 [1] src/scraper.py            ──► data/company.json
      │  Playwright + BeautifulSoup (metadata, Schema.org, text, footer/nav links)
      ▼
 [2] src/link_selector.py      ──► data/selected_links.json
      │  Regex pre-filter + ranking → Ollama (Pydantic JSON) → URL guardrail
      ▼
 [3] src/deep_scraper.py       ──► data/company_enriched.json
      │  Shared Chromium session scrapes up to 5 sub-pages, cleans & trims text
      ▼
 [4] src/brochure_generator.py ──► outputs/brochure.md
      │  Streaming Ollama copywriter grounded strictly in scraped content
      ▼
 [5] src/exporter.py           ──► outputs/brochure.html & outputs/brochure.pdf
         Styled HTML hero + 2-column link grid → A4 PDF via Playwright
```

Both **`main.py`** (CLI) and **`app.py`** (Streamlit UI) orchestrate the exact same modular `src/` pipeline.

---

## Project Structure

```text
WEB2BROCHURE/
├── config.py                  # Central paths, model names, context & scraping limits
├── main.py                    # CLI entry point (Steps 1 → 5 from one command)
├── app.py                     # Streamlit web UI + live streaming + downloads
├── requirements.txt           # Minimal third-party dependencies
├── README.md
├── .gitignore
├── src/
│   ├── __init__.py
│   ├── scraper.py             # Step 1: Homepage & reusable page scraper
│   ├── link_selector.py       # Step 2: Pre-filtering + Ollama structured link picker
│   ├── deep_scraper.py        # Step 3: Multi-page enrichment & text cleanup
│   ├── brochure_generator.py  # Step 4: Streaming Markdown brochure generator
│   └── exporter.py            # Step 5: Styled HTML & A4 PDF renderer
├── data/                      # Auto-generated (gitignored, overwritten per run)
│   ├── company.json
│   ├── selected_links.json
│   └── company_enriched.json
└── outputs/                   # Auto-generated (gitignored, overwritten per run)
    ├── brochure.md
    ├── brochure.html
    └── brochure.pdf
```

---

## Tech Stack

- **Scraping & PDF Rendering:** Playwright (Chromium), BeautifulSoup4
- **Local LLM Inference:** Ollama (`qwen3.5:4b` default, configurable per task via env vars)
- **Schema Validation:** Pydantic v2
- **Formatting & UI:** Python-Markdown, Streamlit

---

## Quick Start

### Prerequisites
- **Python 3.10+**
- **Ollama** installed and running locally
- Local model pulled (recommended default for 6GB+ GPUs):
  ```bash
  ollama pull qwen3.5:4b
  ```

### Installation

```bash
git clone <your-repo-url>
cd WEB2BROCHURE

python -m venv .venv
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# macOS / Linux:
source .venv/bin/activate

pip install -r requirements.txt
playwright install chromium
```

### Usage

#### 1. Web UI (Streamlit) — Recommended
```bash
streamlit run app.py
```
Paste any company URL, watch each pipeline stage complete live with token streaming, inspect the styled brochure, raw Markdown, and scraped source pages, and download **PDF**, **HTML**, or **Markdown** in one click.

#### 2. Command Line Interface (CLI)
```bash
# Full pipeline (Markdown + HTML + PDF)
python main.py [https://www.microsoft.com/en-in](https://www.microsoft.com/en-in)

# Skip PDF export
python main.py [https://stripe.com](https://stripe.com) --no-pdf

# Disable live terminal streaming
python main.py [https://www.microsoft.com/en-in](https://www.microsoft.com/en-in) --quiet
```

#### 3. Run Individual Stages (Debugging / Demo)
Each module in `src/` can also be executed standalone:
```bash
python src/scraper.py [https://www.microsoft.com/en-in](https://www.microsoft.com/en-in)
python src/link_selector.py
python src/deep_scraper.py
python src/brochure_generator.py
python src/exporter.py
```

---

## Configuration

All tunable settings live in **`config.py`**, and models/context size can be overridden via environment variables without editing source code:

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `LINK_SELECTOR_MODEL` | `qwen3.5:4b` | Local Ollama model used in Step 2 |
| `BROCHURE_MODEL` | `qwen3.5:4b` | Local Ollama model used in Step 4 |
| `OLLAMA_NUM_CTX` | `16384` | Shared context window across both LLM calls |

Example (swap to a lighter model for link selection):
```powershell
$env:LINK_SELECTOR_MODEL="llama3.2:3b"
python main.py [https://www.microsoft.com/en-in](https://www.microsoft.com/en-in)
```

---

## Local Hardware Benchmark

Tested on a **Windows laptop (RTX 4050 6GB VRAM · Ryzen 7 8845HS · 16GB RAM)** with `qwen3.5:4b` (`100% GPU`, `3.6 GB` VRAM loaded at `16384` context) on `microsoft.com/en-in`:

- **Deep Scraping (5 sub-pages):** `5/5 succeeded, 0 failed` (~43s with 8s `networkidle` timeout)
- **Brochure Generation:** `891 tokens` in `32.0s` (`38.3 tok/s`)

---

## Design Decisions & Edge Cases Handled

- **Windows + Streamlit + Playwright:** Uses `asyncio.Runner(loop_factory=asyncio.ProactorEventLoop)` in `app.py` to avoid `NotImplementedError` subprocess conflicts on Windows.
- **Python-Markdown list parsing:** Normalizes blank lines before list blocks so bold sub-headers followed immediately by bullet lists render properly.
- **Safe HTML preview & PDF rendering:** Strips raw `<script>`, `<style>`, `<iframe>`, `<object>`, `<embed>`, and `<form>` elements before rendering HTML and runs Chromium PDF export with JavaScript disabled.
- **Fault-tolerant sub-page scraping:** Failures, timeouts, or empty JS gates on individual sub-pages are logged in `company_enriched.json` without crashing the pipeline.
- **Deterministic link fallback:** If the LLM omits every curated URL from its brochure draft, `## Explore More` is appended automatically from the validated link list.

---

## Roadmap

- Optional asset blocking (`image`/`font`/`media`) and bounded concurrency (`asyncio.Semaphore`) to cut deep-scrape time further
- Selectable brochure visual themes (Executive Blue, Minimal Monochrome, Tech Dark)
- Side-by-side multi-model comparison logs (e.g., `llama3.2:3b` vs. `qwen3.5:4b` vs. `gemma3:4b`)