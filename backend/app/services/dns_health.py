"""Domain health: MX, SPF, DKIM, DMARC and Spamhaus DBL blacklist checks."""
import dns.exception
import dns.resolver

COMMON_DKIM_SELECTORS = ["google", "selector1", "selector2", "default", "k1", "s1", "s2", "mail", "dkim", "smtp"]


def _txt(name: str) -> list[str]:
    try:
        answers = dns.resolver.resolve(name, "TXT", lifetime=6)
        return [b"".join(r.strings).decode(errors="ignore") for r in answers]
    except (dns.exception.DNSException, Exception):
        return []


def check_domain(domain: str, dkim_selector: str = "") -> dict:
    result: dict = {"domain": domain, "checks": {}, "advice": []}

    try:
        mx = [str(r.exchange).rstrip(".") for r in dns.resolver.resolve(domain, "MX", lifetime=6)]
    except (dns.exception.DNSException, Exception):
        mx = []
    result["checks"]["mx"] = {"ok": bool(mx), "records": mx}
    if not mx:
        result["advice"].append("Add MX records so replies can be received.")

    spf = [t for t in _txt(domain) if t.lower().startswith("v=spf1")]
    spf_ok = len(spf) == 1
    result["checks"]["spf"] = {"ok": spf_ok, "records": spf}
    if not spf:
        result["advice"].append("Add an SPF TXT record, e.g. 'v=spf1 include:_spf.google.com ~all'.")
    elif len(spf) > 1:
        result["advice"].append("Multiple SPF records found - merge them into one.")
    elif "+all" in spf[0]:
        result["checks"]["spf"]["ok"] = False
        result["advice"].append("SPF uses '+all' which allows anyone to send as you - use '~all' or '-all'.")

    dmarc = [t for t in _txt(f"_dmarc.{domain}") if t.lower().startswith("v=dmarc1")]
    result["checks"]["dmarc"] = {"ok": bool(dmarc), "records": dmarc}
    if not dmarc:
        result["advice"].append(f"Add a DMARC record at _dmarc.{domain}: 'v=DMARC1; p=none; rua=mailto:dmarc@{domain}'.")

    selectors = [dkim_selector] if dkim_selector else []
    selectors += [s for s in COMMON_DKIM_SELECTORS if s != dkim_selector]
    dkim_found = None
    for sel in selectors:
        recs = [t for t in _txt(f"{sel}._domainkey.{domain}") if "p=" in t]
        if recs:
            dkim_found = sel
            break
    result["checks"]["dkim"] = {"ok": bool(dkim_found), "selector": dkim_found}
    if not dkim_found:
        result["advice"].append("No DKIM record found - enable DKIM signing in your email provider and publish the key.")

    listed = False
    try:
        dns.resolver.resolve(f"{domain}.dbl.spamhaus.org", "A", lifetime=6)
        listed = True
    except (dns.exception.DNSException, Exception):
        pass
    result["checks"]["blacklist"] = {"ok": not listed, "list": "Spamhaus DBL"}
    if listed:
        result["advice"].append("Domain is on the Spamhaus DBL blacklist - stop sending from it.")

    result["all_ok"] = all(c["ok"] for c in result["checks"].values())
    return result
