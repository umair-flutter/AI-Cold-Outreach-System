import csv
import io

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import audit, current_user, current_workspace
from ..models import CampaignLead, Event, Lead, Message, Reply, User, Workspace
from ..schemas import LeadIn, LeadOut, LeadPatch
from ..services import engine
from ..services.compliance import add_to_dnc
from ..services.integrations import IntegrationError, apollo_search
from .core import job_dict

router = APIRouter(prefix="/api/leads", tags=["leads"])
MAX_CSV_BYTES = 10 * 1024 * 1024


def _lead(db: Session, ws: Workspace, lead_id: int) -> Lead:
    lead = db.get(Lead, lead_id)
    if not lead or lead.workspace_id != ws.id:
        raise HTTPException(404, "Lead not found")
    return lead


@router.get("")
def list_leads(
    status: str | None = None, q: str | None = None, min_icp: int | None = None, flagged: bool | None = None,
    min_signal: int | None = None,
    page: int = Query(1, ge=1), per_page: int = Query(50, ge=1, le=500),
    ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
):
    query = db.query(Lead).filter(Lead.workspace_id == ws.id)
    if status:
        query = query.filter(Lead.status.in_(status.split(",")))
    if q:
        like = f"%{q.lower()}%"
        query = query.filter(or_(func.lower(Lead.email).like(like), func.lower(Lead.company).like(like),
                                 func.lower(Lead.first_name).like(like), func.lower(Lead.last_name).like(like)))
    if min_icp is not None:
        query = query.filter(Lead.icp_score >= min_icp)
    if flagged:
        query = query.filter(Lead.quality_score < 100)
    if min_signal is not None:
        query = query.filter(Lead.signal_score >= min_signal)
    total = query.count()
    rows = query.order_by(Lead.id.desc()).offset((page - 1) * per_page).limit(per_page).all()
    counts = dict(db.query(Lead.status, func.count(Lead.id)).filter(Lead.workspace_id == ws.id).group_by(Lead.status))
    with_signals = db.query(func.count(Lead.id)).filter(Lead.workspace_id == ws.id, Lead.signal_score > 0).scalar() or 0
    return {"total": total, "page": page, "items": [LeadOut.model_validate(r) for r in rows], "status_counts": counts,
            "with_signals": with_signals}


@router.post("/import")
async def import_csv(
    file: UploadFile = File(...), tags: str = Form(""), auto_verify: bool = Form(True),
    ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db), user: User = Depends(current_user),
):
    raw = await file.read(MAX_CSV_BYTES + 1)
    if len(raw) > MAX_CSV_BYTES:
        raise HTTPException(413, "CSV too large (max 10 MB)")
    text = raw.decode("utf-8-sig", errors="ignore")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
    if not rows:
        raise HTTPException(400, "CSV is empty or has no header row")
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    stats = engine.import_leads(db, ws, rows, "csv", tag_list)
    job = engine.enqueue(db, "verify", ws.id) if auto_verify and stats.get("created") else None
    return {"stats": stats, "verify_job": job_dict(job) if job else None}


class ApolloIn(BaseModel):
    person_titles: list[str] = []
    person_locations: list[str] = []
    organization_num_employees_ranges: list[str] = []
    q_keywords: str = ""
    page: int = 1
    per_page: int = 25
    auto_verify: bool = True


