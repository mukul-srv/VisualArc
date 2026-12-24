import re
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from api import auth, mail, verification
from api.db import EmailCodeRow, SessionRow, UserRow, session
from api.main import app

pytestmark = pytest.mark.anon

A = "/api/v1/auth"
PW = "correct horse battery"


@pytest.fixture
def sent(monkeypatch):
    """Verification on; captured mail as a list of (to, body)."""
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "1")
    box: list[tuple[str, str]] = []
    monkeypatch.setattr(mail, "send", lambda to, subject, body, html=None, **kw: box.append((to, body + (html or ""))))
    monkeypatch.setattr(verification, "_spawn", lambda fn, *a: fn(*a))
    return box


@pytest.fixture
def client():
    return TestClient(app)


def _code(sent) -> str:
    return re.search(r"\b(\d{6})\b", sent[-1][1]).group(1)


def _register(c, email="v@verify.example"):
    return c.post(f"{A}/register", json={"email": email, "password": PW, "consent": True})


def _expire_code(email):
    with session() as db:
        db.execute(update(EmailCodeRow).where(EmailCodeRow.email == email).values(expires_at=datetime.now(UTC) - timedelta(minutes=1)))
        db.commit()


def _expire_cooldown(email):
    with session() as db:
        db.execute(update(EmailCodeRow).where(EmailCodeRow.email == email).values(sent_at=datetime.now(UTC) - timedelta(minutes=2)))
        db.commit()


def test_register_waits_for_code_then_verify_logs_in(client, sent):
    r = _register(client)
    assert r.status_code == 202 and r.json()["verify"] is True and r.json()["email"] == "v@verify.example"
    assert client.get(f"{A}/me").json() is None  # no session before the code
    v = client.post(f"{A}/verify", json={"email": "v@verify.example", "password": PW, "code": _code(sent)})
    assert v.status_code == 200 and client.get(f"{A}/me").status_code == 200
    with session() as db:
        assert db.scalar(select(UserRow.email_verified_at).where(UserRow.email == "v@verify.example"))


def test_wrong_code_and_attempt_cap(client, sent):
    _register(client, "w@verify.example")
    good = _code(sent)
    bad = "000000" if good != "000000" else "111111"
    for _ in range(verification.MAX_ATTEMPTS):
        assert client.post(f"{A}/verify", json={"email": "w@verify.example", "password": PW, "code": bad}).status_code == 400
    # locked: even the right code fails once the cap is hit
    assert client.post(f"{A}/verify", json={"email": "w@verify.example", "password": PW, "code": good}).status_code == 400


