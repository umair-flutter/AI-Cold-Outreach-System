"""Buying signals from a company's own website - free, no data credits.

Sending tools (Instantly, Smartlead) have no signal layer, and signal tools (Clay and similar) charge
per lookup. We already fetch the homepage and About page, so we read them for timing signals too:
hiring (especially sales/marketing roles), funding, launches, expansion and traction claims, plus the
tech stack from script fingerprints and the site language. Each signal keeps the exact phrase it came
from, so the AI opener can cite it and a human can check it.
"""
import re

from bs4 import BeautifulSoup

CAREERS_HINTS = ("careers", "jobs", "join-us", "join-our-team", "work-with-us", "hiring", "open-positions")

# (type, label, weight, regex). Order matters only for display.
PATTERNS: list[tuple[str, str, int, re.Pattern]] = [
    ("funding", "Recently raised funding", 35, re.compile(
        r"\b(raised|raises|closes?|secured|announc\w+)\b[^.\n]{0,60}\b(series [a-e]|seed|pre-seed|funding|round)\b"
        r"|\$\s?\d+(\.\d+)?\s?(m|mm|million|b|billion)\b[^.\n]{0,40}\b(series [a-e]|seed|funding|round)\b"
        r"|\b(series [a-e]|seed round)\b[^.\n]{0,40}\b(led by|from|funding)\b", re.I)),
    ("hiring_sales", "Hiring for sales / growth roles", 30, re.compile(
        r"\b(sdr|bdr|sales development|account executive|head of sales|vp of sales|sales manager|"
        r"growth marketer|head of growth|demand gen\w*|marketing manager|business development)\b", re.I)),
    ("hiring", "Actively hiring", 15, re.compile(
        r"\b(we'?re hiring|we are hiring|join our team|open (positions|roles)|now hiring|career opportunities|"
        r"see open roles|view (all )?jobs)\b", re.I)),
    ("launch", "New product or feature launch", 20, re.compile(
        r"\b(introducing|now available|just launched|we launched|announcing|new:|launching|meet the new|"
        r"is here|out now|now in beta|public beta)\b", re.I)),
    ("expansion", "Expanding to new markets or offices", 20, re.compile(
        r"\b(new office|opened (an|our) office|expanding (to|into)|now (available|live|operating) in|"
        r"launch(ed|ing)? in (the )?(uk|us|usa|europe|emea|apac|asia|canada|australia|germany|france|india))\b", re.I)),
    ("traction", "Shares customer / growth numbers", 10, re.compile(
        r"\b\d[\d,.]*\s?(k|m|\+)?\+?\s?(customers|clients|users|companies|teams|businesses|brands)\b"
        r"|\btrusted by\b[^.\n]{0,40}\d", re.I)),
    ("award", "Recent award or recognition", 10, re.compile(
        r"\b(award[- ]winning|named (a|the) (leader|top)|winner of|recognized (as|by)|inc\.? 5000|"
        r"g2 (leader|high performer)|forbes|gartner)\b", re.I)),
]

# Script/markup fingerprints -> tool name. Lowercase substrings matched against raw HTML.
TECH_FINGERPRINTS: dict[str, tuple[str, ...]] = {
    "HubSpot": ("js.hs-scripts.com", "hs-analytics", "js.hsforms.net", "hubspot"),
    "Salesforce": ("pardot", "salesforce.com", "force.com"),
    "Marketo": ("munchkin", "marketo"),
    "Intercom": ("widget.intercom.io", "intercomsettings"),
    "Drift": ("js.driftt.com", "drift.com"),
    "Zendesk": ("zdassets.com", "zendesk"),
    "Segment": ("cdn.segment.com",),
    "Google Analytics": ("googletagmanager.com", "google-analytics.com"),
    "Hotjar": ("static.hotjar.com",),
    "Stripe": ("js.stripe.com",),
    "Shopify": ("cdn.shopify.com", "myshopify.com"),
    "WordPress": ("wp-content", "wp-includes"),
    "Webflow": ("webflow.js", "assets.website-files.com", "webflow.com"),
    "Wix": ("wixstatic.com", "wix.com"),
    "Squarespace": ("squarespace.com", "static1.squarespace"),
    "Next.js": ("/_next/static",),
    "Calendly": ("assets.calendly.com", "calendly.com/"),
    "Typeform": ("embed.typeform.com",),
    "Klaviyo": ("klaviyo",),
    "Mailchimp": ("chimpstatic.com", "list-manage.com"),
    "LinkedIn Insight": ("snap.licdn.com",),
    "Meta Pixel": ("connect.facebook.net",),
}

