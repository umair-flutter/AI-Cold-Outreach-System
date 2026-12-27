"""The core pipeline: import -> verify -> research -> personalise -> review -> launch -> send -> replies."""
import logging
import random
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import get_settings
from ..deps import audit
from ..models import (
    Campaign,
    CampaignLead,
    Event,
    Inbox,
    Job,
    Lead,
    Message,
    Reply,
    SequenceStep,
    Task,
    Workspace,
    utcnow,
)
from . import classifier, integrations, personalize, scraper, verifier
from .compliance import add_to_dnc, domain_from_url, email_domain, is_suppressed, normalize_email, normalize_website
from .mailer import SendError, build_message, send_smtp
from .platforms import Instantly, Smartlead, platform_for
from .templating import DEFAULT_SEQUENCE, render_email, tracking_token, unsubscribe_url

log = logging.getLogger(__name__)
settings = get_settings()

ACTIVE_CL = ("pending", "active")


# ============================================================ import
FIELD_ALIASES = {
    "email": ["email", "email address", "e-mail", "work email", "email_address"],
    "first_name": ["first_name", "first name", "firstname", "first"],
    "last_name": ["last_name", "last name", "lastname", "last", "surname"],
    "company": ["company", "company name", "company_name", "organization", "account name"],
    "website": ["website", "company website", "url", "domain", "company domain", "website url"],
    "title": ["title", "job title", "job_title", "position", "role"],
    "linkedin_url": ["linkedin", "linkedin url", "linkedin_url", "person linkedin url"],
    "country": ["country", "location"],
    "industry": ["industry"],
}


def map_row(row: dict) -> dict:
    lowered = {str(k).strip().lower(): (v or "").strip() if isinstance(v, str) else v for k, v in row.items()}
    out, used = {}, set()
    for field, aliases in FIELD_ALIASES.items():
        for a in aliases:
            if lowered.get(a):
                out[field] = lowered[a]
                used.add(a)
                break
    out["custom_fields"] = {k.replace(" ", "_"): v for k, v in lowered.items() if k not in used and v}
    if "full name" in lowered and not out.get("first_name"):
        parts = lowered["full name"].split(" ", 1)
        out["first_name"], out["last_name"] = parts[0], parts[1] if len(parts) > 1 else ""
    return out


def import_leads(db: Session, ws: Workspace, rows: list[dict], source: str = "csv", tags: list[str] | None = None) -> dict:
    stats = Counter()
    seen: set[str] = set()
    existing = {e for (e,) in db.query(Lead.email).filter(Lead.workspace_id == ws.id)}
    for raw in rows:
        row = map_row(raw) if source == "csv" else raw
        email = normalize_email(row.get("email", ""))
        if not email or "@" not in email:
            stats["missing_email"] += 1
            continue
        if email in seen or email in existing:
            stats["duplicates"] += 1
            continue
        seen.add(email)
        if is_suppressed(db, ws.id, email):
            stats["suppressed"] += 1
            continue
        website = normalize_website(row.get("website", "")) or f"https://{email_domain(email)}"
        db.add(Lead(
            workspace_id=ws.id, email=email,
            first_name=(row.get("first_name") or "").strip().title(),
            last_name=(row.get("last_name") or "").strip().title(),
            company=(row.get("company") or "").strip(), website=website, domain=domain_from_url(website),
            title=row.get("title") or "", linkedin_url=row.get("linkedin_url") or "",
            country=row.get("country") or "", industry=row.get("industry") or "",
            source=source, tags=tags or [], custom_fields=row.get("custom_fields") or {},
        ))
        stats["created"] += 1
    db.commit()
    audit(db, "leads.import", ws.id, entity="lead", source=source, **stats)
    db.commit()
    return dict(stats)


# ============================================================ jobs
def enqueue(db: Session, job_type: str, workspace_id: int | None, **payload) -> Job:
    job = Job(job_type=job_type, workspace_id=workspace_id, payload=payload)
    db.add(job)
    db.commit()
    return job