def test_expired_code_rejected(client, sent):
    _register(client, "x@verify.example")
    with session() as db:
        db.execute(update(EmailCodeRow).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        db.commit()
    assert client.post(f"{A}/verify", json={"email": "x@verify.example", "password": PW, "code": _code(sent)}).status_code == 400


def test_login_blocked_until_verified_and_resends(client, sent):
    _register(client, "l@verify.example")
    _expire_cooldown("l@verify.example")
    r = client.post(f"{A}/login", json={"email": "l@verify.example", "password": PW})
    assert r.status_code == 403 and r.json()["detail"] == "email_not_verified" and len(sent) == 2


def test_resend_cooldown_and_no_enumeration(client, sent):
    _register(client, "c@verify.example")
    assert client.post(f"{A}/resend", json={"email": "c@verify.example"}).status_code == 204
    assert len(sent) == 1  # cooldown
    assert client.post(f"{A}/resend", json={"email": "nobody@verify.example"}).status_code == 204
    assert len(sent) == 1


def test_whoever_proves_the_mailbox_sets_the_password(client, sent):
    strangers = "another long password"
    email = "a@verify.example"
    client.post(f"{A}/register", json={"email": email, "password": strangers, "consent": True})
    code = _code(sent)
    assert _register(client, email).status_code == 202 and len(sent) == 1  # the live code stands, nothing is re-pointed
    assert client.post(f"{A}/verify", json={"email": email, "password": "short", "code": code}).status_code == 422
    assert client.post(f"{A}/verify", json={"email": email, "password": PW, "code": code}).status_code == 200
    client.post(f"{A}/logout")
    assert client.post(f"{A}/login", json={"email": email, "password": strangers}).status_code == 401
    assert client.post(f"{A}/login", json={"email": email, "password": PW}).status_code == 200


def test_code_mail_says_what_the_code_does():
    for purpose, says in (("verify", "finish creating your account"), ("reset", "choose a new password"), ("reauth", "confirm the change")):
        html = mail.code_email("123456", 10, purpose)[1]
        assert says in html and ("creating your account" in html) == (purpose == "verify")


def test_expired_signup_can_be_retaken_verified_cannot(client, sent):
    _register(client, "e@verify.example")
    _expire_code("e@verify.example")
    assert client.post(f"{A}/register", json={"email": "e@verify.example", "password": "another long password", "consent": True}).status_code == 202
    client.post(f"{A}/verify", json={"email": "e@verify.example", "password": "another long password", "code": _code(sent)})
    before = len(sent)
    # uniform reply (S7): no 409 that would reveal the account; the owner gets a notice, no code
    assert client.post(f"{A}/register", json={"email": "e@verify.example", "password": PW, "consent": True}).status_code == 202
    assert [to for to, _ in sent[before:]] == ["e@verify.example"] and "already has one" in sent[-1][1]
    client.post(f"{A}/logout")
    assert client.post(f"{A}/login", json={"email": "e@verify.example", "password": "another long password"}).status_code == 200


def test_unset_flag_without_mailer_still_requires_code(client, monkeypatch):
    monkeypatch.delenv("REQUIRE_EMAIL_VERIFICATION", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert _register(client, "n@verify.example").status_code == 202


def test_mail_failure_is_logged(monkeypatch, caplog):
    def boom(*a):
        raise OSError("smtp down")

    monkeypatch.setattr(mail, "send", boom)
    verification._send_safely("a@b.co", "s", "b")
    assert "verification mail failed" in caplog.text


def test_startup_refuses_without_secret(monkeypatch):
    from api.main import check_secrets

    monkeypatch.delenv("SESSION_SECRET", raising=False)
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "1")
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        check_secrets()
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "0")
    monkeypatch.setenv("GITHUB_CLIENT_ID", "x")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "y")
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        check_secrets()


def test_off_flag_keeps_instant_login(client, monkeypatch):
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "0")
    assert _register(client, "o@verify.example").status_code == 201
    assert client.get(f"{A}/me").status_code == 200


def test_email_has_html_part_with_code(client, sent):
    _register(client, "h@verify.example")
    assert "<table" in sent[-1][1] and f">{_code(sent)[0]}</td>" in sent[-1][1]


def test_smtp_message_embeds_logo_images(monkeypatch):
    sent_msgs = []

    class Fake:
        def __init__(self, *a, **k): ...
        def __enter__(self): return self
        def __exit__(self, *a): ...
        def login(self, *a): ...
        def send_message(self, m): sent_msgs.append(m)

    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.setenv("SMTP_PORT", "465")
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", Fake)
    text, html = mail.code_email("123456", 10)
    mail.send("a@b.co", "s", text, html)
    cids = {p["Content-ID"] for p in sent_msgs[0].walk() if p.get_content_maintype() == "image"}
    assert cids == {"<wordmark>", "<mark>"}


def test_resend_does_not_reset_guess_count(client, sent):
    _register(client)
    email = "v@verify.example"
    for _ in range(verification.MAX_ATTEMPTS):
        client.post(f"{A}/verify", json={"email": email, "password": PW, "code": "000000"})
    _expire_cooldown(email)
    n = len(sent)
    client.post(f"{A}/resend", json={"email": email})
    assert len(sent) == n  # locked until the window ends: no fresh code, no fresh guesses


def _oauth_profile(monkeypatch, email, uid="sq-1"):
    from api import auth

    async def fake(provider, request):
        return auth.OAuthProfile(provider_user_id=uid, email=email, email_verified=True, name="Own")

    monkeypatch.setattr(auth, "fetch_profile", fake)
    monkeypatch.setattr(auth, "_client", lambda p: object())


