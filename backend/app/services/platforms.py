"""Instantly API v2 and Smartlead connectors.

Strategy: we render every email ourselves (personal line, spintax, compliant footer) and upload the
finished copy as per-lead custom variables (subject_1, body_1, ...). The platform's sequence just says
{{body_1}}. That keeps personalisation identical no matter which sender you use, while Instantly /
Smartlead handle warm-up, inbox rotation and deliverability.
"""
import logging

import httpx

from ..models import Campaign, Workspace
from .secrets import get_secret, is_dry_run

log = logging.getLogger(__name__)


class PlatformError(RuntimeError):
    pass


def _day_names(days: list[int]) -> dict[str, bool]:
    # Instantly: keys "0".."6" with 0 = Sunday. Our model: 0 = Monday.
    return {str((d + 1) % 7): True for d in days}


def sequence_payload(campaign: Campaign, var_style: str = "{{%s}}") -> list[dict]:
    steps, prev_day = [], 0
    for s in [s for s in campaign.steps if s.step_type == "email"]:
        n = s.step_number
        variants = [{"subject": var_style % f"subject_{n}_a", "body": var_style % f"body_{n}"}]
        if s.subject_b:
            variants.append({"subject": var_style % f"subject_{n}_b", "body": var_style % f"body_{n}"})
        steps.append({"type": "email", "delay": max(0, s.day_offset - prev_day), "variants": variants,
                      "step_number": n})
        prev_day = s.day_offset
    return steps


# ---------------- Instantly v2 ----------------
class Instantly:
    BASE = "https://api.instantly.ai/api/v2"

    def __init__(self, ws: Workspace):
        self.key = get_secret(ws, "instantly_api_key")
        if not self.key and not is_dry_run():
            raise PlatformError("Instantly API key not configured")

    def _req(self, method: str, path: str, **kw) -> dict:
        if is_dry_run():
            log.info("[instantly dry-run] %s %s", method, path)
            return {"id": "dry-run-instantly-campaign"}
        r = httpx.request(method, f"{self.BASE}{path}", timeout=30,
                          headers={"Authorization": f"Bearer {self.key}"}, **kw)
        if r.status_code >= 400:
            raise PlatformError(f"Instantly {method} {path}: {r.status_code} {r.text[:300]}")
        return r.json() if r.content else {}

    def create_campaign(self, campaign: Campaign, sending_emails: list[str]) -> str:
        steps = [{"type": s["type"], "delay": s["delay"], "variants": s["variants"]}
                 for s in sequence_payload(campaign)]
        body = {
            "name": campaign.name,
            "campaign_schedule": {"schedules": [{
                "name": "Business hours",
                "timing": {"from": f"{campaign.send_window_start:02d}:00", "to": f"{campaign.send_window_end:02d}:00"},
                "days": _day_names(campaign.send_days),
                "timezone": campaign.timezone,
            }]},
            "sequences": [{"steps": steps}],
            "daily_limit": campaign.daily_cap_per_inbox * max(1, len(sending_emails)),
            "stop_on_reply": True,
            "stop_on_auto_reply": False,
            "link_tracking": campaign.track_clicks,
            "open_tracking": campaign.track_opens,
            "text_only": True,
        }
        if sending_emails:
            body["email_list"] = sending_emails
        return str(self._req("POST", "/campaigns", json=body).get("id", ""))

    def add_lead(self, campaign_id: str, email: str, first_name: str, last_name: str, company: str,
                 website: str, variables: dict) -> None:
        self._req("POST", "/leads", json={
            "campaign": campaign_id, "email": email, "first_name": first_name, "last_name": last_name,
            "company_name": company, "website": website, "custom_variables": variables,
            "skip_if_in_workspace": True,
        })

    def activate(self, campaign_id: str) -> None:
        self._req("POST", f"/campaigns/{campaign_id}/activate")

    def pause(self, campaign_id: str) -> None:
        self._req("POST", f"/campaigns/{campaign_id}/pause")

    def stop_lead(self, email: str) -> None:
        """Add to Instantly's block list so no further steps go out."""
        self._req("POST", "/block-lists-entries", json={"bl_value": email})

    def analytics(self, campaign_id: str) -> dict:
        if is_dry_run():
            return {}
        data = self._req("GET", "/campaigns/analytics", params={"id": campaign_id})
        return data[0] if isinstance(data, list) and data else data


# ---------------- Smartlead ----------------
class Smartlead:
    BASE = "https://server.smartlead.ai/api/v1"

    def __init__(self, ws: Workspace):
        self.key = get_secret(ws, "smartlead_api_key")
        if not self.key and not is_dry_run():
            raise PlatformError("Smartlead API key not configured")

    def _req(self, method: str, path: str, **kw) -> dict:
        if is_dry_run():
            log.info("[smartlead dry-run] %s %s", method, path)
            return {"id": "dry-run-smartlead-campaign"}
        params = kw.pop("params", {}) | {"api_key": self.key}
        r = httpx.request(method, f"{self.BASE}{path}", params=params, timeout=30, **kw)
        if r.status_code >= 400:
            raise PlatformError(f"Smartlead {method} {path}: {r.status_code} {r.text[:300]}")
        return r.json() if r.content else {}

    def create_campaign(self, campaign: Campaign, sending_emails: list[str]) -> str:
        cid = str(self._req("POST", "/campaigns/create", json={"name": campaign.name}).get("id", ""))
        seqs = []
        for s in sequence_payload(campaign):
            n = s["step_number"]
            seqs.append({
                "seq_number": n,
                "seq_delay_details": {"delay_in_days": s["delay"]},
                "subject": "" if n > 1 else "{{subject_%d_a}}" % n,  # empty subject = same thread
                "email_body": "{{body_%d}}" % n,
            })
        self._req("POST", f"/campaigns/{cid}/sequences", json={"sequences": seqs})
        self._req("POST", f"/campaigns/{cid}/schedule", json={
            "timezone": campaign.timezone,
            "days_of_the_week": [(d + 1) % 7 for d in campaign.send_days],
            "start_hour": f"{campaign.send_window_start:02d}:00",
            "end_hour": f"{campaign.send_window_end:02d}:00",
            "min_time_btw_emails": 9,
            "max_new_leads_per_day": campaign.daily_cap_per_inbox * max(1, len(sending_emails)),
        })
        return cid

    def add_leads(self, campaign_id: str, leads: list[dict]) -> None:
        for i in range(0, len(leads), 100):  # API accepts batches of 100
            self._req("POST", f"/campaigns/{campaign_id}/leads", json={"lead_list": leads[i:i + 100]})

    def activate(self, campaign_id: str) -> None:
        self._req("POST", f"/campaigns/{campaign_id}/status", json={"status": "START"})

    def pause(self, campaign_id: str) -> None:
        self._req("POST", f"/campaigns/{campaign_id}/status", json={"status": "PAUSED"})


def platform_for(provider: str, ws: Workspace):
    if provider == "instantly":
        return Instantly(ws)
    if provider == "smartlead":
        return Smartlead(ws)
    return None
