"""User edits (Section D): engine ops on a floor, then the job/API round trip with versions."""

from pathlib import Path

import ezdxf
import pytest
from fastapi.testclient import TestClient
from jobhelp import add_floor
from pydantic import ValidationError
from shapely.geometry import LineString
from shapely.ops import unary_union
from sqlalchemy import func, select

from api import jobs
from api.db import GenerationRow, ProjectVersionRow, session
from api.engine.adapters.dxf.reader import read_dxf
from api.engine.edits import EditsRequest, apply_geometry_edits, unbuilt_walls
from api.engine.geometry2d.walls import Segment
from api.main import app

INPUT = Path(__file__).resolve().parents[3] / "fixtures" / "input"
H = {"wall_height": 3000, "ceiling_height": 3000}
P = "/api/v1/projects"


def _two_rooms(path: Path) -> Path:
    """8200 x 5200 box (200 mm walls, continuous faces) with a 200 mm partition at x = 4100: two 3800 x 4800 rooms."""
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for x0, y0, x1, y1 in ((0, 0, 8200, 5200), (200, 200, 8000, 5000)):
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        for i, a in enumerate(pts):
            msp.add_line(a, pts[(i + 1) % 4], dxfattribs={"layer": "A-WALL"})
    for x in (4000, 4200):
        msp.add_line((x, 200), (x, 5000), dxfattribs={"layer": "A-WALL"})
    doc.saveas(path)
    return path


@pytest.fixture
def two(tmp_path):
    return _two_rooms(tmp_path / "two.dxf")


def _read(path, ops=(), **kw):
    edits = EditsRequest.model_validate({"edits": list(ops)}).edits
    p = read_dxf(path, 3000, ceiling_height=3000, building_type="residential", edits=edits, **kw)
    return p, p.buildings[0].floors[0]


def _wall_ref(w):
    return {"start": w.centreline.start, "end": w.centreline.end, "thickness": w.thickness.value,
            "handles": [s.entity_handle for s in w.sources]}


def _partition(floor):
    return next(w for w in floor.walls if w.centreline.start[0] == 4100)


def _codes(p):
    return [i.code for i in p.issues]


def test_move_wall_rederives_rooms(two):
    _, f = _read(two)
    assert sorted(r.area.value for r in f.rooms) == [3800 * 4800] * 2
    ref = _wall_ref(_partition(f))
    p, f = _read(two, [{"op": "set_wall", "id": "e1", "target": ref, "start": [3100, 200], "end": [3100, 5000],
                        "thickness": 200}])
    assert sorted(r.area.value for r in f.rooms) == [2800 * 4800, 4800 * 4800]
    w = next(w for w in f.walls if w.centreline.start[0] == 3100)
    # moved, not thickened: its thickness is still the drawing's; only the lines are the edit's
    assert (w.thickness.source, w.sources[0].format, w.sources[0].entity_handle) == ("source_extracted", "edit", "e1")
    assert "edit_target_missing" not in _codes(p)
    _, f = _read(two, [{"op": "set_wall", "id": "e2", "target": ref, "start": [4100, 200], "end": [4100, 5000],
                        "thickness": 300}])
    assert next(w for w in f.walls if w.centreline.start[0] == 4100).thickness.source == "user_modified"


def test_removing_a_wall_keeps_the_lines_of_a_wall_crossing_it(tmp_path):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for x0, y0, x1, y1 in ((0, 0, 8200, 5200), (200, 200, 8000, 5000)):
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        for i, a in enumerate(pts):
            msp.add_line(a, pts[(i + 1) % 4], dxfattribs={"layer": "A-WALL"})
    for x in (4000, 4200):  # the partition, drawn in two pieces either side of the crossing wall
        msp.add_line((x, 200), (x, 2400), dxfattribs={"layer": "A-WALL"})
        msp.add_line((x, 2600), (x, 5000), dxfattribs={"layer": "A-WALL"})
    for y in (2400, 2600):  # the crossing wall: its faces run through the partition's footprint
        msp.add_line((200, y), (8000, y), dxfattribs={"layer": "A-WALL"})
    path = tmp_path / "cross.dxf"
    doc.saveas(path)
    _, f0 = _read(path)
    crossing = next(w for w in f0.walls if w.centreline.start[1] == 2500)
    part = [w for w in f0.walls if w.centreline.start[0] == 4100]
    assert part and crossing.centreline.end[0] - crossing.centreline.start[0] > 7000
    ops = [{"op": "remove_wall", "id": f"e{i}", "target": _wall_ref(w)} for i, w in enumerate(part)]
    p, f = _read(path, ops)
    after = next(w for w in f.walls if w.centreline.start[1] == 2500)
    assert (after.centreline.start, after.centreline.end) == (crossing.centreline.start, crossing.centreline.end)
    assert not [w for w in f.walls if w.centreline.start[0] == 4100] and "edit_target_missing" not in _codes(p)


def test_remove_wall_merges_rooms(two):
    _, f = _read(two)
    _, f = _read(two, [{"op": "remove_wall", "id": "e1", "target": _wall_ref(_partition(f))}])
    assert [r.area.value for r in f.rooms] == [7800 * 4800]


def test_add_wall_splits_a_room(two):
    _, f = _read(two, [{"op": "add_wall", "id": "e1", "start": [6000, 200], "end": [6000, 5000], "thickness": 200}])
    assert len(f.rooms) == 3
    assert sum(r.area.value for r in f.rooms) == pytest.approx(2 * 3800 * 4800 - 200 * 4800)  # the new wall's footprint


def test_add_door_to_a_wall_is_user_modified(two):
    _, f = _read(two)
    top = next(w for w in f.walls if w.centreline.start[1] == 100)
    _, f = _read(two, [{"op": "add_opening", "id": "e1", "wall": _wall_ref(top), "kind": "door",
                        "start": [1000, 100], "end": [1900, 100], "height": 2000}])
    (o,) = f.openings
    assert (o.kind, o.span.start, o.span.end) == ("door", (1000.0, 100.0), (1900.0, 100.0))
    assert (o.width.source, o.offset.source, o.height.value, o.height.source) == (
        "user_modified", "user_modified", 2000, "user_modified")
    assert o.sill_height.source == "defaulted" and o.sources[0].format == "edit"


