"""Central configuration for Web2Brochure."""
import os
import uuid
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
OUTPUTS_DIR = BASE_DIR / "outputs"

# Isolated per-job folders for the FastAPI backend
JOBS_DATA_DIR = DATA_DIR / "jobs"
JOBS_OUTPUTS_DIR = OUTPUTS_DIR / "jobs"

# Single-run paths used by main.py (CLI) and standalone src/ scripts
COMPANY_JSON_PATH = DATA_DIR / "company.json"
SELECTED_LINKS_PATH = DATA_DIR / "selected_links.json"
ENRICHED_DATA_PATH = DATA_DIR / "company_enriched.json"

BROCHURE_MD_PATH = OUTPUTS_DIR / "brochure.md"
BROCHURE_HTML_PATH = OUTPUTS_DIR / "brochure.html"
BROCHURE_PDF_PATH = OUTPUTS_DIR / "brochure.pdf"

# ---------------------------------------------------------------------------
# FastAPI Backend Settings
# ---------------------------------------------------------------------------
API_HOST = os.getenv("API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("API_PORT", "8000"))
API_BASE_URL = os.getenv("API_BASE_URL", f"http://{API_HOST}:{API_PORT}").rstrip("/")

# ---------------------------------------------------------------------------
# Ollama / LLM Settings
# ---------------------------------------------------------------------------
LINK_SELECTOR_MODEL = os.getenv("LINK_SELECTOR_MODEL", "qwen3.5:4b")
BROCHURE_MODEL = os.getenv("BROCHURE_MODEL", "qwen3.5:4b")

# Shared context window across both calls to prevent model reloads mid-pipeline
# and override Ollama's 4,096-token default on sub-24GB GPUs
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "16384"))

LINK_SELECTOR_TEMPERATURE = 0.1  # Low for strict, deterministic link selection
BROCHURE_TEMPERATURE = 0.4       # Slightly creative for readable marketing copy

# ---------------------------------------------------------------------------
# Scraping & Content Limits
# ---------------------------------------------------------------------------
SCRAPE_TIMEOUT_MS = 30000
NETWORK_IDLE_TIMEOUT_MS = 2500

MAX_SELECTED_LINKS = 5           # Key sub-pages to deep-scrape and feature
MAX_CANDIDATE_LINKS = 40         # Cap pre-filtered URLs sent to the LLM
MAX_HOMEPAGE_CHARS = 10000       # Keeps total prompt + output safely inside 16K ctx
MAX_SUBPAGE_CHARS = 4500


def ensure_directories() -> None:
    """Create base data/, outputs/, and per-job directories if missing."""
    for directory in (DATA_DIR, OUTPUTS_DIR, JOBS_DATA_DIR, JOBS_OUTPUTS_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def get_job_paths(job_id: str) -> dict[str, Path]:
    """Return isolated file paths for a UUID job (validates UUID to block traversal)."""
    safe_id = str(uuid.UUID(job_id))
    job_data_dir = JOBS_DATA_DIR / safe_id
    job_outputs_dir = JOBS_OUTPUTS_DIR / safe_id
    return {
        "data_dir": job_data_dir,
        "outputs_dir": job_outputs_dir,
        "company_json": job_data_dir / "company.json",
        "selected_links_json": job_data_dir / "selected_links.json",
        "enriched_data_json": job_data_dir / "company_enriched.json",
        "brochure_md": job_outputs_dir / "brochure.md",
        "brochure_html": job_outputs_dir / "brochure.html",
        "brochure_pdf": job_outputs_dir / "brochure.pdf",
    }


def ensure_job_directories(job_id: str) -> dict[str, Path]:
    """Create and return isolated data/outputs folders for a single job."""
    paths = get_job_paths(job_id)
    paths["data_dir"].mkdir(parents=True, exist_ok=True)
    paths["outputs_dir"].mkdir(parents=True, exist_ok=True)
    return paths