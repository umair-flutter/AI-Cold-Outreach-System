"""Compliance helpers: do-not-contact list, B2B-only rule, domain normalisation."""
import re
from urllib.parse import urlparse

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..models import DoNotContact, Workspace

FREE_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.uk", "hotmail.com", "outlook.com",
    "live.com", "msn.com", "aol.com", "icloud.com", "me.com", "mac.com", "proton.me",
    "protonmail.com", "gmx.com", "gmx.de", "web.de", "mail.com", "yandex.com", "yandex.ru",
    "zoho.com", "qq.com", "163.com", "hotmail.co.uk", "live.co.uk",
}
DISPOSABLE_DOMAINS = {
    "mailinator.com", "guerrillamail.com", "10minutemail.com", "tempmail.com", "temp-mail.org",
    "yopmail.com", "trashmail.com", "sharklasers.com", "getnada.com", "dispostable.com",
    "throwawaymail.com", "maildrop.cc", "fakeinbox.com",
}
ROLE_PREFIXES = {
    "info", "admin", "support", "sales", "contact", "hello", "office", "help", "billing",
    "noreply", "no-reply", "postmaster", "webmaster", "abuse", "marketing", "team", "jobs",
    "careers", "hr", "privacy", "legal", "accounts", "enquiries", "inquiries",
}
EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def email_domain(email: str) -> str:
    return normalize_email(email).rsplit("@", 1)[-1] if "@" in (email or "") else ""


def domain_from_url(url: str) -> str:
    url = (url or "").strip().lower()
    if not url:
        return ""
    if "://" not in url:
        url = "https://" + url
    host = urlparse(url).netloc.split(":")[0]
    return host[4:] if host.startswith("www.") else host


def normalize_website(url: str) -> str:
    url = (url or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    return url


def is_free_email(email: str) -> bool:
    return email_domain(email) in FREE_EMAIL_DOMAINS


def is_role_email(email: str) -> bool:
    return normalize_email(email).split("@")[0] in ROLE_PREFIXES


def is_suppressed(db: Session, workspace_id: int, email: str) -> DoNotContact | None:
    """True if the email or its domain is on this workspace's or the global do-not-contact list."""
    email = normalize_email(email)
    domain = email_domain(email)
    return (
        db.query(DoNotContact)
        .filter(or_(DoNotContact.workspace_id == workspace_id, DoNotContact.workspace_id.is_(None)))
        .filter(or_(DoNotContact.value == email, (DoNotContact.kind == "domain") & (DoNotContact.value == domain)))
        .first()
    )


def add_to_dnc(db: Session, workspace_id: int | None, value: str, reason: str, kind: str | None = None) -> DoNotContact:
    value = normalize_email(value)
    kind = kind or ("email" if "@" in value else "domain")
    existing = (
        db.query(DoNotContact)
        .filter(DoNotContact.workspace_id == workspace_id, DoNotContact.value == value)
        .first()
    )
    if existing:
        return existing
    entry = DoNotContact(workspace_id=workspace_id, value=value, kind=kind, reason=reason)
    db.add(entry)
    db.flush()
    return entry


def launch_blockers(ws: Workspace) -> list[str]:
    """CAN-SPAM requires a real sender and a physical postal address in every email."""
    problems = []
    if not ws.sender_name.strip():
        problems.append("Set a real sender name in Settings > Compliance")
    if not ws.physical_address.strip():
        problems.append("Set a physical postal address in Settings > Compliance (CAN-SPAM)")
    if not ws.company_name.strip():
        problems.append("Set your company name in Settings > Compliance")
    return problems