def test_an_added_door_can_be_removed_again(two):
    _, f = _read(two)
    top = next(w for w in f.walls if w.centreline.start[1] == 100)
    add = {"op": "add_opening", "id": "e1", "wall": _wall_ref(top), "kind": "door",
           "start": [1000, 100], "end": [1900, 100], "height": 2000}
    _, f = _read(two, [add])
    (o,) = f.openings
    p, f = _read(two, [add, {"op": "remove_opening", "id": "e2", "target": _ref(o)}])
    assert not f.openings and not [i for i in p.issues if i.severity == "blocking"]


def test_a_renamed_room_leaves_the_defaulted_name_issue(two):
    def listed(p):
        return [i.message for i in p.issues if i.code == "room_name_defaulted"]

    rename = {"op": "rename_room", "id": "e1", "point": [1000, 1000], "name": "Kitchen"}
    p, f = _read(two, [rename])
    left = [r for r in f.rooms if r.name_source == "defaulted"]
    assert listed(p) == [f"no label inside {left[0].name}; numbered names assumed"]
    p, _ = _read(two, [rename, {**rename, "id": "e2", "point": [6000, 1000], "name": "Hall"}])
    assert listed(p) == []


def test_rename_room_is_user_modified(two):
    _, f = _read(two, [{"op": "rename_room", "id": "e1", "point": [1000, 1000], "name": " Kitchen "}])
    assert [(r.name, r.name_source) for r in f.rooms if r.name == "Kitchen"] == [("Kitchen", "user_modified")]


def test_stale_targets_warn_and_change_nothing(two):
    _, f = _read(two)
    stale = {**_wall_ref(_partition(f)), "handles": ["ZZ"]}
    ops = [
        {"op": "set_wall", "id": "e1", "target": stale, "start": [3100, 200], "end": [3100, 5000], "thickness": 200},
        {"op": "remove_wall", "id": "e2", "target": stale},
        {"op": "remove_opening", "id": "e3", "target": {"kind": "door", "start": [0, 0], "end": [1000, 0], "handles": ["ZZ"]}},
        {"op": "rename_room", "id": "e4", "point": [-5000, -5000], "name": "Nowhere"},
    ]
    p, f2 = _read(two, ops)
    assert _codes(p).count("edit_target_missing") == 4
    assert [r.area.value for r in f2.rooms] == [r.area.value for r in f.rooms]
    assert len(f2.walls) == len(f.walls)
    assert all(i.sources[0].format == "edit" for i in p.issues if i.code == "edit_target_missing")


def test_zero_length_and_duplicate_edits_are_rejected():
    bad = {"op": "add_wall", "id": "e1", "start": [0, 0], "end": [0, 0], "thickness": 200}
    with pytest.raises(ValidationError, match="length"):
        EditsRequest.model_validate({"edits": [bad]})
    EditsRequest.model_validate({"edits": [{**bad, "end": [1000, 500]}]})  # a slanted wall is a valid edit now
    ok = {**bad, "end": [1000, 0]}
    with pytest.raises(ValidationError, match="unique"):
        EditsRequest.model_validate({"edits": [ok, ok]})


def test_edit_coordinates_are_bounded_for_new_requests_only():
    wall = {"op": "add_wall", "id": "e1", "start": [5e8, 5e8], "end": [5e8 + 1000, 5e8], "thickness": 200}
    EditsRequest.model_validate({"edits": [wall]})  # a survey/UTM origin is fine
    far = {**wall, "end": [1e12, 5e8]}
    with pytest.raises(ValidationError, match="within"):
        EditsRequest.model_validate({"edits": [far]})
    EditsRequest.model_validate({"edits": [far]}, context={"stored": True})  # stored edits replay as saved


def test_stored_out_of_range_values_load_and_are_said():
    wall = {"op": "add_wall", "id": "e1", "start": [0, 0], "end": [1000, 0], "thickness": 5000}
    with pytest.raises(ValidationError, match="thickness"):
        EditsRequest.model_validate({"edits": [wall]})
    op = EditsRequest.model_validate({"edits": [wall]}, context={"stored": True}).edits[0]
    assert op.thickness == 5000
    door = {"op": "add_opening", "id": "e2", "kind": "door", "wall": {"start": [0, 0], "end": [1000, 0], "thickness": 200, "handles": ["A"]},
            "start": [100, 0], "end": [900, 0], "height": 99999}
    with pytest.raises(ValidationError, match="height"):
        EditsRequest.model_validate({"edits": [door]})
    stored = EditsRequest.model_validate({"edits": [wall, door]}, context={"stored": True}).edits
    assert stored[1].height == 99999  # a stored opening loads too
    issues = apply_geometry_edits([], [], stored)[2]
    assert {i.code for i in issues} >= {"edit_value_out_of_range"}
    assert next(i.message for i in issues if i.code == "edit_value_out_of_range").startswith("edit e1")


# --- openings of a real drawing -------------------------------------------------------------------------

OPENINGS = INPUT / "fixture_openings.dxf"


def _ref(o):
    return {"kind": o.kind, "start": o.span.start, "end": o.span.end,
            "handles": [s.entity_handle for s in o.sources]}


def _window(f):  # a window on a horizontal wall, taken from the model as the editor would
    return next(o for o in f.openings if o.kind == "window" and o.span.start[1] == o.span.end[1])


