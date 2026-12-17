"""Web2Brochure generator - Step 4: generate a polished Markdown brochure."""
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

import ollama

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import (
    BROCHURE_MD_PATH,
    BROCHURE_MODEL,
    BROCHURE_TEMPERATURE,
    ENRICHED_DATA_PATH,
    OLLAMA_NUM_CTX,
    ensure_directories,
)


def _resolve_company_name(enriched_data: dict) -> str:
    """Return the best available company name without falling back to None."""
    name = (enriched_data.get("company_name") or "").strip()
    if name:
        return name
    url = (enriched_data.get("url") or "").strip()
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    if host:
        return host.split(".")[0].replace("-", " ").title()
    return (enriched_data.get("title") or "Company").strip()


def _strip_outer_code_fence(text: str) -> str:
    """Remove an outer ```markdown ... ``` wrapper if the model added one."""
    cleaned = text.strip()
    match = re.match(
        r"^```(?:markdown|md)?\s*\n(.*?)\n```\s*$",
        cleaned,
        flags=re.DOTALL | re.IGNORECASE,
    )
    return match.group(1).strip() if match else cleaned


def _ensure_explore_links(markdown: str, links: list[dict]) -> str:
    """Append an Explore More section only if the model omitted every curated URL."""
    valid_links = [link for link in links if (link.get("url") or "").strip()]
    if not valid_links:
        return markdown
    if any(link["url"].strip() in markdown for link in valid_links):
        return markdown

    lines = ["", "## Explore More"]
    for link in valid_links:
        label = (link.get("label") or link["url"]).strip()
        url = link["url"].strip()
        reason = (link.get("reason") or "").strip()
        suffix = f" — {reason}" if reason else ""
        lines.append(f"- [{label}]({url}){suffix}")
    return markdown.rstrip() + "\n" + "\n".join(lines) + "\n"


def _build_user_prompt(enriched_data: dict, company_name: str) -> str:
    """Assemble homepage text, successful sub-pages, and curated links into one prompt."""
    sections = [
        f"Company Name: {company_name}",
        f"Homepage URL: {enriched_data.get('url') or 'N/A'}",
        f"Page Title: {enriched_data.get('title') or 'N/A'}",
        f"Meta Description: {enriched_data.get('description') or 'N/A'}",
    ]

    homepage_text = (enriched_data.get("homepage_text") or "").strip()
    if homepage_text:
        sections.append(f"\n=== HOMEPAGE CONTENT ===\n{homepage_text}")

    ok_pages = [
        p
        for p in (enriched_data.get("pages") or [])
        if p.get("status") == "ok" and (p.get("text") or "").strip()
    ]
    for idx, page in enumerate(ok_pages, start=1):
        label = (page.get("label") or f"Page {idx}").strip()
        url = (page.get("final_url") or page.get("url") or "").strip()
        sections.append(f"\n=== SUB-PAGE {idx}: {label} ({url}) ===\n{page['text']}")

    links = enriched_data.get("selected_links") or []
    if links:
        link_lines = [
            f"- {link.get('label', 'Link')}: {link.get('url', '')} ({link.get('reason', '')})"
            for link in links
            if (link.get("url") or "").strip()
        ]
        sections.append("\n=== CURATED LINKS TO FEATURE ===\n" + "\n".join(link_lines))

    return "\n".join(sections)


