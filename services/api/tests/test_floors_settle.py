"""A floor's model and check can rest on another floor: the stairs that arrive on it. It follows when that floor changes."""

import pytest
from fastapi.testclient import TestClient
from jobhelp import add_floor
from test_edits import _wall_ref
from test_house_styles import _plan
from test_stairwell import STAIR
from test_terrace import RECT, make

from api import projects
from api.engine.canonical.model import Wall
from api.main import app
from api.storage import upload_path

P = "/api/v1/projects"
H = {"wall_height": 3000, "ceiling_height": 3000}


@pytest.fixture
def house(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path / "data"))
    c = TestClient(app)
    pid = c.post(P, json={"name": "H"}).json()["project_id"]

    def add(name, elevation, stairs=()):
        data = make(tmp_path, RECT, stairs=stairs, name=name).read_bytes()
        up = c.post("/api/v1/uploads", content=data).json()["upload_id"]
        r = add_floor(c, pid, json={"upload_id": up, "floor_name": name, "elevation": elevation, **H})
        assert r.status_code == 201, r.text
        return r.json()["floor"]
    return c, pid, add


def _floors(c, pid):
    return {f["name"]: f for f in c.get(f"{P}/{pid}").json()["floors"]}


def _holes(c, floor):
    m = c.get(f"/api/v1/generations/{floor['generation_id']}/artifacts/canonical").json()
    return len(m["buildings"][0]["floors"][0]["slabs"][0]["holes"])


def test_a_floor_added_or_removed_below_changes_the_slab_above(house):
    c, pid, add = house
    top = add("Top", 6400)
    assert _holes(c, top) == 0
    mid = add("Mid", 3200, stairs=(STAIR,))
    after = _floors(c, pid)["Top"]
    assert _holes(c, after) == 1 and after["roof"] and not _floors(c, pid)["Mid"]["roof"]
    ground = add("Ground", 0)  # no stair arrives on Mid and Top still stands on Mid: nothing is built again
    assert _floors(c, pid)["Top"] == after and _floors(c, pid)["Mid"]["generation_id"] == mid["generation_id"]
    assert c.delete(f"{P}/{pid}/floors/{ground['id']}").status_code == 200
    assert _floors(c, pid)["Top"] == after
    assert c.delete(f"{P}/{pid}/floors/{mid['id']}").json() == {"issues": []}
    assert _holes(c, _floors(c, pid)["Top"]) == 0


def test_a_floor_that_cannot_follow_is_not_checked(house):
    c, pid, add = house
    mid, top = add("Mid", 3200, stairs=(STAIR,)), add("Top", 6400)
    assert _holes(c, top) == 1
    upload_path(top["request"]["upload_id"]).unlink()
    r = c.delete(f"{P}/{pid}/floors/{mid['id']}")
    assert r.status_code == 200 and [i["code"] for i in r.json()["issues"]] == ["floor_not_rebuilt"]
    left = c.get(f"{P}/{pid}").json()
    assert left["floors"][0]["generation_id"] == top["generation_id"]
    assert left["floors"][0]["check"]["status"] == left["check"]["status"] == "not_checked"


def test_an_edit_that_changes_the_stairs_changes_the_floor_above(house, monkeypatch):
    c, pid, add = house
    low, top = add("Low", 0, stairs=(STAIR,)), add("Top", 3200)
    model = c.get(f"/api/v1/generations/{low['generation_id']}/artifacts/canonical").json()
    wall = Wall.model_validate(model["buildings"][0]["floors"][0]["walls"][0])
    wall_edit = {"op": "set_wall", "id": "e1", "target": _wall_ref(wall), "start": wall.centreline.start,
                 "end": wall.centreline.end, "thickness": 150}
    owner = c.get("/api/v1/auth/me").json()["id"]
    out = projects.apply_edits(pid, low["id"], [wall_edit], owner)
    assert out["floor"]["generation_id"] != low["generation_id"]
    assert _floors(c, pid)["Top"]["generation_id"] == top["generation_id"]  # the stair stands: Top is left alone
    real = projects._stairs_below
    monkeypatch.setattr(projects, "_stairs_below", lambda db, floors, f: [  # no edit removes a drawn stair today
        s for s in real(db, floors, f) if any(g["generation_id"] == out["floor"]["generation_id"] for g in floors)])
    projects.apply_edits(pid, low["id"], [], owner)
    assert _holes(c, _floors(c, pid)["Top"]) == 0


def test_a_split_that_names_the_upper_floor_first_builds_the_lowest_first(monkeypatch, tmp_path):
    from test_split import _body, _post, _upload

    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    c = TestClient(app)
    pre = _upload(c)
    r = _post(c, pre, _body(pre, elevs=(3200, 0)))
    assert r.status_code == 201
    assert [f["name"] for f in c.get(f"{P}/{r.json()['project_id']}").json()["floors"]] == ["First", "Ground"]


def test_a_house_style_given_with_the_first_floor_sets_the_roof_shown():
    given = {"house_style": {"value": "indian", "source": "user_provided"}}
    shown = projects.effective_parameters({"floors": [{"id": "f", "name": "F", "elevation": {"value": 0}, "request": {}}], "params": {"f": given}})
    style = projects.DEFAULTS.house_style("indian")
    assert (shown["house_style"]["value"], shown["roof_type"]["value"]) == ("indian", style.roof_type)
    assert style.roof_type != "gable"


def test_the_house_style_told_on_one_floor_reaches_the_others(house, tmp_path):
    c, pid, _ = house

    def add(name, elevation, labels=()):
        up = c.post("/api/v1/uploads", content=_plan(tmp_path, labels).read_bytes()).json()["upload_id"]
        r = add_floor(c, pid, json={"upload_id": up, "floor_name": name, "elevation": elevation, **H, "building_type": "residential"})
        assert r.status_code == 201, r.text
        return r.json()["floor"]

    def roof(name):
        m = c.get(f"/api/v1/generations/{_floors(c, pid)[name]['generation_id']}/artifacts/canonical").json()
        return m["buildings"][0]["floors"][0]["roofs"][0]["kind"]

    add("Top", 3200)
    assert roof("Top") == "gable"
    ground = add("Ground", 0, [("POOJA", 1000, 1500)])
    assert roof("Top") == "flat"  # the label is on the ground floor, the roof on the top floor
    assert c.delete(f"{P}/{pid}/floors/{ground['id']}").status_code == 200
    assert roof("Top") == "gable"