def test_move_opening_and_remove_opening_close_the_old_gap():
    _, f0 = _read(OPENINGS)
    w = _window(f0)
    a, b = w.span.start[0] + 200, w.span.end[0] - 200
    p, f = _read(OPENINGS, [{"op": "set_opening", "id": "e1", "target": _ref(w), "kind": "window",
                             "start": [a, w.span.start[1]], "end": [b, w.span.start[1]], "height": 900, "sill_height": 1000}])
    o = next(o for o in f.openings if o.sources[0].entity_handle == "e1")
    assert (o.span.start[0], o.span.end[0], o.width.value) == (a, b, b - a)
    assert (o.height.source, o.sill_height.value, o.width.source, o.offset.source) == (
        "user_modified", 1000, "user_modified", "user_modified")
    # a height-only edit leaves the drawn width and offset as they were
    _, f = _read(OPENINGS, [{"op": "set_opening", "id": "e2", "target": _ref(w), "kind": "window",
                             "start": w.span.start, "end": w.span.end, "height": 900}])
    o = next(o for o in f.openings if o.sources[0].entity_handle == "e2")
    assert (o.height.source, o.width.source, o.offset.source) == ("user_modified", w.width.source, w.offset.source)
    assert (o.width.value, o.offset.value) == (w.width.value, w.offset.value)
    assert len(f.openings) == len(f0.openings)
    assert not {"unmarked_wall_gap", "unmarked_gap_bridged"} & set(_codes(p))
    p, f = _read(OPENINGS, [{"op": "remove_opening", "id": "e1", "target": _ref(w)}])
    assert len(f.openings) == len(f0.openings) - 1
    assert not {"unmarked_wall_gap", "unmarked_gap_bridged"} & set(_codes(p))
    assert len(f.walls) == len(f0.walls)


def test_remove_wall_removes_its_openings_with_an_issue():
    _, f0 = _read(OPENINGS)
    host = next(w for w in f0.walls if w.id == _window(f0).wall_id)
    on_host = [o for o in f0.openings if o.wall_id == host.id]
    p, f = _read(OPENINGS, [{"op": "remove_wall", "id": "e1", "target": _wall_ref(host)}])
    assert len(f.openings) == len(f0.openings) - len(on_host)
    removed = [i for i in p.issues if i.code == "edit_opening_removed"]
    assert len(removed) == len(on_host) and "removed wall" in removed[0].message and removed[0].sources[0].format == "edit"


def test_an_opening_edited_taller_than_its_wall_is_built_to_fit():
    _, f0 = _read(OPENINGS)
    w = _window(f0)
    p, f = _read(OPENINGS, [{"op": "set_opening", "id": "e1", "target": _ref(w), "kind": "window",
                             "start": w.span.start, "end": w.span.end, "height": 3500}])
    assert [i.severity for i in p.issues if i.code == "opening_exceeds_wall_height"] == ["warning"]
    o = next(o for o in f.openings if o.sources[0].entity_handle == "e1")
    assert (o.sill_height.value, o.height.value, o.height.source) == (900, 2100, "inferred")
    assert (o.span.start, o.span.end) == (w.span.start, w.span.end)


# --- API: job, versions, parameters ------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(jobs, "submit", lambda job_id: None)
    return TestClient(app)


def _project(c, tmp_path):
    pid = c.post(P, json={"name": "E"}).json()["project_id"]
    up = c.post("/api/v1/uploads", content=_two_rooms(tmp_path / "two.dxf").read_bytes()).json()["upload_id"]
    r = add_floor(c, pid, json={"upload_id": up, "floor_name": "G", "elevation": 0, **H})
    assert r.status_code == 201, r.text
    return pid, r.json()["floor"]["id"]


def _job(c, r):
    assert r.status_code == 202, r.text
    jid = r.json()["job_id"]
    jobs.execute(jid)
    return c.get(f"/api/v1/jobs/{jid}").json()


def _edit(c, pid, fid, edits):
    return _job(c, c.put(f"/api/v1/jobs/projects/{pid}/floors/{fid}/edits", json={"edits": edits}))


def _versions(pid):
    with session() as db:
        return db.scalar(select(func.count()).select_from(ProjectVersionRow).where(ProjectVersionRow.project_id == pid))


def _generations():
    with session() as db:
        return db.scalar(select(func.count()).select_from(GenerationRow))


def _plan(c, pid, fid):
    return c.get(f"{P}/{pid}/floors/{fid}/plan").json()


def _move(c, pid, fid):
    w = next(w for w in _plan(c, pid, fid)["model"]["walls"] if w["start"][0] == 4100)
    ref = {"start": w["start"], "end": w["end"], "thickness": w["thickness"], "handles": w["handles"]}
    return [{"op": "set_wall", "id": "e1", "target": ref, "start": [3100, 200], "end": [3100, 5000], "thickness": 200}]


def _areas(c, pid, fid):
    return sorted(r["area"] for r in _plan(c, pid, fid)["model"]["rooms"])


def test_edit_job_replays_one_floor_and_makes_one_version(client, tmp_path):
    pid, fid = _project(client, tmp_path)
    before = _versions(pid)
    ov = _plan(client, pid, fid)
    assert _areas(client, pid, fid) == [3800 * 4800] * 2
    assert ov["edits"] == [] and all(w["handles"] and w["provenance"] for w in ov["model"]["walls"])
    assert all(len(r["label_point"]) == 2 for r in ov["model"]["rooms"])
    j = _edit(client, pid, fid, _move(client, pid, fid))
    assert j["status"] == "succeeded", j
    assert _versions(pid) == before + 1
    assert _areas(client, pid, fid) == [2800 * 4800, 4800 * 4800]
    ov = _plan(client, pid, fid)
    assert ov["edits"][0]["id"] == "e1"
    moved = next(w for w in ov["model"]["walls"] if w["start"][0] == 3100)
    assert (moved["provenance"], moved["handles"]) == ("source_extracted", ["e1", "e1"])  # edited lines, drawn thickness


def test_edits_survive_parameter_change_and_restore_drops_them(client, tmp_path):
    pid, fid = _project(client, tmp_path)
    original = client.get(f"{P}/{pid}").json()["version"]
    assert _edit(client, pid, fid, _move(client, pid, fid))["status"] == "succeeded"
    edited = client.get(f"{P}/{pid}").json()["version"]
    j = _job(client, client.post(f"/api/v1/jobs/projects/{pid}/parameters", json={"wall_height": 3200, "ceiling_height": 3200}))
    assert j["status"] == "succeeded", j
    assert _areas(client, pid, fid) == [2800 * 4800, 4800 * 4800]  # the edit is still applied
    assert client.get(f"{P}/{pid}?version={edited}").json()["floors"][0]["edits"][0]["id"] == "e1"
    assert "edits" not in client.get(f"{P}/{pid}?version={original}").json()["floors"][0]
    assert client.post(f"{P}/{pid}/versions/{original}/restore").status_code == 201
    assert _plan(client, pid, fid)["edits"] == []
    assert _areas(client, pid, fid) == [3800 * 4800] * 2


