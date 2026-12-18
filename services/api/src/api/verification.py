"""Six-digit email codes for password sign-up. One live code per email, 10 minutes, 5 tries."""

import hashlib
import hmac
import logging
import os
import secrets
import threading
from datetime import UTC, datetime, timedelta

from api import mail
from api.db import EmailCodeRow, UserRow, session

log = logging.getLogger(__name__)
TTL = timedelta(minutes=10)
COOLDOWN = timedelta(seconds=60)
MAX_ATTEMPTS = 5


def _spawn(fn, *args) -> None:  # tests swap this for a direct call
    threading.Thread(target=fn, args=args, daemon=True).start()


def _send_safely(*args) -> None:
    try:
        mail.send(*args)
    except Exception:
        log.exception("verification mail failed")


def required() -> bool:
    # fail safe: on unless REQUIRE_EMAIL_VERIFICATION=0
    return os.environ.get("REQUIRE_EMAIL_VERIFICATION") != "0"


def _hash(email: str, code: str) -> str:
    key = os.environ["SESSION_SECRET"].encode()  # startup refuses to run without it when verification is on
    return hmac.new(key, f"{email}:{code}".encode(), hashlib.sha256).hexdigest()


def send_code(email: str, purpose: str = "verify") -> bool:
    """Issue and email a fresh code; False while the resend cooldown is running."""
    now = datetime.now(UTC)
    with session() as db:
        row = db.get(EmailCodeRow, (email, purpose), with_for_update=True)
        if row and now - row.sent_at < COOLDOWN:
            return False
        live = row is not None and row.expires_at > now
        if live and row.attempts >= MAX_ATTEMPTS:
            return False  # locked until the window ends; resending must not reset the guess count
        code = f"{secrets.randbelow(10**6):06d}"
        if row is None:
            row = EmailCodeRow(email=email, purpose=purpose)
            db.add(row)
        row.code_hash, row.attempts, row.sent_at, row.expires_at = _hash(email, code), row.attempts if live else 0, now, now + TTL
        db.commit()
    text, html = mail.code_email(code, int(TTL.total_seconds() // 60))
    # off the request thread: SMTP latency must not reveal which accounts exist
    _spawn(_send_safely, email, f"{code} is your Edifeye code", text, html)
    return True


def check_code(email: str, code: str) -> UserRow | None:
    """Mark the account verified when the code matches; None for any failure (no detail leaked)."""
    now = datetime.now(UTC)
    with session() as db:
        row = db.get(EmailCodeRow, (email, "verify"), with_for_update=True)
        user = db.query(UserRow).filter(UserRow.email == email).one_or_none()
        if row is None or user is None or row.expires_at < now or row.attempts >= MAX_ATTEMPTS:
            return None
        row.attempts += 1
        if not hmac.compare_digest(row.code_hash, _hash(email, code.strip())):
            db.commit()
            return None
        user.email_verified_at = now
        db.delete(row)
        db.commit()
        db.refresh(user)
        return user


def check_reset(email: str, code: str) -> UserRow | None:
    """Consume a reset code; the matching password account, or None for any failure."""
    now = datetime.now(UTC)
    with session() as db:
        row = db.get(EmailCodeRow, (email, "reset"), with_for_update=True)
        user = db.query(UserRow).filter(UserRow.email == email).one_or_none()
        if row is None or user is None or not user.password_hash or row.expires_at < now or row.attempts >= MAX_ATTEMPTS:
            return None
        row.attempts += 1
        if not hmac.compare_digest(row.code_hash, _hash(email, code.strip())):
            db.commit()
            return None
        db.delete(row)
        db.commit()
        db.refresh(user)
        return user
