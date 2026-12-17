"""Web2Brochure link selector - Step 2: pick essential pages for the brochure."""
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

import ollama
from pydantic import BaseModel, Field, ValidationError

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import (
    COMPANY_JSON_PATH,
    LINK_SELECTOR_MODEL,
    LINK_SELECTOR_TEMPERATURE,
    MAX_CANDIDATE_LINKS,
    MAX_SELECTED_LINKS,
    OLLAMA_NUM_CTX,
    SELECTED_LINKS_PATH,
    ensure_directories,
)

# Obvious non-brochure URL patterns (checked before sending to the LLM)
EXCLUDED_URL_PATTERNS = re.compile(
    r"("
    r"fwlink|aka\.ms|privacy|cookie|terms|legal|trademark|californiaprivacy|"
    r"choice\.microsoft|about\.ads\.|/ads(/|$)|/locale(/|$)|/account(/|$)|"
    r"^https?://account\.|/orders(/|$)|/returns(/|$)|/cart(/|$)|/checkout(/|$)|"
    r"/login|/signin|/sign-in|/signup|/sign-up|/download(/|$)|"
    r"facebook\.com|twitter\.com|x\.com|instagram\.com|youtube\.com|tiktok\.com|"
    r"linkedin\.com|pinterest\.com|reddit\.com|discord\.gg"
    r")",
    re.IGNORECASE,
)

EXCLUDED_LABEL_PATTERNS = re.compile(
    r"\b(privacy|cookie|terms of use|trademarks|about our ads|manage cookies|"
    r"order tracking|returns|account profile|sign in|log in|cart|"
    r"consumer health privacy|your privacy choices|download center)\b",
    re.IGNORECASE,
)

# Higher-signal brochure topics kept first if a website has > MAX_CANDIDATE_LINKS
PRIORITY_PATTERNS = re.compile(
    r"\b(about|company|mission|product|products|solution|solutions|service|"
    r"services|business|enterprise|platform|ai|cloud|azure|security|sustain|"
    r"career|careers|investor|investors|news|education|contact)\b",
    re.IGNORECASE,
)


class BrochureLink(BaseModel):
    label: str = Field(
        description="Clean 2-4 word display label (e.g., 'About Us', 'Cloud Solutions')."
    )
    url: str = Field(
        description="Exact URL copied verbatim from the provided candidate list."
    )
    reason: str = Field(
        description="One concise sentence describing what this specific page offers (do not copy instructions)."
    )


class SelectedLinksResponse(BaseModel):
    links: list[BrochureLink] = Field(
        description="The most essential brochure pages selected from the candidate list."
    )


