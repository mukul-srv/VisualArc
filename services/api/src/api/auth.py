"""Accounts: email+password and GitHub/Google OAuth, with server-side sessions.

Session cookie = random 32-byte token; only its SHA-256 is stored (sessions.id), so a DB
leak cannot be replayed. Logout deletes the row (revocation). `current_user` is the guard
dependency for every other /api/v1 router. Ownership checks are NOT here (subtask 03).
"""

import hashlib
import logging
import os
import re
import secrets
import time
import unicodedata
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from authlib.integrations.starlette_client import OAuth
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from api import verification
from api.access import claim_invites
from api.db import EmailCodeRow, OAuthAccountRow, SessionRow, UserRow, session
from api.storage import new_id

router = APIRouter(prefix="/api/v1/auth")

COOKIE = "session"
SESSION_DAYS = 30  # cookie lifetime; the server cuts a session idle for IDLE_DAYS
IDLE_DAYS = 14
MIN_PASSWORD = 10
NOTICE_VERSION = "2026-12-23"  # privacy notice and terms; mirrors apps/web/src/lib/legal.ts
_EMAIL = re.compile(r"^[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+$")  # dot-free labels: no backtracking blow-up
_hasher = PasswordHasher()
# verified against when the email is unknown, so timing does not reveal whether it exists
_DUMMY_HASH = _hasher.hash("not-a-real-password")


# ---- sessions ---------------------------------------------------------------------------


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id: str) -> str:
    """Store a new session for the user and return the raw cookie token."""
    token = secrets.token_urlsafe(32)
    with session() as db:
        db.add(
            SessionRow(
                id=_digest(token),
                user_id=user_id,
                expires_at=datetime.now(UTC) + timedelta(days=IDLE_DAYS),
            )
        )
        db.commit()
    return token


def cookie_secure() -> bool:
    return os.environ.get("AUTH_COOKIE_SECURE", "").lower() in ("1", "true", "yes")


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        secure=cookie_secure(),
        path="/",
    )


def optional_user(request: Request) -> UserRow | None:
    try:
        return current_user(request)
    except HTTPException:
        return None


def current_user(request: Request) -> UserRow:
    """FastAPI guard: the user owning a live session cookie, else 401."""
    token = request.cookies.get(COOKIE)
    if token:
        with session() as db:
            row = db.get(SessionRow, _digest(token))
            now = datetime.now(UTC)
            # idle limit, and an absolute one: a stolen token that stays in use must still end
            if row is not None and row.expires_at > now and row.created_at > now - timedelta(days=SESSION_DAYS):
                user = db.get(UserRow, row.user_id)
                if user is not None:
                    if row.expires_at < now + timedelta(days=IDLE_DAYS - 1):  # slide, at most one write a day
                        row.expires_at = now + timedelta(days=IDLE_DAYS)
                        db.commit()
                    return user
            if row is not None:  # expired: tidy up
                db.delete(row)
                db.commit()
    raise HTTPException(401, "not authenticated")


CurrentUser = Annotated[UserRow, Depends(current_user)]


# ---- rate limit -------------------------------------------------------------------------

_hits: dict[str, deque[float]] = defaultdict(deque)


_last_sweep = 0.0


def _client_ip(request: Request) -> str:
    # TRUSTED_PROXY_HOPS = proxies in front of the API that each append the address they saw
    # (default 0; set it only where a proxy is deployed). The client is then the Nth entry from the right.
    # 0 = no proxy: ignore X-Forwarded-For (spoofable) and use the socket address.
    hops = proxy_hops()
    fwd = request.headers.get("x-forwarded-for")
    if hops > 0 and fwd:
        parts = [p.strip() for p in fwd.split(",") if p.strip()]  # "1.2.3.4," has one entry
        if hops <= len(parts):  # fewer entries than proxies: the header did not come through them all
            return parts[-hops]
    return request.client.host if request.client else "?"


def proxy_hops() -> int:
    """TRUSTED_PROXY_HOPS as a non-negative int; the app checks it once at startup."""
    raw = os.environ.get("TRUSTED_PROXY_HOPS", "0")
    if not (raw.isascii() and raw.isdecimal()):
        raise RuntimeError(f"TRUSTED_PROXY_HOPS must be a non-negative integer, got {raw!r}")
    return int(raw)


