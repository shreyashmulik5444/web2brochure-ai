"""Central configuration for Web2Brochure."""
import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
OUTPUTS_DIR = BASE_DIR / "outputs"

COMPANY_JSON_PATH = DATA_DIR / "company.json"
SELECTED_LINKS_PATH = DATA_DIR / "selected_links.json"
ENRICHED_DATA_PATH = DATA_DIR / "company_enriched.json"

BROCHURE_MD_PATH = OUTPUTS_DIR / "brochure.md"
BROCHURE_HTML_PATH = OUTPUTS_DIR / "brochure.html"
BROCHURE_PDF_PATH = OUTPUTS_DIR / "brochure.pdf"

# ---------------------------------------------------------------------------
# Ollama / LLM Settings
# ---------------------------------------------------------------------------
# Two separate variables so you can swap models per task later (or via env vars)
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
NETWORK_IDLE_TIMEOUT_MS = 8000

MAX_SELECTED_LINKS = 5           # Key sub-pages to deep-scrape and feature
MAX_CANDIDATE_LINKS = 40         # Cap pre-filtered URLs sent to the LLM
MAX_HOMEPAGE_CHARS = 10000       # Keeps total prompt + output safely inside 16K ctx
MAX_SUBPAGE_CHARS = 4500


def ensure_directories() -> None:
    """Create data/ and outputs/ directories if they do not exist."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)