def test_a_save_built_on_stale_edits_is_refused(client, tmp_path):
    pid, fid = _project(client, tmp_path)
    url = f"/api/v1/jobs/projects/{pid}/floors/{fid}/edits"
    move = _move(client, pid, fid)
    assert _job(client, client.put(url, json={"edits": [], "base": []}))["status"] == "succeeded"  # fresh base: saved
    assert _edit(client, pid, fid, move)["status"] == "succeeded"  # another save lands
    before = _versions(pid)
    j = _job(client, client.put(url, json={"edits": [], "base": []}))  # built before it: refused
    assert (j["status"], j["error"]) == ("failed", "This floor changed. Check the rooms again.")
    assert _versions(pid) == before
    assert _job(client, client.put(url, json={"edits": move, "base": ["e1"]}))["status"] == "succeeded"
    assert _job(client, client.put(url, json={"edits": move}))["status"] == "succeeded"  # no base: unguarded


def test_blocking_edit_saves_nothing(client, tmp_path):
    pid, fid = _project(client, tmp_path)
    before = _versions(pid)
    top = next(w for w in _plan(client, pid, fid)["model"]["walls"] if w["start"][1] == 100)
    ref = {"start": top["start"], "end": top["end"], "thickness": top["thickness"], "handles": top["handles"]}
    op = {"op": "add_opening", "id": "e1", "wall": ref, "kind": "door", "start": [1000, 100], "end": [1900, 100],
          "height": 2000}
    manifest, gens = client.get(f"{P}/{pid}").json(), _generations()
    j = _edit(client, pid, fid, [op, _add("e2", 4500)])  # a wall too near the partition: the good door is not saved either
    assert j["status"] == "failed"
    assert "blocking" in {i["severity"] for i in j["result"]["issues"]}
    assert _versions(pid) == before and _plan(client, pid, fid)["edits"] == []
    assert client.get(f"{P}/{pid}").json() == manifest and _generations() == gens  # the block rolled everything back


def _add(i, x):
    return {"op": "add_wall", "id": i, "start": [x, 200], "end": [x, 5000], "thickness": 200}


def test_an_edit_that_would_lose_walls_saves_nothing(client, tmp_path):
    pid, fid = _project(client, tmp_path)
    manifest, versions, gens = client.get(f"{P}/{pid}").json(), _versions(pid), _generations()
    j = _edit(client, pid, fid, [_add("e1", 4500)])  # as far from the partition as it is thick: pairing is unclear
    assert j["status"] == "failed"
    issues = j["result"]["issues"]
    assert {"edit_wall_not_built", "edit_wall_lost"} <= {i["code"] for i in issues if i["severity"] == "blocking"}
    assert next(i for i in issues if i["code"] == "edit_wall_not_built")["sources"][0]["entity_handle"] == "e1"
    assert client.get(f"{P}/{pid}").json() == manifest and _versions(pid) == versions and _generations() == gens
    # a clear wall saves, and so does taking it out again
    assert _edit(client, pid, fid, [_add("e1", 6000)])["status"] == "succeeded"
    assert len(_plan(client, pid, fid)["model"]["walls"]) == 6
    assert _edit(client, pid, fid, [])["status"] == "succeeded"
    assert _areas(client, pid, fid) == [3800 * 4800] * 2


def test_a_corner_fill_does_not_stand_for_a_wall(two):
    floor = _read(two)[1].model_dump(mode="json")  # its outer corners are junction fills
    stub = {"op": "add_wall", "id": "e1", "start": [0, 100], "end": [200, 100], "thickness": 200}  # inside one
    assert [i.code for i in unbuilt_walls(floor, floor, [], [stub], set())] == ["edit_wall_not_built"]
    short = {**floor["walls"][0], "centreline": {"start": [0, 100], "end": [200, 100]}}
    had = {**floor, "walls": [*floor["walls"], short]}
    assert [i.code for i in unbuilt_walls(had, floor, [], [], set())] == ["edit_wall_lost"]
    through = {**stub, "end": [8200, 100]}  # the bottom wall drawn corner to corner: the fills only complete it
    assert unbuilt_walls(floor, floor, [], [through], set()) == []


def test_undoing_part_of_a_walls_moves_saves(client, tmp_path):
    pid, fid = _project(client, tmp_path)
    first = _move(client, pid, fid)
    assert _edit(client, pid, fid, first)["status"] == "succeeded"
    w = next(w for w in _plan(client, pid, fid)["model"]["walls"] if w["start"][0] == 3100)
    ref = {k: w[k] for k in ("start", "end", "thickness", "handles")}
    again = {"op": "set_wall", "id": "e2", "target": ref, "start": [2100, 200], "end": [2100, 5000], "thickness": 200}
    assert _edit(client, pid, fid, [*first, again])["status"] == "succeeded"
    j = _edit(client, pid, fid, first)  # only the second move is undone
    assert j["status"] == "succeeded", j
    assert _areas(client, pid, fid) == [2800 * 4800, 4800 * 4800]