def _hit(key: str, limit: int, message: str) -> None:
    # shortcut: in-process sliding window; each worker counts separately and a restart resets it.
    # Use a shared store (Redis/Postgres) when running several workers.
    global _last_sweep
    now = time.monotonic()
    if now - _last_sweep > 60:  # drop keys whose window has passed so _hits cannot grow without bound
        _last_sweep = now
        for k, d in list(_hits.items()):
            if not d or now - d[-1] > 60:
                _hits.pop(k, None)
    hits = _hits[key]
    while hits and now - hits[0] > 60:
        hits.popleft()
    if len(hits) >= limit:
        raise HTTPException(429, message)
    hits.append(now)


_fails: dict[str, deque[float]] = defaultdict(deque)
# Lock per (email, ip) so a stranger cannot lock the owner out; the per-email backstop is higher.
_FAIL_LIMIT, _FAIL_LIMIT_EMAIL, _FAIL_WINDOW, _FAILS_MAX = 10, 100, 15 * 60, 10000


def _recent_fails(key: str) -> deque[float]:
    now = time.monotonic()
    d = _fails[key]
    while d and now - d[0] > _FAIL_WINDOW:
        d.popleft()
    if not d:
        _fails.pop(key, None)
    return d


def _check_login_lock(email: str, ip: str) -> bool:
    """429 while this (email, ip) is locked. True when only the any-IP email backstop is hit: the caller then
    lets a correct password through, so a stranger spreading failures over many IPs cannot lock the owner out.
    shortcut: in-process like _hit; each worker counts separately. Move to a shared store with several workers."""
    if len(_recent_fails(f"{email}|{ip}")) >= _FAIL_LIMIT:
        raise HTTPException(429, "too many failed sign-ins; try again later")
    return len(_recent_fails(email)) >= _FAIL_LIMIT_EMAIL


def _clear_fails(email: str) -> None:
    for k in [k for k in _fails if k == email or k.startswith(f"{email}|")]:
        _fails.pop(k, None)


def _record_fail(email: str, ip: str) -> None:
    now = time.monotonic()
    if len(_fails) >= _FAILS_MAX - 1:  # room for 2 keys; prune expired entries, then evict oldest-inserted to hold the cap
        for k, d in list(_fails.items()):
            if not d or now - d[-1] > _FAIL_WINDOW:
                _fails.pop(k, None)
        while len(_fails) >= _FAILS_MAX - 1:
            _fails.pop(next(iter(_fails)))
    for k in (f"{email}|{ip}", email):
        _recent_fails(k)
        _fails[k].append(now)


def rate_limit(request: Request) -> None:
    _hit(f"auth:{_client_ip(request)}", int(os.environ.get("AUTH_RATE_LIMIT_PER_MIN", "10")),
         "too many attempts; try again in a minute")


def user_rate_limit(bucket: str, env: str, default: int):
    """Dependency: `default` calls per minute per signed-in user (env overrides it)."""

    def dep(user: CurrentUser) -> None:
        _hit(f"{bucket}:{user.id}", int(os.environ.get(env, default)), "too many requests; try again in a minute")

    return dep


def mutation_rate_limit(request: Request, user: CurrentUser) -> None:
    """Router dependency: caps writes (not reads) per user per minute; each write may store a version."""
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        _hit(f"mutate:{user.id}", int(os.environ.get("MUTATION_RATE_LIMIT_PER_MIN", "60")),
             "too many requests; try again in a minute")


# ---- models -----------------------------------------------------------------------------


def _norm_email(v: str) -> str:
    v = v.strip().lower()
    if len(v) > 254 or not _EMAIL.match(v):
        raise ValueError("invalid email address")
    return v


Email = Annotated[str, AfterValidator(_norm_email)]


def _clean_name(v: str | None) -> str | None:
    if v is not None and any(unicodedata.category(c) in ("Cc", "Cf") for c in v):
        raise ValueError("display name must not contain control or direction characters")  # e.g. U+202E
    return v


DisplayName = Annotated[str | None, AfterValidator(_clean_name)]


@lru_cache(maxsize=1)
def _common_passwords() -> frozenset[str]:
    return frozenset((Path(__file__).resolve().parents[2] / "data" / "common-passwords.txt").read_text("utf8").split())


def _check_password(v: str | None) -> str | None:
    if v is not None and (len(set(v)) == 1 or v.lower() in _common_passwords()):
        raise ValueError("choose a less common password")
    return v


