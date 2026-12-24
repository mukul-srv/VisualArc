"""Optional emails: who gets one, what it says, how often, and the profile switch."""

from datetime import UTC, datetime, timedelta
from email import message_from_bytes

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from api import jobs, mail, notify, verification
from api.db import JobRow, session
from api.main import app
from api.storage import new_id

P = "/api/v1/projects"


@pytest.fixture
def sent(monkeypatch):
    """A mail server is set; captured mail as (to, subject, text, html)."""
    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.setenv("WEB_BASE_URL", "https://web.test")
    monkeypatch.setattr(notify, "_sent", {})
    box: list[tuple] = []
    monkeypatch.setattr(mail, "send", lambda *a: box.append(a))
    monkeypatch.setattr(verification, "_spawn", lambda fn, *a: fn(*a))
    return box


def _user():
    c = TestClient(app)
    me = c.get("/api/v1/auth/me").json()
    return c, me["email"], me["id"]


@pytest.fixture
def home():
    c, email, uid = _user()
    pid = c.post(P, json={"name": "<b>Villa</b>"}).json()["project_id"]
    return c, email, uid, pid


def _grant(c, pid, email, role="viewer"):
    return c.put(f"{P}/{pid}/access", json={"email": email, "role": role})


def _comment(c, pid):
    r = c.post(f"{P}/{pid}/comments", json={"body": "secret words"})
    assert r.status_code == 201, r.text


def test_invitation_is_the_same_with_and_without_an_account(home, sent):
    c, owner, _, pid = home
    _, member, _ = _user()
    assert _grant(c, pid, member).status_code == _grant(c, pid, "new@invite.example").status_code == 200
    assert [m[0] for m in sent] == [member, "new@invite.example"] and sent[0][1:] == sent[1][1:]
    assert owner in sent[0][2] and f"https://web.test/app/projects/{pid}" in sent[0][2]
    assert "Villa" not in "".join(sent[0])  # free text of the inviter stays out
    _grant(c, pid, member, "editor")  # a role change is not a new invitation
    c.delete(f"{P}/{pid}/access", params={"email": member})
    _grant(c, pid, member)  # nor is adding the same person again
    assert len(sent) == 2


def test_invitations_stop_at_the_daily_cap(home, sent, monkeypatch):
    c, _, _, pid = home
    monkeypatch.setattr(notify, "INVITES_PER_DAY", 2)
    for i in range(4):
        assert _grant(c, pid, f"n{i}@invite.example").status_code == 200
    assert len(sent) == 2


def test_comment_goes_to_the_owner_and_earlier_commenters_only(home, sent):
    c, owner, _, pid = home
    (a, a_mail, _), (b, b_mail, _), (_, silent, _) = _user(), _user(), _user()
    for e in (a_mail, b_mail, silent):
        _grant(c, pid, e)
    sent.clear()
    _comment(a, pid)
    assert [m[0] for m in sent] == [owner]
    assert "secret words" not in "".join(sent[0]) and "<b>Villa" not in sent[0][3] and "&lt;b&gt;Villa" in sent[0][3]
    _comment(b, pid)  # the owner was told moments ago
    assert [m[0] for m in sent] == [owner, a_mail]
    c.delete(f"{P}/{pid}/access", params={"email": b_mail})
    _comment(c, pid)
    assert [m[0] for m in sent] == [owner, a_mail]  # a: told moments ago; b: no access any more


def test_the_profile_switch_stops_every_optional_mail(home, sent):
    c, _, _, pid = home
    m, email, _ = _user()
    for who in (c, m):
        assert who.get("/api/v1/auth/me").json()["notify_email"] is True
        assert who.patch("/api/v1/auth/profile", json={"notify_email": False}).json()["notify_email"] is False
    assert c.patch("/api/v1/auth/profile", json={"notify_email": None}).status_code == 422
    _grant(c, pid, email)
    _comment(m, pid)
    assert sent == []


@pytest.mark.parametrize(("age", "status", "kind", "subject"), [
    (5, "succeeded", "generation", "Your home is ready"),
    (5, "failed", "floor", "Your home could not be finished"),
    (1, "succeeded", "generation", None),
    (5, "succeeded", "draft", None),
])
def test_only_a_long_job_is_reported(home, sent, age, status, kind, subject):
    _, email, uid, pid = home
    jid = new_id()
    with session() as db, db.begin():
        db.add(JobRow(id=jid, owner_id=uid, project_id=pid, kind=kind, status=status, stage="done", progress=100, request={},
                      created_at=datetime.now(UTC) - timedelta(minutes=age)))
    notify.job_finished(jid)
    assert [(m[0], m[1]) for m in sent] == ([(email, subject)] if subject else [])


def test_a_job_that_ends_is_reported_and_a_mail_error_does_not_matter(home, sent, monkeypatch):
    _, email, uid, pid = home
    jid = new_id()
    with session() as db, db.begin():
        db.add(JobRow(id=jid, owner_id=uid, project_id=pid, kind="edits", status="queued", stage="queued", progress=0,
                      request={"floor_id": "x", "edits": {}}))
        db.flush()
        db.execute(update(JobRow).where(JobRow.id == jid).values(created_at=datetime.now(UTC) - timedelta(minutes=3)))
    jobs.execute(jid)
    assert [m[0] for m in sent] == [email]
    monkeypatch.setattr(notify, "_mail", lambda *a: 1 / 0)
    notify.job_finished(jid)  # must not raise


def test_nothing_happens_without_a_mail_server(home, sent, monkeypatch):
    c, _, _, pid = home
    monkeypatch.delenv("SMTP_HOST")
    _grant(c, pid, "new@invite.example")
    assert sent == []


def test_the_message_carries_its_pictures(monkeypatch):
    box = []

    class Smtp:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self): pass
        def send_message(self, m): box.append(m.as_bytes())

    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.delenv("SMTP_USER", raising=False)
    monkeypatch.setattr(mail.smtplib, "SMTP", Smtp)
    mail.send("a@b.example", "Hi", *mail.note_email("Hi", "Text", "Open", "https://web.test/x", "Why"))
    types = [p.get_content_type() for p in message_from_bytes(box[0]).walk()]
    assert types.count("image/png") == 2 and "text/plain" in types and "text/html" in types
