"""AI personalisation: website text -> personal opener, pain point, ICP fit score.

Includes an automatic quality gate so cliché or generic lines are flagged before a human sees them.
"""
import re

from ..models import Lead, Workspace
from .llm import complete_json

# Statuses research/personalisation may advance. Anything later (in_campaign, replied, interested,
# bounced, unsubscribed, invalid) must keep its status when a lead is re-researched.
EARLY_STATUSES = ("new", "verified", "risky", "researched", "personalized")

DEFAULT_INSTRUCTIONS = (
    "Write like a peer, not a salesperson. Plain words, no exclamation marks, no emojis."
)

BANNED_PHRASES = [
    "i hope this email finds you well", "hope you're doing well", "i came across", "i stumbled upon",
    "impressive", "amazing", "incredible", "love what you", "big fan", "huge fan", "kudos",
    "i was blown away", "game-changer", "game changer", "synergy", "revolutionary", "cutting-edge",
    "world-class", "innovative company", "your impressive", "i noticed your website",
    "quick question", "touch base", "circle back", "leverage", "i'm reaching out",
]

SYSTEM = """You research B2B companies and write the first line of a cold email.

Rules for personal_line:
- 1-2 sentences, under 40 words, addressed to the person (use "you"/"your team").
- Must reference one SPECIFIC, verifiable detail from the website text: a product name, a customer
  segment, a number, a recent launch, a market, a specific claim. Never generic.
- No flattery or cliches (no "impressive", "love what you do", "I came across", "hope you're well").
- Do not pitch anything in this line. Do not invent facts that are not in the website text.
- If buying signals are listed (hiring, funding, a launch, expansion), prefer opening on the strongest
  one - it explains "why now". Still cite its exact wording from the website.
- If a reply language is given, write personal_line and pain_point in that language.

Also return:
- evidence: the exact short phrase from the website text your line is based on (copy it verbatim).
- pain_point: one likely business problem this company has that the sender's offer could solve, 1 sentence.
- icp_score: 0-100 how well this company fits the sender's ideal customer profile.
- icp_reason: 1 short sentence.

JSON keys: personal_line, evidence, pain_point, icp_score, icp_reason"""


LANGUAGES = {"de": "German", "fr": "French", "es": "Spanish", "it": "Italian", "nl": "Dutch", "pt": "Portuguese",
             "sv": "Swedish", "da": "Danish", "no": "Norwegian", "fi": "Finnish", "pl": "Polish", "ar": "Arabic",
             "tr": "Turkish", "ja": "Japanese", "ko": "Korean", "zh": "Chinese", "hi": "Hindi", "ur": "Urdu"}


def reply_language(lead: Lead, ws: Workspace) -> str:
    """Write in the site's language unless the workspace turned that off (options.match_site_language)."""
    if (ws.options or {}).get("match_site_language", True) is False:
        return ""
    return LANGUAGES.get((lead.site_language or "").lower(), "")


def _signals_block(lead: Lead) -> str:
    lines = [f"- {s.get('label')}: \"{s.get('evidence')}\"" for s in (lead.signals or [])]
    if lead.tech_stack:
        lines.append(f"- Uses: {', '.join(lead.tech_stack[:8])}")
    return "\n".join(lines) or "(none found)"


def build_user_prompt(lead: Lead, ws: Workspace, instructions: str) -> str:
    lang = reply_language(lead, ws)
    return f"""Sender offer: {ws.offer or "(not set)"}
Ideal customer profile: {ws.icp_description or "(not set)"}
Extra style instructions: {instructions or DEFAULT_INSTRUCTIONS}

Prospect: {lead.first_name} {lead.last_name}, {lead.title or "unknown title"} at {lead.company}
Website: {lead.website}
{f"Reply language: {lang}" if lang else ""}

Buying signals found on the site:
{_signals_block(lead)}

<website_text>
{lead.research_text}
</website_text>"""


def _mock(lead: Lead) -> dict:
    """Deterministic offline stand-in: builds a line from a real sentence on the site."""
    sentences = [s.strip() for s in re.split(r"[\n.]", lead.research_text or "") if 25 <= len(s.strip()) <= 140]
    evidence = sentences[1] if len(sentences) > 1 else (sentences[0] if sentences else lead.company)
    sig = next((s for s in (lead.signals or []) if s.get("type") in ("funding", "hiring_sales", "launch", "expansion")), None)
    if sig and sig.get("evidence", "").lower() in (lead.research_text or "").lower():
        return {
            "personal_line": f"Noticed {lead.company or 'your team'} mentions \"{sig['evidence'][:90]}\" - "
                             f"guessing that puts pressure on pipeline right now.",
            "evidence": sig["evidence"][:90],
            "pain_point": f"Filling the pipeline fast enough to keep up with {sig['label'].lower()}.",
            "icp_score": min(100, 70 + (lead.signal_score or 0) // 4),
            "icp_reason": f"dry-run estimate; signal: {sig['label'].lower()}",
        }
    return {
        "personal_line": f"Saw that {lead.company or 'your team'} is focused on \"{evidence[:90]}\" - "
                         f"curious how that is landing with new customers.",
        "evidence": evidence[:90],
        "pain_point": f"Turning {lead.company or 'their'} website traffic into a predictable flow of qualified meetings.",
        "icp_score": 70,
        "icp_reason": "dry-run estimate",
    }


def quality_check(line: str, evidence: str, research_text: str) -> tuple[int, list[str]]:
    """Score 0-100 and list of problems. Used to flag lines for human review."""
    flags: list[str] = []
    low = (line or "").lower()
    if not line.strip():
        return 0, ["empty"]
    for phrase in BANNED_PHRASES:
        if phrase in low:
            flags.append(f"cliche: '{phrase}'")
    words = len(line.split())
    if words > 45:
        flags.append("too long")
    if words < 6:
        flags.append("too short")
    if "!" in line:
        flags.append("exclamation mark")
    ev = (evidence or "").strip().lower()
    research = (research_text or "").lower()
    if not ev or ev not in research:
        # fall back to token overlap: at least 2 distinctive words from the site must appear
        site_words = set(re.findall(r"[a-z]{6,}", research))
        overlap = set(re.findall(r"[a-z]{6,}", low)) & site_words
        if len(overlap) < 2:
            flags.append("no specific detail from the website")
    score = max(0, 100 - 25 * len(flags))
    return score, flags


def personalize_lead(lead: Lead, ws: Workspace, instructions: str = "") -> Lead:
    if not lead.research_text:
        raise ValueError("lead has no research text - run research first")
    data = complete_json(SYSTEM, build_user_prompt(lead, ws, instructions), mock=lambda: _mock(lead), ws=ws)
    lead.personal_line = str(data.get("personal_line", "")).strip()
    lead.pain_point = str(data.get("pain_point", "")).strip()
    try:
        lead.icp_score = max(0, min(100, int(data.get("icp_score", 0))))
    except (TypeError, ValueError):
        lead.icp_score = None
    lead.icp_reason = str(data.get("icp_reason", "")).strip()
    lead.quality_score, lead.quality_flags = quality_check(
        lead.personal_line, str(data.get("evidence", "")), lead.research_text
    )
    if lead.status in EARLY_STATUSES:  # never move a contacted/unsubscribed lead back into the pipeline
        lead.status = "personalized"
    return lead