# Tools that are themselves a buying signal for an outbound / pipeline offer.
SALES_TOOLS = {"HubSpot", "Salesforce", "Marketo", "Intercom", "Drift"}


def find_careers_link(html: str, base_url: str) -> str | None:
    from urllib.parse import urljoin, urlparse

    soup = BeautifulSoup(html, "html.parser")
    base_host = urlparse(base_url).netloc
    for a in soup.find_all("a", href=True):
        href = a["href"].lower()
        text = a.get_text(" ", strip=True).lower()
        if any(h in href for h in CAREERS_HINTS) or text in ("careers", "jobs", "we're hiring", "join us"):
            full = urljoin(base_url, a["href"])
            if urlparse(full).netloc == base_host:
                return full
    return None


def detect_language(html: str) -> str:
    m = re.search(r"<html[^>]*\blang=[\"']?([a-zA-Z]{2})", html[:5000])
    return m.group(1).lower() if m else ""


def detect_tech(html: str) -> list[str]:
    low = html.lower()
    return [name for name, marks in TECH_FINGERPRINTS.items() if any(m in low for m in marks)]


def _visible_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    return re.sub(r"[ \t]+", " ", soup.get_text("\n", strip=True))


def _evidence(text: str, match: re.Match) -> str:
    start = max(0, text.rfind("\n", 0, match.start()) + 1, match.start() - 80)
    end = text.find("\n", match.end())
    end = min(end if end != -1 else len(text), match.end() + 80)
    return re.sub(r"\s+", " ", text[start:end]).strip()[:160]


def detect_signals(pages: list[tuple[str, str]], has_careers_page: bool = False) -> dict:
    """pages: [(kind, html)] where kind is home | about | careers.

    Returns {"signals": [{type, label, evidence, source}], "tech_stack": [...], "language": "en",
    "signal_score": 0-100}.
    """
    signals: list[dict] = []
    seen_types: set[str] = set()
    tech: list[str] = []
    language = ""
    for kind, html in pages:
        if not html:
            continue
        language = language or detect_language(html)
        for t in detect_tech(html):
            if t not in tech:
                tech.append(t)
        text = _visible_text(html)
        for typ, label, _w, pattern in PATTERNS:
            if typ in seen_types:
                continue
            # sales-role words on a marketing homepage are often the product pitch, not a job ad:
            # only trust them on the careers page.
            if typ == "hiring_sales" and kind != "careers":
                continue
            m = pattern.search(text)
            if m:
                seen_types.add(typ)
                signals.append({"type": typ, "label": label, "evidence": _evidence(text, m), "source": kind})
    if has_careers_page and "hiring" not in seen_types:
        signals.append({"type": "hiring", "label": "Has a careers page", "evidence": "careers page linked from site",
                        "source": "home"})
        seen_types.add("hiring")
    order = {typ: i for i, (typ, *_rest) in enumerate(PATTERNS)}
    signals.sort(key=lambda s: order.get(s["type"], 99))  # strongest first
    weights = {typ: w for typ, _l, w, _p in PATTERNS}
    score = sum(weights.get(s["type"], 10) for s in signals)
    if any(t in SALES_TOOLS for t in tech):
        score += 10
    return {"signals": signals, "tech_stack": tech, "language": language, "signal_score": min(100, score)}


def top_signal_line(signals: list[dict]) -> str:
    """Short human phrase for {{signal}} - strongest signal first."""
    order = {typ: i for i, (typ, *_rest) in enumerate(PATTERNS)}
    best = sorted(signals or [], key=lambda s: order.get(s.get("type"), 99))
    return best[0]["label"].lower() if best else ""
