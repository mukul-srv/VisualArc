"""Perception wired into the reader and API: sheet, scale (inferred, asked, user's), floors and room names."""

from pathlib import Path

import ezdxf
import pytest
from fastapi.testclient import TestClient
from jobhelp import add_floor

from api import jobs
from api.engine.adapters.dxf.reader import load_doc, read_dxf, read_scale
from api.engine.adapters.dxf.split import FloorScope
from api.engine.edits import rescale
from api.engine.perceive.reading import floor_split, room_word
from api.engine.settings import DEFAULTS
from api.main import app

N = 96.0  # the synthetic sheet is a building drawn at 1:96, in paper mm


def _building(msp, x, y, stairs=True):
    """9 x 7 m, 200 mm walls, one partition and a stair (sizes in real mm, drawn at 1:N)."""
    def line(x0, y0, x1, y1):
        msp.add_line((x + x0 / N, y + y0 / N), (x + x1 / N, y + y1 / N), dxfattribs={"layer": "SCAN"})

    for x0, y0, x1, y1 in ((0, 0, 9000, 7000), (200, 200, 8800, 6800)):
        line(x0, y0, x1, y0), line(x1, y0, x1, y1), line(x1, y1, x0, y1), line(x0, y1, x0, y0)
    line(4500, 200, 4500, 6800), line(4700, 200, 4700, 6800)
    for i in range(10 if stairs else 0):
        line(600, 1000 + 275 * i, 1600, 1000 + 275 * i)


def _sheet(tmp_path: Path, plans: int = 2, stairs: bool = True) -> Path:
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for n in range(plans):
        _building(msp, 20, 20 + 110 * n, stairs)
    path = tmp_path / "sheet.dxf"
    doc.saveas(path)
    return path


def _floors(path, **kw):
    """Each floor of the split, as the confirm step reads them."""
    doc = load_doc(path)
    k, reading = read_scale(doc, **{key: v for key, v in kw.items() if key == "scale_ratio"})
    split = floor_split(doc, k, DEFAULTS, reading)
    return [(c, read_dxf(path, 3000, ceiling_height=2700, scope=FloorScope(c.handles, c.bbox[:2]), **kw))
            for c in split.candidates]


def _codes(p):
    return {i.code for i in p.issues}


def test_a_sheet_gives_floors_at_an_inferred_scale_lowest_plan_first(tmp_path):
    path = _sheet(tmp_path)
    whole = read_dxf(path, 3000, ceiling_height=2700)
    assert {"floor_split_unconfirmed", "scale_inferred"} <= _codes(whole)
    assert whole.parameters["scale_ratio"].source == "inferred"
    assert whole.parameters["scale_ratio"].value == pytest.approx(N, rel=0.05)
    floors = _floors(path)
    assert [c.key for c, _ in floors] == ["plan-1", "plan-2"] and floors[0][0].bbox[1] < floors[1][0].bbox[1]
    for _, p in floors:
        f = p.buildings[0].floors[0]
        assert not [i for i in p.issues if i.severity == "blocking"] and len(f.rooms) == 2
        assert {w.thickness.source for w in f.walls} == {"inferred"}


def test_the_users_scale_wins_and_is_user_provided(tmp_path):
    p = _floors(_sheet(tmp_path), scale_ratio=100)[0][1]
    f = p.buildings[0].floors[0]
    assert p.parameters["scale_ratio"].model_dump() == {"value": 100.0, "unit": "none", "source": "user_provided"}
    assert max(w.thickness.value for w in f.walls) == pytest.approx(200 * 100 / N, abs=1)
    assert "scale_user_provided" in _codes(p) and not {"scale_inferred", "units_user_provided"} & _codes(p)


def test_an_uncertain_scale_is_asked_with_the_guess(tmp_path):
    p = read_dxf(_sheet(tmp_path, plans=1, stairs=False), 3000, ceiling_height=2700)
    asked = next(i for i in p.issues if i.code == "scale_unconfirmed")
    assert asked.severity == "blocking" and not p.buildings
    assert asked.suggestions[0].kind == "scale" and float(asked.suggestions[0].value) > 1


def test_wrong_units_are_corrected_not_scaled(tmp_path):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4  # drawn in metres
    msp = doc.modelspace()
    for pts in (((0, 0), (9, 0), (9, 7), (0, 7)), ((0.2, 0.2), (8.8, 0.2), (8.8, 6.8), (0.2, 6.8))):
        msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "A-WALL"})
    for i in range(10):
        msp.add_line((1, 1 + 0.275 * i), (2, 1 + 0.275 * i), dxfattribs={"layer": "STAIRS"})
    doc.saveas(tmp_path / "m.dxf")
    p = read_dxf(tmp_path / "m.dxf", 3000, ceiling_height=2700)
    assert p.parameters["units_read"].value == "m" and p.parameters["scale_ratio"].value == 1000
    assert "units_corrected" in _codes(p) and "scale_inferred" not in _codes(p)
    assert len(p.buildings[0].floors[0].walls) == 4


def test_no_cue_or_a_convention_layer_leaves_the_reader_as_it_was(tmp_path):
    for layer in ("SCAN", "A-COLS"):
        doc = ezdxf.new("R2018", setup=False)
        doc.header["$INSUNITS"] = 4
        doc.modelspace().add_lwpolyline([(0, 0), (300, 0), (300, 300), (0, 300)], close=True,
                                        dxfattribs={"layer": layer})
        doc.saveas(tmp_path / "x.dxf")
        p = read_dxf(tmp_path / "x.dxf", 3000, ceiling_height=2700)
        assert p.buildings and not p.parameters.get("scale_ratio") and "scale_unconfirmed" not in _codes(p)


