"""Auth, workspaces, settings/integrations, jobs, audit log."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import audit, current_user, current_workspace
from ..models import AuditLog, Job, User, Workspace
from ..schemas import LoginIn, WorkspaceIn, WorkspaceOut
from ..security import create_access_token, verify_password
from ..services import integrations, portal
from ..services.compliance import launch_blockers
from ..services.secrets import SECRET_NAMES, is_dry_run, secret_status, set_secret

router = APIRouter(prefix="/api")


@router.post("/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email.lower().strip()).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password")
    return {"access_token": create_access_token(user.email), "user": {"email": user.email, "name": user.name}}


@router.get("/auth/me")
def me(user: User = Depends(current_user)):
    return {"email": user.email, "name": user.name, "is_admin": user.is_admin, "dry_run": is_dry_run()}


# ---------- workspaces ----------
@router.get("/workspaces", response_model=list[WorkspaceOut])
def list_workspaces(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return db.query(Workspace).order_by(Workspace.id).all()


@router.post("/workspaces", response_model=WorkspaceOut)
def create_workspace(body: WorkspaceIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    ws = Workspace(name=body.name or "New workspace")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(ws, k, v)
    db.add(ws)
    db.commit()
    audit(db, "workspace.create", ws.id, user.email, "workspace", ws.id)
    db.commit()
    return ws


@router.get("/workspace", response_model=WorkspaceOut)
def get_workspace(ws: Workspace = Depends(current_workspace)):
    return ws


@router.patch("/workspace", response_model=WorkspaceOut)
def update_workspace(body: WorkspaceIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
                     user: User = Depends(current_user)):
    for k, v in body.model_dump(exclude_unset=True).items():
        if k == "options":
            # merge, so a page holding an old copy can't wipe keys it doesn't know about (e.g. portal settings)
            v = {**(ws.options or {}), **{ok: ov for ok, ov in (v or {}).items() if ok != "portal"}}
        setattr(ws, k, v)
    audit(db, "workspace.update", ws.id, user.email, "workspace", ws.id, fields=list(body.model_dump(exclude_unset=True)))
    db.commit()
    return ws


# ---------------- client portal ----------------
def _portal_out(ws: Workspace) -> dict:
    from ..config import get_settings

    p = portal.settings(ws)
    base = get_settings().dashboard_url.rstrip("/")
    return {**p, "url": f"{base}/portal/{p['token']}" if p["enabled"] and p["token"] else ""}


@router.get("/workspace/portal")
def get_portal(ws: Workspace = Depends(current_workspace)):
    return _portal_out(ws)


@router.put("/workspace/portal")
def put_portal(body: dict, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
               user: User = Depends(current_user)):
    portal.save_settings(ws, body, regenerate=bool(body.get("regenerate")))
    audit(db, "portal.update", ws.id, user.email, "workspace", ws.id,
          enabled=portal.settings(ws)["enabled"], regenerated=bool(body.get("regenerate")))
    db.commit()
    return _portal_out(ws)


@router.get("/workspace/readiness")
def readiness(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    """Checklist shown on the dashboard: what's still missing before you can send."""
    from ..models import Domain, Inbox

    status = secret_status(ws)
    domains = db.query(Domain).filter(Domain.workspace_id == ws.id).all()
    inboxes = db.query(Inbox).filter(Inbox.workspace_id == ws.id, Inbox.is_active.is_(True)).count()
    items = [
        {"key": "compliance", "label": "Sender name, company and postal address set", "ok": not launch_blockers(ws)},
        {"key": "offer", "label": "Offer and ideal customer profile described", "ok": bool(ws.offer and ws.icp_description)},
        {"key": "ai", "label": "AI key connected (Claude or OpenAI)",
         "ok": status["anthropic_api_key"] or status["openai_api_key"]},
        {"key": "verifier", "label": "Email verifier connected (ZeroBounce/NeverBounce)",
         "ok": status["zerobounce_api_key"] or status["neverbounce_api_key"]},
        {"key": "sender", "label": "Sending set up (inboxes, Instantly or Smartlead)",
         "ok": inboxes > 0 or status["instantly_api_key"] or status["smartlead_api_key"]},
        {"key": "domains", "label": "Secondary sending domain(s) pass SPF/DKIM/DMARC",
         "ok": bool(domains) and all(d.spf_ok and d.dkim_ok and d.dmarc_ok and not d.is_primary_domain for d in domains)},
        {"key": "crm", "label": "HubSpot connected (optional)", "ok": status["hubspot_token"], "optional": True},
        {"key": "slack", "label": "Slack alerts connected (optional)", "ok": status["slack_webhook_url"], "optional": True},
        {"key": "booking", "label": "Booking link set (optional)", "ok": bool(ws.booking_url), "optional": True},
    ]
    return {"dry_run": is_dry_run(), "items": items}


# ---------- integrations ----------
@router.get("/integrations")
def get_integrations(ws: Workspace = Depends(current_workspace)):
    return {"configured": secret_status(ws), "dry_run": is_dry_run()}


@router.put("/integrations")
def put_integrations(body: dict[str, str], ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db),
                     user: User = Depends(current_user)):
    unknown = set(body) - set(SECRET_NAMES)
    if unknown:
        raise HTTPException(400, f"Unknown integration keys: {sorted(unknown)}")
    for name, value in body.items():
        set_secret(ws, name, value.strip())
    audit(db, "integrations.update", ws.id, user.email, "workspace", ws.id, keys=sorted(body))
    db.commit()
    return {"configured": secret_status(ws)}


@router.post("/integrations/test-slack")
def test_slack(ws: Workspace = Depends(current_workspace)):
    ok = integrations.slack_notify(ws, ":wave: Test alert from your AI Cold Outreach System")
    return {"ok": ok, "note": "dry-run mode: nothing was sent" if is_dry_run() else ""}


# ---------- jobs + audit ----------
def job_dict(j: Job) -> dict:
    return {"id": j.id, "job_type": j.job_type, "status": j.status, "progress": j.progress, "total": j.total,
            "result": j.result, "error": j.error, "created_at": j.created_at, "finished_at": j.finished_at}


@router.get("/jobs")
def list_jobs(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    jobs = db.query(Job).filter(Job.workspace_id == ws.id).order_by(Job.id.desc()).limit(50).all()
    return [job_dict(j) for j in jobs]


@router.get("/jobs/{job_id}")
def get_job(job_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job or job.workspace_id != ws.id:
        raise HTTPException(404, "Job not found")
    return job_dict(job)


@router.get("/audit")
def audit_log(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    rows = db.query(AuditLog).filter(AuditLog.workspace_id == ws.id).order_by(AuditLog.id.desc()).limit(200).all()
    return [{"id": r.id, "actor": r.actor, "action": r.action, "entity": r.entity, "entity_id": r.entity_id,
             "details": r.details, "created_at": r.created_at} for r in rows]
