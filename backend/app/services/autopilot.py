"""Autopilot: keeps an approved campaign fed and answers hot leads without anyone clicking.

Every few minutes, for each active campaign with autopilot on:
  1. verify   - new leads in the workspace get verified
  2. research - verified leads get researched + an AI opener (with buying signals)
  3. enrol    - leads that pass the gates (no quality flags, ICP >= min, optional buying signal) join
                the campaign and start sending, up to a daily limit; flagged leads wait for a human
  4. reply    - (opt-in) interested replies with high confidence get the AI-written answer + booking
                link in the same thread after a delay, so a human can step in first
  5. digest   - once a day, a summary goes to Slack

Autopilot never launches a campaign by itself: a human must have reviewed and approved it first. Every
send still passes the do-not-contact check, the company limit and the bounce guard.
"""
import logging
from datetime import timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Campaign, CampaignLead, Event, Inbox, Job, Lead, Message, Reply, Task, Workspace, utcnow
from . import analytics, integrations
from .compliance import is_suppressed, launch_blockers
from .mailer import SendError, build_message, send_smtp
from .templating import unsubscribe_url

log = logging.getLogger(__name__)
settings = get_settings()

DEFAULTS = {
    "enabled": False,
    "verify": True,
    "personalize": True,
    "auto_add": True,
    "min_icp": 60,
    "require_signal": False,
    "max_new_per_day": 50,
    "auto_reply": False,
    "reply_delay_minutes": 15,
    "min_confidence": 0.8,
    "digest": True,
}
BATCH = 100
LOG_SIZE = 30


def config(c: Campaign) -> dict:
    return {**DEFAULTS, **{k: v for k, v in (c.autopilot or {}).items() if k in DEFAULTS}}


def state(c: Campaign) -> dict:
    return dict((c.autopilot or {}).get("state") or {})


def save_config(c: Campaign, changes: dict) -> dict:
    cfg = config(c)
    for k, default in DEFAULTS.items():
        if k not in changes or changes[k] is None:
            continue
        v = changes[k]
        try:
            cfg[k] = bool(v) if isinstance(default, bool) else type(default)(v)
        except (TypeError, ValueError):
            continue
    cfg["min_icp"] = max(0, min(100, cfg["min_icp"]))
    cfg["max_new_per_day"] = max(1, min(500, cfg["max_new_per_day"]))
    cfg["reply_delay_minutes"] = max(0, min(1440, cfg["reply_delay_minutes"]))
    cfg["min_confidence"] = max(0.5, min(1.0, cfg["min_confidence"]))
    c.autopilot = {**cfg, "state": state(c)}  # reassign so SQLAlchemy sees the JSON change
    return cfg


def _log(st: dict, text: str) -> None:
    entries = st.get("log") or []
    entries.insert(0, {"at": utcnow().isoformat(timespec="seconds"), "text": text})
    st["log"] = entries[:LOG_SIZE]


def _job_pending(db: Session, ws_id: int, job_type: str) -> bool:
    return db.query(Job).filter(Job.workspace_id == ws_id, Job.job_type == job_type,
                                Job.status.in_(("queued", "running"))).count() > 0


def blockers(db: Session, c: Campaign, ws: Workspace) -> list[str]:
    out = []
    if not c.approved_at:
        out.append("A human must review and approve this campaign first")
    if c.status != "active":
        out.append("Campaign is not active (launch it, or resume it)")
    out += launch_blockers(ws)
    return out


# ------------------------------------------------------------------ steps
def _verify(db: Session, ws: Workspace, st: dict) -> int:
    from .engine import enqueue

    if _job_pending(db, ws.id, "verify"):
        return 0
    ids = [i for (i,) in db.query(Lead.id).filter(Lead.workspace_id == ws.id, Lead.status == "new",
                                                   Lead.verification_status == "unverified").limit(BATCH * 5)]
    if ids:
        enqueue(db, "verify", ws.id, lead_ids=ids)
        _log(st, f"Queued email verification for {len(ids)} new lead(s)")
    return len(ids)