def test_room_words_are_matched_and_garbage_is_not():
    assert room_word("CHAMBEK", DEFAULTS) == "CHAMBER"
    assert room_word("BAT R`M", DEFAULTS) is not None
    assert room_word("cee llate xl", DEFAULTS) is None and room_word("CL", DEFAULTS) is None


def test_rescale_moves_positions_and_keeps_typed_sizes():
    ref = {"start": [0, 0], "end": [100, 0], "thickness": 20, "handles": ["A"]}
    moved, thick, added = rescale([
        {"op": "set_wall", "id": "e1", "target": ref, "start": [0, 10], "end": [100, 10], "thickness": 20},
        {"op": "set_wall", "id": "e2", "target": ref, "start": [0, 0], "end": [100, 0], "thickness": 250},
        {"op": "add_opening", "id": "e3", "wall": ref, "kind": "door", "start": [10, 0], "end": [40, 0], "height": 2100},
    ], 2.0)
    assert (moved["start"], moved["thickness"], moved["target"]["thickness"]) == ([0, 20], 40, 40)
    assert thick["thickness"] == 250 and added["height"] == 2100 and added["end"] == [80, 0]


@pytest.mark.parametrize("first", [
    {"op": "add_wall", "id": "e1", "start": [0, 0], "end": [100, 0], "thickness": 200},
    {"op": "set_wall", "id": "e1", "target": {"start": [0, 0], "end": [100, 0], "thickness": 20, "handles": ["A"]},
     "start": [0, 0], "end": [100, 0], "thickness": 200},
])
def test_rescale_never_changes_a_typed_thickness_through_later_edits(first):
    def ref(handle):
        return {"start": [0, 0], "end": [100, 0], "thickness": 200, "handles": [handle]}

    _, moved, again, removed = rescale([
        first,
        {"op": "set_wall", "id": "e2", "target": ref("e1"), "start": [0, 10], "end": [100, 10], "thickness": 200},
        {"op": "set_wall", "id": "e3", "target": ref("e2"), "start": [0, 20], "end": [100, 20], "thickness": 200},
        {"op": "remove_wall", "id": "e4", "target": ref("e3")},
    ], 2.0)
    assert [moved["thickness"], again["thickness"]] == [200, 200]
    assert [o["target"]["thickness"] for o in (moved, again, removed)] == [200, 200, 200]
    assert moved["start"] == [0, 20]


def test_rescale_follows_a_drawing_thickness_through_a_move():
    ref = {"start": [0, 0], "end": [100, 0], "thickness": 20, "handles": ["A"]}
    _, later = rescale([
        {"op": "set_wall", "id": "e1", "target": ref, "start": [0, 10], "end": [100, 10], "thickness": 20},
        {"op": "set_wall", "id": "e2", "target": {**ref, "handles": ["e1"]}, "start": [0, 0], "end": [100, 0], "thickness": 20},
    ], 2.0)
    assert later["thickness"] == later["target"]["thickness"] == 40


def test_the_scale_is_a_versioned_floor_parameter_that_keeps_edits(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "submit", lambda _: None)
    c = TestClient(app)
    up = c.post("/api/v1/uploads", content=_sheet(tmp_path, plans=1).read_bytes()).json()
    assert up["scale"]["source"] == "inferred" and up["needs"] == []
    pid = c.post("/api/v1/projects", json={"name": "s"}).json()["project_id"]
    r = add_floor(c, pid, json={"upload_id": up["upload_id"], "floor_name": "G"})
    assert r.status_code == 201, r.text
    floor = r.json()["floor"]
    assert floor["scale"]["ratio"] == pytest.approx(N, rel=0.05)

    def wall_ys():
        plan = c.get(f"/api/v1/projects/{pid}/floors/{floor['id']}/plan").json()
        return plan, max(w["start"][1] for w in plan["model"]["walls"])

    plan, top = wall_ys()
    room = plan["model"]["rooms"][0]
    edits = [{"op": "rename_room", "id": "e1", "point": room["label_point"], "name": "Study"}]
    job = c.put(f"/api/v1/jobs/projects/{pid}/floors/{floor['id']}/edits", json={"edits": edits}).json()
    jobs.execute(job["job_id"])
    ratio = floor["scale"]["ratio"] * 2
    job = c.post(f"/api/v1/jobs/projects/{pid}/parameters", json={"scale_ratio": ratio}).json()
    jobs.execute(job["job_id"])
    done = c.get(f"/api/v1/jobs/{job['job_id']}").json()
    assert done["status"] == "succeeded", done["error"]
    now = c.get(f"/api/v1/projects/{pid}").json()["floors"][0]
    assert now["scale"] == {"ratio": ratio, "source": "user_provided", "units": None}
    plan, taller = wall_ys()
    assert taller == pytest.approx(2 * top, rel=0.01)
    assert [r["name"] for r in plan["model"]["rooms"]].count("Study") == 1

    def change(values):
        job = c.post(f"/api/v1/jobs/projects/{pid}/parameters", json=values).json()
        jobs.execute(job["job_id"])
        return c.get(f"/api/v1/projects/{pid}").json()["floors"][0]["scale"]

    # the user's scale survives a later rebuild; null hands the scale back to the drawing
    assert change({"wall_height": 3200}) == {"ratio": ratio, "source": "user_provided", "units": None}
    assert change({"scale_ratio": None})["source"] == "inferred"
