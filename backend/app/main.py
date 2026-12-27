import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .db import SessionLocal, init_db
from .models import User, Workspace
from .routers import campaigns, core, leads, ops, public
from .security import hash_password

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")
settings = get_settings()


def seed() -> None:
    db = SessionLocal()
    try:
        if not db.query(User).first():
            db.add(User(email=settings.admin_email.lower(), name="Admin",
                        password_hash=hash_password(settings.admin_password), is_admin=True))
            log.info("created admin user %s", settings.admin_email)
        if not db.query(Workspace).first():
            db.add(Workspace(name="My Agency"))
        db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed()
    if settings.environment == "production" and settings.secret_key.startswith("change-me"):
        log.error("SECRET_KEY is still the default - set a strong SECRET_KEY before going live!")
    stop = None
    if os.getenv("RUN_WORKER_IN_API", "true").lower() == "true":
        from .worker import start_background

        stop = start_background()
    log.info("ready (dry_run=%s)", settings.dry_run)
    yield
    if stop:
        stop.set()


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
for r in (core.router, leads.router, campaigns.router, ops.router, public.router):
    app.include_router(r)


@app.get("/health")
def health():
    return {"ok": True, "dry_run": settings.dry_run}