def _personalize(db: Session, c: Campaign, ws: Workspace, st: dict) -> int:
    from .engine import enqueue

    if _job_pending(db, ws.id, "personalize"):
        return 0
    ids = [i for (i,) in db.query(Lead.id).filter(
        Lead.workspace_id == ws.id, Lead.status.in_(("verified", "researched")),
        (Lead.research_error == "") | (Lead.research_error.is_(None))).limit(BATCH)]
    if ids:
        enqueue(db, "personalize", ws.id, lead_ids=ids, instructions=c.personalization_prompt or "")
        _log(st, f"Queued research + AI openers for {len(ids)} lead(s)")
    return len(ids)


def _enrol(db: Session, c: Campaign, ws: Workspace, cfg: dict, st: dict) -> dict:
    from .engine import add_leads_to_campaign, launch_campaign

    today = utcnow().date().isoformat()
    if st.get("day") != today:
        st["day"], st["added_today"] = today, 0
    room = cfg["max_new_per_day"] - int(st.get("added_today") or 0)
    if room <= 0:
        return {"added": 0, "waiting_review": 0}
    in_any = db.query(CampaignLead.lead_id)
    q = db.query(Lead).filter(Lead.workspace_id == ws.id, Lead.status == "personalized",
                              Lead.quality_score == 100, Lead.icp_score >= cfg["min_icp"], ~Lead.id.in_(in_any))
    if cfg["require_signal"]:
        q = q.filter(Lead.signal_score > 0)
    # strongest "why now" first, then best fit
    q = q.order_by(Lead.signal_score.desc().nullslast(), Lead.icp_score.desc())
    ids = [l.id for l in q.limit(room)]
    waiting = db.query(func.count(Lead.id)).filter(Lead.workspace_id == ws.id, Lead.status == "personalized",
                                                   Lead.quality_score < 100).scalar() or 0
    if not ids:
        return {"added": 0, "waiting_review": waiting}
    stats = add_leads_to_campaign(db, c, ids)
    added = stats.get("added", 0)
    if added:
        res = launch_campaign(db, c, ws, "autopilot")
        st["added_today"] = int(st.get("added_today") or 0) + added
        st["added_total"] = int(st.get("added_total") or 0) + added
        _log(st, f"Enrolled {added} lead(s) and started their sequence ({res['launched']} scheduled)"
                 + (f"; {waiting} flagged opener(s) wait for review" if waiting else ""))
    return {"added": added, "waiting_review": waiting}


def _with_booking_link(text: str, ws: Workspace) -> str:
    text = (text or "").strip()
    if ws.booking_url and ws.booking_url not in text:
        text += f"\n\nIf it's easier, grab any time that suits you here: {ws.booking_url}"
    sig = ws.signature or f"{ws.sender_name}\n{ws.company_name}".strip()
    if sig and sig.splitlines()[0] not in text:
        text += f"\n\n{sig}"
    return text


def _auto_reply(db: Session, c: Campaign, ws: Workspace, cfg: dict, st: dict) -> int:
    if c.provider != "native":
        return 0  # Instantly/Smartlead replies are answered inside those tools
    cutoff = utcnow() - timedelta(minutes=cfg["reply_delay_minutes"])
    replies = db.query(Reply).filter(Reply.workspace_id == ws.id, Reply.campaign_id == c.id,
                                     Reply.label == "interested", Reply.handled.is_(False),
                                     Reply.confidence >= cfg["min_confidence"], Reply.received_at <= cutoff,
                                     Reply.lead_id.isnot(None)).limit(20).all()
    sent = 0
    for r in replies:
        lead = db.get(Lead, r.lead_id)
        if not lead or is_suppressed(db, ws.id, lead.email):
            continue
        draft = (r.suggested_response or "").strip()
        if not draft:
            if not ws.booking_url:
                continue  # nothing useful to say without the AI draft or a booking link
            draft = f"Hi {lead.first_name or 'there'},\n\nThanks for getting back to me - glad this is relevant."
        last = (db.query(Message).filter(Message.lead_id == lead.id, Message.campaign_id == c.id,
                                         Message.status == "sent").order_by(Message.sent_at.desc()).first())
        inbox = db.get(Inbox, last.inbox_id) if last and last.inbox_id else None
        if not inbox or not inbox.is_active:
            continue
        subject = f"Re: {(r.subject or last.subject).removeprefix('Re: ').removeprefix('RE: ')}"
        body = _with_booking_link(draft, ws)
        msg = build_message(inbox, lead.email, subject, body, unsubscribe_url(ws.id, lead.id),
                            in_reply_to=last.message_id)
        try:
            mid = send_smtp(inbox, msg)
        except SendError as e:
            _log(st, f"Auto-reply to {lead.email} failed: {e}")
            continue
        db.add(Message(workspace_id=ws.id, campaign_id=c.id, lead_id=lead.id, step_number=0, inbox_id=inbox.id,
                       to_email=lead.email, from_email=inbox.email, subject=subject, body=body, message_id=mid))
        r.handled = True
        for t in db.query(Task).filter(Task.lead_id == lead.id, Task.task_type == "reply", Task.status == "open"):
            t.status, t.notes = "done", f"Answered by autopilot:\n\n{body}"
            t.completed_at = utcnow()
        db.add(Event(workspace_id=ws.id, lead_id=lead.id, campaign_id=c.id, event_type="auto_reply",
                     meta={"reply_id": r.id}))
        integrations.slack_notify(ws, f":robot_face: Autopilot answered {lead.first_name} ({lead.company}) "
                                      f"with your booking link.")
        st["auto_replies_total"] = int(st.get("auto_replies_total") or 0) + 1
        _log(st, f"Answered interested reply from {lead.first_name or lead.email} ({lead.company}) with the booking link")
        sent += 1
    return sent