def run_verify(db: Session, job: Job) -> dict:
    ws = db.get(Workspace, job.workspace_id)
    q = db.query(Lead).filter(Lead.workspace_id == ws.id)
    q = q.filter(Lead.id.in_(job.payload["lead_ids"])) if job.payload.get("lead_ids") else q.filter(Lead.status == "new")
    leads = q.all()
    job.total = len(leads)
    counts = Counter()
    for i, lead in enumerate(leads, 1):
        res = verifier.verify_email(lead.email, ws)
        lead.verification_status, lead.verification_reason = res.status, res.reason[:255]
        keep_risky = job.payload.get("keep_risky", False)
        lead.status = "verified" if res.status == "valid" or (res.status == "risky" and keep_risky) else (
            "risky" if res.status == "risky" else "invalid")
        counts[lead.status] += 1
        job.progress = i
        if i % 20 == 0:
            db.commit()
    db.commit()
    return dict(counts)


def run_personalize(db: Session, job: Job) -> dict:
    """Research the website and write the opener for each lead."""
    ws = db.get(Workspace, job.workspace_id)
    instructions = job.payload.get("instructions", "")
    q = db.query(Lead).filter(Lead.workspace_id == ws.id)
    if job.payload.get("lead_ids"):
        q = q.filter(Lead.id.in_(job.payload["lead_ids"]))
    else:
        q = q.filter(Lead.status.in_(["verified", "researched"]))
    leads = q.all()
    job.total = len(leads)
    counts = Counter()
    research_cache: dict[str, dict] = {}  # several leads at one company -> scrape once
    for i, lead in enumerate(leads, 1):
        try:
            if not lead.research_text or job.payload.get("rescrape"):
                key = lead.domain or lead.website
                if key not in research_cache:
                    research_cache[key] = scraper.research_website_full(lead.website)
                res = research_cache[key]
                lead.research_text, lead.research_error = res["text"], ""
                lead.signals, lead.signal_score = res.get("signals", []), res.get("signal_score", 0)
                lead.tech_stack, lead.site_language = res.get("tech_stack", []), res.get("language", "")
                if lead.status in personalize.EARLY_STATUSES:
                    lead.status = "researched"
                if lead.signals:
                    counts["with_signals"] += 1
            personalize.personalize_lead(lead, ws, instructions)
            counts["personalized"] += 1
            if lead.quality_flags:
                counts["flagged"] += 1
        except scraper.ScrapeError as e:
            lead.research_error = str(e)[:500]
            counts["research_failed"] += 1
        except Exception as e:  # keep the batch going
            log.exception("personalize failed for lead %s", lead.id)
            lead.research_error = f"AI error: {e}"[:500]
            counts["ai_failed"] += 1
        job.progress = i
        db.commit()
    return dict(counts)


# ============================================================ campaigns
def create_default_steps(campaign: Campaign) -> None:
    campaign.steps = [SequenceStep(**s) for s in DEFAULT_SEQUENCE]


def add_leads_to_campaign(db: Session, campaign: Campaign, lead_ids: list[int]) -> dict:
    stats = Counter()
    existing = {lid for (lid,) in db.query(CampaignLead.lead_id).filter(CampaignLead.campaign_id == campaign.id)}
    # leads already running in ANOTHER active campaign are skipped (never double-email someone)
    busy = {lid for (lid,) in db.query(CampaignLead.lead_id).join(Campaign).filter(
        Campaign.workspace_id == campaign.workspace_id, Campaign.id != campaign.id,
        CampaignLead.status.in_(ACTIVE_CL))}
    per_company = Counter(d for (d,) in db.query(Lead.domain).join(CampaignLead, CampaignLead.lead_id == Lead.id)
                          .filter(CampaignLead.campaign_id == campaign.id))
    has_b = any(s.subject_b for s in campaign.steps)
    for lead in db.query(Lead).filter(Lead.workspace_id == campaign.workspace_id, Lead.id.in_(lead_ids)):
        if lead.id in existing:
            stats["already_in_campaign"] += 1
        elif lead.id in busy:
            stats["in_other_campaign"] += 1
        elif lead.status not in ("verified", "researched", "personalized"):
            stats[f"skipped_{lead.status}"] += 1
        elif is_suppressed(db, campaign.workspace_id, lead.email):
            stats["suppressed"] += 1
        elif per_company[lead.domain] >= settings.max_contacts_per_company:
            stats["company_limit"] += 1
        else:
            per_company[lead.domain] += 1
            variant = random.choice("AB") if has_b else "A"
            db.add(CampaignLead(campaign_id=campaign.id, lead_id=lead.id, variant=variant))
            stats["added"] += 1
    db.commit()
    return dict(stats)


