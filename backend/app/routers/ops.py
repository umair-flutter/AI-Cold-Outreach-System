"""Inboxes, domains, do-not-contact, replies (unified inbox), tasks, meetings, analytics."""
import csv
import io

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import audit, current_user, current_workspace
from ..models import (
    Campaign,
    DoNotContact,
    Domain,
    Inbox,
    Lead,
    Meeting,
    Reply,
    Task,
    User,
    Workspace,
    utcnow,
)
from ..schemas import DNCIn, DomainIn, InboxIn, InboxOut, MeetingIn, ReplyIn, ReplyPatch, TaskPatch
from ..security import encrypt
from ..services import analytics, engine
from ..services.compliance import add_to_dnc, is_suppressed, normalize_email
from ..services.dns_health import check_domain
from ..services.mailer import SendError, build_message, send_smtp
from ..services.secrets import is_dry_run

router = APIRouter(prefix="/api")


# ================= inboxes =================
@router.get("/inboxes")
def list_inboxes(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    now = utcnow()
    out = []
    for i in db.query(Inbox).filter(Inbox.workspace_id == ws.id).order_by(Inbox.id):
        d = InboxOut.model_validate(i).model_dump()
        d["sent_today"] = engine.inbox_sent_today(db, i.id, now)
        d["effective_cap"] = engine.warmup_cap(i, now)
        out.append(d)
    return out


@router.post("/inboxes", response_model=InboxOut)
def create_inbox(body: InboxIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
                 user: User = Depends(current_user)):
    data = body.model_dump()
    password, in_warmup = data.pop("smtp_password"), data.pop("in_warmup")
    inbox = Inbox(workspace_id=ws.id, smtp_password_enc=encrypt(password), **data)
    if in_warmup:
        inbox.warmup_started_at = utcnow()
    domain = body.email.split("@")[1].lower()
    if db.query(Domain).filter(Domain.workspace_id == ws.id, Domain.domain == domain,
                               Domain.is_primary_domain.is_(True)).first():
        raise HTTPException(400, f"{domain} is marked as your primary domain - never cold email from it")
    db.add(inbox)
    if not db.query(Domain).filter(Domain.workspace_id == ws.id, Domain.domain == domain).first():
        db.add(Domain(workspace_id=ws.id, domain=domain))
    audit(db, "inbox.create", ws.id, user.email, "inbox", body.email)
    db.commit()
    return inbox


@router.patch("/inboxes/{iid}", response_model=InboxOut)
def update_inbox(iid: int, body: dict, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    inbox = db.get(Inbox, iid)
    if not inbox or inbox.workspace_id != ws.id:
        raise HTTPException(404, "Inbox not found")
    allowed = {"from_name", "smtp_host", "smtp_port", "smtp_username", "imap_host", "imap_port", "daily_cap",
               "is_active", "paused_reason"}
    for k, v in body.items():
        if k == "smtp_password" and v:
            inbox.smtp_password_enc = encrypt(v)
        elif k == "daily_cap":
            inbox.daily_cap = max(1, min(50, int(v)))
        elif k in allowed:
            setattr(inbox, k, v)
    db.commit()
    return inbox


@router.delete("/inboxes/{iid}")
def delete_inbox(iid: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    inbox = db.get(Inbox, iid)
    if not inbox or inbox.workspace_id != ws.id:
        raise HTTPException(404, "Inbox not found")
    db.delete(inbox)
    db.commit()
    return {"ok": True}


class TestSendIn(BaseModel):
    to: str


@router.post("/inboxes/{iid}/test")
def test_inbox(iid: int, body: TestSendIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    inbox = db.get(Inbox, iid)
    if not inbox or inbox.workspace_id != ws.id:
        raise HTTPException(404, "Inbox not found")
    msg = build_message(inbox, body.to, "Test from AI Cold Outreach System",
                        "If you can read this, SMTP is configured correctly.", "https://example.com/unsubscribe")
    try:
        send_smtp(inbox, msg)
    except SendError as e:
        raise HTTPException(400, f"SMTP failed: {e}")
    return {"ok": True, "dry_run": is_dry_run()}


# ================= domains =================
@router.get("/domains")
def list_domains(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return [{"id": d.id, "domain": d.domain, "is_primary_domain": d.is_primary_domain, "mx_ok": d.mx_ok,
             "spf_ok": d.spf_ok, "dkim_ok": d.dkim_ok, "dmarc_ok": d.dmarc_ok, "blacklisted": d.blacklisted,
             "details": d.details, "last_checked_at": d.last_checked_at, "dkim_selector": d.dkim_selector}
            for d in db.query(Domain).filter(Domain.workspace_id == ws.id).order_by(Domain.id)]


@router.post("/domains")
def add_domain(body: DomainIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    name = body.domain.lower().strip().removeprefix("https://").removeprefix("http://").split("/")[0]
    d = db.query(Domain).filter(Domain.workspace_id == ws.id, Domain.domain == name).first()
    if not d:
        d = Domain(workspace_id=ws.id, domain=name)
        db.add(d)
    d.dkim_selector, d.is_primary_domain = body.dkim_selector, body.is_primary_domain
    db.commit()
    return _check(db, d)


@router.post("/domains/{did}/check")
def recheck_domain(did: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    d = db.get(Domain, did)
    if not d or d.workspace_id != ws.id:
        raise HTTPException(404, "Domain not found")
    return _check(db, d)


def _check(db: Session, d: Domain) -> dict:
    res = check_domain(d.domain, d.dkim_selector)
    c = res["checks"]
    d.mx_ok, d.spf_ok, d.dkim_ok, d.dmarc_ok = c["mx"]["ok"], c["spf"]["ok"], c["dkim"]["ok"], c["dmarc"]["ok"]
    d.blacklisted = not c["blacklist"]["ok"]
    d.details, d.last_checked_at = res, utcnow()
    db.commit()
    return {"id": d.id, **res}


@router.delete("/domains/{did}")
def delete_domain(did: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    d = db.get(Domain, did)
    if not d or d.workspace_id != ws.id:
        raise HTTPException(404, "Domain not found")
    db.delete(d)
    db.commit()
    return {"ok": True}


# ================= do-not-contact =================
@router.get("/dnc")
def list_dnc(q: str = "", ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    query = db.query(DoNotContact).filter(or_(DoNotContact.workspace_id == ws.id, DoNotContact.workspace_id.is_(None)))
    if q:
        query = query.filter(DoNotContact.value.like(f"%{q.lower()}%"))
    return [{"id": d.id, "value": d.value, "kind": d.kind, "reason": d.reason, "global": d.workspace_id is None,
             "created_at": d.created_at} for d in query.order_by(DoNotContact.id.desc()).limit(1000)]


@router.post("/dnc")
def add_dnc(body: DNCIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
            user: User = Depends(current_user)):
    value = normalize_email(body.value).removeprefix("@")
    entry = add_to_dnc(db, None if body.global_list else ws.id, value, body.reason)
    # stop anyone currently being emailed who matches
    leads = db.query(Lead).filter(Lead.workspace_id == ws.id)
    leads = leads.filter(Lead.email == value) if "@" in value else leads.filter(Lead.domain == value)
    for lead in leads:
        engine.stop_lead_everywhere(db, ws, lead, "added to do-not-contact", status="unsubscribed")
        lead.status = "unsubscribed"
    audit(db, "dnc.add", ws.id, user.email, "dnc", entry.id, kind=entry.kind)
    db.commit()
    return {"id": entry.id, "value": entry.value, "kind": entry.kind}


@router.post("/dnc/import")
async def import_dnc(file: UploadFile = File(...), ws: Workspace = Depends(current_workspace),
                     db: Session = Depends(get_db)):
    text = (await file.read(5 * 1024 * 1024)).decode("utf-8-sig", errors="ignore")
    added = 0
    for row in csv.reader(io.StringIO(text)):
        for cell in row:
            cell = normalize_email(cell)
            if cell and ("@" in cell or "." in cell) and " " not in cell:
                add_to_dnc(db, ws.id, cell, "bulk import")
                added += 1
    db.commit()
    return {"added": added}


@router.delete("/dnc/{did}")
def delete_dnc(did: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
               user: User = Depends(current_user)):
    d = db.get(DoNotContact, did)
    if not d or d.workspace_id != ws.id:
        raise HTTPException(404, "Entry not found (global entries can't be removed here)")
    if d.reason.startswith(("unsubscribed", "replied: unsubscribe", "GDPR")):
        raise HTTPException(400, "This person opted out themselves - it is not legal to remove them")
    db.delete(d)
    audit(db, "dnc.remove", ws.id, user.email, "dnc", did)
    db.commit()
    return {"ok": True}


@router.get("/dnc/check")
def check_dnc(email: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    hit = is_suppressed(db, ws.id, email)
    return {"suppressed": bool(hit), "reason": hit.reason if hit else ""}


# ================= replies =================
def reply_dict(r: Reply, lead: Lead | None) -> dict:
    return {"id": r.id, "from_email": r.from_email, "subject": r.subject, "body": r.body, "label": r.label,
            "confidence": r.confidence, "summary": r.summary, "suggested_response": r.suggested_response,
            "handled": r.handled, "crm_synced": r.crm_synced, "received_at": r.received_at,
            "campaign_id": r.campaign_id, "lead_id": r.lead_id, "return_date": r.return_date,
            "referral_email": r.referral_email,
            "lead": {"name": f"{lead.first_name} {lead.last_name}".strip(), "company": lead.company,
                     "title": lead.title} if lead else None}


@router.get("/replies")
def list_replies(label: str | None = None, handled: bool | None = None, ws: Workspace = Depends(current_workspace),
                 db: Session = Depends(get_db)):
    q = db.query(Reply).filter(Reply.workspace_id == ws.id)
    if label:
        q = q.filter(Reply.label.in_(label.split(",")))
    if handled is not None:
        q = q.filter(Reply.handled.is_(handled))
    rows = q.order_by(Reply.received_at.desc()).limit(500).all()
    leads = {l.id: l for l in db.query(Lead).filter(Lead.id.in_([r.lead_id for r in rows if r.lead_id]))}
    counts = dict(db.query(Reply.label, func.count(Reply.id)).filter(Reply.workspace_id == ws.id,
                                                                    Reply.handled.is_(False)).group_by(Reply.label))
    return {"items": [reply_dict(r, leads.get(r.lead_id)) for r in rows], "unhandled_counts": counts}


@router.post("/replies")
def add_reply(body: ReplyIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    """Paste a reply manually (e.g. one that landed in a mailbox we don't sync)."""
    r = engine.process_reply(db, ws, body.from_email, body.subject, body.body, "manual", body.campaign_id)
    return reply_dict(r, db.get(Lead, r.lead_id) if r.lead_id else None)


@router.patch("/replies/{rid}")
def patch_reply(rid: int, body: ReplyPatch, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
                user: User = Depends(current_user)):
    r = db.get(Reply, rid)
    if not r or r.workspace_id != ws.id:
        raise HTTPException(404, "Reply not found")
    if body.handled is not None:
        r.handled = body.handled
    if body.label and body.label != r.label:
        old, r.label = r.label, body.label
        lead = db.get(Lead, r.lead_id) if r.lead_id else None
        if lead and body.label == "unsubscribe":
            engine.unsubscribe_lead(db, ws, lead, "manual relabel")
        elif lead and body.label == "interested":
            lead.status = "interested"
            from ..services import integrations

            try:
                lead.crm_id = integrations.hubspot_upsert(ws, lead, r) or lead.crm_id
                r.crm_synced = True
            except Exception:
                pass
        audit(db, "reply.relabel", ws.id, user.email, "reply", rid, old=old, new=body.label)
    db.commit()
    return reply_dict(r, db.get(Lead, r.lead_id) if r.lead_id else None)


# ================= tasks =================
@router.get("/tasks")
def list_tasks(status: str = "open", ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    rows = (db.query(Task).filter(Task.workspace_id == ws.id, Task.status == status)
            .order_by(Task.due_at).limit(500).all())
    leads = {l.id: l for l in db.query(Lead).filter(Lead.id.in_([t.lead_id for t in rows if t.lead_id]))}
    return [{"id": t.id, "task_type": t.task_type, "title": t.title, "notes": t.notes, "due_at": t.due_at,
             "status": t.status, "campaign_id": t.campaign_id, "lead_id": t.lead_id,
             "linkedin_url": leads[t.lead_id].linkedin_url if t.lead_id in leads else "",
             "email": leads[t.lead_id].email if t.lead_id in leads else ""} for t in rows]


@router.patch("/tasks/{tid}")
def patch_task(tid: int, body: TaskPatch, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    t = db.get(Task, tid)
    if not t or t.workspace_id != ws.id:
        raise HTTPException(404, "Task not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(t, k, v)
    if body.status in ("done", "skipped"):
        t.completed_at = utcnow()
    db.commit()
    return {"ok": True}


# ================= meetings =================
@router.get("/meetings")
def list_meetings(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    rows = db.query(Meeting).filter(Meeting.workspace_id == ws.id).order_by(Meeting.created_at.desc()).all()
    return {"items": [{"id": m.id, "invitee_email": m.invitee_email, "scheduled_for": m.scheduled_for,
                       "source": m.source, "status": m.status, "campaign_id": m.campaign_id,
                       "billable_amount": m.billable_amount, "created_at": m.created_at} for m in rows],
            "billable_total": sum(m.billable_amount for m in rows if m.status in ("booked", "held"))}


@router.post("/meetings")
def add_meeting(body: MeetingIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    m = engine.record_meeting(db, ws, body.invitee_email, body.scheduled_for, "manual", body.billable_amount)
    return {"id": m.id}


@router.patch("/meetings/{mid}")
def patch_meeting(mid: int, body: dict, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    m = db.get(Meeting, mid)
    if not m or m.workspace_id != ws.id:
        raise HTTPException(404, "Meeting not found")
    if body.get("status") in ("booked", "held", "no_show", "canceled"):
        m.status = body["status"]
    if "billable_amount" in body:
        m.billable_amount = float(body["billable_amount"])
    db.commit()
    return {"ok": True}


# ================= analytics =================
@router.get("/analytics/overview")
def overview(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    campaigns = db.query(Campaign).filter(Campaign.workspace_id == ws.id).all()
    return {
        "totals": analytics.campaign_stats(db, workspace_id=ws.id),
        "daily": analytics.daily(db, ws.id),
        "campaigns": [{"id": c.id, "name": c.name, "status": c.status, **analytics.campaign_stats(db, c.id)}
                      for c in campaigns],
        "leads_by_status": dict(db.query(Lead.status, func.count(Lead.id)).filter(Lead.workspace_id == ws.id)
                                .group_by(Lead.status)),
        "open_tasks": db.query(Task).filter(Task.workspace_id == ws.id, Task.status == "open",
                                            Task.due_at <= utcnow()).count(),
        "unhandled_replies": db.query(Reply).filter(Reply.workspace_id == ws.id, Reply.handled.is_(False),
                                                    Reply.label.in_(("interested", "not_now", "wrong_person", "other"))).count(),
    }
