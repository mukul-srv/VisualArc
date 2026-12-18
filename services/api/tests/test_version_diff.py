"""Version diff (S2.3): snapshot comparison, roles, and nothing silently dropped."""

import pytest
from fastapi.testclient import TestClient
from test_building import P, _floor

from api.db import ProjectVersionRow, session
from api.main import app
from api.projects import _diff


@pytest.fixture(autouse=True)
def _data(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))


def test_diff_walks_objects_and_id_lists_and_keeps_unknown_fields():
    a = {"floors": [{"id": "f0", "name": "G"}, {"id": "f1", "name": "1"}], "mystery": [1], "gone": 1}
    b = {"floors": [{"id": "f1", "name": "1"}, {"id": "f0", "name": "Ground"}], "mystery": [2], "new": None}
    got = {tuple(c["path"]): c["kind"] for c in _diff(a, b)}
    assert got == {("floors", "f0", "name"): "changed", ("floors", "(order)"): "changed",
                   ("mystery",): "changed", ("gone",): "removed", ("new",): "added"}
    dup = [{"id": "x"}, {"id": "x"}]  # not keyable: compared whole
    assert _diff(dup, dup[:1]) == [{"path": [], "kind": "changed", "before": dup, "after": dup[:1]}]
    assert _diff(a, a) == []


def test_diff_reports_type_only_changes_also_nested():
    a = {"t": True, "z": 0, "deep": {"x": [{"y": 1}]}, "floors": [{"id": "f0", "roof": 1}], "n": 1, "same": {"b": 1, "a": 2}}
    b = {"t": 1, "z": False, "deep": {"x": [{"y": True}]}, "floors": [{"id": "f0", "roof": True}], "n": 1.0, "same": {"a": 2, "b": 1}}
    assert [c["path"] for c in _diff(a, b)] == [["t"], ["z"], ["deep", "x"], ["floors", "f0", "roof"], ["n"]]


def test_endpoint_compares_two_versions():
    c = TestClient(app)
    pid = c.post(P, json={"name": "D"}).json()["project_id"]
    g = _floor(c, pid, "Ground", 0)
    a = c.get(f"{P}/{pid}").json()["version"]
    c.patch(f"{P}/{pid}/floors/{g['id']}", json={"name": "Base"})
    assert c.put(f"{P}/{pid}/lighting", json={"north_deg": 30}).status_code == 200
    b = a + 2
    r = c.get(f"{P}/{pid}/versions/{a}/diff/{b}")
    assert r.status_code == 200, r.text
    assert (r.json()["from"]["number"], r.json()["to"]["number"]) == (a, b)
    changes = {tuple(x["path"]): (x["before"], x["after"]) for x in r.json()["changes"]}
    assert changes == {("floors", g["id"], "name"): ("Ground", "Base"), ("lighting", "north_deg"): (0.0, 30.0)}
    assert c.get(f"{P}/{pid}/versions/{b}/diff/{b}").json()["changes"] == []
    # a snapshot from before a setting existed equals its default; a field nobody knows still shows
    with session() as db, db.begin():
        v = db.query(ProjectVersionRow).filter_by(project_id=pid, number=1).one()
        v.snapshot = {"floors": [], "generation_ids": []}
        v2 = db.query(ProjectVersionRow).filter_by(project_id=pid, number=b).one()
        v2.snapshot = {**v2.snapshot, "floors": [], "generation_ids": [], "materials": {},
                       "params": {}, "lighting": {"location": None, "north_deg": 0.0, "lights": []},
                       "future_field": 1}
    assert c.get(f"{P}/{pid}/versions/1/diff/{b}").json()["changes"] == [
        {"path": ["future_field"], "kind": "added", "after": 1}]


def test_roles_and_unknown_versions():
    owner, viewer, stranger = (TestClient(app) for _ in range(3))
    pid = owner.post(P, json={"name": "D"}).json()["project_id"]
    other = owner.post(P, json={"name": "E"}).json()["project_id"]
    owner.patch(f"{P}/{other}", json={"name": "E2"})
    _floor(owner, other, "Ground", 0)  # `other` has a version 2, `pid` does not
    email = viewer.get("/api/v1/auth/me").json()["email"]
    owner.put(f"{P}/{pid}/access", json={"email": email, "role": "viewer"})
    url = f"{P}/{pid}/versions/1/diff/1"
    assert viewer.get(url).status_code == 200
    assert stranger.get(url).status_code == 404
    for a, b in ((1, 2), (2, 1)):
        assert owner.get(f"{P}/{pid}/versions/{a}/diff/{b}").status_code == 404
    assert owner.get(f"{P}/{pid}/versions/0/diff/1").status_code == 422  # below 1 is out of range (AD-07)
    token = owner.post(f"{P}/{pid}/link").json()["token"]
    anon = TestClient(app)
    anon.cookies.clear()
    assert anon.get(f"{url}?share={token}").status_code == 401  # session only
