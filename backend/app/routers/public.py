"""Unauthenticated endpoints: webhooks, unsubscribe page, click/open tracking."""
import base64
import html
import logging
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Campaign, Event, Lead, Message, Workspace, utcnow
from ..security import verify_token, verify_webhook_secret
from ..services import engine, portal

log = logging.getLogger(__name__)
router = APIRouter()

PIXEL = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")


def _auth_webhook(secret_q: str | None, secret_h: str | None) -> None:
    if not verify_webhook_secret(secret_h or secret_q):
        raise HTTPException(401, "Bad webhook secret")


def _ws(db: Session, workspace_id: int) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if not ws:
        raise HTTPException(404, "Workspace not found")
    return ws


def _campaign_by_external(db: Session, ws: Workspace, external_id) -> Campaign | None:
    if not external_id:
        return None
    return db.query(Campaign).filter(Campaign.workspace_id == ws.id, Campaign.external_id == str(external_id)).first()


def _record_platform_send(db: Session, ws: Workspace, campaign: Campaign | None, email: str, subject: str,
                          step: int, from_email: str) -> None:
    lead = db.query(Lead).filter(Lead.workspace_id == ws.id, Lead.email == email.lower()).first()
    if lead:
        db.add(Message(workspace_id=ws.id, campaign_id=campaign.id if campaign else None, lead_id=lead.id,
                       step_number=step or 1, to_email=lead.email, from_email=from_email or "", subject=subject or ""))
        db.commit()


def _engagement(db: Session, ws: Workspace, campaign: Campaign | None, email: str, kind: str) -> None:
    lead = db.query(Lead).filter(Lead.workspace_id == ws.id, Lead.email == email.lower()).first()
    if not lead:
        return
    msg = db.query(Message).filter(Message.lead_id == lead.id).order_by(Message.sent_at.desc()).first()
    if msg:
        if kind == "open" and not msg.opened_at:
            msg.opened_at = utcnow()
        if kind == "click" and not msg.clicked_at:
            msg.clicked_at = utcnow()
    db.add(Event(workspace_id=ws.id, lead_id=lead.id, campaign_id=campaign.id if campaign else None,
                 event_type=kind, meta={"via": "platform"}))
    db.commit()


# ---------------- webhooks ----------------
@router.post("/webhooks/instantly/{workspace_id}")
async def instantly_webhook(workspace_id: int, request: Request, secret: str | None = None,
                            x_webhook_secret: str | None = Header(default=None), db: Session = Depends(get_db)):
    _auth_webhook(secret, x_webhook_secret)
    ws = _ws(db, workspace_id)
    p = await request.json()
    event = p.get("event_type", "")
    email = p.get("lead_email") or p.get("email") or ""
    campaign = _campaign_by_external(db, ws, p.get("campaign_id"))
    if event in ("reply_received", "auto_reply_received"):
        body = p.get("reply_text") or p.get("reply_text_snippet") or p.get("reply_html") or ""
        r = engine.process_reply(db, ws, email, p.get("reply_subject", ""), body, "instantly",
                                 campaign.id if campaign else None)
        return {"ok": True, "label": r.label}
    if event == "email_sent":
        _record_platform_send(db, ws, campaign, email, p.get("email_subject", ""), int(p.get("step") or 1),
                              p.get("email_account", ""))
    elif event == "email_bounced":
        engine.process_reply(db, ws, email, "bounce", "Delivery failed", "instantly",
                             campaign.id if campaign else None, bounced_email=email)
    elif event == "lead_unsubscribed":
        lead = db.query(Lead).filter(Lead.workspace_id == ws.id, Lead.email == email.lower()).first()
        if lead:
            engine.unsubscribe_lead(db, ws, lead, "instantly")
    elif event == "email_opened":
        _engagement(db, ws, campaign, email, "open")
    elif event == "link_clicked":
        _engagement(db, ws, campaign, email, "click")
    elif event == "lead_meeting_booked":
        engine.record_meeting(db, ws, email, None, "instantly")
    return {"ok": True, "event": event}


