from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginIn(BaseModel):
    email: str
    password: str


class WorkspaceIn(BaseModel):
    name: str | None = None
    sender_name: str | None = None
    company_name: str | None = None
    physical_address: str | None = None
    signature: str | None = None
    booking_url: str | None = None
    offer: str | None = None
    icp_description: str | None = None
    allow_free_email_domains: bool | None = None
    options: dict | None = None


class WorkspaceOut(ORM):
    id: int
    name: str
    sender_name: str
    company_name: str
    physical_address: str
    signature: str
    booking_url: str
    offer: str
    icp_description: str
    allow_free_email_domains: bool
    options: dict


class LeadIn(BaseModel):
    email: EmailStr
    first_name: str = ""
    last_name: str = ""
    company: str = ""
    website: str = ""
    title: str = ""
    linkedin_url: str = ""


class LeadPatch(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    company: str | None = None
    website: str | None = None
    title: str | None = None
    personal_line: str | None = None
    pain_point: str | None = None
    status: str | None = None
    tags: list[str] | None = None


class LeadOut(ORM):
    id: int
    email: str
    first_name: str
    last_name: str
    title: str
    company: str
    website: str
    domain: str
    linkedin_url: str
    source: str
    tags: list
    status: str
    verification_status: str
    verification_reason: str
    research_text: str
    research_error: str
    personal_line: str
    pain_point: str
    icp_score: int | None
    icp_reason: str
    quality_score: int | None
    quality_flags: list
    custom_fields: dict
    signals: list | None = None
    signal_score: int | None = None
    tech_stack: list | None = None
    site_language: str | None = None
    created_at: datetime


class StepIn(BaseModel):
    step_number: int
    day_offset: int = 0
    step_type: str = "email"
    subject_a: str = ""
    subject_b: str = ""
    body: str = ""
    same_thread: bool = True


class StepOut(StepIn, ORM):
    id: int


class CampaignIn(BaseModel):
    name: str | None = None
    provider: str | None = Field(default=None, pattern="^(native|instantly|smartlead)$")
    personalization_prompt: str | None = None
    daily_cap_per_inbox: int | None = Field(default=None, ge=1, le=50)
    send_window_start: int | None = Field(default=None, ge=0, le=23)
    send_window_end: int | None = Field(default=None, ge=1, le=24)
    timezone: str | None = None
    send_days: list[int] | None = None
    stop_on_company_reply: bool | None = None
    track_opens: bool | None = None
    track_clicks: bool | None = None
    inbox_ids: list[int] | None = None


class CampaignOut(ORM):
    id: int
    name: str
    status: str
    provider: str
    external_id: str
    personalization_prompt: str
    daily_cap_per_inbox: int
    send_window_start: int
    send_window_end: int
    timezone: str
    send_days: list
    stop_on_company_reply: bool
    track_opens: bool
    track_clicks: bool
    inbox_ids: list
    approved_at: datetime | None
    approved_by: str
    launched_at: datetime | None
    pause_reason: str
    created_at: datetime
    steps: list[StepOut] = []


class InboxIn(BaseModel):
    email: EmailStr
    from_name: str = ""
    provider: str = "smtp"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    imap_host: str = ""
    imap_port: int = 993
    daily_cap: int = Field(default=30, ge=1, le=50)
    in_warmup: bool = False
    is_active: bool = True


class InboxOut(ORM):
    id: int
    email: str
    from_name: str
    provider: str
    smtp_host: str
    smtp_port: int
    smtp_username: str
    imap_host: str
    imap_port: int
    daily_cap: int
    warmup_started_at: datetime | None
    is_active: bool
    paused_reason: str


class DomainIn(BaseModel):
    domain: str
    dkim_selector: str = ""
    is_primary_domain: bool = False


class DNCIn(BaseModel):
    value: str
    reason: str = "manual"
    global_list: bool = False


class ReplyIn(BaseModel):
    from_email: str
    subject: str = ""
    body: str
    campaign_id: int | None = None


class ReplyPatch(BaseModel):
    label: str | None = None
    handled: bool | None = None


class TaskPatch(BaseModel):
    status: str | None = Field(default=None, pattern="^(open|done|skipped)$")
    notes: str | None = None
    due_at: datetime | None = None


class MeetingIn(BaseModel):
    invitee_email: str
    scheduled_for: datetime | None = None
    billable_amount: float = 0.0
