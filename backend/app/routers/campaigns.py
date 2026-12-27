import random

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import audit, current_user, current_workspace
from ..models import Campaign, CampaignLead, Lead, SequenceStep, User, Workspace, utcnow
from ..schemas import CampaignIn, CampaignOut, LeadOut, StepIn
from ..services import analytics, engine
from ..services.compliance import launch_blockers
from ..services.personalize import personalize_lead
from ..services.platforms import PlatformError
from ..services.templating import lead_variables, missing_variables, spam_check

router = APIRouter(prefix="/api/campaigns", tags=["campaigns"])
EDITABLE = ("draft", "review", "approved", "paused")


def _campaign(db: Session, ws: Workspace, cid: int) -> Campaign:
    c = db.get(Campaign, cid)
    if not c or c.workspace_id != ws.id:
        raise HTTPException(404, "Campaign not found")
    return c


@router.get("")
def list_campaigns(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    out = []
    for c in db.query(Campaign).filter(Campaign.workspace_id == ws.id).order_by(Campaign.id.desc()):
        data = CampaignOut.model_validate(c).model_dump()
        data["stats"] = analytics.campaign_stats(db, c.id)
        out.append(data)
    return out


@router.post("", response_model=CampaignOut)
def create_campaign(body: CampaignIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    c = Campaign(workspace_id=ws.id, name=body.name or "New campaign")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(c, k, v)
    engine.create_default_steps(c)
    db.add(c)
    db.commit()
    audit(db, "campaign.create", ws.id, user.email, "campaign", c.id)
    db.commit()
    return c


@router.get("/{cid}", response_model=CampaignOut)
def get_campaign(cid: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return _campaign(db, ws, cid)


@router.patch("/{cid}", response_model=CampaignOut)
def update_campaign(cid: int, body: CampaignIn, ws: Workspace = Depends(current_workspace),
                    db: Session = Depends(get_db)):
    c = _campaign(db, ws, cid)
    data = body.model_dump(exclude_unset=True)
    if c.status == "active" and set(data) - {"name", "daily_cap_per_inbox", "inbox_ids"}:
        raise HTTPException(400, "Pause the campaign before changing these settings")
    for k, v in data.items():
        setattr(c, k, v)
    db.commit()
    return c


@router.delete("/{cid}")
def delete_campaign(cid: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    c = _campaign(db, ws, cid)
    if c.status == "active":
        raise HTTPException(400, "Pause the campaign first")
    db.query(CampaignLead).filter(CampaignLead.campaign_id == c.id).delete()
    db.delete(c)
    audit(db, "campaign.delete", ws.id, user.email, "campaign", cid)
    db.commit()
    return {"ok": True}


@router.put("/{cid}/steps", response_model=CampaignOut)
def put_steps(cid: int, steps: list[StepIn], ws: Workspace = Depends(current_workspace),
              db: Session = Depends(get_db)):
    c = _campaign(db, ws, cid)
    if c.status not in EDITABLE:
        raise HTTPException(400, "Pause the campaign before editing the sequence")
    if not steps or steps[0].step_type != "email":
        raise HTTPException(400, "The first step must be an email")
    if c.external_id:
        raise HTTPException(400, "This campaign was already pushed to the sending platform - duplicate it to change steps")
    ordered = sorted(steps, key=lambda s: s.day_offset)
    for i, s in enumerate(ordered, 1):
        s.step_number = i
    c.steps = [SequenceStep(**s.model_dump()) for s in ordered]
    if c.status == "approved":
        c.status = "review"  # copy changed -> needs approval again
    db.commit()
    return c


@router.post("/{cid}/duplicate", response_model=CampaignOut)
def duplicate(cid: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    c = _campaign(db, ws, cid)
    copy = Campaign(workspace_id=ws.id, name=f"{c.name} (copy)", provider=c.provider,
                    personalization_prompt=c.personalization_prompt, daily_cap_per_inbox=c.daily_cap_per_inbox,
                    send_window_start=c.send_window_start, send_window_end=c.send_window_end, timezone=c.timezone,
                    send_days=c.send_days, stop_on_company_reply=c.stop_on_company_reply, track_opens=c.track_opens,
                    track_clicks=c.track_clicks, inbox_ids=c.inbox_ids)
    copy.steps = [SequenceStep(step_number=s.step_number, day_offset=s.day_offset, step_type=s.step_type,
                               subject_a=s.subject_a, subject_b=s.subject_b, body=s.body, same_thread=s.same_thread)
                  for s in c.steps]
    db.add(copy)
    db.commit()
    return copy


class AddLeadsIn(BaseModel):
    lead_ids: list[int] = []
    all_personalized: bool = False
    min_icp: int | None = None
    min_signal: int | None = None  # only leads showing buying signals (hiring, funding, launch...)


@router.post("/{cid}/leads")
def add_leads(cid: int, body: AddLeadsIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    c = _campaign(db, ws, cid)
    ids = body.lead_ids
    if body.all_personalized:
        q = db.query(Lead.id).filter(Lead.workspace_id == ws.id, Lead.status == "personalized")
        if body.min_icp is not None:
            q = q.filter(Lead.icp_score >= body.min_icp)
        if body.min_signal is not None:
            q = q.filter(Lead.signal_score >= body.min_signal)
        ids = [i for (i,) in q]
    return engine.add_leads_to_campaign(db, c, ids)


@router.get("/{cid}/leads")
def campaign_leads(cid: int, status: str | None = None, ws: Workspace = Depends(current_workspace),
                   db: Session = Depends(get_db)):
    _campaign(db, ws, cid)
    q = db.query(CampaignLead).filter(CampaignLead.campaign_id == cid)
    if status:
        q = q.filter(CampaignLead.status == status)
    return [{"id": cl.id, "lead_id": cl.lead_id, "email": cl.lead.email,
             "name": f"{cl.lead.first_name} {cl.lead.last_name}".strip(), "company": cl.lead.company,
             "status": cl.status, "current_step": cl.current_step, "next_send_at": cl.next_send_at,
             "variant": cl.variant, "stop_reason": cl.stop_reason} for cl in q.order_by(CampaignLead.id).limit(2000)]


@router.delete("/{cid}/leads/{lead_id}")
def remove_lead(cid: int, lead_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    _campaign(db, ws, cid)
    cl = db.query(CampaignLead).filter(CampaignLead.campaign_id == cid, CampaignLead.lead_id == lead_id).first()
    if cl:
        cl.status, cl.stop_reason, cl.next_send_at = "stopped", "removed manually", None
        db.commit()
    return {"ok": True}


# ---------- review & approve ----------
@router.post("/{cid}/review/sample")
def new_sample(cid: int, size: int = 20, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    c = _campaign(db, ws, cid)
    if not db.query(CampaignLead).filter(CampaignLead.campaign_id == cid).count():
        raise HTTPException(400, "Add leads to the campaign first")
    return {"sample": engine.pick_review_sample(db, c, size)}


@router.get("/{cid}/review")
def review(cid: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    """The human review page: N random leads with their fully-rendered emails and quality checks."""
    c = _campaign(db, ws, cid)
    if not c.review_sample_ids:
        if not db.query(CampaignLead).filter(CampaignLead.campaign_id == cid).count():
            return {"campaign_status": c.status, "items": [], "summary": {}, "blockers": launch_blockers(ws)}
        engine.pick_review_sample(db, c)
    leads = db.query(Lead).filter(Lead.id.in_(c.review_sample_ids)).all()
    variants = {cl.lead_id: cl.variant for cl in db.query(CampaignLead).filter(CampaignLead.campaign_id == cid)}
    items = []
    for lead in leads:
        emails = engine.preview_for_lead(c, lead, ws, variants.get(lead.id, "A"))
        values = lead_variables(lead, ws, c)
        missing = sorted({v for s in c.steps for v in missing_variables(s.body + s.subject_a, values)})
        spam = spam_check(emails[0]["body"]) if emails else {"score": 100, "warnings": []}
        items.append({"lead": LeadOut.model_validate(lead), "emails": emails, "missing_variables": missing,
                      "spam": spam})
    # campaign-wide quality summary
    q = db.query(Lead).join(CampaignLead, CampaignLead.lead_id == Lead.id).filter(CampaignLead.campaign_id == cid)
    summary = {
        "total_leads": q.count(),
        "not_personalized": q.filter(Lead.personal_line == "").count(),
        "flagged": q.filter(Lead.quality_score < 100).count(),
        "avg_icp": round(q.with_entities(func.avg(Lead.icp_score)).scalar() or 0),
    }
    return {"campaign_status": c.status, "items": items, "summary": summary, "blockers": launch_blockers(ws)}


class RegenerateIn(BaseModel):
    instructions: str
    lead_ids: list[int] = []  # empty = the current review sample
    apply_to_all: bool = False


@router.post("/{cid}/review/regenerate")
def regenerate(cid: int, body: RegenerateIn, ws: Workspace = Depends(current_workspace),
               db: Session = Depends(get_db)):
    """Edit the prompt and regenerate. Runs inline for the sample; queues a job for the whole campaign."""
    c = _campaign(db, ws, cid)
    c.personalization_prompt = body.instructions
    if body.apply_to_all:
        ids = [cl.lead_id for cl in db.query(CampaignLead).filter(CampaignLead.campaign_id == cid)]
        db.commit()
        from .core import job_dict

        return {"job": job_dict(engine.enqueue(db, "personalize", ws.id, lead_ids=ids,
                                               instructions=body.instructions))}
    ids = body.lead_ids or c.review_sample_ids
    errors = 0
    for lead in db.query(Lead).filter(Lead.id.in_(ids), Lead.workspace_id == ws.id):
        try:
            personalize_lead(lead, ws, body.instructions)
        except Exception:
            errors += 1
    if c.status == "approved":
        c.status = "review"
    db.commit()
    return {"regenerated": len(ids) - errors, "errors": errors}


@router.post("/{cid}/approve", response_model=CampaignOut)
def approve(cid: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
            user: User = Depends(current_user)):
    c = _campaign(db, ws, cid)
    blockers = launch_blockers(ws)
    if blockers:
        raise HTTPException(400, " / ".join(blockers))
    if not c.review_sample_ids:
        raise HTTPException(400, "Review a sample of emails before approving")
    c.status, c.approved_at, c.approved_by = "approved", utcnow(), user.email
    audit(db, "campaign.approve", ws.id, user.email, "campaign", c.id, sample=len(c.review_sample_ids))
    db.commit()
    return c


@router.post("/{cid}/launch")
def launch(cid: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
           user: User = Depends(current_user)):
    c = _campaign(db, ws, cid)
    if c.status not in ("approved", "active", "paused"):
        raise HTTPException(400, "A human must review and approve the campaign before launch")
    if blockers := launch_blockers(ws):
        raise HTTPException(400, " / ".join(blockers))
    try:
        return engine.launch_campaign(db, c, ws, user.email)
    except (PlatformError, ValueError) as e:
        db.rollback()
        raise HTTPException(400, str(e))


@router.post("/{cid}/pause", response_model=CampaignOut)
def pause(cid: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
          user: User = Depends(current_user)):
    c = _campaign(db, ws, cid)
    engine.set_campaign_paused(db, c, ws, True, f"paused by {user.email}")
    return c


@router.post("/{cid}/resume", response_model=CampaignOut)
def resume(cid: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    c = _campaign(db, ws, cid)
    if c.status != "paused":
        raise HTTPException(400, "Campaign is not paused")
    engine.set_campaign_paused(db, c, ws, False)
    return c


@router.get("/{cid}/preview/{lead_id}")
def preview(cid: int, lead_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    c = _campaign(db, ws, cid)
    lead = db.get(Lead, lead_id)
    if not lead or lead.workspace_id != ws.id:
        raise HTTPException(404, "Lead not found")
    return {"A": engine.preview_for_lead(c, lead, ws, "A"), "B": engine.preview_for_lead(c, lead, ws, "B")}


class SpamIn(BaseModel):
    text: str


@router.post("/spam-check")
def spam(body: SpamIn, _: User = Depends(current_user)):
    return spam_check(body.text)


@router.get("/{cid}/analytics")
def campaign_analytics(cid: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    _campaign(db, ws, cid)
    return {"stats": analytics.campaign_stats(db, cid), "steps": analytics.step_stats(db, cid),
            "ab": analytics.ab_stats(db, cid), "daily": analytics.daily(db, ws.id, cid)}


@router.get("/{cid}/random-lead")
def random_lead(cid: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    _campaign(db, ws, cid)
    ids = [i for (i,) in db.query(CampaignLead.lead_id).filter(CampaignLead.campaign_id == cid)]
    return {"lead_id": random.choice(ids) if ids else None}


# ---------------- autopilot ----------------
def _autopilot_out(db: Session, c: Campaign, ws: Workspace) -> dict:
    from ..services import autopilot

    return {"config": autopilot.config(c), "state": autopilot.state(c), "blockers": autopilot.blockers(db, c, ws),
            "provider": c.provider}


@router.get("/{cid}/autopilot")
def get_autopilot(cid: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return _autopilot_out(db, _campaign(db, ws, cid), ws)


@router.put("/{cid}/autopilot")
def put_autopilot(cid: int, body: dict, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
                  user: User = Depends(current_user)):
    from ..services import autopilot

    c = _campaign(db, ws, cid)
    cfg = autopilot.save_config(c, body)
    audit(db, "autopilot.update", ws.id, user.email, "campaign", c.id, **cfg)
    db.commit()
    return _autopilot_out(db, c, ws)


@router.post("/{cid}/autopilot/run")
def run_autopilot(cid: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    from ..services import autopilot

    c = _campaign(db, ws, cid)
    result = autopilot.run_campaign(db, c, force=True)
    return {"result": result, **_autopilot_out(db, db.get(Campaign, cid), ws)}