def _digest(db: Session, c: Campaign, ws: Workspace, st: dict) -> bool:
    now = utcnow()
    today = now.date().isoformat()
    if st.get("digest_day") == today or now.hour < 7:
        return False
    st["digest_day"] = today
    s = analytics.campaign_stats(db, c.id)
    since = now - timedelta(days=1)
    replies_24h = db.query(Reply).filter(Reply.campaign_id == c.id, Reply.received_at >= since,
                                         Reply.label.in_(analytics.HUMAN_LABELS)).count()
    sent_24h = db.query(Message).filter(Message.campaign_id == c.id, Message.sent_at >= since,
                                        Message.step_number > 0).count()
    text = (f":sunrise: *{c.name}* daily autopilot report\n"
            f"Last 24h: {sent_24h} emails sent, {replies_24h} replies\n"
            f"All time: {s['contacted']} contacted, {s['reply_rate']}% reply rate, {s['interested']} interested, "
            f"{s['meetings']} meetings\n"
            f"Autopilot so far: {st.get('added_total', 0)} leads enrolled, {st.get('auto_replies_total', 0)} hot leads answered\n"
            f"{settings.dashboard_url}/campaigns/{c.id}")
    integrations.slack_notify(ws, text)
    _log(st, "Sent the daily report to Slack")
    return True


# ------------------------------------------------------------------ entry points
def run_campaign(db: Session, c: Campaign, force: bool = False) -> dict:
    cfg = config(c)
    st = state(c)
    ws = db.get(Workspace, c.workspace_id)
    result: dict = {"ran": False}
    if not cfg["enabled"] and not force:
        return result
    problems = blockers(db, c, ws)
    if problems:
        if st.get("blocked") != problems:
            _log(st, "Waiting: " + " / ".join(problems))
        st["blocked"] = problems
        c.autopilot = {**cfg, "state": st}
        db.commit()
        return {"ran": False, "blocked": problems}
    st["blocked"] = []
    try:
        result = {"ran": True}
        if cfg["verify"]:
            result["verify_queued"] = _verify(db, ws, st)
        if cfg["personalize"]:
            result["personalize_queued"] = _personalize(db, c, ws, st)
        if cfg["auto_add"]:
            result.update(_enrol(db, c, ws, cfg, st))
        if cfg["auto_reply"]:
            result["auto_replies"] = _auto_reply(db, c, ws, cfg, st)
        if cfg["digest"]:
            result["digest"] = _digest(db, c, ws, st)
    except Exception as e:  # one bad campaign must not stop the others
        log.exception("autopilot failed for campaign %s", c.id)
        db.rollback()
        c = db.get(Campaign, c.id)
        _log(st, f"Error: {e}"[:300])
        result["error"] = str(e)
    st["last_run"] = utcnow().isoformat(timespec="seconds")
    c.autopilot = {**config(c), "state": st}
    db.commit()
    return result


def tick(db: Session) -> dict:
    out = {}
    for c in db.query(Campaign).filter(Campaign.status == "active").all():
        if config(c)["enabled"]:
            out[c.id] = run_campaign(db, c)
    return out
