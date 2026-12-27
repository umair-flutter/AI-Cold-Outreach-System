"""Background worker: job queue + sending scheduler + inbox sync + domain re-checks.

Run standalone:  python -m app.worker
Or embedded in the API process (RUN_WORKER_IN_API=true, the default for simple deployments).
"""
import logging
import threading
import time
from datetime import timedelta

from sqlalchemy import update

from .config import get_settings
from .db import SessionLocal, init_db
from .models import Domain, Inbox, Job, Lead, Reply, Workspace, utcnow
from .services import autopilot, engine
from .services.dns_health import check_domain
from .services.mailer import fetch_replies

log = logging.getLogger("worker")
settings = get_settings()

HANDLERS = {"verify": engine.run_verify, "personalize": engine.run_personalize}


def claim_job(db) -> Job | None:
    job = db.query(Job).filter(Job.status == "queued").order_by(Job.id).first()
    if not job:
        return None
    # optimistic claim so two workers never run the same job
    res = db.execute(update(Job).where(Job.id == job.id, Job.status == "queued")
                     .values(status="running", started_at=utcnow(), attempts=Job.attempts + 1))
    db.commit()
    if res.rowcount != 1:
        return None
    db.refresh(job)
    return job


def run_one_job() -> bool:
    db = SessionLocal()
    try:
        job = claim_job(db)
        if not job:
            return False
        handler = HANDLERS.get(job.job_type)
        try:
            if not handler:
                raise ValueError(f"unknown job type {job.job_type}")
            job.result = handler(db, job)
            job.status = "done"
        except Exception as e:
            log.exception("job %s failed", job.id)
            db.rollback()
            job = db.get(Job, job.id)
            job.status, job.error = "failed", str(e)[:2000]
        job.finished_at = utcnow()
        db.commit()
        return True
    finally:
        db.close()


def sync_inboxes() -> None:
    db = SessionLocal()
    try:
        for inbox in db.query(Inbox).filter(Inbox.is_active.is_(True), Inbox.imap_host != ""):
            ws = db.get(Workspace, inbox.workspace_id)
            for m in fetch_replies(inbox):
                sender = m["from_email"]
                mid = (m.get("message_id") or "").strip()
                if mid and db.query(Reply.id).filter(Reply.workspace_id == ws.id, Reply.message_id == mid).first():
                    continue  # already processed (messages are read without marking them seen)
                if "mailer-daemon" in sender or "postmaster" in sender:
                    if m["original_recipient"]:
                        engine.process_reply(db, ws, sender, m["subject"], m["body"], "imap",
                                             bounced_email=m["original_recipient"], message_id=mid)
                    continue
                if db.query(Lead).filter(Lead.workspace_id == ws.id, Lead.email == sender).first():
                    engine.process_reply(db, ws, sender, m["subject"], m["body"], "imap", message_id=mid)
    except Exception:
        log.exception("inbox sync failed")
    finally:
        db.close()


def recheck_domains() -> None:
    db = SessionLocal()
    try:
        stale = utcnow() - timedelta(hours=24)
        for d in db.query(Domain).filter((Domain.last_checked_at.is_(None)) | (Domain.last_checked_at < stale)).limit(20):
            res = check_domain(d.domain, d.dkim_selector)
            c = res["checks"]
            d.mx_ok, d.spf_ok, d.dkim_ok, d.dmarc_ok = c["mx"]["ok"], c["spf"]["ok"], c["dkim"]["ok"], c["dmarc"]["ok"]
            d.blacklisted, d.details, d.last_checked_at = not c["blacklist"]["ok"], res, utcnow()
            if d.blacklisted:  # protect reputation: pause inboxes on a blacklisted domain
                for inbox in db.query(Inbox).filter(Inbox.workspace_id == d.workspace_id, Inbox.is_active.is_(True)):
                    if inbox.email.endswith("@" + d.domain):
                        inbox.is_active, inbox.paused_reason = False, "domain blacklisted"
        db.commit()
    except Exception:
        log.exception("domain recheck failed")
    finally:
        db.close()


def tick_scheduler() -> None:
    db = SessionLocal()
    try:
        stats = engine.scheduler_tick(db)
        if stats:
            log.info("scheduler: %s", stats)
    except Exception:
        log.exception("scheduler tick failed")
    finally:
        db.close()


def tick_autopilot() -> None:
    db = SessionLocal()
    try:
        out = autopilot.tick(db)
        if out:
            log.info("autopilot: %s", out)
    except Exception:
        log.exception("autopilot tick failed")
    finally:
        db.close()


def loop(stop: threading.Event | None = None) -> None:
    last = {"sched": 0.0, "imap": 0.0, "dns": 0.0, "auto": 0.0}
    while not (stop and stop.is_set()):
        now = time.time()
        if now - last["sched"] >= 60:
            last["sched"] = now
            tick_scheduler()
        if now - last["imap"] >= 300:
            last["imap"] = now
            sync_inboxes()
        if now - last["auto"] >= 300:
            last["auto"] = now
            tick_autopilot()
        if now - last["dns"] >= 3600:
            last["dns"] = now
            recheck_domains()
        while run_one_job():
            pass
        time.sleep(settings.worker_poll_seconds)


def start_background() -> threading.Event:
    stop = threading.Event()
    threading.Thread(target=loop, args=(stop,), daemon=True, name="worker").start()
    return stop


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    init_db()
    log.info("worker started (dry_run=%s)", settings.dry_run)
    loop()