def test_oauth_takes_over_unverified_password_account(client, sent, monkeypatch):
    _register(client, "sq@verify.example")  # squatter: unverified, code pending
    _oauth_profile(monkeypatch, "sq@verify.example")
    with session() as db:
        uid = db.scalar(select(UserRow.id).where(UserRow.email == "sq@verify.example"))
    old = auth.create_session(uid)  # a login the squatter already holds
    c2 = TestClient(app)
    r = c2.get(f"{A}/oauth/google/callback", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/"
    assert c2.get(f"{A}/me").status_code == 200
    with session() as db:
        assert db.get(SessionRow, auth._digest(old)) is None
    with session() as db:
        u = db.scalar(select(UserRow).where(UserRow.email == "sq@verify.example"))
        assert u.password_hash is None and u.email_verified_at is not None
        assert db.get(EmailCodeRow, ("sq@verify.example", "verify")) is None
    # squatter's password no longer works
    assert TestClient(app).post(f"{A}/login", json={"email": "sq@verify.example", "password": PW}).status_code == 401


def test_oauth_still_refuses_verified_password_account(client, sent, monkeypatch):
    _register(client, "ok@verify.example")
    client.post(f"{A}/verify", json={"email": "ok@verify.example", "password": PW, "code": _code(sent)})
    _oauth_profile(monkeypatch, "ok@verify.example", "ok-1")
    r = TestClient(app).get(f"{A}/oauth/google/callback", follow_redirects=False)
    assert r.headers["location"] == "/login?error=email_exists"


def test_code_sending_and_checking_share_the_per_ip_limit(sent, client, monkeypatch):
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MIN", "3")
    assert _register(client, "lim@verify.example").status_code == 202
    assert client.post(f"{A}/resend", json={"email": "lim@verify.example"}).status_code == 204
    assert client.post(f"{A}/verify", json={"email": "lim@verify.example", "password": PW, "code": "000000"}).status_code == 400
    for path, body in (("resend", {"email": "other@verify.example"}), ("register", {"email": "o@verify.example", "password": PW})):
        assert client.post(f"{A}/{path}", json=body).status_code == 429


def test_register_202_says_a_code_was_sent_for_new_and_pending(client, sent):
    first = _register(client, "p@verify.example")
    again = _register(client, "p@verify.example")  # pending account, live code
    assert first.status_code == again.status_code == 202
    assert first.json()["message"] == again.json()["message"] and "code was sent" in again.json()["message"]


def test_sixth_send_per_hour_is_dropped_but_still_204(client, sent):
    email = "cap@verify.example"
    _register(client, email)  # send 1
    for _ in range(verification.SEND_CAP - 1):
        _expire_cooldown(email)
        assert client.post(f"{A}/resend", json={"email": email}).status_code == 204
    assert len(sent) == verification.SEND_CAP
    _expire_cooldown(email)
    assert client.post(f"{A}/resend", json={"email": email}).status_code == 204
    assert len(sent) == verification.SEND_CAP  # 6th dropped
    with session() as db:  # window over: sends resume
        db.execute(update(EmailCodeRow).where(EmailCodeRow.email == email).values(send_window_start=datetime.now(UTC) - timedelta(hours=2)))
        db.commit()
    assert client.post(f"{A}/resend", json={"email": email}).status_code == 204
    assert len(sent) == verification.SEND_CAP + 1


def test_reset_mail_says_reset_code(client, sent):
    _register(client, "rs@verify.example")
    client.post(f"{A}/reset/request", json={"email": "rs@verify.example"})
    assert "password reset code" in sent[-1][1] and "verification code" not in sent[-1][1].split("<")[0]


def test_a_code_never_changes_the_password_of_a_verified_account(client, sent):
    _register(client, "done@verify.example")
    with session() as db:  # verified another way while the code is still live
        db.execute(update(UserRow).where(UserRow.email == "done@verify.example").values(email_verified_at=datetime.now(UTC)))
        db.commit()
    body = {"email": "done@verify.example", "password": "another-long-password", "code": _code(sent)}
    assert client.post(f"{A}/verify", json=body).status_code == 400
    assert TestClient(app).post(f"{A}/login", json={"email": "done@verify.example", "password": PW}).status_code == 200
