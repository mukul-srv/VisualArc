from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from api import mail, verification
from api.db import EmailCodeRow, session
from api.main import app

pytestmark = pytest.mark.anon

A = "/api/v1/auth"
PW = "correct horse battery"
NEW = "a brand new passphrase"


@pytest.fixture
def sent(monkeypatch):
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "0")
    box: list[tuple[str, str]] = []
    monkeypatch.setattr(mail, "send", lambda to, subject, body, html=None, **kw: box.append((to, body)))
    monkeypatch.setattr(verification, "_spawn", lambda fn, *a: fn(*a))
    return box


@pytest.fixture
def client():
    return TestClient(app)


def _code(sent) -> str:
    return next(w.strip(".") for w in sent[-1][1].split() if w.strip(".").isdigit() and len(w.strip(".")) == 6)


def _user(c, email):
    assert c.post(f"{A}/register", json={"email": email, "password": PW, "consent": True}).status_code == 201


def test_reset_sets_password_and_ends_sessions(client, sent):
    _user(client, "r1@reset.example")  # registration also signs this client in
    assert client.post(f"{A}/reset/request", json={"email": "r1@reset.example"}).status_code == 204
    code = _code(sent)
    r = client.post(f"{A}/reset", json={"email": "r1@reset.example", "code": code, "new_password": NEW})
    assert r.status_code == 204
    assert client.get(f"{A}/me").json() is None
    assert TestClient(app).post(f"{A}/login", json={"email": "r1@reset.example", "password": PW}).status_code == 401
    assert TestClient(app).post(f"{A}/login", json={"email": "r1@reset.example", "password": NEW}).status_code == 200
    with session() as db:
        assert db.get(EmailCodeRow, ("r1@reset.example", "reset")) is None
    # a used code cannot be replayed
    assert client.post(f"{A}/reset", json={"email": "r1@reset.example", "code": code, "new_password": NEW}).status_code == 400


def test_request_is_204_for_unknown_and_sends_nothing(client, sent):
    assert client.post(f"{A}/reset/request", json={"email": "nobody@reset.example"}).status_code == 204
    assert sent == []


def test_wrong_code_locks_after_five_tries(client, sent):
    _user(client, "r2@reset.example")
    client.post(f"{A}/reset/request", json={"email": "r2@reset.example"})
    good = _code(sent)
    bad = "000000" if good != "000000" else "111111"
    for _ in range(5):
        assert client.post(f"{A}/reset", json={"email": "r2@reset.example", "code": bad, "new_password": NEW}).status_code == 400
    assert client.post(f"{A}/reset", json={"email": "r2@reset.example", "code": good, "new_password": NEW}).status_code == 400


def test_expired_code_and_weak_password_rejected(client, sent):
    _user(client, "r3@reset.example")
    client.post(f"{A}/reset/request", json={"email": "r3@reset.example"})
    code = _code(sent)
    assert client.post(f"{A}/reset", json={"email": "r3@reset.example", "code": code, "new_password": "short"}).status_code == 422
    for weak in ("a" * 12, "businessbabe"):
        assert client.post(f"{A}/reset", json={"email": "r3@reset.example", "code": code, "new_password": weak}).status_code == 422
    with session() as db:
        db.execute(update(EmailCodeRow).where(EmailCodeRow.email == "r3@reset.example").values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        db.commit()
    assert client.post(f"{A}/reset", json={"email": "r3@reset.example", "code": code, "new_password": NEW}).status_code == 400


def test_reset_code_does_not_verify_and_verify_code_does_not_reset(client, sent):
    _user(client, "r4@reset.example")
    client.post(f"{A}/reset/request", json={"email": "r4@reset.example"})
    with session() as db:
        purposes = set(db.scalars(select(EmailCodeRow.purpose).where(EmailCodeRow.email == "r4@reset.example")))
    assert purposes == {"reset"}
    assert client.post(f"{A}/verify", json={"email": "r4@reset.example", "password": PW, "code": _code(sent)}).status_code == 400


def test_reset_request_answers_204_for_known_and_unknown_and_sends_only_for_known(sent, client):
    _user(client, "reset-known@example.com")
    sent.clear()
    assert client.post(f"{A}/reset/request", json={"email": "nobody@example.com"}).status_code == 204
    assert sent == []
    assert client.post(f"{A}/reset/request", json={"email": "reset-known@example.com"}).status_code == 204
    assert len(sent) == 1


def test_validation_message_has_no_pydantic_prefix(client):
    r = client.post(f"{A}/register", json={"email": "v@example.com", "password": "short"})
    assert r.status_code == 422
    assert not any(e["msg"].startswith("Value error") for e in r.json()["detail"])


def test_reset_clears_the_login_lock_and_verifies_the_address(client, sent):
    from api import auth
    from api.db import UserRow
    _user(client, "r9@reset.example")
    with session() as db:
        db.execute(update(UserRow).where(UserRow.email == "r9@reset.example").values(email_verified_at=None))
        db.commit()
    auth._record_fail("r9@reset.example", "1.1.1.1")
    client.post(f"{A}/reset/request", json={"email": "r9@reset.example"})
    assert client.post(f"{A}/reset", json={"email": "r9@reset.example", "code": _code(sent), "new_password": NEW}).status_code == 204
    assert not [k for k in auth._fails if k.startswith("r9@reset.example")]
    with session() as db:
        assert db.scalar(select(UserRow.email_verified_at).where(UserRow.email == "r9@reset.example")) is not None