def pick_review_sample(db: Session, campaign: Campaign, size: int = 20) -> list[int]:
    ids = [cl.lead_id for cl in db.query(CampaignLead).filter(CampaignLead.campaign_id == campaign.id)]
    sample = random.sample(ids, min(size, len(ids)))
    campaign.review_sample_ids = sample
    if campaign.status == "draft":
        campaign.status = "review"
    db.commit()
    return sample


def preview_for_lead(campaign: Campaign, lead: Lead, ws: Workspace, variant: str = "A") -> list[dict]:
    out, first_subject = [], ""
    for step in campaign.steps:
        if step.step_type != "email":
            out.append({"step_number": step.step_number, "day_offset": step.day_offset,
                        "step_type": step.step_type, "subject": "", "body": step.body or "(manual task)"})
            continue
        subj_tpl = (step.subject_b if variant == "B" and step.subject_b else step.subject_a)
        subject, body = render_email(subj_tpl, step.body, lead, ws, campaign, seed=f"{lead.id}-{step.step_number}")
        if step.step_number == 1 or not first_subject:
            first_subject = first_subject or subject
        if not subject:
            subject = f"Re: {first_subject}"
        out.append({"step_number": step.step_number, "day_offset": step.day_offset, "step_type": "email",
                    "subject": subject, "body": body})
    return out


def launch_campaign(db: Session, campaign: Campaign, ws: Workspace, actor: str) -> dict:
    cls = db.query(CampaignLead).filter(CampaignLead.campaign_id == campaign.id, CampaignLead.status == "pending").all()
    # final suppression sweep right before sending
    for cl in cls:
        if is_suppressed(db, ws.id, cl.lead.email):
            cl.status, cl.stop_reason = "stopped", "do-not-contact"
    cls = [cl for cl in cls if cl.status == "pending"]
    now = utcnow()

    if campaign.provider in ("instantly", "smartlead"):
        platform = platform_for(campaign.provider, ws)
        inboxes = db.query(Inbox).filter(Inbox.id.in_(campaign.inbox_ids or [])).all() if campaign.inbox_ids else []
        if not campaign.external_id:
            campaign.external_id = platform.create_campaign(campaign, [i.email for i in inboxes])
        payload = []
        for cl in cls:
            vars_ = platform_variables(campaign, cl.lead, ws, cl.variant)
            if isinstance(platform, Instantly):
                platform.add_lead(campaign.external_id, cl.lead.email, cl.lead.first_name, cl.lead.last_name,
                                  cl.lead.company, cl.lead.website, vars_)
            else:
                payload.append({"email": cl.lead.email, "first_name": cl.lead.first_name,
                                "last_name": cl.lead.last_name, "company_name": cl.lead.company,
                                "website": cl.lead.website, "custom_fields": vars_})
            cl.status = "active"
            cl.lead.status = "in_campaign"
        if isinstance(platform, Smartlead) and payload:
            platform.add_leads(campaign.external_id, payload)
        platform.activate(campaign.external_id)
    else:
        if not campaign.inbox_ids:
            raise ValueError("Select at least one sending inbox for this campaign")
        # stagger first sends so they don't all go at once
        for i, cl in enumerate(cls):
            cl.status = "active"
            cl.next_send_at = now + timedelta(seconds=i * 20)
            cl.lead.status = "in_campaign"
    campaign.status = "active"
    campaign.launched_at = campaign.launched_at or now
    audit(db, "campaign.launch", ws.id, actor, "campaign", campaign.id, leads=len(cls), provider=campaign.provider)
    db.commit()
    return {"launched": len(cls), "provider": campaign.provider, "external_id": campaign.external_id}


