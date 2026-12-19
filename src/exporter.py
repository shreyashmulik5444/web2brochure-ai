"""Web2Brochure exporter - Step 5: convert brochure Markdown to styled HTML and PDF."""
import asyncio
import html
import json
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import markdown
from playwright.async_api import async_playwright

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import (
    BROCHURE_HTML_PATH,
    BROCHURE_MD_PATH,
    BROCHURE_PDF_PATH,
    ENRICHED_DATA_PATH,
    ensure_directories,
)

# Strip potentially unsafe raw HTML blocks before rendering HTML previews
_UNSAFE_BLOCK_RE = re.compile(
    r"<\s*(script|style|iframe|object|embed|form)\b[^>]*>.*?<\s*/\s*\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_UNSAFE_VOID_RE = re.compile(
    r"<\s*(script|iframe|object|embed|meta|link|base)\b[^>]*>",
    re.IGNORECASE,
)

BROCHURE_CSS = """
:root {
  --brand-dark: #0f172a;
  --brand-primary: #1d4ed8;
  --brand-accent: #0ea5e9;
  --text-main: #1e293b;
  --text-muted: #475569;
  --surface: #ffffff;
  --surface-alt: #f8fafc;
  --border: #e2e8f0;
}

* {
  box-sizing: border-box;
}

body {
  margin: 0;
  padding: 32px 16px;
  background: #f1f5f9;
  color: var(--text-main);
  font-family: "Segoe UI", system-ui, -apple-system, BlinkMacSystemFont, Roboto, Arial, sans-serif;
  line-height: 1.6;
  font-size: 14.5px;
  -webkit-font-smoothing: antialiased;
}

.brochure {
  max-width: 820px;
  margin: 0 auto;
  background: var(--surface);
  border-radius: 14px;
  overflow: hidden;
  box-shadow: 0 18px 45px rgba(15, 23, 42, 0.08);
  border: 1px solid var(--border);
}

.hero {
  background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 60%, #0369a1 100%);
  color: #f8fafc;
  padding: 40px 44px 36px;
}

.hero-eyebrow {
  display: inline-block;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: #bae6fd;
  background: rgba(255, 255, 255, 0.1);
  border: 1px solid rgba(186, 230, 253, 0.25);
  padding: 4px 10px;
  border-radius: 999px;
  margin-bottom: 14px;
}

.hero h1 {
  margin: 0 0 10px;
  font-size: 36px;
  font-weight: 800;
  letter-spacing: -0.02em;
  line-height: 1.15;
  color: #ffffff;
}

.hero-tagline {
  margin: 0;
  max-width: 620px;
  font-size: 16.5px;
  font-weight: 400;
  line-height: 1.5;
  color: #e0f2fe;
}

.hero-source {
  display: inline-block;
  margin-top: 16px;
  font-size: 12.5px;
  color: #e0f2fe;
  text-decoration: none;
  border-bottom: 1px solid rgba(224, 242, 254, 0.4);
}

.hero-source:hover {
  color: #ffffff;
  border-bottom-color: #ffffff;
}

.content {
  padding: 34px 44px 28px;
}

.content h2 {
  margin: 28px 0 12px;
  padding-bottom: 7px;
  font-size: 19px;
  font-weight: 700;
  color: var(--brand-dark);
  border-bottom: 2px solid var(--border);
  position: relative;
  break-after: avoid;
}

.content h2::after {
  content: "";
  position: absolute;
  left: 0;
  bottom: -2px;
  width: 56px;
  height: 2px;
  background: linear-gradient(90deg, var(--brand-primary), var(--brand-accent));
}

.content > h2:first-child {
  margin-top: 0;
}

.content h3 {
  margin: 18px 0 6px;
  font-size: 15px;
  font-weight: 700;
  color: var(--brand-primary);
  break-after: avoid;
}

.content p {
  margin: 0 0 12px;
  color: var(--text-main);
}

/* Bold-only lines such as "**Productivity & Office**" act as sub-group labels */
.content p:has(> strong:only-child) {
  margin: 18px 0 6px;
  font-size: 14px;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--brand-primary);
  break-after: avoid;
}

.content ul,
.content ol {
  margin: 6px 0 14px;
  padding-left: 20px;
}

.content li {
  margin-bottom: 7px;
  padding-left: 2px;
  break-inside: avoid;
}

.content li::marker {
  color: var(--brand-primary);
}

.content strong {
  color: var(--brand-dark);
}

.content blockquote {
  margin: 14px 0;
  padding: 12px 16px;
  background: var(--surface-alt);
  border-left: 4px solid var(--brand-primary);
  border-radius: 0 8px 8px 0;
  color: var(--text-muted);
  break-inside: avoid;
}

.content a {
  color: var(--brand-primary);
  text-decoration: none;
  font-weight: 500;
}

.content a:hover {
  text-decoration: underline;
}

.content ul.explore-grid {
  list-style: none;
  padding-left: 0;
  margin-top: 12px;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.content ul.explore-grid li {
  margin: 0;
  padding: 10px 14px;
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 8px;
  font-size: 13.5px;
}

.content ul.explore-grid li a::after {
  content: " \\2192";
  font-size: 12px;
}

.brochure-footer {
  padding: 14px 44px;
  background: var(--surface-alt);
  border-top: 1px solid var(--border);
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  color: var(--text-muted);
}

@media (max-width: 640px) {
  body {
    padding: 12px 8px;
  }
  .hero,
  .content,
  .brochure-footer {
    padding-left: 22px;
    padding-right: 22px;
  }
  .content ul.explore-grid {
    grid-template-columns: 1fr;
  }
}

@media print {
  body {
    padding: 0;
    background: #ffffff;
    font-size: 12.8px;
    line-height: 1.5;
  }
  .brochure {
    max-width: none;
    margin: 0;
    border: none;
    border-radius: 0;
    box-shadow: none;
  }
  .hero {
    padding: 28px 30px 24px;
  }
  .hero h1 {
    font-size: 30px;
  }
  .hero-tagline {
    font-size: 14.5px;
  }
  .content {
    padding: 22px 30px 12px;
  }
  .content h2 {
    margin-top: 20px;
    font-size: 16.5px;
  }
  .brochure-footer {
    display: none;
  }
}
"""


