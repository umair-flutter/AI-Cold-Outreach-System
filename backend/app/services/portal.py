"""White-label client portal: a read-only results page an agency shares with its client.

Agencies today pay per client for a view-only report portal, and pay-per-meeting billing lives in
spreadsheets. The portal does both: live campaign results, every meeting with its proof (the prospect's
own reply and the booking), and the amount due under the agreed billing rule (only held meetings, or
every booked meeting). No login for the client - an unguessable link that the agency can revoke.
"""
import hmac
import secrets

from sqlalchemy.orm import Session

from ..models import Campaign, Lead, Meeting, Reply, Workspace
from . import analytics

DEFAULTS = {"enabled": False, "token": "", "brand_name": "", "brand_color": "#2563eb", "logo_url": "",
            "billing_rule": "held", "show_reply_evidence": True}


def settings(ws: Workspace) -> dict:
    return {**DEFAULTS, **((ws.options or {}).get("portal") or {})}


def save_settings(ws: Workspace, changes: dict, regenerate: bool = False) -> dict:
    current = settings(ws)
    for k in ("enabled", "brand_name", "brand_color", "logo_url", "billing_rule", "show_reply_evidence"):
        if k in changes and changes[k] is not None:
            current[k] = changes[k]
    if current["billing_rule"] not in ("held", "booked"):
        current["billing_rule"] = "held"
    color = str(current["brand_color"] or "")
    if not (color.startswith("#") and len(color) in (4, 7) and all(c in "0123456789abcdefABCDEF" for c in color[1:])):
        current["brand_color"] = DEFAULTS["brand_color"]
    logo = str(current["logo_url"] or "")
    if logo and not logo.startswith("https://"):
        current["logo_url"] = ""
    if regenerate or (current["enabled"] and not current["token"]):
        current["token"] = secrets.token_urlsafe(24)
    # reassign so SQLAlchemy notices the JSON change
    ws.options = {**(ws.options or {}), "portal": current}
    return current


def find_workspace(db: Session, token: str) -> Workspace | None:
    if not token or len(token) < 20:
        return None
    for ws in db.query(Workspace).all():
        p = settings(ws)
        if p["enabled"] and p["token"] and hmac.compare_digest(p["token"], token):
            return ws
    return None


def _is_billable(status: str, rule: str) -> bool:
    return status == "held" if rule == "held" else status in ("booked", "held")


def build(db: Session, ws: Workspace) -> dict:
    p = settings(ws)
    rule = p["billing_rule"]
    campaigns = db.query(Campaign).filter(Campaign.workspace_id == ws.id).all()
    camp_names = {c.id: c.name for c in campaigns}
    meetings = db.query(Meeting).filter(Meeting.workspace_id == ws.id).order_by(Meeting.created_at.desc()).all()
    lead_ids = [m.lead_id for m in meetings if m.lead_id]
    leads = {l.id: l for l in db.query(Lead).filter(Lead.id.in_(lead_ids))} if lead_ids else {}
    evidence: dict[int, Reply] = {}
    if p["show_reply_evidence"] and lead_ids:
        for r in (db.query(Reply).filter(Reply.workspace_id == ws.id, Reply.lead_id.in_(lead_ids),
                                         Reply.label == "interested").order_by(Reply.received_at)):
            evidence.setdefault(r.lead_id, r)

    rows, due, pending, no_shows = [], 0.0, 0.0, 0
    for m in meetings:
        lead = leads.get(m.lead_id)
        billable = _is_billable(m.status, rule)
        if billable:
            due += m.billable_amount
        elif m.status == "booked":
            pending += m.billable_amount
        if m.status == "no_show":
            no_shows += 1
        reply = evidence.get(m.lead_id)
        rows.append({
            "id": m.id,
            # first name + title + company only: enough to verify, no email addresses on a shared page
            "contact": f"{lead.first_name} {lead.last_name[:1]}.".strip() if lead and lead.first_name else "Prospect",
            "title": lead.title if lead else "",
            "company": lead.company if lead else m.invitee_email.split("@")[-1],
            "campaign": camp_names.get(m.campaign_id, ""),
            "scheduled_for": m.scheduled_for, "booked_at": m.created_at, "source": m.source, "status": m.status,
            "amount": m.billable_amount, "billable": billable,
            "reply_quote": (reply.body or "").strip()[:280] if reply else "",
            "reply_at": reply.received_at if reply else None,
        })
    return {
        "client": ws.name,
        "brand": {"name": p["brand_name"] or ws.company_name or "Your outreach team", "color": p["brand_color"],
                  "logo_url": p["logo_url"]},
        "totals": analytics.campaign_stats(db, workspace_id=ws.id),
        "daily": analytics.daily(db, ws.id),
        "campaigns": [{"name": c.name, "status": c.status, **{k: v for k, v in analytics.campaign_stats(db, c.id).items()
                                                              if k in ("sent", "contacted", "replied", "interested",
                                                                       "meetings", "reply_rate")}}
                      for c in campaigns if c.status != "draft"],
        "meetings": rows,
        "billing": {"rule": rule, "due": round(due, 2), "pending": round(pending, 2), "no_shows": no_shows,
                    "held": sum(1 for m in meetings if m.status == "held"),
                    "booked": sum(1 for m in meetings if m.status == "booked")},
    }
