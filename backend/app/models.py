"""Database models. Works on Postgres (Supabase) and SQLite."""
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class User(Base, TimestampMixin):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)


class Workspace(Base, TimestampMixin):
    """One workspace per client (agency use) or one for yourself."""

    __tablename__ = "workspaces"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    # Compliance (CAN-SPAM / GDPR) - required before a campaign can launch
    sender_name: Mapped[str] = mapped_column(String(255), default="")
    company_name: Mapped[str] = mapped_column(String(255), default="")
    physical_address: Mapped[str] = mapped_column(Text, default="")
    signature: Mapped[str] = mapped_column(Text, default="")
    booking_url: Mapped[str] = mapped_column(String(1000), default="")
    # What you sell - fed to the AI
    offer: Mapped[str] = mapped_column(Text, default="")
    icp_description: Mapped[str] = mapped_column(Text, default="")
    allow_free_email_domains: Mapped[bool] = mapped_column(Boolean, default=False)
    # Encrypted integration credentials {name: ciphertext}
    secrets: Mapped[dict] = mapped_column(JSON, default=dict)
    # Plain integration options (e.g. hubspot pipeline id)
    options: Mapped[dict] = mapped_column(JSON, default=dict)


class Lead(Base, TimestampMixin):
    __tablename__ = "leads"
    __table_args__ = (UniqueConstraint("workspace_id", "email", name="uq_lead_ws_email"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(320), index=True)
    first_name: Mapped[str] = mapped_column(String(255), default="")
    last_name: Mapped[str] = mapped_column(String(255), default="")
    title: Mapped[str] = mapped_column(String(255), default="")
    company: Mapped[str] = mapped_column(String(255), default="")
    website: Mapped[str] = mapped_column(String(1000), default="")
    domain: Mapped[str] = mapped_column(String(255), default="", index=True)
    linkedin_url: Mapped[str] = mapped_column(String(1000), default="")
    country: Mapped[str] = mapped_column(String(100), default="")
    industry: Mapped[str] = mapped_column(String(255), default="")
    source: Mapped[str] = mapped_column(String(50), default="csv")  # csv | apollo | manual
    tags: Mapped[list] = mapped_column(JSON, default=list)
    custom_fields: Mapped[dict] = mapped_column(JSON, default=dict)
    # Pipeline status: new -> verified|invalid|risky -> researched -> personalized
    # -> in_campaign -> replied|interested|bounced|unsubscribed
    status: Mapped[str] = mapped_column(String(30), default="new", index=True)
    verification_status: Mapped[str] = mapped_column(String(30), default="unverified")
    verification_reason: Mapped[str] = mapped_column(String(255), default="")
    # Research + AI output
    research_text: Mapped[str] = mapped_column(Text, default="")
    research_error: Mapped[str] = mapped_column(String(500), default="")
    personal_line: Mapped[str] = mapped_column(Text, default="")
    pain_point: Mapped[str] = mapped_column(Text, default="")
    icp_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    icp_reason: Mapped[str] = mapped_column(Text, default="")
    quality_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_flags: Mapped[list] = mapped_column(JSON, default=list)
    # Buying signals read from the website (hiring, funding, launches...) + tech stack + site language
    signals: Mapped[list] = mapped_column(JSON, default=list)
    signal_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tech_stack: Mapped[list] = mapped_column(JSON, default=list)
    site_language: Mapped[str] = mapped_column(String(10), default="")
    # GDPR
    lawful_basis: Mapped[str] = mapped_column(String(50), default="legitimate_interest")
    crm_id: Mapped[str] = mapped_column(String(100), default="")


class Campaign(Base, TimestampMixin):
    __tablename__ = "campaigns"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    # draft -> review -> approved -> active <-> paused -> completed
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    # native = our own SMTP scheduler; instantly / smartlead = push to that platform
    provider: Mapped[str] = mapped_column(String(30), default="native")
    external_id: Mapped[str] = mapped_column(String(255), default="")
    personalization_prompt: Mapped[str] = mapped_column(Text, default="")
    daily_cap_per_inbox: Mapped[int] = mapped_column(Integer, default=30)
    send_window_start: Mapped[int] = mapped_column(Integer, default=8)  # local hour
    send_window_end: Mapped[int] = mapped_column(Integer, default=17)
    timezone: Mapped[str] = mapped_column(String(64), default="America/New_York")
    send_days: Mapped[list] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4])  # Mon-Fri
    stop_on_company_reply: Mapped[bool] = mapped_column(Boolean, default=True)
    track_opens: Mapped[bool] = mapped_column(Boolean, default=False)  # off by default: hurts deliverability
    track_clicks: Mapped[bool] = mapped_column(Boolean, default=True)
    inbox_ids: Mapped[list] = mapped_column(JSON, default=list)  # rotation pool
    review_sample_ids: Mapped[list] = mapped_column(JSON, default=list)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approved_by: Mapped[str] = mapped_column(String(255), default="")
    launched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    pause_reason: Mapped[str] = mapped_column(String(500), default="")
    # Autopilot settings + run state (see services/autopilot.py)
    autopilot: Mapped[dict | None] = mapped_column(JSON, default=dict, nullable=True)

    steps: Mapped[list["SequenceStep"]] = relationship(
        back_populates="campaign", cascade="all, delete-orphan", order_by="SequenceStep.step_number"
    )


