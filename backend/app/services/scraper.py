"""Company website research: homepage (+ about page) -> clean text, max ~2,000 chars."""
import ipaddress
import logging
import re
import socket
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from .compliance import normalize_website

log = logging.getLogger(__name__)

MAX_CHARS = 2000
USER_AGENT = "Mozilla/5.0 (compatible; OutreachResearchBot/1.0; +company research)"
ABOUT_HINTS = ("about", "company", "who-we-are", "our-story", "team")


class ScrapeError(RuntimeError):
    pass


def _is_public_host(url: str) -> bool:
    """SSRF guard: never fetch internal/private addresses from user-supplied URLs."""
    host = urlparse(url).hostname
    if not host:
        return False
    try:
        for info in socket.getaddrinfo(host, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
    except (socket.gaierror, ValueError):
        return False
    return True


def fetch_html(url: str, client: httpx.Client) -> str:
    if not _is_public_host(url):
        raise ScrapeError(f"refusing to fetch non-public host: {url}")
    r = client.get(url)
    r.raise_for_status()
    if "html" not in r.headers.get("content-type", "html"):
        raise ScrapeError("not an HTML page")
    return r.text[:500_000]


def extract_text(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "iframe", "form", "nav", "footer", "header"]):
        tag.decompose()
    title = (soup.title.string or "").strip() if soup.title else ""
    meta = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "og:description"})
    description = (meta.get("content") or "").strip() if meta else ""
    headings = [h.get_text(" ", strip=True) for h in soup.find_all(["h1", "h2", "h3"])][:12]
    paragraphs = [p.get_text(" ", strip=True) for p in soup.find_all(["p", "li"])]
    paragraphs = [p for p in paragraphs if 40 <= len(p) <= 600][:30]
    return {"title": title, "description": description, "headings": headings, "paragraphs": paragraphs}


def find_about_link(html: str, base_url: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    base_host = urlparse(base_url).netloc
    for a in soup.find_all("a", href=True):
        href = a["href"].lower()
        if any(h in href for h in ABOUT_HINTS):
            full = urljoin(base_url, a["href"])
            if urlparse(full).netloc == base_host:
                return full
    return None


def compose(parts: list[dict], max_chars: int = MAX_CHARS) -> str:
    lines: list[str] = []
    seen: set[str] = set()
    for p in parts:
        for line in [p["title"], p["description"], *p["headings"], *p["paragraphs"]]:
            line = re.sub(r"\s+", " ", line or "").strip()
            if line and line.lower() not in seen:
                seen.add(line.lower())
                lines.append(line)
    return "\n".join(lines)[:max_chars]


def research_website(website: str) -> str:
    url = normalize_website(website)
    if not url:
        raise ScrapeError("lead has no website")
    with httpx.Client(timeout=15, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        try:
            html = fetch_html(url, client)
        except httpx.HTTPError as e:
            raise ScrapeError(f"could not fetch {url}: {e.__class__.__name__}") from e
        parts = [extract_text(html)]
        about = find_about_link(html, url)
        if about:
            try:
                parts.append(extract_text(fetch_html(about, client)))
            except (httpx.HTTPError, ScrapeError) as e:
                log.info("about page skipped for %s: %s", url, e)
    text = compose(parts)
    if len(text) < 80:
        raise ScrapeError("site has too little readable text (JS-only site?)")
    return text