def test_undoing_a_wall_added_onto_a_drawn_one_saves(client, tmp_path):
    path = _two_rooms(tmp_path / "stub.dxf")
    doc = ezdxf.readfile(path)
    for x in (5900, 6100):  # a free-standing wall off the bottom wall
        doc.modelspace().add_line((x, 200), (x, 3000), dxfattribs={"layer": "A-WALL"})
    doc.saveas(path)
    pid = client.post(P, json={"name": "S"}).json()["project_id"]
    up = client.post("/api/v1/uploads", content=path.read_bytes()).json()["upload_id"]
    r = add_floor(client, pid, json={"upload_id": up, "floor_name": "G", "elevation": 0, **H})
    assert r.status_code == 201, r.text
    fid = r.json()["floor"]["id"]

    def stub():
        (w,) = [w for w in _plan(client, pid, fid)["model"]["walls"] if w["start"][0] == 6000]
        return w["start"][1], w["end"][1]

    op = {"op": "add_wall", "id": "e1", "start": [6000, 2000], "end": [6000, 4000], "thickness": 200}
    assert _edit(client, pid, fid, [op])["status"] == "succeeded"
    assert stub() == (200, 4000)  # one wall: the drawn one and the added one
    j = _edit(client, pid, fid, [])
    assert j["status"] == "succeeded", j
    assert stub() == (200, 3000)


def test_stored_edits_of_a_rescaled_floor_save_again(client, tmp_path):
    pid, fid = _project(client, tmp_path)
    assert _edit(client, pid, fid, _move(client, pid, fid))["status"] == "succeeded"
    j = _job(client, client.post(f"/api/v1/jobs/projects/{pid}/parameters", json={"scale_ratio": 1.5}))
    assert j["status"] == "succeeded", j
    stored = _plan(client, pid, fid)["edits"]
    assert stored[0]["start"] == [4650, 300]  # the edit followed the drawing
    areas = _areas(client, pid, fid)
    add = {"op": "add_wall", "id": "e2", "start": [9000, 300], "end": [9000, 7500], "thickness": 200}
    j = _edit(client, pid, fid, [*stored, add])
    assert j["status"] == "succeeded", j
    j = _edit(client, pid, fid, stored)  # the add undone: both models are at the new scale
    assert j["status"] == "succeeded", j
    assert _areas(client, pid, fid) == areas
    j = _edit(client, pid, fid, [])
    assert j["status"] == "succeeded", j
    assert _areas(client, pid, fid) == [5700 * 7200] * 2


def test_reading_keeps_a_partial_build_and_it_can_still_be_edited(client, tmp_path):
    path = _two_rooms(tmp_path / "unclear.dxf")
    doc = ezdxf.readfile(path)
    for x in (4400, 4600):  # the same unclear lines, this time in the drawing itself
        doc.modelspace().add_line((x, 200), (x, 5000), dxfattribs={"layer": "A-WALL"})
    doc.saveas(path)
    pid = client.post(P, json={"name": "U"}).json()["project_id"]
    up = client.post("/api/v1/uploads", content=path.read_bytes()).json()["upload_id"]
    r = add_floor(client, pid, json={"upload_id": up, "floor_name": "G", "elevation": 0, **H})
    assert r.status_code == 201, r.text  # built in part, the unclear lines reported
    assert "ambiguous_pairing" in {i["code"] for i in r.json()["issues"]}
    op = {"op": "add_wall", "id": "e1", "start": [200, 2500], "end": [4000, 2500], "thickness": 200}
    j = _edit(client, pid, r.json()["floor"]["id"], [op])
    assert j["status"] == "succeeded", j  # what the drawing already lacked does not block the user's edit


def test_edits_api_validation_and_access(client, tmp_path):
    pid, fid = _project(client, tmp_path)
    url = f"/api/v1/jobs/projects/{pid}/floors/{fid}/edits"
    bad = {"op": "add_wall", "id": "e1", "start": [0, 0], "end": [0, 0], "thickness": 200}
    assert client.put(url, json={"edits": [bad]}).status_code == 422
    assert client.put(f"/api/v1/jobs/projects/{pid}/floors/floor-9/edits", json={"edits": []}).status_code == 404
    assert TestClient(app).put(url, json={"edits": []}).status_code == 404  # another account


def test_overlay_reports_edited_openings_with_their_details(client, tmp_path):
    pid, fid = _project(client, tmp_path)
    top = next(w for w in _plan(client, pid, fid)["model"]["walls"] if w["start"][1] == 100)
    ref = {k: top[k] for k in ("start", "end", "thickness", "handles")}
    op = {"op": "add_opening", "id": "e1", "wall": ref, "kind": "window", "start": [1000, 100], "end": [2000, 100],
          "height": 1100, "sill_height": 900}
    assert _edit(client, pid, fid, [op])["status"] == "succeeded"
    (o,) = _plan(client, pid, fid)["model"]["openings"]
    assert (o["width"], o["height"], o["sill"], o["provenance"], o["handles"][0]) == (1000, 1100, 900, "user_modified", "e1")
    assert o["wall_id"].startswith("wall-")


def test_stored_edits_replay_with_their_legacy_ids():
    from api.engine.edits import EditsRequest

    stored = {"edits": [{"op": "add_wall", "id": "legacy-1", "start": [0, 0], "end": [10, 0], "thickness": 200}]}
    assert EditsRequest.model_validate(stored, context={"stored": True}).edits[0].id == "legacy-1"
    with pytest.raises(ValueError):
        EditsRequest.model_validate(stored)


@pytest.mark.parametrize("bad", ["1F", "e", "e1x", "wall-1", ""])
def test_op_ids_must_be_the_webs_e_number(bad):
    from api.engine.edits import AddWall

    with pytest.raises(ValueError):
        AddWall(op="add_wall", id=bad, start=(0, 0), end=(10, 0), thickness=200)
    assert AddWall(op="add_wall", id="e12", start=(0, 0), end=(10, 0), thickness=200)


def test_swing_set_in_an_edit_is_user_provided_and_axis_hosts_keep_opens_toward(two):
    _, f = _read(two)
    south = min((w for w in f.walls if w.centreline.start[1] == w.centreline.end[1]), key=lambda w: w.centreline.start[1])
    y = south.centreline.start[1]
    def door(side, hinge, **kw):
        return {"op": "add_opening", "id": "e1", "wall": _wall_ref(south), "kind": "door", "start": [1000, y], "end": [1900, y],
                "swing": {"hinge": hinge, "side": side}, **kw}
    _, f = _read(two, [door("left", "end")])
    s = f.openings[0].swing
    assert (s.hinge, s.opens_toward, s.side, s.provenance, s.source.format) == ("end", "+y", None, "user_provided", "edit")
    assert _read(two, [door("right", "start")])[1].openings[0].swing.opens_toward == "-y"
    with pytest.raises(ValidationError, match="only a door"):
        EditsRequest.model_validate({"edits": [door("left", "end", kind="window")]})