class SequenceStep(Base):
    __tablename__ = "sequence_steps"
    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    step_number: Mapped[int] = mapped_column(Integer)
    day_offset: Mapped[int] = mapped_column(Integer, default=0)
    # email | linkedin_connect | linkedin_message | call  (non-email steps become manual tasks)
    step_type: Mapped[str] = mapped_column(String(30), default="email")
    subject_a: Mapped[str] = mapped_column(String(500), default="")
    subject_b: Mapped[str] = mapped_column(String(500), default="")  # A/B test variant (optional)
    body: Mapped[str] = mapped_column(Text, default="")
    same_thread: Mapped[bool] = mapped_column(Boolean, default=True)  # follow-ups reply in thread

    campaign: Mapped[Campaign] = relationship(back_populates="steps")


class CampaignLead(Base, TimestampMixin):
    __tablename__ = "campaign_leads"
    __table_args__ = (UniqueConstraint("campaign_id", "lead_id", name="uq_campaign_lead"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    # pending -> active -> completed | replied | bounced | unsubscribed | stopped
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    current_step: Mapped[int] = mapped_column(Integer, default=0)  # last completed step number
    next_send_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    variant: Mapped[str] = mapped_column(String(1), default="A")
    inbox_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # sticky inbox per lead
    thread_message_id: Mapped[str] = mapped_column(String(500), default="")
    stop_reason: Mapped[str] = mapped_column(String(255), default="")

    lead: Mapped[Lead] = relationship()


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(Integer, index=True)
    campaign_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    lead_id: Mapped[int] = mapped_column(Integer, index=True)
    campaign_lead_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    step_number: Mapped[int] = mapped_column(Integer, default=1)
    variant: Mapped[str] = mapped_column(String(1), default="A")
    inbox_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_email: Mapped[str] = mapped_column(String(320))
    from_email: Mapped[str] = mapped_column(String(320), default="")
    subject: Mapped[str] = mapped_column(String(500), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="sent")  # sent | failed | bounced
    error: Mapped[str] = mapped_column(String(500), default="")
    message_id: Mapped[str] = mapped_column(String(500), default="", index=True)
    tracking_token: Mapped[str] = mapped_column(String(64), default="", index=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    clicked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Reply(Base):
    __tablename__ = "replies"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(Integer, index=True)
    lead_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    campaign_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    from_email: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(500), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(30), default="webhook")
    # interested | not_now | not_interested | unsubscribe | out_of_office | wrong_person | bounce | other
    label: Mapped[str] = mapped_column(String(30), default="other", index=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    summary: Mapped[str] = mapped_column(Text, default="")
    suggested_response: Mapped[str] = mapped_column(Text, default="")
    referral_email: Mapped[str] = mapped_column(String(320), default="")
    return_date: Mapped[str] = mapped_column(String(50), default="")  # for out-of-office
    handled: Mapped[bool] = mapped_column(Boolean, default=False)
    message_id: Mapped[str | None] = mapped_column(String(500), default="", nullable=True, index=True)
    crm_synced: Mapped[bool] = mapped_column(Boolean, default=False)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Inbox(Base, TimestampMixin):
    """A sending mailbox on a secondary domain (never the main domain)."""

    __tablename__ = "inboxes"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(320))
    from_name: Mapped[str] = mapped_column(String(255), default="")
    provider: Mapped[str] = mapped_column(String(30), default="smtp")  # smtp | instantly | smartlead
    smtp_host: Mapped[str] = mapped_column(String(255), default="")
    smtp_port: Mapped[int] = mapped_column(Integer, default=587)
    smtp_username: Mapped[str] = mapped_column(String(320), default="")
    smtp_password_enc: Mapped[str] = mapped_column(Text, default="")
    imap_host: Mapped[str] = mapped_column(String(255), default="")
    imap_port: Mapped[int] = mapped_column(Integer, default=993)
    daily_cap: Mapped[int] = mapped_column(Integer, default=30)
    warmup_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    paused_reason: Mapped[str] = mapped_column(String(255), default="")


class Domain(Base, TimestampMixin):
    __tablename__ = "domains"
    __table_args__ = (UniqueConstraint("workspace_id", "domain", name="uq_domain_ws"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    domain: Mapped[str] = mapped_column(String(255))
    is_primary_domain: Mapped[bool] = mapped_column(Boolean, default=False)
    dkim_selector: Mapped[str] = mapped_column(String(100), default="google")
    mx_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    spf_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    dkim_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    dmarc_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    blacklisted: Mapped[bool] = mapped_column(Boolean, default=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class DoNotContact(Base):
    __tablename__ = "do_not_contact"
    __table_args__ = (UniqueConstraint("workspace_id", "value", name="uq_dnc_value"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    # workspace_id NULL = global suppression across every client
    workspace_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    value: Mapped[str] = mapped_column(String(320), index=True)  # email or domain
    kind: Mapped[str] = mapped_column(String(10), default="email")  # email | domain
    reason: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Task(Base, TimestampMixin):
    """Manual steps: LinkedIn connect/message, call, or follow up on a hot reply."""

    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(Integer, index=True)
    lead_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    campaign_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    campaign_lead_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    task_type: Mapped[str] = mapped_column(String(30), default="linkedin_connect")
    title: Mapped[str] = mapped_column(String(500))
    notes: Mapped[str] = mapped_column(Text, default="")
    due_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open | done | skipped
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Event(Base):
    """Engagement events: open, click, booking_click, meeting_booked, unsubscribe."""

    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(Integer, index=True)
    lead_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    campaign_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    event_type: Mapped[str] = mapped_column(String(30), index=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Meeting(Base):
    """Booked meetings - the proof of value and the basis for pay-per-meeting billing."""

    __tablename__ = "meetings"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(Integer, index=True)
    lead_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    campaign_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    invitee_email: Mapped[str] = mapped_column(String(320), default="")
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source: Mapped[str] = mapped_column(String(30), default="manual")  # calendly | cal | manual
    status: Mapped[str] = mapped_column(String(20), default="booked")  # booked | held | no_show | canceled
    billable_amount: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Job(Base):
    """DB-backed background job queue (no Redis needed)."""

    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    job_type: Mapped[str] = mapped_column(String(50), index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)  # queued|running|done|failed
    progress: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(320), default="system")
    action: Mapped[str] = mapped_column(String(100))
    entity: Mapped[str] = mapped_column(String(50), default="")
    entity_id: Mapped[str] = mapped_column(String(50), default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