@router.post("/webhooks/smartlead/{workspace_id}")
async def smartlead_webhook(workspace_id: int, request: Request, secret: str | None = None,
                            x_webhook_secret: str | None = Header(default=None), db: Session = Depends(get_db)):
    _auth_webhook(secret, x_webhook_secret)
    ws = _ws(db, workspace_id)
    p = await request.json()
    event = (p.get("event_type") or "").upper()
    email = p.get("to_email") or p.get("lead_email") or (p.get("lead") or {}).get("email") or ""
    campaign = _campaign_by_external(db, ws, p.get("campaign_id"))
    if event == "EMAIL_REPLY":
        msg = p.get("reply_message") or {}
        body = msg.get("text") or msg.get("html") or p.get("reply_body") or ""
        r = engine.process_reply(db, ws, email, p.get("subject", ""), body, "smartlead",
                                 campaign.id if campaign else None)
        return {"ok": True, "label": r.label}
    if event == "EMAIL_SENT":
        _record_platform_send(db, ws, campaign, email, p.get("subject", ""), int(p.get("sequence_number") or 1),
                              p.get("from_email", ""))
    elif event == "EMAIL_BOUNCE":
        engine.process_reply(db, ws, email, "bounce", "Delivery failed", "smartlead",
                             campaign.id if campaign else None, bounced_email=email)
    elif event == "LEAD_UNSUBSCRIBED":
        lead = db.query(Lead).filter(Lead.workspace_id == ws.id, Lead.email == email.lower()).first()
        if lead:
            engine.unsubscribe_lead(db, ws, lead, "smartlead")
    elif event == "EMAIL_OPEN":
        _engagement(db, ws, campaign, email, "open")
    elif event == "EMAIL_LINK_CLICK":
        _engagement(db, ws, campaign, email, "click")
    return {"ok": True, "event": event}


@router.post("/webhooks/reply/{workspace_id}")
async def generic_reply_webhook(workspace_id: int, request: Request, secret: str | None = None,
                                x_webhook_secret: str | None = Header(default=None), db: Session = Depends(get_db)):
    """Generic: {from_email, subject, body, campaign_id?} - use from n8n/Zapier/any mail parser."""
    _auth_webhook(secret, x_webhook_secret)
    ws = _ws(db, workspace_id)
    p = await request.json()
    if not p.get("from_email") or not p.get("body"):
        raise HTTPException(400, "from_email and body are required")
    r = engine.process_reply(db, ws, p["from_email"], p.get("subject", ""), p["body"], "webhook", p.get("campaign_id"))
    return {"ok": True, "reply_id": r.id, "label": r.label}