def test_door_edit_without_a_swing_keeps_the_read_swing_and_a_set_one_replaces_it():
    _, f0 = _read(OPENINGS)
    d = next(o for o in f0.openings if o.kind == "door" and o.swing and o.span.start[1] == o.span.end[1])
    base = {"op": "set_opening", "id": "e1", "target": _ref(d), "kind": "door", "start": d.span.start, "end": d.span.end, "height": 2000}
    _, f = _read(OPENINGS, [base])
    assert next(o for o in f.openings if o.sources[0].entity_handle == "e1").swing == d.swing
    other = "right" if d.swing.opens_toward == "+y" else "left"  # left of +x is +y
    _, f = _read(OPENINGS, [{**base, "swing": {"hinge": d.swing.hinge, "side": other}}])
    s = next(o for o in f.openings if o.sources[0].entity_handle == "e1").swing
    assert s.provenance == "user_provided" and s.opens_toward != d.swing.opens_toward


def test_a_swing_added_to_a_door_survives_a_later_resize_of_it(two):
    _, f = _read(two)
    south = min((w for w in f.walls if w.centreline.start[1] == w.centreline.end[1]), key=lambda w: w.centreline.start[1])
    y = south.centreline.start[1]
    door = {"op": "add_opening", "id": "e1", "wall": _wall_ref(south), "kind": "door", "start": [1000, y], "end": [1900, y]}
    made = _read(two, [door])[1].openings[0]
    assert made.swing is None
    add = {"op": "set_opening", "id": "e2", "target": _ref(made), "kind": "door", "start": made.span.start,
           "end": made.span.end, "swing": {"hinge": "end", "side": "left"}}
    set_ = _read(two, [door, add])[1].openings[0]
    assert set_.swing.provenance == "user_provided"
    wider = {"op": "set_opening", "id": "e3", "target": _ref(set_), "kind": "door", "start": [1000, y], "end": [2000, y]}
    kept = _read(two, [door, add, wider])[1].openings[0].swing
    assert (kept.hinge, kept.opens_toward, kept.provenance) == ("end", "+y", "user_provided")


@pytest.mark.parametrize("edited", [True, False])
def test_scale_change_that_would_drop_a_wall_is_blocked_only_for_a_floor_with_edits(client, tmp_path, monkeypatch, edited):
    from api import projects
    pid, fid = _project(client, tmp_path)
    if edited:
        assert _edit(client, pid, fid, _move(client, pid, fid))["status"] == "succeeded"  # the partition moves
    stored = client.get(f"{P}/{pid}").json()["floors"][0]["generation_id"]
    xs = sorted({w["start"][0] for w in _plan(client, pid, fid)["model"]["walls"] if w["start"][0] == w["end"][0]})
    x = xs[1] * 1.5  # the partition: the vertical wall between the two outer ones, at the new scale
    old = projects._stored_model

    def losing(gid):  # the replayed floor comes back without its partition
        m = old(gid)
        if gid != stored:
            f = m["buildings"][0]["floors"][0]
            f["walls"] = [w for w in f["walls"] if not w["centreline"]["start"][0] == w["centreline"]["end"][0] == x]
        return m

    monkeypatch.setattr(projects, "_stored_model", losing)
    versions, rooms = _versions(pid), _plan(client, pid, fid)["model"]["rooms"]
    j = _job(client, client.post(f"/api/v1/jobs/projects/{pid}/parameters", json={"scale_ratio": 1.5}))
    if not edited:  # the drawing's own walls are not the guard's business
        assert j["status"] == "succeeded", j
        return
    assert j["status"] == "failed" and "edit_wall_lost" in {i["code"] for i in j["result"]["issues"]}
    assert _versions(pid) == versions and _plan(client, pid, fid)["model"]["rooms"] == rooms


def test_scale_change_keeps_a_typed_wall_thickness_and_is_not_blocked(client, tmp_path):
    pid, fid = _project(client, tmp_path)
    xs = sorted({w["start"][0] for w in _plan(client, pid, fid)["model"]["walls"] if w["start"][0] == w["end"][0]})
    w = next(w for w in _plan(client, pid, fid)["model"]["walls"] if w["start"][0] == xs[1])  # the partition
    ref = {"start": w["start"], "end": w["end"], "thickness": w["thickness"], "handles": w["handles"]}
    thicker = {"op": "set_wall", "id": "e1", "target": ref, "start": w["start"], "end": w["end"], "thickness": 300}
    assert _edit(client, pid, fid, [thicker])["status"] == "succeeded"
    j = _job(client, client.post(f"/api/v1/jobs/projects/{pid}/parameters", json={"scale_ratio": 1.5}))
    assert j["status"] == "succeeded", j
    assert _plan(client, pid, fid)["edits"][0]["thickness"] == 300  # typed, not scaled


def test_swing_of_a_reversed_opening_drag_is_read_against_its_own_direction(two):
    _, f = _read(two)
    south = min((w for w in f.walls if w.centreline.start[1] == w.centreline.end[1]), key=lambda w: w.centreline.start[1])
    y = south.centreline.start[1]
    def door(start, end, hinge, side):
        return {"op": "add_opening", "id": "e1", "wall": _wall_ref(south), "kind": "door", "start": start, "end": end,
                "swing": {"hinge": hinge, "side": side}}
    fwd = _read(two, [door([1000, y], [1900, y], "start", "left")])[1].openings[0].swing
    rev = _read(two, [door([1900, y], [1000, y], "end", "right")])[1].openings[0].swing  # the same door, dragged backwards
    assert (rev.hinge, rev.opens_toward) == (fwd.hinge, fwd.opens_toward) == ("start", "+y")