@router.post("/apollo")
def import_apollo(body: ApolloIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    filters = body.model_dump(exclude={"auto_verify"})
    try:
        people = apollo_search(ws, filters)
    except IntegrationError as e:
        raise HTTPException(400, str(e))
    stats = engine.import_leads(db, ws, people, "apollo")
    job = engine.enqueue(db, "verify", ws.id) if body.auto_verify and stats.get("created") else None
    return {"found": len(people), "stats": stats, "verify_job": job_dict(job) if job else None}


@router.post("", response_model=LeadOut)
def create_lead(body: LeadIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    stats = engine.import_leads(db, ws, [body.model_dump()], "manual")
    if not stats.get("created"):
        raise HTTPException(400, f"Lead not created: {stats}")
    return db.query(Lead).filter(Lead.workspace_id == ws.id, Lead.email == body.email.lower()).first()


class IdsIn(BaseModel):
    lead_ids: list[int] = []
    keep_risky: bool = False
    instructions: str = ""
    rescrape: bool = False


@router.post("/verify")
def verify(body: IdsIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return job_dict(engine.enqueue(db, "verify", ws.id, lead_ids=body.lead_ids, keep_risky=body.keep_risky))


@router.post("/personalize")
def personalize(body: IdsIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return job_dict(engine.enqueue(db, "personalize", ws.id, lead_ids=body.lead_ids,
                                   instructions=body.instructions, rescrape=body.rescrape))


@router.get("/export.csv")
def export_csv(status: str | None = None, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    query = db.query(Lead).filter(Lead.workspace_id == ws.id)
    if status:
        query = query.filter(Lead.status.in_(status.split(",")))
    cols = ["email", "first_name", "last_name", "title", "company", "website", "status", "verification_status",
            "personal_line", "pain_point", "icp_score", "quality_score", "source"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for lead in query.order_by(Lead.id):
        w.writerow([getattr(lead, c) for c in cols])
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=leads.csv"})


@router.get("/{lead_id}")
def get_lead(lead_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    lead = _lead(db, ws, lead_id)
    messages = db.query(Message).filter(Message.lead_id == lead.id).order_by(Message.sent_at).all()
    replies = db.query(Reply).filter(Reply.lead_id == lead.id).order_by(Reply.received_at).all()
    timeline = [{"type": "sent", "at": m.sent_at, "subject": m.subject, "body": m.body, "status": m.status,
                 "step": m.step_number} for m in messages]
    timeline += [{"type": "reply", "at": r.received_at, "subject": r.subject, "body": r.body, "label": r.label,
                  "summary": r.summary} for r in replies]
    timeline.sort(key=lambda x: x["at"])
    campaigns = [{"campaign_id": cl.campaign_id, "status": cl.status, "current_step": cl.current_step,
                  "stop_reason": cl.stop_reason}
                 for cl in db.query(CampaignLead).filter(CampaignLead.lead_id == lead.id)]
    return {"lead": LeadOut.model_validate(lead), "timeline": timeline, "campaigns": campaigns}


@router.patch("/{lead_id}", response_model=LeadOut)
def patch_lead(lead_id: int, body: LeadPatch, ws: Workspace = Depends(current_workspace),
               db: Session = Depends(get_db), user: User = Depends(current_user)):
    lead = _lead(db, ws, lead_id)
    data = body.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(lead, k, v)
    if "personal_line" in data:
        lead.quality_flags = [f for f in lead.quality_flags if f != "edited"] + ["edited by human"]
        lead.quality_score = 100
    audit(db, "lead.update", ws.id, user.email, "lead", lead.id, fields=list(data))
    db.commit()
    return lead


@router.get("/{lead_id}/gdpr-export")
def gdpr_export(lead_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    """GDPR Art. 15 subject access: everything we hold about this person."""
    lead = _lead(db, ws, lead_id)
    return {
        "lead": LeadOut.model_validate(lead).model_dump(mode="json"),
        "lawful_basis": lead.lawful_basis,
        "messages": [{"sent_at": str(m.sent_at), "subject": m.subject, "body": m.body}
                     for m in db.query(Message).filter(Message.lead_id == lead.id)],
        "replies": [{"received_at": str(r.received_at), "subject": r.subject, "body": r.body}
                    for r in db.query(Reply).filter(Reply.lead_id == lead.id)],
        "events": [{"type": e.event_type, "at": str(e.created_at)} for e in db.query(Event).filter(Event.lead_id == lead.id)],
    }


@router.delete("/{lead_id}")
def delete_lead(lead_id: int, erase: bool = False, ws: Workspace = Depends(current_workspace),
                db: Session = Depends(get_db), user: User = Depends(current_user)):
    """erase=true is GDPR Art. 17 erasure: wipes personal data and suppresses the address so it is
    never re-imported (a suppression entry is the minimum needed to honour the request)."""
    lead = _lead(db, ws, lead_id)
    if erase:
        add_to_dnc(db, ws.id, lead.email, "GDPR erasure request")
        db.query(Message).filter(Message.lead_id == lead.id).delete()
        db.query(Reply).filter(Reply.lead_id == lead.id).delete()
        db.query(Event).filter(Event.lead_id == lead.id).delete()
    db.query(CampaignLead).filter(CampaignLead.lead_id == lead.id).delete()
    audit(db, "lead.erase" if erase else "lead.delete", ws.id, user.email, "lead", lead.id)
    db.delete(lead)
    db.commit()
    return {"ok": True}
