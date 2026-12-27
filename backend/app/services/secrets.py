"""Per-workspace integration credentials, falling back to global env settings."""
from ..config import get_settings
from ..models import Workspace
from ..security import decrypt, encrypt

SECRET_NAMES = [
    "anthropic_api_key",
    "openai_api_key",
    "apollo_api_key",
    "zerobounce_api_key",
    "neverbounce_api_key",
    "instantly_api_key",
    "smartlead_api_key",
    "hubspot_token",
    "slack_webhook_url",
]


def get_secret(ws: Workspace | None, name: str) -> str:
    if ws and ws.secrets and ws.secrets.get(name):
        value = decrypt(ws.secrets[name])
        if value:
            return value
    return getattr(get_settings(), name, "") or ""


def set_secret(ws: Workspace, name: str, value: str) -> None:
    secrets = dict(ws.secrets or {})
    if value:
        secrets[name] = encrypt(value)
    else:
        secrets.pop(name, None)
    ws.secrets = secrets


def secret_status(ws: Workspace) -> dict[str, bool]:
    """Which integrations are configured (never returns the values)."""
    return {name: bool(get_secret(ws, name)) for name in SECRET_NAMES}


def is_dry_run() -> bool:
    return get_settings().dry_run
