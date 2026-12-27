"""Auth (JWT), secret encryption (Fernet) and signed public tokens (unsubscribe / tracking)."""
import base64
import hashlib
import hmac
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings

settings = get_settings()


# ---------- passwords ----------
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


# ---------- JWT ----------
def create_access_token(email: str, hours: int = 24 * 7) -> str:
    payload = {"sub": email, "exp": datetime.now(timezone.utc) + timedelta(hours=hours)}
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")


def decode_access_token(token: str) -> str | None:
    try:
        return jwt.decode(token, settings.secret_key, algorithms=["HS256"])["sub"]
    except jwt.PyJWTError:
        return None


# ---------- secret encryption ----------
def _fernet() -> Fernet:
    key = settings.encryption_key
    if not key:
        key = base64.urlsafe_b64encode(hashlib.sha256(settings.secret_key.encode()).digest()).decode()
    return Fernet(key.encode())


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode() if value else ""


def decrypt(value: str) -> str:
    if not value:
        return ""
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        return ""


# ---------- signed public tokens ----------
def _sig(data: str) -> str:
    return hmac.new(settings.secret_key.encode(), data.encode(), hashlib.sha256).hexdigest()[:24]


def sign_token(kind: str, *parts: int | str) -> str:
    """e.g. sign_token('u', workspace_id, lead_id) -> 'u.3.42.ab12...'"""
    data = ".".join([kind, *map(str, parts)])
    return f"{data}.{_sig(data)}"


def verify_token(token: str, kind: str) -> list[str] | None:
    try:
        data, sig = token.rsplit(".", 1)
    except ValueError:
        return None
    if not hmac.compare_digest(_sig(data), sig):
        return None
    pieces = data.split(".")
    if pieces[0] != kind:
        return None
    return pieces[1:]


def verify_webhook_secret(provided: str | None) -> bool:
    return bool(provided) and hmac.compare_digest(provided, settings.webhook_secret)
