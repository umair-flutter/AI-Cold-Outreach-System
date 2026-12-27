"""Reply classification with AI, plus a keyword fallback that also handles bounces cheaply."""
import re

from ..models import Workspace
from .llm import LLMError, complete_json

LABELS = ["interested", "not_now", "not_interested", "unsubscribe", "out_of_office", "wrong_person", "bounce", "other"]

SYSTEM = f"""You classify replies to B2B cold emails.

Labels:
- interested: wants to talk, asks for info/pricing/a call, says yes or "send more".
- not_now: some interest but bad timing ("next quarter", "reach out in 6 months").
- not_interested: polite or blunt no, without asking to be removed.
- unsubscribe: asks to stop, be removed, not be contacted, mentions GDPR/spam/legal. When in doubt between
  not_interested and unsubscribe, choose unsubscribe.
- out_of_office: automatic away/vacation/leave message.
- wrong_person: says they are not the right contact, left the company, or refers someone else.
- bounce: delivery failure / mailer-daemon.
- other: anything else.

Return JSON: label (one of {LABELS}), confidence (0-1), summary (1 sentence),
referral_email (email of a referred colleague or ""), return_date (for out_of_office, else ""),
suggested_response (a short, friendly reply the sender could send; "" for unsubscribe/bounce/out_of_office)."""

PATTERNS = [
    ("bounce", r"mailer-daemon|delivery status notification|undeliverable|address not found|"
               r"delivery has failed|mail delivery failed|recipient address rejected|does not exist"),
    ("out_of_office", r"out of (the )?office|on vacation|on holiday|on leave|annual leave|away from|"
                      r"limited access to email|automatic reply|auto-?reply|return on|back on"),
    ("unsubscribe", r"unsubscribe|remove me|take me off|stop (emailing|contacting)|do not (email|contact)|"
                    r"don'?t (email|contact)|opt.?out|gdpr|reported as spam|cease"),
    ("wrong_person", r"not the right (person|contact)|no longer (with|at|work)|left the company|"
                     r"wrong person|you should (talk|speak|reach)|better contact"),
    ("not_now", r"not (right )?now|next (quarter|year|month)|maybe later|in a few months|bad timing|"
                r"circle back|reach out (again )?in"),
    ("not_interested", r"not interested|no thanks|no thank you|we('re| are) (all )?set|not a fit|pass on this"),
    ("interested", r"interested|sounds good|let'?s (talk|chat|connect|set up)|send (me )?(more|info|details)|"
                   r"how much|pricing|book a (call|time)|happy to (chat|talk)|tell me more|calendar|"
                   r"what times?|available"),
]

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def keyword_classify(subject: str, body: str) -> dict:
    text = f"{subject}\n{body}".lower()
    # Only look at the new part of the reply, not the quoted original
    text = re.split(r"\n\s*(on .+wrote:|-----original message-----|from: )", text)[0]
    for label, pattern in PATTERNS:
        if re.search(pattern, text):
            referral = ""
            if label == "wrong_person":
                m = EMAIL_RE.search(text)
                referral = m.group(0) if m else ""
            return {"label": label, "confidence": 0.6, "summary": f"keyword match: {label}",
                    "referral_email": referral, "return_date": "", "suggested_response": ""}
    return {"label": "other", "confidence": 0.3, "summary": "no clear intent", "referral_email": "",
            "return_date": "", "suggested_response": ""}


def classify_reply(subject: str, body: str, ws: Workspace | None = None) -> dict:
    quick = keyword_classify(subject, body)
    if quick["label"] == "bounce":  # no need to spend tokens on bounces
        return quick
    user = f"Subject: {subject}\n\n<reply>\n{body[:4000]}\n</reply>"
    try:
        data = complete_json(SYSTEM, user, mock=lambda: quick, ws=ws, fast=True, max_tokens=800)
    except LLMError:
        return quick
    if data.get("label") not in LABELS:
        data["label"] = quick["label"]
    try:
        data["confidence"] = float(data.get("confidence", 0.5))
    except (TypeError, ValueError):
        data["confidence"] = 0.5
    for key in ("summary", "referral_email", "return_date", "suggested_response"):
        data[key] = str(data.get(key) or "")
    return data