NewPassword = Annotated[str | None, AfterValidator(_check_password)]


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Email
    password: str = Field(max_length=1024)


class RegisterRequest(Credentials):
    password: Annotated[str, AfterValidator(_check_password)] = Field(min_length=MIN_PASSWORD, max_length=1024)
    display_name: DisplayName = Field(None, min_length=1, max_length=100)
    consent: Literal[True]  # 18+ and agrees to the privacy notice and terms


class ProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: DisplayName = Field(None, min_length=1, max_length=100)
    current_password: str | None = Field(None, max_length=1024)
    new_password: NewPassword = Field(None, min_length=MIN_PASSWORD, max_length=1024)
    code: str | None = Field(None, pattern=r"^\d{6}$")  # emailed code: re-auth for a first password
    notify_email: bool = None  # optional emails, see api.notify


class ReauthRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str | None = Field(None, max_length=1024)
    code: str | None = Field(None, pattern=r"^\d{6}$")


def require_reauth(user: UserRow, password: str | None, code: str | None) -> None:
    """403 unless the caller proves who they are: the password, or for a no-password account a fresh emailed code."""
    if user.password_hash is not None:
        try:
            good = password is not None and _hasher.verify(user.password_hash, password)
        except (VerificationError, InvalidHashError):
            good = False
    else:
        good = code is not None and verification.check_code_for(user.email, code, "reauth")
    if not good:
        raise HTTPException(403, "confirm with your password" if user.password_hash else "confirm with the emailed code")


def _user_out(u: UserRow) -> dict:
    return {
        "id": u.id,
        "email": u.email,
        "display_name": u.display_name,
        "has_password": u.password_hash is not None,
        "notify_email": u.notify_email,
        "consent_current": u.consent_version == NOTICE_VERSION,  # false: the web asks again (DPDP consent record)
    }


def _login_response(user: UserRow, status_code: int = 200) -> Response:
    resp = JSONResponse(_user_out(user), status_code=status_code)
    _set_cookie(resp, create_session(user.id))
    return resp


# ---- password endpoints -----------------------------------------------------------------


@router.post("/register", status_code=201, dependencies=[Depends(rate_limit)])
def register(req: RegisterRequest):
    need = verification.required()
    now = datetime.now(UTC)
    name = (req.display_name or req.email.split("@")[0]).strip()
    send, notify = True, False
    with session() as db:
        user = db.scalar(select(UserRow).where(UserRow.email == req.email))
        if user is None:
            user = UserRow(id=new_id(), email=req.email, password_hash=_hasher.hash(req.password),
                           display_name=name, email_verified_at=None if need else now,
                           consent_at=now, consent_version=NOTICE_VERSION)
            db.add(user)
        elif need and user.password_hash and user.email_verified_at is None:
            # abandoned sign-up: the newest attempt replaces it, but only once the pending code is
            # dead; while it lives, a stranger must not re-point the account to their password
            code = db.get(EmailCodeRow, (user.email, "verify"), with_for_update=True)
            if code is None or code.expires_at <= now:
                if code is not None:
                    db.delete(code)
                user.password_hash, user.display_name = _hasher.hash(req.password), name
                user.consent_at, user.consent_version = now, NOTICE_VERSION
            else:
                send = False  # same 202, nothing changed; /resend covers a lost mail
        elif need:
            send = False  # a verified (or OAuth) account: same 202, the owner gets a notice instead
            notify = True
        else:
            raise HTTPException(409, "an account with this email already exists")
        try:
            db.commit()
            db.refresh(user)
        except IntegrityError:  # another sign-up with this email landed after the check above
            db.rollback()
            if not need:
                raise HTTPException(409, "an account with this email already exists") from None
            send = False  # that sign-up sends the code
    if need:
        if send:
            verification.send_code(req.email)
        elif notify:
            verification.send_notice(req.email)
        # one message for every 202, so it cannot tell a new address from a pending one
        return JSONResponse({"verify": True, "email": req.email,
                             "message": "A code was sent to this email. If you registered recently, use that code or ask for a new one."},
                            status_code=202)
    return _login_response(user, 201)


class CodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Email
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class VerifyRequest(CodeRequest):
    password: Annotated[str, AfterValidator(_check_password)] = Field(min_length=MIN_PASSWORD, max_length=1024)


class ResendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Email