def _normalize_url(url: str) -> str:
    """Build a canonical host+path key for deduplication and homepage checks."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower().removeprefix("www.")
    path = parts.path.rstrip("/") or "/"
    return f"{host}{path}".lower()


def _extract_raw_items(company_data: dict) -> list[dict[str, str]]:
    """Read link_items (new format) or fall back to footer_links (old format)."""
    if company_data.get("link_items"):
        return company_data["link_items"]
    return [
        {"text": "", "url": url, "source": "footer"}
        for url in company_data.get("footer_links", [])
    ]


def _score_candidate(item: dict[str, str]) -> int:
    """Prioritize high-value brochure URLs before applying the candidate cap."""
    haystack = f"{item.get('text', '')} {item.get('url', '')}"
    return len(PRIORITY_PATTERNS.findall(haystack))


def prefilter_links(company_data: dict) -> list[dict[str, str]]:
    """Remove noisy/duplicate URLs in Python to save tokens and improve accuracy."""
    homepage_key = _normalize_url(company_data.get("url", ""))
    seen_keys: set[str] = {homepage_key} if homepage_key else set()
    candidates: list[dict[str, str]] = []

    for item in _extract_raw_items(company_data):
        url = (item.get("url") or "").strip()
        label = (item.get("text") or "").strip()
        if not url or urlsplit(url).scheme not in ("http", "https"):
            continue
        if EXCLUDED_URL_PATTERNS.search(url):
            continue
        if label and EXCLUDED_LABEL_PATTERNS.search(label):
            continue

        key = _normalize_url(url)
        if key in seen_keys:
            continue
        seen_keys.add(key)

        candidates.append(
            {
                "text": label or "(no anchor text)",
                "url": url,
                "source": item.get("source", "footer"),
            }
        )

    # Sort high-signal pages first (Python sort is stable, keeping page order on ties)
    candidates.sort(key=_score_candidate, reverse=True)
    return candidates[:MAX_CANDIDATE_LINKS]


def _validate_selected_links(
    proposed: list[BrochureLink], candidates: list[dict[str, str]]
) -> list[dict[str, str]]:
    """Drop hallucinated URLs and enforce uniqueness + MAX_SELECTED_LINKS."""
    exact_urls = {c["url"] for c in candidates}
    normalized_map = {_normalize_url(c["url"]): c["url"] for c in candidates}

    validated: list[dict[str, str]] = []
    used_keys: set[str] = set()

    for link in proposed:
        raw_url = link.url.strip()
        if raw_url in exact_urls:
            canonical_url = raw_url
        else:
            canonical_url = normalized_map.get(_normalize_url(raw_url))

        if not canonical_url:
            continue  # reject URLs not present in the scraped candidate list

        key = _normalize_url(canonical_url)
        if key in used_keys:
            continue
        used_keys.add(key)

        validated.append(
            {
                "label": link.label.strip(),
                "url": canonical_url,
                "reason": link.reason.strip(),
            }
        )
        if len(validated) >= MAX_SELECTED_LINKS:
            break

    return validated


def select_links(company_data: dict) -> dict:
    """Filter candidate links using local Ollama and return validated brochure links."""
    candidates = prefilter_links(company_data)
    if not candidates:
        return {
            "company_name": company_data.get("company_name"),
            "source_url": company_data.get("url"),
            "model": LINK_SELECTOR_MODEL,
            "selected_links": [],
        }

    company_name = (
        company_data.get("company_name") or company_data.get("title") or "Company"
    )

    system_prompt = (
        "You are a marketing analyst preparing a company brochure.\n"
        f"Select up to {MAX_SELECTED_LINKS} distinct, high-value pages from the candidate list "
        "to deep-scrape and include in the brochure.\n\n"
        "Aim for a balanced mix covering the company overview, core products or services, "
        "enterprise/business offerings, impact/careers/investors/news, and contact info (if available).\n"
        "Write a short, page-specific reason for each pick (do not repeat prompt instructions).\n"
        "Avoid redundant pages covering the same topic, developer-only docs, store checkout, "
        "or locale/support links.\n"
        "Copy each URL EXACTLY as written in the candidate list. Return valid JSON only."
    )

    user_prompt = (
        f"Company: {company_name}\n"
        f"Homepage: {company_data.get('url', '')}\n"
        f"Description: {company_data.get('description') or 'N/A'}\n\n"
        "Candidate links (JSON):\n"
        f"{json.dumps(candidates, indent=2, ensure_ascii=False)}"
    )

    # Top-level think=False disables hidden reasoning loops for fast URL filtering
    # (putting it inside options={} is silently ignored by Ollama).
    try:
        response = ollama.chat(
            model=LINK_SELECTOR_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            format=SelectedLinksResponse.model_json_schema(),
            think=False,
            options={
                "temperature": LINK_SELECTOR_TEMPERATURE,
                "num_ctx": OLLAMA_NUM_CTX,
            },
        )
    except ollama.ResponseError as exc:
        raise RuntimeError(
            f"Ollama returned an error for '{LINK_SELECTOR_MODEL}': {exc}. "
            f"Check that the model is pulled (`ollama pull {LINK_SELECTOR_MODEL}`)."
        ) from exc
    except (ConnectionError, OSError) as exc:
        raise RuntimeError(
            "Could not connect to Ollama. Make sure the Ollama app/service is running."
        ) from exc

    thinking_chars = len(getattr(response.message, "thinking", None) or "")
    duration_s = (response.total_duration or 0) / 1e9
    eval_tokens = response.eval_count or 0
    print(
        f"[Timing] {duration_s:.1f}s | output tokens: {eval_tokens} | "
        f"thinking chars: {thinking_chars}"
    )

    raw_content = (response.message.content or "").strip()
    if not raw_content:
        raise RuntimeError(
            f"Model '{LINK_SELECTOR_MODEL}' returned empty content. "
            "Try running again or increase OLLAMA_NUM_CTX in config.py."
        )

    try:
        parsed = SelectedLinksResponse.model_validate_json(raw_content)
    except ValidationError as exc:
        raise RuntimeError(
            "Model output failed JSON schema validation "
            "(if think=False conflicts with format on your Ollama build, "
            "try switching LINK_SELECTOR_MODEL in config.py to a non-thinking model "
            f"like 'llama3.2:3b'):\n{raw_content}"
        ) from exc

    selected = _validate_selected_links(parsed.links, candidates)

    return {
        "company_name": company_data.get("company_name"),
        "source_url": company_data.get("url"),
        "model": LINK_SELECTOR_MODEL,
        "selected_links": selected,
    }


def run() -> dict:
    """Load data/company.json, select essential links, and save data/selected_links.json."""
    if not COMPANY_JSON_PATH.exists():
        raise FileNotFoundError(
            f"{COMPANY_JSON_PATH} not found. Run `python src/scraper.py <url>` first."
        )

    ensure_directories()
    with open(COMPANY_JSON_PATH, "r", encoding="utf-8") as f:
        company_data = json.load(f)

    result = select_links(company_data)

    with open(SELECTED_LINKS_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    return result


if __name__ == "__main__":
    output = run()
    print(f"Selected {len(output['selected_links'])} links -> {SELECTED_LINKS_PATH}")
    for idx, item in enumerate(output["selected_links"], start=1):
        print(f"  {idx}. {item['label']}: {item['url']}")