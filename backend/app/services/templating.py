"""Email rendering: {{variables}}, {spin|tax}, link tracking, compliant footer, spam-word check."""
import hashlib
import random
import re

from ..config import get_settings
from ..models import Campaign, Lead, Workspace
from ..security import sign_token
from .signals import top_signal_line

VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*(?:\|\s*([^}]*))?\}\}")
SPIN_RE = re.compile(r"\{([^{}]*\|[^{}]*)\}")
URL_RE = re.compile(r"https?://[^\s<>\")]+")

SPAM_WORDS = [
    "free", "guarantee", "guaranteed", "risk-free", "no obligation", "act now", "limited time",
    "urgent", "winner", "cash", "$$$", "100%", "click here", "buy now", "order now", "cheap",
    "earn money", "double your", "increase sales", "best price", "special promotion", "no cost",
    "credit card", "congratulations", "amazing offer", "once in a lifetime",
]

DEFAULT_SEQUENCE = [
    {
        "step_number": 1, "day_offset": 0, "step_type": "email",
        "subject_a": "{{company}} + {{sender_company}}",
        "subject_b": "question about {{company}}",
        "body": "Hi {{first_name}},\n\n{{personal_line}}\n\n"
                "Teams like yours often run into this: {{pain_point}} We help with exactly that - {{offer}}\n\n"
                "Worth a 15-minute chat to see if it fits? {{booking_link}}\n\n{{signature}}",
    },
    {
        "step_number": 2, "day_offset": 3, "step_type": "email", "subject_a": "", "subject_b": "",
        "body": "Hi {{first_name}},\n\n{Following up on|Bumping} my note below - would it be useful if I sent "
                "a short example of how this would work for {{company}}?\n\n{{signature}}",
    },
    {
        "step_number": 3, "day_offset": 7, "step_type": "email", "subject_a": "", "subject_b": "",
        "body": "Hi {{first_name}},\n\nI'll close the loop here. If {{pain_point_short}} becomes a priority later, "
                "just reply and I'll pick it up.\n\n{{signature}}",
    },
]


def lead_variables(lead: Lead, ws: Workspace, campaign: Campaign | None = None) -> dict[str, str]:
    pain = (lead.pain_point or "").rstrip(".")
    values = {
        "first_name": lead.first_name or "there",
        "last_name": lead.last_name,
        "full_name": f"{lead.first_name} {lead.last_name}".strip(),
        "title": lead.title,
        "company": lead.company or "your team",
        "website": lead.website,
        "domain": lead.domain,
        "personal_line": lead.personal_line,
        "pain_point": lead.pain_point,
        "pain_point_short": pain[:1].lower() + pain[1:] if pain else "this",
        "sender_name": ws.sender_name,
        "sender_company": ws.company_name,
        "offer": ws.offer,
        "signature": ws.signature or f"{ws.sender_name}\n{ws.company_name}",
        "booking_link": ws.booking_url,
        "signal": top_signal_line(lead.signals or []),
        "tech_stack": ", ".join((lead.tech_stack or [])[:3]),
    }
    for k, v in (lead.custom_fields or {}).items():
        values.setdefault(str(k), str(v))
    return values


def render_variables(text: str, values: dict[str, str]) -> str:
    def repl(m: re.Match) -> str:
        val = values.get(m.group(1), "")
        return val if val else (m.group(2) or "").strip()

    return VAR_RE.sub(repl, text or "")


def render_spintax(text: str, seed: str) -> str:
    rnd = random.Random(seed)
    while True:
        new = SPIN_RE.sub(lambda m: rnd.choice(m.group(1).split("|")), text)
        if new == text:
            return new
        text = new


def missing_variables(text: str, values: dict[str, str]) -> list[str]:
    return sorted({m.group(1) for m in VAR_RE.finditer(text or "") if not values.get(m.group(1)) and not m.group(2)})


def tracking_token(message_seed: str) -> str:
    return hashlib.sha256(message_seed.encode()).hexdigest()[:20]


def wrap_links(body: str, token: str, booking_url: str) -> str:
    base = get_settings().public_base_url.rstrip("/")

    def repl(m: re.Match) -> str:
        url = m.group(0)
        kind = "b" if booking_url and url.startswith(booking_url) else "c"
        from urllib.parse import quote

        return f"{base}/t/{kind}/{token}?u={quote(url, safe='')}"

    return URL_RE.sub(repl, body)


def unsubscribe_url(ws_id: int, lead_id: int) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/u/{sign_token('u', ws_id, lead_id)}"


def footer(ws: Workspace, lead: Lead) -> str:
    return (
        f"\n\n--\n{ws.company_name} | {ws.physical_address}\n"
        f"Not relevant? Reply \"unsubscribe\" or use this link and you won't hear from me again: "
        f"{unsubscribe_url(ws.id, lead.id)}"
    )


def render_email(
    subject_tpl: str,
    body_tpl: str,
    lead: Lead,
    ws: Workspace,
    campaign: Campaign | None = None,
    seed: str = "",
    track_clicks: bool = False,
    token: str = "",
) -> tuple[str, str]:
    values = lead_variables(lead, ws, campaign)
    seed = seed or f"{lead.id}"
    subject = render_spintax(render_variables(subject_tpl, values), seed).strip()
    body = render_spintax(render_variables(body_tpl, values), seed).strip()
    body = re.sub(r"\n{3,}", "\n\n", body)
    if track_clicks and token:
        body = wrap_links(body, token, ws.booking_url)
    return subject, body + footer(ws, lead)


def spam_check(text: str) -> dict:
    low = (text or "").lower()
    hits = [w for w in SPAM_WORDS if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low)]
    links = len(URL_RE.findall(text or ""))
    caps = len(re.findall(r"\b[A-Z]{4,}\b", text or ""))
    warnings = []
    if hits:
        warnings.append(f"spam trigger words: {', '.join(hits)}")
    if links > 2:
        warnings.append(f"{links} links - keep cold emails to 1 link or less")
    if caps:
        warnings.append("ALL CAPS words")
    if "!" in (text or "") and (text or "").count("!") > 1:
        warnings.append("multiple exclamation marks")
    words = len((text or "").split())
    if words > 150:
        warnings.append(f"{words} words - cold emails perform best under 120 words")
    score = max(0, 100 - 15 * len(warnings) - 5 * max(0, len(hits) - 1))
    return {"score": score, "warnings": warnings, "spam_words": hits, "word_count": words}