def platform_variables(campaign: Campaign, lead: Lead, ws: Workspace, variant: str) -> dict:
    vars_: dict[str, str] = {"personal_line": lead.personal_line, "pain_point": lead.pain_point}
    for step in campaign.steps:
        if step.step_type != "email":
            continue
        n = step.step_number
        subj_a, body = render_email(step.subject_a, step.body, lead, ws, campaign, seed=f"{lead.id}-{n}")
        vars_[f"subject_{n}_a"] = subj_a
        vars_[f"body_{n}"] = body
        if step.subject_b:
            subj_b, _ = render_email(step.subject_b, step.body, lead, ws, campaign, seed=f"{lead.id}-{n}")
            vars_[f"subject_{n}_b"] = subj_b
    return vars_


def set_campaign_paused(db: Session, campaign: Campaign, ws: Workspace, paused: bool, reason: str = "") -> None:
    platform = platform_for(campaign.provider, ws) if campaign.external_id else None
    if platform:
        (platform.pause if paused else platform.activate)(campaign.external_id)
    campaign.status = "paused" if paused else "active"
    campaign.pause_reason = reason if paused else ""
    db.commit()


# ============================================================ native sending
def _in_window(campaign: Campaign, now_utc: datetime) -> bool:
    try:
        local = now_utc.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo(campaign.timezone))
    except Exception:
        local = now_utc
    return local.weekday() in (campaign.send_days or []) and campaign.send_window_start <= local.hour < campaign.send_window_end


def inbox_sent_today(db: Session, inbox_id: int, now: datetime) -> int:
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return db.query(func.count(Message.id)).filter(Message.inbox_id == inbox_id, Message.sent_at >= start,
                                                   Message.status == "sent").scalar() or 0


def warmup_cap(inbox: Inbox, now: datetime) -> int:
    """Ramp new inboxes slowly: 5/day in week 1, +5 per week, up to the configured cap."""
    if not inbox.warmup_started_at:
        return inbox.daily_cap
    weeks = (now - inbox.warmup_started_at).days // 7
    return min(inbox.daily_cap, 5 + 5 * weeks)


def scheduler_tick(db: Session, now: datetime | None = None, ignore_window: bool = False) -> dict:
    """Send everything that is due for native campaigns. Called every minute by the worker."""
    now = now or utcnow()
    stats = Counter()
    for campaign in db.query(Campaign).filter(Campaign.status == "active", Campaign.provider == "native"):
        if not ignore_window and not _in_window(campaign, now):
            continue
        ws = db.get(Workspace, campaign.workspace_id)
        inboxes = db.query(Inbox).filter(Inbox.id.in_(campaign.inbox_ids or []), Inbox.is_active.is_(True)).all()
        capacity = {i.id: min(campaign.daily_cap_per_inbox, warmup_cap(i, now)) - inbox_sent_today(db, i.id, now)
                    for i in inboxes}
        due = (db.query(CampaignLead).filter(CampaignLead.campaign_id == campaign.id,
                                             CampaignLead.status == "active", CampaignLead.next_send_at <= now)
               .order_by(CampaignLead.next_send_at).limit(200).all())
        steps = {s.step_number: s for s in campaign.steps}
        for cl in due:
            step = steps.get(cl.current_step + 1)
            if not step:
                cl.status, cl.next_send_at = "completed", None
                continue
            if is_suppressed(db, ws.id, cl.lead.email):
                cl.status, cl.stop_reason, cl.next_send_at = "unsubscribed", "do-not-contact", None
                continue
            if step.step_type != "email":
                db.add(Task(workspace_id=ws.id, lead_id=cl.lead_id, campaign_id=campaign.id, campaign_lead_id=cl.id,
                            task_type=step.step_type, due_at=now, notes=step.body,
                            title=f"{step.step_type.replace('_', ' ').title()}: {cl.lead.first_name} "
                                  f"{cl.lead.last_name} ({cl.lead.company})"))
                stats["tasks"] += 1
                _advance(cl, steps, step, now)
                continue
            inbox_id = cl.inbox_id if cl.inbox_id in capacity else None
            if inbox_id is None:  # rotation: the inbox with the most room left
                inbox_id = max(capacity, key=capacity.get, default=None)
            if inbox_id is None or capacity[inbox_id] <= 0:
                stats["capped"] += 1
                continue
            inbox = next(i for i in inboxes if i.id == inbox_id)
            try:
                send_step(db, ws, campaign, cl, step, inbox, now)
            except SendError as e:
                stats["failed"] += 1
                log.warning("send failed campaign=%s lead=%s: %s", campaign.id, cl.lead_id, e)
                cl.next_send_at = now + timedelta(hours=1)  # retry later, same step
                continue
            capacity[inbox_id] -= 1
            stats["sent"] += 1
            _advance(cl, steps, step, now)
        db.commit()
        check_bounce_guard(db, campaign, ws)
    return dict(stats)


