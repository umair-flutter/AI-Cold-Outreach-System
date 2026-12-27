"""Email verification: local checks first (free), then ZeroBounce or NeverBounce.

Result status: valid | invalid | risky (catch-all/unknown) | do_not_mail (role/free/disposable)
"""
import logging
from dataclasses import dataclass
from functools import lru_cache

import dns.exception
import dns.resolver
import httpx

from ..models import Workspace
from .compliance import (
    DISPOSABLE_DOMAINS,
    EMAIL_RE,
    email_domain,
    is_free_email,
    is_role_email,
    normalize_email,
)
from .secrets import get_secret, is_dry_run

log = logging.getLogger(__name__)


@dataclass
class VerifyResult:
    status: str
    reason: str = ""


@lru_cache(maxsize=4096)
def has_mx(domain: str) -> bool:
    try:
        return bool(dns.resolver.resolve(domain, "MX", lifetime=5))
    except (dns.exception.DNSException, Exception):
        return False


def local_checks(email: str, allow_free: bool = False, check_dns: bool = True) -> VerifyResult | None:
    email = normalize_email(email)
    if not EMAIL_RE.match(email):
        return VerifyResult("invalid", "bad syntax")
    domain = email_domain(email)
    if domain in DISPOSABLE_DOMAINS:
        return VerifyResult("invalid", "disposable domain")
    if is_role_email(email):
        return VerifyResult("do_not_mail", "role-based address (not a person)")
    if is_free_email(email) and not allow_free:
        return VerifyResult("do_not_mail", "personal email provider - B2B contacts only (GDPR)")
    if check_dns and not has_mx(domain):
        return VerifyResult("invalid", "domain has no MX record")
    return None


def _zerobounce(api_key: str, email: str) -> VerifyResult:
    r = httpx.get(
        "https://api.zerobounce.net/v2/validate",
        params={"api_key": api_key, "email": email, "ip_address": ""},
        timeout=30,
    )
    r.raise_for_status()
    data = r.json()
    status = data.get("status", "unknown")
    mapping = {"valid": "valid", "invalid": "invalid", "spamtrap": "invalid", "abuse": "invalid",
               "do_not_mail": "do_not_mail", "catch-all": "risky", "unknown": "risky"}
    return VerifyResult(mapping.get(status, "risky"), f"zerobounce:{status} {data.get('sub_status', '')}".strip())


def _neverbounce(api_key: str, email: str) -> VerifyResult:
    r = httpx.get(
        "https://api.neverbounce.com/v4/single/check",
        params={"key": api_key, "email": email},
        timeout=30,
    )
    r.raise_for_status()
    result = r.json().get("result", "unknown")
    mapping = {"valid": "valid", "invalid": "invalid", "disposable": "invalid",
               "catchall": "risky", "unknown": "risky"}
    return VerifyResult(mapping.get(result, "risky"), f"neverbounce:{result}")


def _mock(email: str) -> VerifyResult:
    local = email.split("@")[0]
    if "invalid" in local or "bounce" in local:
        return VerifyResult("invalid", "dry-run: simulated mailbox not found")
    if "catchall" in local or "risky" in local:
        return VerifyResult("risky", "dry-run: simulated catch-all")
    return VerifyResult("valid", "dry-run: simulated valid")


def verify_email(email: str, ws: Workspace | None = None) -> VerifyResult:
    allow_free = bool(ws and ws.allow_free_email_domains)
    dry = is_dry_run()
    pre = local_checks(email, allow_free=allow_free, check_dns=not dry)
    if pre:
        return pre
    if dry:
        return _mock(normalize_email(email))
    try:
        if key := get_secret(ws, "zerobounce_api_key"):
            return _zerobounce(key, email)
        if key := get_secret(ws, "neverbounce_api_key"):
            return _neverbounce(key, email)
    except httpx.HTTPError as e:
        log.warning("verification API error for %s: %s", email, e)
        return VerifyResult("risky", f"verification API error: {e}")
    # No paid verifier configured: syntax + MX passed, but mailbox not confirmed.
    return VerifyResult("risky", "only syntax/MX checked - add a ZeroBounce or NeverBounce key")