@pytest.mark.parametrize("move, thicker", [(0, 20), (0, -20), (50, 0), (-50, 0)])
def test_joined_lines_follow_an_edited_wall_and_no_room_opens(move, thicker):
    drawn = _read(OPENINGS)[1]
    for w in drawn.walls:
        across = 1 if w.centreline.start[1] == w.centreline.end[1] else 0
        start, end = (tuple(v + move * (i == across) for i, v in enumerate(p))
                      for p in (w.centreline.start, w.centreline.end))
        t = w.thickness.value + thicker
        p, f = _read(OPENINGS, [{"op": "set_wall", "id": "e1", "target": _wall_ref(w), "start": start, "end": end,
                                 "thickness": t}])
        assert len(f.rooms) == len(drawn.rooms), w.id
        assert "room_closed_over_gaps" not in _codes(p), w.id  # closed by the joints, not by the reader's fallback
        assert any(x.centreline.start == start and x.centreline.end == end and x.thickness.value == t
                   for x in f.walls), w.id  # the edited value is exact


def _room_codes(before, after, ops):
    return [i.code for i in unbuilt_walls(before, after, [], ops, set()) if i.code == "edit_room_lost"]


def test_a_save_that_loses_a_room_is_blocked_and_a_removal_is_not(two):
    floor = _read(two)[1].model_dump(mode="json")
    one = {**floor, "rooms": floor["rooms"][:1]}
    assert _room_codes(floor, one, []) == ["edit_room_lost"]
    assert [i.code for i in unbuilt_walls(floor, floor, [], [], set(), closed_over=True)] == ["edit_room_lost"]
    w = _partition(_read(two)[1])
    remove = [{"op": "remove_wall", "id": "e1", "target": _wall_ref(w)}]
    merged = _read(two, remove)[1].model_dump(mode="json")
    assert len(merged["rooms"]) == 1 and _room_codes(floor, merged, remove) == []


def test_a_removal_does_not_excuse_a_room_lost_elsewhere_in_the_same_save():
    drawn = _read(OPENINGS)[1]
    floor = drawn.model_dump(mode="json")
    left, mid = sorted((w for w in drawn.walls if w.role == "interior"), key=lambda w: w.centreline.start[0])
    remove = [{"op": "remove_wall", "id": "e1", "target": _wall_ref(left)}]
    after = _read(OPENINGS, remove)[1].model_dump(mode="json")
    assert len(after["rooms"]) == 2 and _room_codes(floor, after, remove) == []
    move = {"op": "set_wall", "id": "e2", "target": _wall_ref(mid), "start": mid.centreline.start,
            "end": mid.centreline.end, "thickness": mid.thickness.value}
    by_x = sorted(after["rooms"], key=lambda r: min(p[0] for p in r["polygon"]))
    gone = {**after, "rooms": by_x[:1]}  # the third room opened up while the removal merged the other two
    assert _room_codes(floor, gone, [*remove, move]) == ["edit_room_lost"]
    xs, ys = zip(*(p for r in floor["rooms"] for p in r["polygon"]), strict=True)
    box = [[min(xs), min(ys)], [max(xs), min(ys)], [max(xs), max(ys)], [min(xs), max(ys)]]
    all_in_one = {**after, "rooms": [{**by_x[0], "polygon": box, "holes": []}]}  # or leaked into the merged one
    assert _room_codes(floor, all_in_one, [*remove, move]) == ["edit_room_lost"]


def test_an_opening_only_save_is_never_blocked():
    drawn = _read(OPENINGS)[1]
    floor = drawn.model_dump(mode="json")
    assert drawn.openings
    for o in drawn.openings:
        ops = [{"op": "remove_opening", "id": "e1", "target": _ref(o)}]
        after = _read(OPENINGS, ops)[1].model_dump(mode="json")
        assert unbuilt_walls(floor, after, [], ops, set()) == [], o.id
        assert unbuilt_walls(floor, {**after, "rooms": []}, [], ops, set(), closed_over=True) == [], o.id


def _plain(rooms, walls=()):
    ring = lambda x0, y0, x1, y1: {"polygon": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], "holes": []}
    return {"rooms": [ring(*r) for r in rooms], "walls": list(walls), "junctions": []}


def test_the_removed_walls_own_role_says_whether_rooms_may_open_outside(two):
    floor = _read(two)[1].model_dump(mode="json")
    w = _partition(_read(two)[1])
    into = {**_wall_ref(w), "start": [4100, 0], "end": [4100, 5200]}  # runs into both outer walls
    remove = [{"op": "remove_wall", "id": "e1", "target": into}]
    assert _room_codes(floor, {**floor, "rooms": []}, remove) == ["edit_room_lost"]


def test_a_floor_that_already_had_a_closed_gap_still_refuses_a_new_one(two):
    floor = _read(two)[1].model_dump(mode="json")
    w = _partition(_read(two)[1])
    remove = [{"op": "remove_wall", "id": "e1", "target": _wall_ref(w)}]
    merged = _read(two, remove)[1].model_dump(mode="json")
    held = {**merged, "rooms": floor["rooms"]}  # both rooms still closed, though the wall between them is gone

    def codes(after):
        return [i.code for i in unbuilt_walls(floor, after, [], remove, set(), closed_over=True, had_closed=True)]

    assert codes(held) == ["edit_room_lost"]
    assert codes(merged) == []  # the gaps closed elsewhere before the save are not this save's


def test_a_closed_over_save_is_blocked_even_for_a_removal(two):
    floor = _read(two)[1].model_dump(mode="json")
    w = _partition(_read(two)[1])
    remove = [{"op": "remove_wall", "id": "e1", "target": _wall_ref(w)}]
    merged = _read(two, remove)[1].model_dump(mode="json")
    issues = unbuilt_walls(floor, merged, [], remove, set(), closed_over=True)
    assert "edit_room_lost" in [i.code for i in issues]


@pytest.mark.parametrize("side", [min, max])
def test_removing_a_side_wall_leaves_the_other_room_closed_as_drawn(two, side):
    walls = _read(two)[1].walls
    wall = side(walls, key=lambda w: w.centreline.start[0] + w.centreline.end[0])
    project, floor = _read(two, [{"op": "remove_wall", "id": "e1", "target": _wall_ref(wall)}])
    assert len(floor.rooms) == 1
    assert "room_closed_over_gaps" not in [i.code for i in project.issues]


