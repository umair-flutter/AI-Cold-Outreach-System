"""Third-party integrations: Apollo (leads), HubSpot (CRM), Slack (alerts)."""
import logging

import httpx

from ..models import Lead, Reply, Workspace
from .secrets import get_secret, is_dry_run

log = logging.getLogger(__name__)


class IntegrationError(RuntimeError):
    pass


# ---------------- Apollo ----------------
APOLLO = "https://api.apollo.io/api/v1"


def apollo_search(ws: Workspace, filters: dict, enrich_emails: bool = True) -> list[dict]:
    """Search Apollo people. filters: person_titles[], person_locations[], organization_num_employees_ranges[],
    q_keywords, page, per_page. Returns lead dicts (name, email, company, website, title...)."""
    key = get_secret(ws, "apollo_api_key")
    if is_dry_run() or not key:
        if not is_dry_run():
            raise IntegrationError("Apollo API key not configured")
        return [
            {"first_name": f"Demo{i}", "last_name": "Prospect", "email": f"demo{i}@example-{i}.com",
             "company": f"Example Co {i}", "website": f"https://example-{i}.com", "title": "Head of Growth",
             "linkedin_url": "", "country": "United States", "industry": "Software"}
            for i in range(1, min(int(filters.get("per_page", 5)), 10) + 1)
        ]
    headers = {"X-Api-Key": key, "Content-Type": "application/json", "Cache-Control": "no-cache"}
    body = {k: v for k, v in filters.items() if v not in (None, "", [])}
    body.setdefault("per_page", 25)
    with httpx.Client(timeout=30, headers=headers) as client:
        r = client.post(f"{APOLLO}/mixed_people/search", json=body)
        if r.status_code >= 400:
            raise IntegrationError(f"Apollo search failed: {r.status_code} {r.text[:200]}")
        people = r.json().get("people", [])
        out = []
        for p in people:
            org = p.get("organization") or {}
            email = p.get("email") or ""
            if (not email or "email_not_unlocked" in email) and enrich_emails and p.get("id"):
                m = client.post(f"{APOLLO}/people/match", json={"id": p["id"], "reveal_personal_emails": False})
                if m.status_code < 400:
                    email = (m.json().get("person") or {}).get("email") or ""
            if not email or "email_not_unlocked" in email:
                continue
            out.append({
                "first_name": p.get("first_name") or "", "last_name": p.get("last_name") or "",
                "email": email, "title": p.get("title") or "", "linkedin_url": p.get("linkedin_url") or "",
                "company": org.get("name") or "", "website": org.get("website_url") or "",
                "country": p.get("country") or "", "industry": org.get("industry") or "",
            })
        return out


# ---------------- HubSpot ----------------
HUBSPOT = "https://api.hubapi.com"


def hubspot_upsert(ws: Workspace, lead: Lead, reply: Reply | None = None) -> str:
    token = get_secret(ws, "hubspot_token")
    if is_dry_run() or not token:
        return "dry-run" if is_dry_run() else ""
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    props = {
        "email": lead.email, "firstname": lead.first_name, "lastname": lead.last_name,
        "company": lead.company, "website": lead.website, "jobtitle": lead.title,
        "lifecyclestage": "lead", "hs_lead_status": "OPEN",
    }
    with httpx.Client(timeout=30, headers=headers) as client:
        r = client.post(f"{HUBSPOT}/crm/v3/objects/contacts", json={"properties": props})
        if r.status_code == 409:  # already exists -> find and update
            s = client.post(f"{HUBSPOT}/crm/v3/objects/contacts/search", json={
                "filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": lead.email}]}]
            })
            s.raise_for_status()
            contact_id = s.json()["results"][0]["id"]
            props.pop("lifecyclestage", None)  # never downgrade an existing stage
            client.patch(f"{HUBSPOT}/crm/v3/objects/contacts/{contact_id}", json={"properties": props})
        elif r.status_code >= 400:
            raise IntegrationError(f"HubSpot error {r.status_code}: {r.text[:200]}")
        else:
            contact_id = r.json()["id"]
        if reply:
            from datetime import datetime, timezone

            client.post(f"{HUBSPOT}/crm/v3/objects/notes", json={
                "properties": {
                    "hs_timestamp": datetime.now(timezone.utc).isoformat(),
                    "hs_note_body": f"Cold email reply ({reply.label}): {reply.summary}\n\n{reply.body[:3000]}",
                },
                "associations": [{"to": {"id": contact_id}, "types": [
                    {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 202}]}],
            })
    return str(contact_id)


# ---------------- Slack ----------------
def slack_notify(ws: Workspace, text: str) -> bool:
    url = get_secret(ws, "slack_webhook_url")
    if is_dry_run() or not url:
        log.info("[slack dry-run] %s", text)
        return False
    try:
        httpx.post(url, json={"text": text}, timeout=10).raise_for_status()
        return True
    except httpx.HTTPError as e:
        log.warning("Slack notify failed: %s", e)
        return False
