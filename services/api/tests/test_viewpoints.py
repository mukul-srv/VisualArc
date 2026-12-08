"""Saved viewpoints: add and delete, validation, cap, versions, floor removal, roles and share link."""

import json

import pytest
from fastapi.testclient import TestClient
from test_building import P, _floor

from api import building, jobs
from api.main import app


@pytest.fixture(autouse=True)
def _data(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(jobs, "submit", lambda job_id: None)


def _body(floor_id, name="Sofa"):
    return {"name": name, "floor_id": floor_id, "pos": [1.5, 1.6, -2.0], "yaw": 7.5, "pitch": -0.2}


def test_add_delete_validate_version_and_remove_floor():
    c = TestClient(app)
    pid = c.post(P, json={"name": "V"}).json()["project_id"]
    g = _floor(c, pid, "Ground", 0)
    url = f"{P}/{pid}/viewpoints"
    assert c.get(f"{P}/{pid}").json()["viewpoints"] == []
    n = len(c.get(f"{P}/{pid}/versions").json())

    r = c.post(url, json=_body(g["id"], "  Sofa  "))
    assert r.status_code == 201, r.text
    (saved,) = r.json()["viewpoints"]
    assert saved["name"] == "Sofa" and saved["pos"] == [1.5, 1.6, -2.0] and saved["id"]
    assert c.get(f"{P}/{pid}").json()["viewpoints"] == [saved]
    assert len(c.get(f"{P}/{pid}/versions").json()) == n + 1

    for bad in ({"name": "   "}, {"name": "x" * 61}, {"name": "a\nb"}, {"name": "a\tb"}, {"name": "a\x00b"},
                {"name": "a\x7fb"}, {"floor_id": "floor-99"}, {"pos": [1, 2]}, {"yaw": "a"},
                {"pitch": 1e9}, {"extra": 1}):
        assert c.post(url, json={**_body(g["id"]), **bad}).status_code == 422, bad
    nan = json.dumps(_body(g["id"])).replace("7.5", "NaN")
    assert c.post(url, content=nan, headers={"Content-Type": "application/json"}).status_code == 422

    assert c.delete(f"{url}/nope").status_code == 404
    assert c.delete(f"{url}/{saved['id']}").json() == {"viewpoints": []}
    assert c.get(f"{P}/{pid}?version={n + 1}").json()["viewpoints"] == [saved]  # history keeps it
    diff = c.get(f"{P}/{pid}/versions/{n}/diff/{n + 1}").json()["changes"]
    assert [d["path"][0] for d in diff] == ["viewpoints"]
    assert c.post(f"{P}/{pid}/versions/{n + 1}/restore").status_code == 201
    assert c.get(f"{P}/{pid}").json()["viewpoints"] == [saved]
    _floor(c, pid, "First", 3200)
    c.delete(f"{P}/{pid}/floors/{g['id']}")
    assert c.get(f"{P}/{pid}").json()["viewpoints"] == []


def test_cap(monkeypatch):
    assert building.MAX_VIEWPOINTS == 50
    monkeypatch.setattr(building, "MAX_VIEWPOINTS", 1)
    c = TestClient(app)
    pid = c.post(P, json={"name": "V"}).json()["project_id"]
    g = _floor(c, pid, "Ground", 0)
    assert c.post(f"{P}/{pid}/viewpoints", json=_body(g["id"])).status_code == 201
    assert c.post(f"{P}/{pid}/viewpoints", json=_body(g["id"])).status_code == 422


@pytest.mark.parametrize("role", ["viewer", "editor", None])
def test_roles_and_share_link(role):
    owner, other = TestClient(app), TestClient(app)
    pid = owner.post(P, json={"name": "V"}).json()["project_id"]
    g = _floor(owner, pid, "Ground", 0)
    if role:
        email = other.get("/api/v1/auth/me").json()["email"]
        owner.put(f"{P}/{pid}/access", json={"email": email, "role": role})
    url = f"{P}/{pid}/viewpoints"
    vid = owner.post(url, json=_body(g["id"])).json()["viewpoints"][0]["id"]
    want = (201, 200) if role == "editor" else (404, 404)
    assert (other.post(url, json=_body(g["id"])).status_code, other.delete(f"{url}/{vid}").status_code) == want
    token = owner.post(f"{P}/{pid}/link").json()["token"]
    anon = TestClient(app)
    anon.cookies.clear()  # no session: the link alone
    assert "viewpoints" in anon.get(f"{P}/{pid}?share={token}").json()
    assert anon.post(f"{url}?share={token}", json=_body(g["id"])).status_code == 401
    assert anon.delete(f"{url}/{vid}?share={token}").status_code == 401
