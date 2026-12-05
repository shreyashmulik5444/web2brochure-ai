"""Web2Brochure scraper - Step 1: scrape the homepage."""
import asyncio
import json
import re
import sys
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright, Error as PWError


async def load_page(url):
    """Open the page in a browser and return (final_url, html)."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            response = await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            if response and response.status >= 400:
                raise RuntimeError(f"Website returned HTTP {response.status}")
            try:
                await page.wait_for_load_state("networkidle", timeout=8000)
            except PWError:
                pass  # some websites never become idle
            return page.url, await page.content()
        finally:
            await browser.close()


def get_meta(soup, key):
    """Read a meta tag by its name or property."""
    for attr in ("name", "property"):
        tag = soup.find("meta", attrs={attr: key})
        if tag and tag.get("content", "").strip():
            return tag["content"].strip()
    return None


def get_schema_name(soup):
    """Find the organization name in Schema.org JSON-LD."""
    types = {"Organization", "Corporation", "LocalBusiness"}
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            items = [json.loads(script.string or "")]
        except json.JSONDecodeError:
            continue
        while items:
            item = items.pop(0)
            if isinstance(item, list):
                items.extend(item)
            elif isinstance(item, dict):
                kind = item.get("@type")
                kinds = kind if isinstance(kind, list) else [kind]
                name = item.get("name")
                if any(k in types for k in kinds if isinstance(k, str)) and isinstance(name, str):
                    return name.strip()
                items.extend(item.values())
    return None


def name_from_title(title, url):
    """Use the title part that matches the domain, e.g. 'Home | Acme' -> 'Acme'."""
    if not title:
        return None
    domain = urlsplit(url).hostname.removeprefix("www.").split(".")[0].lower()
    for part in re.split(r"\s*[|\u2013\u2014\u00b7:]\s*|\s+-\s+", title):
        if part.replace(" ", "").replace("-", "").lower() == domain.replace("-", ""):
            return part.strip()
    return None  # unsure, so do not guess


def extract_basic_info(html, url):
    """Get the company name, description and visible text."""
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else None

    company_name = (get_meta(soup, "og:site_name")
                    or get_schema_name(soup)
                    or name_from_title(title, url))
    description = get_meta(soup, "description") or get_meta(soup, "og:description")

    # Remove code that is not readable text
    for tag in soup(["script", "style", "noscript", "svg", "iframe"]):
        tag.decompose()

    # Save the footer first, because footers often contain <nav> blocks
    footers = soup.find_all("footer")
    footer_text = "\n".join(f.get_text("\n", strip=True) for f in footers)
    footer_links = list(dict.fromkeys(
        urljoin(url, a["href"]) for f in footers for a in f.find_all("a", href=True)))
    for footer in footers:
        footer.extract()

    # Now remove the menus from the rest of the page
    for tag in soup("nav"):
        tag.extract()

    body = soup.body or soup
    return {
        "url": url,
        "company_name": company_name,
        "title": title,
        "description": description,
        "text": body.get_text("\n", strip=True),
        "footer_text": footer_text,
        "footer_links": footer_links,
    }


def validate_url(url):
    """Add https:// if missing and check the scheme and hostname."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    host = parts.hostname
    if parts.scheme not in ("http", "https") or not host or " " in url:
        raise ValueError("Please enter a valid website URL")
    if "." not in host and host != "localhost":
        raise ValueError("Please enter a valid website URL")
    return url


async def scrape_website(url):
    """Main function: URL in, structured data out."""
    url = validate_url(url)
    final_url, html = await load_page(url)
    return extract_basic_info(html, final_url)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python scraper.py <website-url>")
    result = asyncio.run(scrape_website(sys.argv[1]))
    with open("company.json", "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    print("Saved to company.json")
