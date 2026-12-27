from datetime import timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import CampaignLead, Event, Meeting, Message, Reply, utcnow

HUMAN_LABELS = ("interested", "not_now", "not_interested", "unsubscribe", "wrong_person", "other")


def _rate(n: int, d: int) -> float:
    return round(100 * n / d, 1) if d else 0.0


def campaign_stats(db: Session, campaign_id: int | None = None, workspace_id: int | None = None) -> dict:
    def scope(q, model):
        if campaign_id is not None:
            q = q.filter(model.campaign_id == campaign_id)
        if workspace_id is not None:
            q = q.filter(model.workspace_id == workspace_id)
        return q

    msgs = scope(db.query(Message), Message)
    sent = msgs.filter(Message.status.in_(("sent", "bounced"))).count()
    contacted = msgs.with_entities(func.count(func.distinct(Message.lead_id))).scalar() or 0
    opened = msgs.filter(Message.opened_at.isnot(None)).with_entities(func.count(func.distinct(Message.lead_id))).scalar() or 0
    clicked = msgs.filter(Message.clicked_at.isnot(None)).with_entities(func.count(func.distinct(Message.lead_id))).scalar() or 0
    bounced = msgs.filter(Message.status == "bounced").count()
    replies = scope(db.query(Reply), Reply)
    replied = replies.filter(Reply.label.in_(HUMAN_LABELS)).with_entities(func.count(func.distinct(Reply.lead_id))).scalar() or 0
    interested = replies.filter(Reply.label == "interested").with_entities(func.count(func.distinct(Reply.lead_id))).scalar() or 0
    unsub = scope(db.query(Event), Event).filter(Event.event_type == "unsubscribe").count()
    meetings = scope(db.query(Meeting), Meeting).count()
    stats = {
        "sent": sent, "contacted": contacted, "opened": opened, "clicked": clicked, "replied": replied,
        "interested": interested, "bounced": bounced, "unsubscribed": unsub, "meetings": meetings,
        "open_rate": _rate(opened, contacted), "reply_rate": _rate(replied, contacted),
        "interested_rate": _rate(interested, contacted), "bounce_rate": _rate(bounced, sent),
        "meeting_rate": _rate(meetings, contacted),
    }
    if campaign_id is not None:
        rows = db.query(CampaignLead.status, func.count(CampaignLead.id)).filter(
            CampaignLead.campaign_id == campaign_id).group_by(CampaignLead.status)
        stats["leads_by_status"] = dict(rows)
    return stats


def step_stats(db: Session, campaign_id: int) -> list[dict]:
    rows = (db.query(Message.step_number, func.count(Message.id)).filter(Message.campaign_id == campaign_id)
            .group_by(Message.step_number).order_by(Message.step_number).all())
    # attribute each reply to the last step sent before it
    out = []
    for step, sent in rows:
        out.append({"step": step, "sent": sent})
    return out


def ab_stats(db: Session, campaign_id: int) -> list[dict]:
    out = []
    for variant in ("A", "B"):
        lead_ids = [lid for (lid,) in db.query(CampaignLead.lead_id).filter(
            CampaignLead.campaign_id == campaign_id, CampaignLead.variant == variant)]
        if not lead_ids:
            continue
        contacted = db.query(func.count(func.distinct(Message.lead_id))).filter(
            Message.campaign_id == campaign_id, Message.lead_id.in_(lead_ids)).scalar() or 0
        replied = db.query(func.count(func.distinct(Reply.lead_id))).filter(
            Reply.campaign_id == campaign_id, Reply.lead_id.in_(lead_ids), Reply.label.in_(HUMAN_LABELS)).scalar() or 0
        interested = db.query(func.count(func.distinct(Reply.lead_id))).filter(
            Reply.campaign_id == campaign_id, Reply.lead_id.in_(lead_ids), Reply.label == "interested").scalar() or 0
        out.append({"variant": variant, "leads": len(lead_ids), "contacted": contacted, "replied": replied,
                    "interested": interested, "reply_rate": _rate(replied, contacted)})
    if len(out) == 2 and min(o["contacted"] for o in out) >= 100:
        a, b = out
        winner = max(out, key=lambda o: o["reply_rate"])
        if abs(a["reply_rate"] - b["reply_rate"]) >= 1.0:
            winner["winner"] = True
    return out


def daily(db: Session, workspace_id: int, campaign_id: int | None = None, days: int = 30) -> list[dict]:
    since = utcnow() - timedelta(days=days)
    sq = db.query(func.date(Message.sent_at), func.count(Message.id)).filter(
        Message.workspace_id == workspace_id, Message.sent_at >= since)
    rq = db.query(func.date(Reply.received_at), func.count(Reply.id)).filter(
        Reply.workspace_id == workspace_id, Reply.received_at >= since, Reply.label.in_(HUMAN_LABELS))
    iq = db.query(func.date(Reply.received_at), func.count(Reply.id)).filter(
        Reply.workspace_id == workspace_id, Reply.received_at >= since, Reply.label == "interested")
    if campaign_id:
        sq, rq, iq = (sq.filter(Message.campaign_id == campaign_id), rq.filter(Reply.campaign_id == campaign_id),
                      iq.filter(Reply.campaign_id == campaign_id))
    sent = {str(d): n for d, n in sq.group_by(func.date(Message.sent_at))}
    replied = {str(d): n for d, n in rq.group_by(func.date(Reply.received_at))}
    interested = {str(d): n for d, n in iq.group_by(func.date(Reply.received_at))}
    out = []
    for i in range(days, -1, -1):
        d = str((utcnow() - timedelta(days=i)).date())
        out.append({"date": d, "sent": sent.get(d, 0), "replied": replied.get(d, 0), "interested": interested.get(d, 0)})
    return out