@router.post("/verify", dependencies=[Depends(rate_limit)])
def verify(req: VerifyRequest):
    # whoever proves the mailbox sets the password: the sign-up may have been started by someone else
    user = verification.check_code(req.email, req.code, lambda: _hasher.hash(req.password))
    if user is None:
        raise HTTPException(400, "that code is wrong or has expired")
    with session() as db:
        claim_invites(db, db.get(UserRow, user.id))  # fresh row: merge() would write the stale hash back  # the address is now proven, so pending invites may convert
        db.commit()
    return _login_response(user)


@router.post("/resend", status_code=204, dependencies=[Depends(rate_limit)])
def resend(req: ResendRequest, background: BackgroundTasks):
    background.add_task(_send_verify, req.email)  # after the answer, so timing never shows the address
    return Response(status_code=204, background=background)


def _send_verify(email: str) -> None:
    with session() as db:
        user = db.scalar(select(UserRow).where(UserRow.email == email))
    if user and user.password_hash and user.email_verified_at is None and verification.required():
        verification.send_code(user.email)


class ResetRequest(CodeRequest):
    new_password: Annotated[str, AfterValidator(_check_password)] = Field(min_length=MIN_PASSWORD, max_length=1024)


@router.post("/reset/request", status_code=204, dependencies=[Depends(rate_limit)])
def reset_request(req: ResendRequest, background: BackgroundTasks):
    background.add_task(_send_reset, req.email)  # lookup and send run after the answer, so timing never shows the address
    return Response(status_code=204, background=background)


def _send_reset(email: str) -> None:
    with session() as db:
        user = db.scalar(select(UserRow).where(UserRow.email == email))
    # OAuth-only accounts have no password to reset
    if user and user.password_hash:
        verification.send_code(user.email, "reset")


@router.post("/reset", status_code=204, dependencies=[Depends(rate_limit)])
def reset_password(req: ResetRequest):
    user = verification.check_reset(req.email, req.code)
    if user is None:
        raise HTTPException(400, "that code is wrong or has expired")
    with session() as db:
        # the emailed code proves the mailbox, so the account counts as verified and pending invites convert
        db.execute(update(UserRow).where(UserRow.id == user.id).values(
            password_hash=_hasher.hash(req.new_password), email_verified_at=user.email_verified_at or datetime.now(UTC)))
        db.execute(delete(SessionRow).where(SessionRow.user_id == user.id))  # every device signs out
        claim_invites(db, db.get(UserRow, user.id))  # fresh row: merge() would write the stale hash back
        db.commit()
    _clear_fails(user.email)  # the new password must not hit the old lock
    return Response(status_code=204)


@router.post("/login", dependencies=[Depends(rate_limit)])
def login(req: Credentials, request: Request):
    ip = _client_ip(request)
    backstop = _check_login_lock(req.email, ip)
    with session() as db:
        user = db.scalar(select(UserRow).where(UserRow.email == req.email))
    # one generic failure for unknown email, OAuth-only account and wrong password
    stored = user.password_hash if user and user.password_hash else _DUMMY_HASH
    try:
        ok = _hasher.verify(stored, req.password) and stored is not _DUMMY_HASH
    except (VerificationError, InvalidHashError):
        ok = False
    if not ok or user is None:
        _record_fail(req.email, ip)
        if backstop:
            raise HTTPException(429, "too many failed sign-ins; try again later")
        raise HTTPException(401, "Wrong email or password.")
    _fails.pop(f"{req.email}|{ip}", None)
    if _hasher.check_needs_rehash(stored):  # parameters changed since the hash was made
        with session() as db:
            db.execute(update(UserRow).where(UserRow.id == user.id).values(password_hash=_hasher.hash(req.password)))
            db.commit()
    if user.email_verified_at is None and verification.required():
        verification.send_code(user.email)
        raise HTTPException(403, "email_not_verified")
    return _login_response(user)


@router.post("/logout", status_code=204)
def logout(request: Request):
    token = request.cookies.get(COOKIE)
    if token:
        with session() as db:
            db.execute(delete(SessionRow).where(SessionRow.id == _digest(token)))
            db.commit()
    resp = Response(status_code=204)
    resp.delete_cookie(COOKIE, path="/")
    return resp


@router.get("/me")
def me(request: Request):
    """Anonymous visitors get 200 null (no console 401 on public pages)."""
    user = optional_user(request)
    return _user_out(user) if user else None


class ConsentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consent: Literal[True]


