"""Application settings, loaded from environment variables / .env."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Core
    app_name: str = "AI Cold Outreach System"
    environment: str = "development"
    # Postgres (Supabase) in production, SQLite locally.
    database_url: str = "sqlite:///./outreach.db"
    public_base_url: str = "http://localhost:8000"  # used in unsubscribe / tracking links
    dashboard_url: str = "http://localhost:3000"
    secret_key: str = "change-me-in-production-please-32b"
    # Fernet key used to encrypt integration API keys stored in the DB. Derived from secret_key when empty.
    encryption_key: str = ""
    admin_email: str = "admin@example.com"
    admin_password: str = "admin123"
    cors_origins: str = "http://localhost:3000"

    # When true, no external API is called: verification, AI, sending, CRM are simulated.
    # Lets you run the full pipeline end-to-end locally without keys.
    dry_run: bool = True

    # AI
    llm_provider: str = "anthropic"  # anthropic | openai
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-5"
    anthropic_fast_model: str = "claude-haiku-5-5"  # reply classification
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"

    # Data / verification / sending (global defaults; each workspace can override in Settings)
    apollo_api_key: str = ""
    zerobounce_api_key: str = ""
    neverbounce_api_key: str = ""
    instantly_api_key: str = ""
    smartlead_api_key: str = ""
    hubspot_token: str = ""
    slack_webhook_url: str = ""
    webhook_secret: str = "change-me-webhook-secret"

    # Safety defaults
    default_daily_cap_per_inbox: int = 30
    max_bounce_rate: float = 0.03  # auto-pause campaign above 3% bounces
    max_contacts_per_company: int = 2

    # Worker
    worker_poll_seconds: int = 5


@lru_cache
def get_settings() -> Settings:
    return Settings()