def _advance(cl: CampaignLead, steps: dict, step: SequenceStep, now: datetime) -> None:
    cl.current_step = step.step_number
    nxt = steps.get(step.step_number + 1)
    if nxt:
        cl.next_send_at = now + timedelta(days=max(0, nxt.day_offset - step.day_offset))
    else:
        cl.status, cl.next_send_at = "completed", None


def send_step(db: Session, ws: Workspace, campaign: Campaign, cl: CampaignLead, step: SequenceStep,
              inbox: Inbox, now: datetime) -> Message:
    lead = cl.lead
    token = tracking_token(f"{campaign.id}-{lead.id}-{step.step_number}-{now.isoformat()}")
    subj_tpl = step.subject_b if cl.variant == "B" and step.subject_b else step.subject_a
    subject, body = render_email(subj_tpl, step.body, lead, ws, campaign, seed=f"{lead.id}-{step.step_number}",
                                 track_clicks=campaign.track_clicks, token=token)
    first = db.query(Message).filter(Message.campaign_lead_id == cl.id).order_by(Message.id).first()
    if first and (not subject or step.same_thread):  # follow-up in the same thread
        subject = f"Re: {first.subject.removeprefix('Re: ')}"
    msg = build_message(inbox, lead.email, subject, body, unsubscribe_url(ws.id, lead.id),
                        in_reply_to=cl.thread_message_id if step.same_thread else "")
    record = Message(workspace_id=ws.id, campaign_id=campaign.id, lead_id=lead.id, campaign_lead_id=cl.id,
                     step_number=step.step_number, variant=cl.variant, inbox_id=inbox.id, to_email=lead.email,
                     from_email=inbox.email, subject=subject, body=body, tracking_token=token, sent_at=now)
    try:
        record.message_id = send_smtp(inbox, msg)
    except SendError as e:
        record.status, record.error = "failed", str(e)[:500]
        db.add(record)
        raise
    db.add(record)
    cl.inbox_id = inbox.id
    if not cl.thread_message_id:
        cl.thread_message_id = record.message_id
    cl.next_send_at = None  # _advance sets the next one
    return record


def check_bounce_guard(db: Session, campaign: Campaign, ws: Workspace) -> bool:
    sent = db.query(func.count(Message.id)).filter(Message.campaign_id == campaign.id).scalar() or 0
    bounced = db.query(func.count(Message.id)).filter(Message.campaign_id == campaign.id,
                                                      Message.status == "bounced").scalar() or 0
    if sent >= 20 and bounced / sent > settings.max_bounce_rate and campaign.status == "active":
        set_campaign_paused(db, campaign, ws, True,
                            f"Auto-paused: bounce rate {bounced / sent:.1%} is above {settings.max_bounce_rate:.0%}")
        integrations.slack_notify(ws, f":warning: Campaign *{campaign.name}* auto-paused - bounce rate {bounced / sent:.1%}")
        return True
    return False