def test_undoing_a_wall_edit_may_merge_the_rooms_it_parted():
    floor = _plain([(0, 0, 1000, 1000), (1200, 0, 2200, 1000)])
    old = [{"op": "set_wall", "id": "e1", "start": [1100, 0], "end": [1100, 1000], "thickness": 200,
            "target": {"start": [5000, 0], "end": [5000, 1000], "thickness": 200, "handles": ["x"]}}]
    assert unbuilt_walls(floor, _plain([(0, 0, 2200, 1000)]), old, [], set()) == []


def test_removing_a_stub_shorter_than_it_is_thick_is_not_blocked():
    stub = {"start": [1100, 450], "end": [1100, 550], "thickness": 200, "handles": ["x"]}
    ops = [{"op": "remove_wall", "id": "e1", "target": stub}]
    two_rooms, one = [(0, 0, 1000, 1000), (1200, 0, 2200, 1000)], [(0, 0, 2200, 1000)]
    assert unbuilt_walls(_plain(two_rooms), _plain(one), [], ops, set()) == []
    along = {**stub, "start": [1000, 500], "end": [1200, 500], "thickness": 400}  # the rooms lie past its ends
    ops = [{"op": "remove_wall", "id": "e1", "target": along}]
    assert unbuilt_walls(_plain(two_rooms), _plain(one), [], ops, set()) == []


@pytest.mark.parametrize("twice", [False, True])
def test_a_removed_wall_leaves_the_face_it_split_joined_and_both_handles(twice):
    line = lambda h, a, b: Segment(h, "A-WALL", a, b)
    segs = [line("p", (0, 0), (0, 1000)), line("p", (100, 0), (100, 1000)),
            line("a", (-500, 0), (0, 0)), line("b", (100, 0), (600, 0))]
    if twice:  # a second line stopping on the same side
        segs.append(line("c", (100, 0), (300, 0)))
    ref = {"start": [50, 0], "end": [50, 1000], "thickness": 100, "handles": ["p"]}
    ops = EditsRequest.model_validate({"edits": [{"op": "remove_wall", "id": "e1", "target": ref}]}).edits
    out = apply_geometry_edits(segs, [], ops)[0]
    assert {s.handle for s in out} == ({"a", "b", "c"} if twice else {"a", "b"})
    face = unary_union([LineString([s.start, s.end]) for s in out])
    assert face.buffer(0.5).contains(LineString([(-500, 0), (600, 0)]))


def test_removing_either_partition_merges_its_two_rooms():
    drawn = _read(OPENINGS)[1]
    floor = drawn.model_dump(mode="json")
    for w in (w for w in drawn.walls if w.role == "interior"):
        ops = [{"op": "remove_wall", "id": "e1", "target": _wall_ref(w)}]
        p, f = _read(OPENINGS, ops)
        assert len(f.rooms) == len(drawn.rooms) - 1, w.id
        assert "room_closed_over_gaps" not in _codes(p), w.id
        assert unbuilt_walls(floor, f.model_dump(mode="json"), [], ops, set()) == [], w.id


JOINT_CODES = {"room_outline_open", "unpaired_segment", "room_closed_over_gaps", "edit_target_missing"}


def _moved(wall, move=0, thicker=0):
    across = 1 if wall.centreline.start[1] == wall.centreline.end[1] else 0
    start, end = (tuple(v + move * (i == across) for i, v in enumerate(p))
                  for p in (wall.centreline.start, wall.centreline.end))
    return {"op": "set_wall", "id": "e1", "target": _wall_ref(wall), "start": start, "end": end,
            "thickness": wall.thickness.value + thicker}


@pytest.mark.parametrize("move, thicker", [(0, 20), (0, -20), (50, 0), (-50, 0)])
def test_a_split_exterior_wall_edits_cleanly_while_its_rooms_close(two, move, thicker):
    for path in (OPENINGS, two):
        drawn = _read(path)[1]
        for w in drawn.walls:
            p, f = _read(path, [_moved(w, move, thicker)])
            assert len(f.rooms) == len(drawn.rooms), w.id
            assert not JOINT_CODES & set(_codes(p)), w.id


@pytest.mark.parametrize("ends", [(100, -200), (100, 400), (100, 700), (400, 400)])  # turned; moved inward
def test_a_turned_wall_keeps_its_joints(two, ends):
    _, drawn = _read(two)
    bottom = next(w for w in drawn.walls if w.centreline.start[1] == w.centreline.end[1] == 100)
    op = {**_moved(bottom), "start": (bottom.centreline.start[0], ends[0]), "end": (bottom.centreline.end[0], ends[1])}
    p, f = _read(two, [op])
    assert len(f.rooms) == 2 and not JOINT_CODES & set(_codes(p))
    before, after = drawn.model_dump(mode="json"), f.model_dump(mode="json")
    ops = [o.model_dump(mode="json") for o in EditsRequest.model_validate({"edits": [op]}).edits]
    assert not unbuilt_walls(before, after, [], ops, set())
    sides = [w for w in after["walls"] if w["centreline"]["start"][0] != w["centreline"]["end"][0]]
    gone = unbuilt_walls(before, {**after, "walls": sides}, [], ops, set())  # trimmed is fine, vanished is not
    assert "edit_wall_lost" in [i.code for i in gone]


@pytest.mark.parametrize("t", [5, 49, 601, 1e9])
def test_a_wall_thickness_outside_the_build_window_is_refused(t):
    from api.engine.edits import AddWall

    with pytest.raises(ValidationError):
        AddWall(op="add_wall", id="e1", start=(0, 0), end=(1000, 0), thickness=t)
    assert AddWall(op="add_wall", id="e1", start=(0, 0), end=(1000, 0), thickness=50)
    assert AddWall(op="add_wall", id="e1", start=(0, 0), end=(1000, 0), thickness=600)