def _load_metadata() -> dict:
    """Read optional source metadata from data/company_enriched.json."""
    if not ENRICHED_DATA_PATH.exists():
        return {}
    try:
        with open(ENRICHED_DATA_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _split_hero(md_text: str, fallback_name: str) -> tuple[str, str | None, str]:
    """Pull the leading '# Title' and optional '> Tagline' into the brochure hero."""
    lines = md_text.lstrip().splitlines()
    title = fallback_name
    tagline = None
    idx = 0

    if lines and lines[0].startswith("# "):
        title = lines[0][2:].strip() or fallback_name
        idx = 1
        while idx < len(lines) and not lines[idx].strip():
            idx += 1

    quote_lines: list[str] = []
    while idx < len(lines) and lines[idx].lstrip().startswith(">"):
        quote_lines.append(lines[idx].lstrip()[1:].strip())
        idx += 1
    if quote_lines:
        tagline = " ".join(q for q in quote_lines if q)

    remaining = "\n".join(lines[idx:]).lstrip()
    return title, tagline, remaining


def _normalize_markdown_lists(md_text: str) -> str:
    """Ensure blank lines precede list blocks so Python-Markdown parses them cleanly."""
    list_item_re = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")
    result: list[str] = []
    for line in md_text.splitlines():
        if (
            list_item_re.match(line)
            and result
            and result[-1].strip() != ""
            and not list_item_re.match(result[-1])
        ):
            result.append("")
        result.append(line)
    return "\n".join(result)


def _strip_unsafe_html(raw_html: str) -> str:
    """Remove raw script/embed/style blocks that could slip through Markdown."""
    cleaned = _UNSAFE_BLOCK_RE.sub("", raw_html)
    return _UNSAFE_VOID_RE.sub("", cleaned)


def _enhance_explore_section(html_body: str) -> str:
    """Render the Explore More link list as a clean two-column card grid."""
    return re.sub(
        r"(<h2>\s*Explore More\s*</h2>\s*)<ul>",
        r'\1<ul class="explore-grid">',
        html_body,
        flags=re.IGNORECASE,
    )


def _decorate_external_links(html_body: str) -> str:
    """Open http(s) links in a new tab in HTML previews."""
    return re.sub(
        r'<a\s+href="(https?://[^"]+)"',
        r'<a href="\1" target="_blank" rel="noopener noreferrer"',
        html_body,
    )


def build_html_document(
    md_text: str,
    company_name: str | None = None,
    source_url: str | None = None,
) -> tuple[str, str]:
    """Convert brochure Markdown into a self-contained styled HTML document."""
    fallback_name = (company_name or "Company Brochure").strip()
    title, tagline, body_md = _split_hero(md_text, fallback_name)
    body_md = _normalize_markdown_lists(body_md)

    body_html = markdown.markdown(
        body_md,
        extensions=["extra", "sane_lists"],
        output_format="html",
    )
    body_html = _strip_unsafe_html(body_html)
    body_html = _enhance_explore_section(body_html)
    body_html = _decorate_external_links(body_html)

    safe_title = html.escape(title)
    tagline_html = (
        f'<p class="hero-tagline">{html.escape(tagline)}</p>' if tagline else ""
    )

    source_html = ""
    if source_url and urlsplit(source_url).scheme in ("http", "https"):
        parsed = urlsplit(source_url)
        display_host = (parsed.hostname or "").removeprefix("www.")
        display_path = parsed.path.rstrip("/")
        display_text = f"{display_host}{display_path}" or source_url
        safe_url = html.escape(source_url, quote=True)
        source_html = (
            f'<a class="hero-source" href="{safe_url}" '
            f'target="_blank" rel="noopener noreferrer">{html.escape(display_text)}</a>'
        )

    generated_date = date.today().strftime("%B %d, %Y")

    full_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{safe_title} — Company Brochure</title>
  <style>{BROCHURE_CSS}</style>
</head>
<body>
  <article class="brochure">
    <header class="hero">
      <span class="hero-eyebrow">Company Overview</span>
      <h1>{safe_title}</h1>
      {tagline_html}
      {source_html}
    </header>
    <main class="content">
      {body_html}
    </main>
    <footer class="brochure-footer">
      <span>Generated by Web2Brochure AI</span>
      <span>{html.escape(generated_date)}</span>
    </footer>
  </article>
</body>
</html>
"""
    return title, full_html


async def render_pdf_async(html_doc: str, pdf_path: Path, title: str) -> None:
    """Render styled HTML directly to an A4 PDF using headless Chromium."""
    safe_footer_title = html.escape(title)
    footer_template = (
        '<div style="width:100%;font-size:8px;color:#64748b;'
        "padding:0 12mm;display:flex;justify-content:space-between;"
        'font-family:Segoe UI,Arial,sans-serif;">'
        f"<span>{safe_footer_title} — Company Brochure</span>"
        '<span>Page <span class="pageNumber"></span> of '
        '<span class="totalPages"></span></span>'
        "</div>"
    )

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            context = await browser.new_context(java_script_enabled=False)
            page = await context.new_page()
            await page.set_content(html_doc, wait_until="load")
            await page.pdf(
                path=str(pdf_path),
                format="A4",
                print_background=True,
                margin={
                    "top": "10mm",
                    "right": "10mm",
                    "bottom": "14mm",
                    "left": "10mm",
                },
                display_header_footer=True,
                header_template="<div></div>",
                footer_template=footer_template,
            )
            await context.close()
        finally:
            await browser.close()


def export_brochure(
    md_text: str,
    company_name: str | None = None,
    source_url: str | None = None,
    create_pdf: bool = True,
) -> dict:
    """Save HTML (and optionally PDF) brochures from Markdown text."""
    ensure_directories()
    title, html_doc = build_html_document(
        md_text, company_name=company_name, source_url=source_url
    )

    with open(BROCHURE_HTML_PATH, "w", encoding="utf-8") as f:
        f.write(html_doc)

    pdf_path_str = None
    if create_pdf:
        asyncio.run(render_pdf_async(html_doc, BROCHURE_PDF_PATH, title))
        pdf_path_str = str(BROCHURE_PDF_PATH)

    return {
        "company_name": title,
        "html_path": str(BROCHURE_HTML_PATH),
        "pdf_path": pdf_path_str,
        "html": html_doc,
    }


def run(create_pdf: bool = True) -> dict:
    """Load outputs/brochure.md and export styled HTML and PDF files."""
    if not BROCHURE_MD_PATH.exists():
        raise FileNotFoundError(
            f"{BROCHURE_MD_PATH} not found. Run `python src/brochure_generator.py` first."
        )

    md_text = BROCHURE_MD_PATH.read_text(encoding="utf-8")
    meta = _load_metadata()
    return export_brochure(
        md_text,
        company_name=meta.get("company_name"),
        source_url=meta.get("url"),
        create_pdf=create_pdf,
    )


if __name__ == "__main__":
    output = run(create_pdf=True)
    print(f"Saved HTML -> {output['html_path']}")
    if output["pdf_path"]:
        print(f"Saved PDF  -> {output['pdf_path']}")