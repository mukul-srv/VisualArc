"""Consent at sign-up, data export and account deletion."""

import io
import json
import re
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jobhelp import add_floor
from sqlalchemy import func, select, update

from api import auth
from api.db import (
    GenerationRow,
    ProjectRow,
    SessionRow,
    UploadRow,
    UserRow,
    session,
)
from api.main import app
from api.storage import data_dir, upload_path

pytestmark = pytest.mark.anon
A, P = "/api/v1/auth", "/api/v1/projects"
ROOT = Path(__file__).resolve().parents[3]
H = {"ceiling_height": 3000, "door_height": 2100, "window_height": 1200, "window_sill": 900}


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MIN", "100")


PWBODY = {"password": "a long password"}


def _user(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post(f"{A}/register", json={"email": email, "password": "a long password", "consent": True})
    assert r.status_code == 201, r.text
    c.uid = r.json()["id"]
    return c


def _upload(c) -> str:
    body = (ROOT / "fixtures/input/fixture_a.dxf").read_bytes()
    return c.post("/api/v1/uploads?filename=plan.dxf", content=body).json()["upload_id"]


def _floor(c, pid: str, name: str, elevation: int) -> dict:
    body = {"upload_id": _upload(c), "floor_name": name, "elevation": elevation, **H}
    r = add_floor(c, pid, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _project(c, name: str) -> str:
    return c.post(P, json={"name": name}).json()["project_id"]


@pytest.mark.parametrize("extra", [{}, {"consent": False}])
def test_register_needs_consent(extra):
    body = {"email": "no-consent@example.com", "password": "a long password", **extra}
    assert TestClient(app).post(f"{A}/register", json=body).status_code == 422
    with session() as db:
        assert db.scalar(select(UserRow).where(UserRow.email == body["email"])) is None


def test_consent_is_stored_with_time_and_version():
    c = _user("yes@example.com")
    with session() as db:
        u = db.get(UserRow, c.uid)
        assert u.consent_at is not None and u.consent_version == auth.NOTICE_VERSION


def test_oauth_account_records_the_notice_shown_on_the_button():
    u = auth.user_for_profile("google", auth.OAuthProfile("g-1", "g@example.com", True, "G"))
    assert u.consent_at is not None and u.consent_version == auth.NOTICE_VERSION


def test_web_notice_version_matches_api():
    ts = (ROOT / "apps/web/src/lib/legal.ts").read_text("utf-8")
    assert re.search(r'NOTICE_VERSION = "([^"]+)"', ts)[1] == auth.NOTICE_VERSION


def test_export_holds_account_data_and_uploads_only_of_the_caller():
    me, other = _user("me@example.com"), _user("other@example.com")
    pid = _project(me, "My house")
    _floor(me, pid, "Ground", 0)
    _project(other, "Private to other")
    r = me.get(f"{A}/export")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    raw = z.read("data.json").decode()
    data = json.loads(raw)
    assert data["account"]["email"] == "me@example.com"
    assert data["account"]["consent_version"] == auth.NOTICE_VERSION
    assert [p["data"]["name"] for p in data["projects"]] == ["My house"]
    assert "password_hash" not in raw and "other@example.com" not in raw and "Private to other" not in raw
    (entry,) = [n for n in z.namelist() if n.startswith("uploads/")]
    assert entry.endswith("/plan.dxf")
    assert z.read(entry) == (ROOT / "fixtures/input/fixture_a.dxf").read_bytes()


def test_export_and_delete_need_a_session():
    c = TestClient(app)
    assert c.get(f"{A}/export").status_code == 401
    assert c.delete(f"{A}/account").status_code == 401


def test_delete_removes_rows_files_sessions_and_share_link(caplog):
    me = _user("gone@example.com")
    pid = _project(me, "Gone")
    floor = _floor(me, pid, "Ground", 0)
    token = me.post(f"{P}/{pid}/link").json()["token"]
    me.post(f"{P}/{pid}/comments", json={"body": "note"})
    with session() as db:
        ups = db.scalars(select(UploadRow.id).where(UploadRow.owner_id == me.uid)).all()
    assert all(upload_path(u).is_file() for u in ups)

    gid = floor["generation_id"]
    assert me.get(f"/api/v1/generations/{gid}/export/obj").status_code == 200
    assert any((data_dir() / "exports" / gid).iterdir())  # cached export of the model

    caplog.set_level("INFO", logger="uvicorn.error")
    assert me.request("DELETE", f"{A}/account", json=PWBODY).status_code == 204
    assert not (data_dir() / "exports" / gid).exists()

    with session() as db:
        assert db.get(UserRow, me.uid) is None
        assert db.get(ProjectRow, pid) is None
        assert db.get(GenerationRow, floor["generation_id"]) is None
        for model, col in ((SessionRow, SessionRow.user_id), (UploadRow, UploadRow.owner_id)):
            assert db.scalar(select(func.count()).select_from(model).where(col == me.uid)) == 0
    assert not any(upload_path(u).is_file() for u in ups)
    assert not (data_dir() / "generations" / floor["generation_id"]).exists()
    assert TestClient(app).get(f"{P}/{pid}?share={token}").status_code in (401, 404)
    assert "account erased" in caplog.text
    assert me.uid not in caplog.text and "gone@example.com" not in caplog.text
    _user("gone@example.com")  # the address is free again


def test_delete_keeps_what_another_owner_uses_and_their_data():
    owner, editor = _user("owner@example.com"), _user("editor@example.com")
    pid = _project(owner, "Shared")
    assert owner.put(f"{P}/{pid}/access", json={"email": "editor@example.com", "role": "editor"}).status_code == 200
    floor = _floor(editor, pid, "Ground", 0)
    editor.post(f"{P}/{pid}/comments", json={"body": "editor note"})

    assert editor.request("DELETE", f"{A}/account", json=PWBODY).status_code == 204

    body = owner.get(f"{P}/{pid}").json()
    assert [f["generation_id"] for f in body["floors"]] == [floor["generation_id"]]
    assert owner.get(f"/api/v1/generations/{floor["generation_id"]}/artifacts/glb").status_code == 200
    with session() as db:
        g = db.get(GenerationRow, floor["generation_id"])
        assert g.owner_id == owner.uid
        assert db.get(UploadRow, g.request["upload_id"]).owner_id == owner.uid
    assert "editor note" not in owner.get(f"{P}/{pid}/comments").text
    assert owner.get(f"{A}/export").status_code == 200


def test_delete_owner_leaves_collaborators_their_own_models():
    owner, editor = _user("o2@example.com"), _user("e2@example.com")
    pid = _project(owner, "Shared")
    owner.put(f"{P}/{pid}/access", json={"email": "e2@example.com", "role": "editor"})
    floor = _floor(editor, pid, "Ground", 0)
    assert owner.request("DELETE", f"{A}/account", json=PWBODY).status_code == 204
    assert editor.get(f"{A}/me").status_code == 200
    assert editor.get("/api/v1/generations/recent").json() != []
    with session() as db:
        assert db.get(GenerationRow, floor["generation_id"]).deleted_at is None


def test_delete_needs_reauth_and_wrong_password_is_403():
    c = _user("reauth@example.com")
    assert c.delete(f"{A}/account").status_code == 403
    assert c.request("DELETE", f"{A}/account", json={"password": "wrong wrong wrong"}).status_code == 403
    assert c.get(f"{A}/me").status_code == 200  # still there
    assert c.request("DELETE", f"{A}/account", json=PWBODY).status_code == 204


def test_oauth_account_deletes_with_emailed_code_only(monkeypatch):
    from api import verification
    c = _user("oauthdel@example.com")
    with session() as db:
        db.execute(update(UserRow).where(UserRow.id == c.uid).values(password_hash=None))
        db.commit()
    mails = []
    monkeypatch.setattr(verification, "_spawn", lambda fn, *a: mails.append(a))
    assert c.delete(f"{A}/account").status_code == 403
    assert c.post(f"{A}/reauth/code").status_code == 204
    code = re.search(r"\d{6}", mails[-1][2]).group()
    assert c.request("DELETE", f"{A}/account", json={"code": "000000" if code != "000000" else "111111"}).status_code == 403
    assert c.request("DELETE", f"{A}/account", json={"code": code}).status_code == 204


def test_delete_refused_while_an_editor_job_runs_on_my_project():
    from api.db import JobRow
    owner, editor = _user("jo@example.com"), _user("je@example.com")
    pid = _project(owner, "Busy")
    assert owner.put(f"{P}/{pid}/access", json={"email": "je@example.com", "role": "editor"}).status_code == 200
    with session() as db:
        db.add(JobRow(id="j" * 32, owner_id=editor.uid, project_id=pid, kind="floor", status="running",
                      stage="x", progress=0, request={}))
        db.commit()
    assert owner.request("DELETE", f"{A}/account", json=PWBODY).status_code == 409