# ============================================================ replies
def stop_lead_everywhere(db: Session, ws: Workspace, lead: Lead, reason: str, status: str = "replied") -> int:
    """Stop every active sequence for this lead (and colleagues at the same company, if enabled)."""
    stopped = 0
    base = db.query(CampaignLead).join(Campaign).filter(Campaign.workspace_id == ws.id,
                                                        CampaignLead.status.in_(ACTIVE_CL))
    for cl in base.filter(CampaignLead.lead_id == lead.id).all():
        cl.status, cl.stop_reason, cl.next_send_at = status, reason, None
        stopped += 1
        _stop_on_platform(db, ws, cl, lead.email, hard=status in ("unsubscribed", "bounced"))
    if lead.domain:  # colleagues at the same company
        colleagues = (base.join(Lead, Lead.id == CampaignLead.lead_id)
                      .filter(Lead.domain == lead.domain, Lead.id != lead.id, Campaign.stop_on_company_reply.is_(True)))
        for cl in colleagues.all():
            cl.status, cl.stop_reason, cl.next_send_at = "stopped", f"colleague replied ({lead.email})", None
            stopped += 1
    return stopped


def _stop_on_platform(db: Session, ws: Workspace, cl: CampaignLead, email: str, hard: bool) -> None:
    """Instantly/Smartlead stop on reply by themselves; for unsubscribes/bounces we also block the address."""
    campaign = db.get(Campaign, cl.campaign_id)
    if not hard or campaign.provider != "instantly" or not campaign.external_id:
        return
    try:
        Instantly(ws).stop_lead(email)
    except Exception as e:
        log.warning("could not block %s on Instantly: %s", email, e)


def _block_everywhere(db: Session, ws: Workspace, lead: Lead) -> None:
    if db.query(Campaign).filter(Campaign.workspace_id == ws.id, Campaign.provider == "instantly",
                                 Campaign.external_id != "").first():
        try:
            Instantly(ws).stop_lead(lead.email)
        except Exception as e:
            log.warning("could not block %s on Instantly: %s", lead.email, e)


def unsubscribe_lead(db: Session, ws: Workspace, lead: Lead, via: str) -> None:
    add_to_dnc(db, ws.id, lead.email, f"unsubscribed via {via}")
    stop_lead_everywhere(db, ws, lead, f"unsubscribed via {via}", status="unsubscribed")
    _block_everywhere(db, ws, lead)
    lead.status = "unsubscribed"
    db.add(Event(workspace_id=ws.id, lead_id=lead.id, event_type="unsubscribe", meta={"via": via}))
    audit(db, "lead.unsubscribe", ws.id, entity="lead", entity_id=lead.id, via=via)
    db.commit()