def generate_brochure(
    enriched_data: dict,
    on_chunk: Callable[[str], None] | None = None,
) -> dict:
    """Generate a Markdown brochure from enriched website data using local Ollama."""
    company_name = _resolve_company_name(enriched_data)
    links = enriched_data.get("selected_links") or []

    system_prompt = (
        "You are a senior corporate copywriter creating a polished, reader-friendly "
        "company brochure in clean Markdown.\n\n"
        "STRICT RULES:\n"
        "- Base EVERY claim, product name, initiative, number, and URL strictly on the "
        "provided source material.\n"
        "- NEVER invent phone numbers, email addresses, physical addresses, pricing, "
        "statistics, or URLs.\n"
        "- Ignore website UI clutter (e.g., 'Skip to main content', 'Cart 0', "
        "'Trace Id is missing', 'Sign in', 'Play/Pause', 'Chat now', 'No thanks').\n"
        "- Omit any section if the source material has nothing meaningful for it.\n"
        "- Target roughly 500 to 800 words: punchy, scannable, and executive-ready.\n"
        "- Output raw Markdown directly (do not wrap the entire brochure in ``` code fences).\n\n"
        "SUGGESTED STRUCTURE:\n"
        f"# {company_name}\n"
        "> One crisp tagline capturing what the company does and stands for.\n\n"
        f"## About {company_name}\n"
        "Short overview and value proposition (2-4 concise sentences).\n\n"
        "## Core Products & Solutions\n"
        "Group offerings clearly with bold bullet points or short subsections.\n\n"
        "## Who It Serves\n"
        "Highlight key audiences (consumers, businesses, developers, students, etc.) "
        "mentioned in the scraped content.\n\n"
        "## Innovation, Culture & Impact\n"
        "Include sustainability, AI/R&D, careers, or investor highlights supported by the text.\n\n"
        "## Explore More\n"
        "Bullet list of exact Markdown links `[Label](URL)` using ONLY the curated links provided."
    )

    user_prompt = _build_user_prompt(enriched_data, company_name)

    chunks: list[str] = []
    final_chunk = None

    try:
        stream = ollama.chat(
            model=BROCHURE_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            think=False,
            stream=True,
            options={
                "temperature": BROCHURE_TEMPERATURE,
                "num_ctx": OLLAMA_NUM_CTX,
            },
        )
        for chunk in stream:
            piece = (chunk.message.content or "") if chunk.message else ""
            if piece:
                chunks.append(piece)
                if on_chunk:
                    on_chunk(piece)
            final_chunk = chunk
    except ollama.ResponseError as exc:
        raise RuntimeError(
            f"Ollama returned an error for '{BROCHURE_MODEL}': {exc}. "
            f"Check that the model is pulled (`ollama pull {BROCHURE_MODEL}`)."
        ) from exc
    except (ConnectionError, OSError) as exc:
        raise RuntimeError(
            "Could not connect to Ollama. Make sure the Ollama app/service is running."
        ) from exc

    raw_markdown = "".join(chunks)
    if not raw_markdown.strip():
        raise RuntimeError(
            f"Model '{BROCHURE_MODEL}' returned an empty brochure. "
            "Try running again or check OLLAMA_NUM_CTX in config.py."
        )

    markdown = _strip_outer_code_fence(raw_markdown)
    markdown = _ensure_explore_links(markdown, links)

    duration_s = ((getattr(final_chunk, "total_duration", None) or 0) / 1e9)
    eval_tokens = getattr(final_chunk, "eval_count", None) or 0
    eval_duration_s = ((getattr(final_chunk, "eval_duration", None) or 0) / 1e9)
    tok_per_s = (eval_tokens / eval_duration_s) if eval_duration_s > 0 else 0.0

    return {
        "company_name": company_name,
        "model": BROCHURE_MODEL,
        "markdown": markdown,
        "stats": {
            "duration_s": round(duration_s, 1),
            "output_tokens": eval_tokens,
            "tokens_per_sec": round(tok_per_s, 1),
        },
    }


def run(on_chunk: Callable[[str], None] | None = None) -> dict:
    """Load data/company_enriched.json, generate the brochure, and save outputs/brochure.md."""
    if not ENRICHED_DATA_PATH.exists():
        raise FileNotFoundError(
            f"{ENRICHED_DATA_PATH} not found. Run `python src/deep_scraper.py` first."
        )

    ensure_directories()
    with open(ENRICHED_DATA_PATH, "r", encoding="utf-8") as f:
        enriched_data = json.load(f)

    result = generate_brochure(enriched_data, on_chunk=on_chunk)

    with open(BROCHURE_MD_PATH, "w", encoding="utf-8") as f:
        f.write(result["markdown"].rstrip() + "\n")

    result["output_path"] = str(BROCHURE_MD_PATH)
    return result


if __name__ == "__main__":
    print("Generating brochure...\n")
    output = run(on_chunk=lambda piece: print(piece, end="", flush=True))
    stats = output["stats"]
    print(
        f"\n\nSaved to {output['output_path']} | "
        f"[Timing] {stats['duration_s']}s | "
        f"{stats['output_tokens']} tokens | "
        f"{stats['tokens_per_sec']} tok/s"
    )