@router.post("/consent", dependencies=[Depends(rate_limit)])
def accept_consent(_: ConsentRequest, user: CurrentUser):
    """Record consent to the current notice version (asked again after NOTICE_VERSION changes)."""
    with session() as db:
        db.execute(update(UserRow).where(UserRow.id == user.id).values(
            consent_at=datetime.now(UTC), consent_version=NOTICE_VERSION))
        db.commit()
        return _user_out(db.get(UserRow, user.id))


@router.post("/reauth/code", status_code=204,
             dependencies=[Depends(user_rate_limit("reauth", "PROFILE_RATE_LIMIT_PER_MIN", 5))])
def reauth_code(user: CurrentUser):
    """Email a confirmation code to an account that has no password."""
    if user.password_hash is None:
        verification.send_code(user.email, "reauth")
    return Response(status_code=204)


@router.delete("/sessions", status_code=204)
def sign_out_others(request: Request, user: CurrentUser):
    keep = _digest(request.cookies.get(COOKIE, ""))
    with session() as db:
        db.execute(delete(SessionRow).where(SessionRow.user_id == user.id, SessionRow.id != keep))
        db.commit()
    return Response(status_code=204)


@router.patch("/profile", dependencies=[Depends(user_rate_limit("profile", "PROFILE_RATE_LIMIT_PER_MIN", 5))])
def update_profile(req: ProfileRequest, request: Request, user: CurrentUser):
    with session() as db:
        row = db.get(UserRow, user.id)
        if req.new_password is not None:
            if row.password_hash is not None:
                try:
                    good = req.current_password is not None and _hasher.verify(
                        row.password_hash, req.current_password
                    )
                except (VerificationError, InvalidHashError):
                    good = False
                if not good:
                    raise HTTPException(400, "current password is incorrect")
                # a password change signs out every other device
                keep = _digest(request.cookies.get(COOKIE, ""))
                db.execute(delete(SessionRow).where(SessionRow.user_id == row.id, SessionRow.id != keep))
            else:
                require_reauth(row, None, req.code)  # first password: other sessions stay (a thief must not lock the owner out)
            row.password_hash = _hasher.hash(req.new_password)
        if req.display_name is not None:
            row.display_name = req.display_name.strip()
        if req.notify_email is not None:
            row.notify_email = req.notify_email
        db.commit()
        return _user_out(row)


# ---- OAuth ------------------------------------------------------------------------------

PROVIDERS = {
    "github": {
        "authorize_url": "https://github.com/login/oauth/authorize",
        "access_token_url": "https://github.com/login/oauth/access_token",
        "api_base_url": "https://api.github.com/",
        "client_kwargs": {"scope": "read:user user:email"},
    },
    "google": {
        "authorize_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "access_token_url": "https://oauth2.googleapis.com/token",
        "api_base_url": "https://openidconnect.googleapis.com/v1/",
        # gives authlib the jwks_uri it needs to verify Google's id_token
        "server_metadata_url": "https://accounts.google.com/.well-known/openid-configuration",
        "client_kwargs": {"scope": "openid email profile"},
    },
}


def _creds(provider: str) -> tuple[str, str] | None:
    p = provider.upper()
    cid, secret = os.environ.get(f"{p}_CLIENT_ID"), os.environ.get(f"{p}_CLIENT_SECRET")
    return (cid, secret) if cid and secret else None


def configured_providers() -> dict[str, bool]:
    return {p: _creds(p) is not None for p in PROVIDERS}


def web_base() -> str:
    return os.environ.get("WEB_BASE_URL", "http://localhost:3000").rstrip("/")


def _client(provider: str):
    """Authlib client for a configured provider; 404 unknown, 503 not configured."""
    if provider not in PROVIDERS:
        raise HTTPException(404, "unknown provider")
    creds = _creds(provider)
    if creds is None:
        raise HTTPException(
            503,
            f"{provider} login is not configured: set {provider.upper()}_CLIENT_ID and "
            f"{provider.upper()}_CLIENT_SECRET on the API",
        )
    oauth = OAuth()  # cheap; built per request so env changes apply without a restart
    oauth.register(name=provider, client_id=creds[0], client_secret=creds[1], **PROVIDERS[provider])
    return getattr(oauth, provider)


@dataclass
class OAuthProfile:
    provider_user_id: str
    email: str | None
    email_verified: bool
    name: str | None