def process_reply(db: Session, ws: Workspace, from_email: str, subject: str, body: str,
                  source: str = "webhook", campaign_hint: int | None = None, bounced_email: str = "",
                  message_id: str = "") -> Reply:
    from_email = normalize_email(from_email)
    target = normalize_email(bounced_email) or from_email
    lead = db.query(Lead).filter(Lead.workspace_id == ws.id, Lead.email == target).first()
    result = classifier.classify_reply(subject, body, ws)
    label = result["label"]
    if bounced_email:
        label = "bounce"
    campaign_id = campaign_hint
    if lead and not campaign_id:
        last = db.query(Message).filter(Message.lead_id == lead.id).order_by(Message.sent_at.desc()).first()
        campaign_id = last.campaign_id if last else None
    reply = Reply(workspace_id=ws.id, lead_id=lead.id if lead else None, campaign_id=campaign_id,
                  from_email=from_email, subject=subject[:500], body=body, source=source, label=label,
                  confidence=result["confidence"], summary=result["summary"],
                  suggested_response=result["suggested_response"], referral_email=result["referral_email"],
                  return_date=result["return_date"], message_id=message_id[:500])
    db.add(reply)
    db.flush()
    if not lead:
        db.commit()
        return reply

    now = utcnow()
    if label == "out_of_office":
        # Don't stop - push the next step a week out so we land after they're back.
        for cl in db.query(CampaignLead).filter(CampaignLead.lead_id == lead.id, CampaignLead.status == "active"):
            if cl.next_send_at:
                cl.next_send_at = max(cl.next_send_at, now + timedelta(days=7))
        reply.handled = True
    elif label == "bounce":
        stop_lead_everywhere(db, ws, lead, "bounced", status="bounced")
        lead.status, lead.verification_status = "bounced", "invalid"
        db.query(Message).filter(Message.lead_id == lead.id, Message.status == "sent").update({"status": "bounced"})
        reply.handled = True
    else:
        # ANY human reply stops the sequence immediately
        stop_lead_everywhere(db, ws, lead, f"replied: {label}")
        lead.status = "replied"
        if label == "unsubscribe":
            add_to_dnc(db, ws.id, lead.email, "replied: unsubscribe")
            _block_everywhere(db, ws, lead)
            lead.status = "unsubscribed"
            reply.handled = True
            db.add(Event(workspace_id=ws.id, lead_id=lead.id, campaign_id=campaign_id, event_type="unsubscribe",
                         meta={"via": "reply"}))
        elif label == "interested":
            lead.status = "interested"
            try:
                crm_id = integrations.hubspot_upsert(ws, lead, reply)
                lead.crm_id = crm_id or lead.crm_id
                reply.crm_synced = bool(crm_id)
            except Exception as e:
                log.warning("HubSpot push failed: %s", e)
            integrations.slack_notify(
                ws, f":fire: *Interested reply* from {lead.first_name} {lead.last_name} ({lead.company})\n"
                    f">{result['summary']}\n{settings.dashboard_url}/inbox?reply={reply.id}")
            db.add(Task(workspace_id=ws.id, lead_id=lead.id, campaign_id=campaign_id, task_type="reply",
                        title=f"Reply to hot lead: {lead.first_name} {lead.last_name} ({lead.company})",
                        notes=result["suggested_response"], due_at=now))
        elif label == "not_now":
            db.add(Task(workspace_id=ws.id, lead_id=lead.id, campaign_id=campaign_id, task_type="follow_up",
                        title=f"Re-engage {lead.first_name} at {lead.company} (said not now)",
                        notes=result["summary"], due_at=now + timedelta(days=90)))
        elif label == "wrong_person" and result["referral_email"]:
            ref = normalize_email(result["referral_email"])
            if not db.query(Lead).filter(Lead.workspace_id == ws.id, Lead.email == ref).first():
                db.add(Lead(workspace_id=ws.id, email=ref, company=lead.company, website=lead.website,
                            domain=lead.domain, source="referral", research_text=lead.research_text,
                            custom_fields={"referred_by": lead.email}))
                db.add(Task(workspace_id=ws.id, lead_id=lead.id, task_type="referral",
                            title=f"New referral from {lead.email}: {ref} - verify and add to a campaign",
                            due_at=now))
    audit(db, "reply.processed", ws.id, entity="reply", entity_id=reply.id, label=label, lead=lead.email)
    db.commit()
    return reply


def record_meeting(db: Session, ws: Workspace, invitee_email: str, scheduled_for: datetime | None,
                   source: str, amount: float = 0.0):
    from ..models import Meeting

    invitee_email = normalize_email(invitee_email)
    lead = db.query(Lead).filter(Lead.workspace_id == ws.id, Lead.email == invitee_email).first()
    campaign_id = None
    if lead:
        last = db.query(Message).filter(Message.lead_id == lead.id).order_by(Message.sent_at.desc()).first()
        campaign_id = last.campaign_id if last else None
        lead.status = "interested"
        stop_lead_everywhere(db, ws, lead, "meeting booked")
    meeting = Meeting(workspace_id=ws.id, lead_id=lead.id if lead else None, campaign_id=campaign_id,
                      invitee_email=invitee_email, scheduled_for=scheduled_for, source=source,
                      billable_amount=amount or float((ws.options or {}).get("price_per_meeting", 0)))
    db.add(meeting)
    db.add(Event(workspace_id=ws.id, lead_id=meeting.lead_id, campaign_id=campaign_id, event_type="meeting_booked",
                 meta={"source": source}))
    integrations.slack_notify(ws, f":calendar: Meeting booked with {invitee_email} ({lead.company if lead else 'unknown'})")
    db.commit()
    return meeting
