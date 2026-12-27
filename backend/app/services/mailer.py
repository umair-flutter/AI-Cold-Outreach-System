"""Native sending (SMTP) and reply fetching (IMAP) for inboxes you connect directly."""
import email
import email.utils
import imaplib
import logging
import smtplib
import uuid
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from email.message import EmailMessage

from ..config import get_settings
from ..models import Inbox
from ..security import decrypt
from .secrets import is_dry_run

log = logging.getLogger(__name__)


class SendError(RuntimeError):
    pass


def build_message(inbox: Inbox, to: str, subject: str, body: str, unsubscribe_url: str,
                  in_reply_to: str = "") -> EmailMessage:
    msg = EmailMessage()
    domain = inbox.email.split("@")[-1]
    msg["Message-ID"] = f"<{uuid.uuid4().hex}@{domain}>"
    msg["From"] = email.utils.formataddr((inbox.from_name, inbox.email))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = email.utils.formatdate(localtime=False)
    # RFC 8058 one-click unsubscribe - required by Gmail/Yahoo for bulk senders
    msg["List-Unsubscribe"] = f"<{unsubscribe_url}>, <mailto:{inbox.email}?subject=unsubscribe>"
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(body)  # plain text: best deliverability for cold email
    return msg


def send_smtp(inbox: Inbox, msg: EmailMessage) -> str:
    if is_dry_run():
        log.info("[dry-run send] %s -> %s: %s", inbox.email, msg["To"], msg["Subject"])
        return msg["Message-ID"]
    password = decrypt(inbox.smtp_password_enc)
    if not (inbox.smtp_host and password):
        raise SendError(f"Inbox {inbox.email} has no SMTP host/password")
    user = inbox.smtp_username or inbox.email
    password = clean_password(inbox.smtp_host, password)
    try:
        server = _connect(inbox)
        with server:
            try:
                server.login(user, password)
            except smtplib.SMTPServerDisconnected:
                # Gmail sometimes hangs up on a rejected AUTH PLAIN instead of answering. Retry with
                # AUTH LOGIN on a new connection to get the real reason (usually 535 bad credentials).
                server = _connect(inbox)
                server.ehlo()
                server.user, server.password = user, password
                server.auth("LOGIN", server.auth_login, initial_response_ok=False)
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError as e:
        raise SendError(explain_auth_error(inbox, e)) from e
    except (smtplib.SMTPException, OSError) as e:
        raise SendError(str(e)) from e
    return msg["Message-ID"]


def _connect(inbox: Inbox) -> smtplib.SMTP:
    if inbox.smtp_port == 465:
        return smtplib.SMTP_SSL(inbox.smtp_host, inbox.smtp_port, timeout=30)
    server = smtplib.SMTP(inbox.smtp_host, inbox.smtp_port, timeout=30)
    server.starttls()
    return server


def clean_password(host: str, password: str) -> str:
    """Google shows app passwords as 'abcd efgh ijkl mnop'; the spaces are not part of the password."""
    if any(h in (host or "").lower() for h in ("gmail", "googlemail", "google")):
        return password.replace(" ", "")
    return password


def explain_auth_error(inbox: Inbox, e: smtplib.SMTPAuthenticationError) -> str:
    detail = (e.smtp_error or b"").decode(errors="replace").replace("\n", " ")
    if "gmail" in (inbox.smtp_host or "").lower() or "google" in (inbox.smtp_host or "").lower():
        return (f"Gmail rejected the login for {inbox.smtp_username or inbox.email} ({e.smtp_code}). "
                "Use a 16-letter App Password created while signed in to this same Google account "
                "(myaccount.google.com/apppasswords, needs 2-Step Verification), not the normal password.")
    return f"Login rejected ({e.smtp_code}): {detail}"


def _decode(value: str | None) -> str:
    return str(make_header(decode_header(value))) if value else ""


def _text_body(msg: email.message.Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition")):
                return part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="ignore")
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                from bs4 import BeautifulSoup

                html = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="ignore")
                return BeautifulSoup(html, "html.parser").get_text("\n")
        return ""
    payload = msg.get_payload(decode=True) or b""
    return payload.decode(msg.get_content_charset() or "utf-8", errors="ignore")


def fetch_replies(inbox: Inbox, since_days: int = 3) -> list[dict]:
    """Return unseen inbound messages: {from_email, subject, body, in_reply_to, message_id}."""
    if is_dry_run() or not inbox.imap_host:
        return []
    password = decrypt(inbox.smtp_password_enc)
    out = []
    try:
        with imaplib.IMAP4_SSL(inbox.imap_host, inbox.imap_port, timeout=30) as imap:
            imap.login(inbox.smtp_username or inbox.email, clean_password(inbox.imap_host, password))
            imap.select("INBOX")
            since = (datetime.utcnow() - timedelta(days=since_days)).strftime("%d-%b-%Y")
            _, data = imap.search(None, f'(UNSEEN SINCE "{since}")')
            for num in data[0].split()[:200]:
                # BODY.PEEK leaves the message unread: the inbox may be a person's real mailbox, and
                # duplicates are skipped by Message-ID instead (see worker.sync_inboxes)
                _, msg_data = imap.fetch(num, "(BODY.PEEK[])")
                msg = email.message_from_bytes(msg_data[0][1])
                out.append({
                    "from_email": email.utils.parseaddr(msg.get("From"))[1].lower(),
                    "subject": _decode(msg.get("Subject")),
                    "body": _text_body(msg)[:20000],
                    "in_reply_to": msg.get("In-Reply-To", ""),
                    "message_id": msg.get("Message-ID", ""),
                    "original_recipient": _bounce_recipient(msg),
                })
    except (imaplib.IMAP4.error, OSError) as e:
        log.warning("IMAP fetch failed for %s: %s", inbox.email, e)
    return out


def _bounce_recipient(msg: email.message.Message) -> str:
    """For DSN bounces, the address that failed."""
    for part in msg.walk():
        if part.get_content_type() == "message/delivery-status":
            for sub in part.get_payload():
                rcpt = sub.get("Final-Recipient") or sub.get("Original-Recipient")
                if rcpt:
                    return rcpt.split(";")[-1].strip().lower()
    return ""


def public_url() -> str:
    return get_settings().public_base_url