async def fetch_profile(provider: str, request: Request) -> OAuthProfile:
    """Exchange the callback code for a token and read the provider profile.
    The only network-touching step; tests replace it."""
    client = _client(provider)
    token = await client.authorize_access_token(request)
    if provider == "google":
        info = (await client.get("userinfo", token=token)).json()
        return OAuthProfile(
            str(info["sub"]), info.get("email"), bool(info.get("email_verified")), info.get("name")
        )
    user = (await client.get("user", token=token)).json()
    emails = (await client.get("user/emails", token=token)).json()
    primary = next((e for e in emails if e.get("primary") and e.get("verified")), None)
    return OAuthProfile(
        str(user["id"]), primary["email"] if primary else None, primary is not None,
        user.get("name") or user.get("login"),
    )


def _safe_next(value: str | None) -> str:
    # same-site relative path only, so the callback cannot redirect off-site
    if not value or "\\" in value or "%5c" in value.lower() or not value.startswith("/") or value.startswith("//"):
        return "/"
    parts = urlsplit(value)
    return value if not parts.scheme and not parts.netloc else "/"


@router.get("/providers")
def providers():
    return configured_providers()


@router.get("/oauth/{provider}/login")
async def oauth_login(provider: str, request: Request, next: str | None = None):
    client = _client(provider)
    request.session["next"] = _safe_next(next)
    redirect_uri = f"{web_base()}/api/v1/auth/oauth/{provider}/callback"
    return await client.authorize_redirect(request, redirect_uri)


def _fail(code: str) -> RedirectResponse:
    return RedirectResponse(f"/login?{urlencode({'error': code})}", status_code=302)


def user_for_profile(provider: str, p: OAuthProfile) -> UserRow | str:
    """The account for this provider identity: existing link, else an existing OAuth-only
    user with the same VERIFIED email (linked), else a new OAuth-only user. Returns an
    error code instead when there is no verified email ("no_verified_email") or the email
    belongs to a VERIFIED password account ("email_exists"). An unverified password account
    is taken over (password cleared, marked verified) so squatting cannot block the owner."""
    with session() as db:
        link = db.scalar(
            select(OAuthAccountRow).where(
                OAuthAccountRow.provider == provider,
                OAuthAccountRow.provider_user_id == p.provider_user_id,
            )
        )
        if link is not None:
            return db.get(UserRow, link.user_id)
        if not p.email or not p.email_verified:
            return "no_verified_email"
        email = p.email.strip().lower()
        user = db.scalar(select(UserRow).where(UserRow.email == email))
        if user is not None and user.password_hash is not None:
            if user.email_verified_at is not None:
                return "email_exists"
            # unverified sign-up cannot block the real owner: provider-verified login takes it over
            user.password_hash, user.email_verified_at = None, datetime.now(UTC)
            user.consent_at, user.consent_version = datetime.now(UTC), NOTICE_VERSION
            code = db.get(EmailCodeRow, (email, "verify"))
            if code is not None:
                db.delete(code)
            db.execute(delete(SessionRow).where(SessionRow.user_id == user.id))  # the squatter's logins end
        if user is None:
            user = UserRow(
                id=new_id(), email=email, password_hash=None,
                display_name=(p.name or email.split("@")[0]).strip()[:100],
                email_verified_at=datetime.now(UTC),  # provider-verified
                # the sign-in buttons carry the same notice as the sign-up checkbox
                consent_at=datetime.now(UTC), consent_version=NOTICE_VERSION,
            )
            db.add(user)
            db.flush()
        # email is provider-verified here (password register is not), so pending invites may convert
        claim_invites(db, user)
        db.add(OAuthAccountRow(
            id=new_id(), provider=provider, provider_user_id=p.provider_user_id, user_id=user.id
        ))
        db.commit()
        return user


@router.get("/oauth/{provider}/callback", dependencies=[Depends(rate_limit)])
async def oauth_callback(provider: str, request: Request):
    _client(provider)  # 404/503 before anything else
    try:
        profile = await fetch_profile(provider, request)
    except Exception:
        logging.getLogger("uvicorn.error").exception("%s oauth callback failed", re.sub(r"\W", "", provider))
        return _fail("oauth_failed")
    user = await run_in_threadpool(user_for_profile, provider, profile)
    if isinstance(user, str):
        return _fail(user)
    resp = RedirectResponse(_safe_next(request.session.pop("next", "/")), status_code=302)
    _set_cookie(resp, create_session(user.id))
    return resp