@router.post("/webhooks/booking/{workspace_id}")
async def booking_webhook(workspace_id: int, request: Request, secret: str | None = None,
                          x_webhook_secret: str | None = Header(default=None), db: Session = Depends(get_db)):
    """Calendly (invitee.created) or Cal.com (BOOKING_CREATED) -> meeting booked."""
    _auth_webhook(secret, x_webhook_secret)
    ws = _ws(db, workspace_id)
    p = await request.json()
    email, start, source = "", None, "booking"
    if p.get("event") == "invitee.created":  # Calendly
        payload = p.get("payload") or {}
        email = payload.get("email", "")
        start = (payload.get("scheduled_event") or {}).get("start_time")
        source = "calendly"
    elif p.get("triggerEvent") == "BOOKING_CREATED":  # Cal.com
        payload = p.get("payload") or {}
        email = ((payload.get("attendees") or [{}])[0]).get("email", "")
        start = payload.get("startTime")
        source = "cal.com"
    else:
        return {"ok": True, "ignored": True}
    when = None
    if start:
        try:
            when = datetime.fromisoformat(start.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            pass
    m = engine.record_meeting(db, ws, email, when, source)
    return {"ok": True, "meeting_id": m.id}


# ---------------- unsubscribe ----------------
PAGE = """<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Unsubscribe</title><style>body{{font-family:system-ui,sans-serif;max-width:480px;margin:80px auto;padding:0 20px;
color:#1f2937}}button{{background:#111827;color:#fff;border:0;padding:12px 20px;border-radius:8px;font-size:16px;
cursor:pointer}}</style></head><body>{content}</body></html>"""


def _unsub_target(db: Session, token: str) -> tuple[Workspace, Lead | None]:
    parts = verify_token(token, "u")
    if not parts or len(parts) != 2:
        raise HTTPException(404, "Invalid unsubscribe link")
    ws = db.get(Workspace, int(parts[0]))
    if not ws:
        raise HTTPException(404, "Invalid unsubscribe link")
    lead = db.get(Lead, int(parts[1]))
    return ws, lead if lead and lead.workspace_id == ws.id else None


@router.get("/u/{token}", response_class=HTMLResponse)
def unsubscribe_page(token: str, db: Session = Depends(get_db)):
    ws, lead = _unsub_target(db, token)
    if lead and lead.status == "unsubscribed":
        return PAGE.format(content="<h2>You're unsubscribed.</h2><p>You won't receive any more emails from us.</p>")
    return PAGE.format(content=f"""<h2>Unsubscribe</h2>
<p>Stop all emails from {html.escape(ws.company_name or ws.name)}{' to ' + html.escape(lead.email) if lead else ''}?</p>
<form method="post"><button type="submit">Unsubscribe</button></form>""")


@router.post("/u/{token}", response_class=HTMLResponse)
def unsubscribe(token: str, db: Session = Depends(get_db)):
    """Handles the button click AND RFC 8058 one-click POSTs from Gmail/Yahoo."""
    ws, lead = _unsub_target(db, token)
    if lead and lead.status != "unsubscribed":
        engine.unsubscribe_lead(db, ws, lead, "link")
    return PAGE.format(content="<h2>You're unsubscribed.</h2><p>You won't receive any more emails from us. "
                               "Sorry for the interruption.</p>")


# ---------------- tracking ----------------
@router.get("/t/{kind}/{token}")
def track_click(kind: str, token: str, u: str, db: Session = Depends(get_db)):
    msg = db.query(Message).filter(Message.tracking_token == token).first()
    # Only redirect to URLs that were actually in that email (no open redirect).
    if not msg or f"u={quote(u, safe='')}" not in msg.body or not u.startswith(("http://", "https://")):
        raise HTTPException(404, "Link not found")
    if not msg.clicked_at:
        msg.clicked_at = utcnow()
    event = "booking_click" if kind == "b" else "click"
    db.add(Event(workspace_id=msg.workspace_id, lead_id=msg.lead_id, campaign_id=msg.campaign_id,
                 message_id=msg.id, event_type=event, meta={"url": u}))
    db.commit()
    return RedirectResponse(u, status_code=302)


@router.get("/o/{token}.gif")
def track_open(token: str, db: Session = Depends(get_db)):
    msg = db.query(Message).filter(Message.tracking_token == token).first()
    if msg and not msg.opened_at:
        msg.opened_at = utcnow()
        db.add(Event(workspace_id=msg.workspace_id, lead_id=msg.lead_id, campaign_id=msg.campaign_id,
                     message_id=msg.id, event_type="open"))
        db.commit()
    return Response(PIXEL, media_type="image/gif", headers={"Cache-Control": "no-store"})


# ---------------- client portal (read-only, token link) ----------------
@router.get("/portal-data/{token}")
def portal_data(token: str, db: Session = Depends(get_db)):
    ws = portal.find_workspace(db, token)
    if not ws:
        raise HTTPException(404, "This report link is not active")
    return portal.build(db, ws)
