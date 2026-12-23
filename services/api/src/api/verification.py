"""Six-digit email codes for password sign-up. One live code per email, 10 minutes, 5 tries."""

import hashlib
import hmac
import logging
import os
import secrets
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from api import mail
from api.db import EmailCodeRow, UserRow, session

log = logging.getLogger(__name__)
TTL = timedelta(minutes=10)
COOLDOWN = timedelta(seconds=60)
MAX_ATTEMPTS = 5
SEND_CAP, SEND_WINDOW = 5, timedelta(hours=1)  # code mails per email+purpose per window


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
        if row is not None and row.send_window_start and now - row.send_window_start < SEND_WINDOW:
            if row.send_count >= SEND_CAP:
                return False  # hourly cap: dropped silently, callers still answer the same
            row.send_count += 1
        elif row is not None:
            row.send_count, row.send_window_start = 1, now
        code = f"{secrets.randbelow(10**6):06d}"
        if row is None:
            row = EmailCodeRow(email=email, purpose=purpose, send_count=1, send_window_start=now)
            db.add(row)
        row.code_hash, row.attempts, row.sent_at, row.expires_at = _hash(email, code), row.attempts if live else 0, now, now + TTL
        db.commit()
    text, html = mail.code_email(code, int(TTL.total_seconds() // 60), purpose)
    # off the request thread: SMTP latency must not reveal which accounts exist
    _spawn(_send_safely, email, f"{code} is your Edifeye code", text, html)
    return True


def send_notice(email: str) -> None:
    """Tell the owner of an existing account that someone tried to register their address."""
    _spawn(_send_safely, email, "Someone tried to sign up with your email",
           "Someone tried to create an Edifeye account with this email address, which already has one.\n"
           "If it was you, sign in or use the password reset. If not, ignore this email; nothing changed.")


def check_code(email: str, code: str, password_hash: Callable[[], str]) -> UserRow | None:
    """When the code matches, mark the account verified and set its password (hashed only then); None for any
    failure (no detail leaked)."""
    now = datetime.now(UTC)
    with session() as db:
        row = db.get(EmailCodeRow, (email, "verify"), with_for_update=True)
        user = db.query(UserRow).filter(UserRow.email == email).one_or_none()
        if row is None or user is None or user.email_verified_at or row.expires_at < now or row.attempts >= MAX_ATTEMPTS:
            return None
        row.attempts += 1
        if not hmac.compare_digest(row.code_hash, _hash(email, code.strip())):
            db.commit()
            return None
        user.email_verified_at, user.password_hash = now, password_hash()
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


def check_code_for(email: str, code: str, purpose: str) -> bool:
    """Consume a code of the given purpose; False for any failure."""
    now = datetime.now(UTC)
    with session() as db:
        row = db.get(EmailCodeRow, (email, purpose), with_for_update=True)
        if row is None or row.expires_at < now or row.attempts >= MAX_ATTEMPTS:
            return False
        row.attempts += 1
        if not hmac.compare_digest(row.code_hash, _hash(email, code.strip())):
            db.commit()
            return False
        db.delete(row)
        db.commit()
        return True
