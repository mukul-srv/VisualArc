""""Furnish as" choices: project setting, roles, validation, versions; the drawing stays untouched."""

import pytest
from fastapi.testclient import TestClient
from test_building import P, _floor

from api import jobs
from api.main import app


@pytest.fixture(autouse=True)
def _data(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(jobs, "submit", lambda job_id: None)


def test_set_clear_validate_version_and_remove_floor():
    c = TestClient(app)
    pid = c.post(P, json={"name": "F"}).json()["project_id"]
    g = _floor(c, pid, "Ground", 0)
    canon_url = f"/api/v1/generations/{g['generation_id']}/artifacts/canonical"
    before = c.get(canon_url).content
    rooms = c.get(canon_url).json()["buildings"][0]["floors"][0]["rooms"]
    rid = rooms[0]["id"]
    url = f"{P}/{pid}/floors/{g['id']}/rooms/{rid}/furnish-as"
    body = {"type": "store", "generation_id": g["generation_id"]}
    n = len(c.get(f"{P}/{pid}/versions").json())

    r = c.put(url, json=body)
    assert r.status_code == 200, r.text
    got = r.json()["furnish_as"][f"{g['id']}/{rid}"]
    assert got["type"] == "store" and got["source"] == "user_provided" and len(got["at"]) == 2
    assert c.get(f"{P}/{pid}").json()["furnish_as"] == r.json()["furnish_as"]
    assert c.put(url, json=body).status_code == 200  # unchanged: no new version
    assert len(c.get(f"{P}/{pid}/versions").json()) == n + 1
    assert c.get(canon_url).content == before

    assert c.put(url, json={**body, "type": "garage"}).status_code == 422
    assert c.put(url, json={**body, "generation_id": "0" * 32}).status_code == 409
    assert c.put(url.replace(rid, "room-999"), json=body).status_code == 404

    assert c.put(f"{P}/{pid}/materials", json={"materials": {"x": "brick"}}).status_code == 200  # ends the fold
    assert c.put(url, json={**body, "type": None}).json()["furnish_as"] == {}
    assert c.get(f"{P}/{pid}?version={n + 1}").json()["furnish_as"]  # history keeps it
    assert c.post(f"{P}/{pid}/versions/{n + 1}/restore").status_code == 201
    assert c.get(f"{P}/{pid}").json()["furnish_as"]
    _floor(c, pid, "First", 3200)
    c.delete(f"{P}/{pid}/floors/{g['id']}")
    assert c.get(f"{P}/{pid}").json()["furnish_as"] == {}


@pytest.mark.parametrize("role", ["viewer", "editor", None])
def test_roles_and_share_link(role):
    owner, other = TestClient(app), TestClient(app)
    pid = owner.post(P, json={"name": "F"}).json()["project_id"]
    g = _floor(owner, pid, "Ground", 0)
    if role:
        email = other.get("/api/v1/auth/me").json()["email"]
        owner.put(f"{P}/{pid}/access", json={"email": email, "role": role})
    url = f"{P}/{pid}/floors/{g['id']}/rooms/room-001/furnish-as"
    body = {"type": "bedroom", "generation_id": g["generation_id"]}
    assert other.put(url, json=body).status_code == (200 if role == "editor" else 404)
    assert owner.put(url, json=body).status_code == 200
    token = owner.post(f"{P}/{pid}/link").json()["token"]
    anon = TestClient(app)
    anon.cookies.clear()  # no session: the link alone
    assert anon.get(f"{P}/{pid}?share={token}").json()["furnish_as"]
    assert anon.put(f"{url}?share={token}", json=body).status_code == 401
