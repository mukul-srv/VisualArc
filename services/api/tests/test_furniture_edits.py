"""Furniture edits: per-floor op list in the manifest, validation, 409, roles, versions, floor removal."""

import json

import pytest
from fastapi.testclient import TestClient
from test_building import P, _floor

from api import jobs
from api.main import app


@pytest.fixture(autouse=True)
def _data(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(jobs, "submit", lambda job_id: None)


def _ops():
    return [
        {"op": "move", "piece": "room-001-sofa-0", "at": [1000, 1000], "x": 2000, "y": 2500, "rot": 1.5},
        {"op": "swap", "piece": "room-001-sofa-0", "at": [1000, 1000], "kind": "armchair", "model": "armchair-1.glb"},
        {"op": "delete", "piece": "room-001-plant-3", "at": [1000, 1000]},
        {"op": "add", "id": "user-1", "room_at": [1000, 1000], "kind": "desk", "x": 1500, "y": 1500, "rot": 0},
    ]


def test_save_replace_clear_version_and_remove_floor():
    c = TestClient(app)
    pid = c.post(P, json={"name": "F"}).json()["project_id"]
    g = _floor(c, pid, "Ground", 0)
    url = f"{P}/{pid}/floors/{g['id']}/furniture"
    body = {"ops": _ops(), "generation_id": g["generation_id"]}
    n = len(c.get(f"{P}/{pid}/versions").json())

    r = c.put(url, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["furniture"][g["id"]] == _ops()
    assert c.get(f"{P}/{pid}").json()["furniture"] == r.json()["furniture"]
    assert c.put(url, json=body).status_code == 200  # unchanged: no new version
    assert len(c.get(f"{P}/{pid}/versions").json()) == n + 1

    assert c.put(f"{P}/{pid}/materials", json={"materials": {"x": "brick"}}).status_code == 200  # ends the fold
    assert c.put(url, json={**body, "ops": _ops()[:1]}).json()["furniture"][g["id"]] == _ops()[:1]  # replaced, not appended
    assert c.put(url, json={**body, "ops": []}).json()["furniture"] == {}
    assert c.get(f"{P}/{pid}?version={n + 1}").json()["furniture"]  # history keeps it
    assert c.post(f"{P}/{pid}/versions/{n + 1}/restore").status_code == 201
    assert c.get(f"{P}/{pid}").json()["furniture"][g["id"]] == _ops()
    _floor(c, pid, "First", 3200)
    c.delete(f"{P}/{pid}/floors/{g['id']}")
    assert c.get(f"{P}/{pid}").json()["furniture"] == {}


def test_validation_409_and_cap():
    c = TestClient(app)
    pid = c.post(P, json={"name": "F"}).json()["project_id"]
    g = _floor(c, pid, "Ground", 0)
    url = f"{P}/{pid}/floors/{g['id']}/furniture"
    gen = g["generation_id"]
    move = _ops()[0]
    assert c.put(url, json={"ops": [move], "generation_id": "0" * 32}).status_code == 409
    assert c.put(url.replace(g["id"], "floor-999"), json={"ops": [move], "generation_id": gen}).status_code == 404
    for bad in (
        {**move, "x": float("nan")}, {**move, "x": 1e12}, {**move, "extra": 1}, {**move, "op": "teleport"},
        {**_ops()[1], "kind": "piano"}, {**_ops()[3], "kind": "piano"}, {**move, "at": [1]}, {**move, "piece": ""},
    ):
        r = c.put(url, content=json.dumps({"ops": [bad], "generation_id": gen}, allow_nan=True),
                  headers={"content-type": "application/json"})
        assert r.status_code == 422, bad
    assert c.put(url, json={"ops": [move] * 500, "generation_id": gen}).status_code == 200
    assert c.put(url, json={"ops": [move] * 501, "generation_id": gen}).status_code == 422
    assert c.get(f"{P}/{pid}").json()["furniture"][g["id"]] == [move] * 500


@pytest.mark.parametrize("role", ["viewer", "editor", None])
def test_roles_and_share_link(role):
    owner, other = TestClient(app), TestClient(app)
    pid = owner.post(P, json={"name": "F"}).json()["project_id"]
    g = _floor(owner, pid, "Ground", 0)
    if role:
        email = other.get("/api/v1/auth/me").json()["email"]
        owner.put(f"{P}/{pid}/access", json={"email": email, "role": role})
    url = f"{P}/{pid}/floors/{g['id']}/furniture"
    body = {"ops": _ops()[:1], "generation_id": g["generation_id"]}
    assert other.put(url, json=body).status_code == (200 if role == "editor" else 404)
    assert owner.put(url, json=body).status_code == 200
    token = owner.post(f"{P}/{pid}/link").json()["token"]
    anon = TestClient(app)
    anon.cookies.clear()
    assert anon.get(f"{P}/{pid}?share={token}").json()["furniture"]
    assert anon.put(f"{url}?share={token}", json=body).status_code == 401
