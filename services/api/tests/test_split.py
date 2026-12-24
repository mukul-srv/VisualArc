"""B8: floor split of a consolidated DXF (detection, scoped reading, endpoint).

Expectations come from the generator's constants (scripts/make_fixture_f.py).
"""

import importlib.util
from dataclasses import replace
from pathlib import Path

import ezdxf
import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient
from jobhelp import generate

from api import jobs, uploads
from api.engine.adapters.dxf.reader import load_doc, read_dxf
from api.engine.adapters.dxf.split import FloorScope, detect_floors
from api.engine.canonical.model import Issue
from api.engine.settings import DEFAULTS, Settings
from api.main import app

ROOT = Path(__file__).resolve().parents[3]
INPUT = ROOT / "fixtures" / "input"
_spec = importlib.util.spec_from_file_location("make_fixture_f", ROOT / "scripts" / "make_fixture_f.py")
f = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(f)
H = {"wall_height": 3000, "ceiling_height": 3000}
SIZES = [(f.W1, f.H1), (f.W2, f.H2)]


def _split(name="fixture_f.dxf", settings=DEFAULTS):
    return detect_floors(load_doc(INPUT / name), 1.0, settings)


def _codes(issues):
    return [i.code for i in issues]


# --- detection ---------------------------------------------------------------


def test_spatial_split_candidates_from_generator_constants():
    s = _split()
    assert [c.key for c in s.candidates] == ["cluster-1", "cluster-2"]
    for c, (x0, y0, w, h) in zip(s.candidates, f.FLOORS):
        assert c.bbox == (x0, y0, x0 + w, y0 + h)
        d = c.to_dict()
        assert d["proposed_offset"] == {"x": x0, "y": y0, "source": "inferred"}
        assert d["entity_counts"] == {"LINE": 8, "LWPOLYLINE": 1}
        assert d["sources"]  # refs to the wall/boundary entities


def test_prefix_split_candidates():
    s = _split("fixture_f2.dxf")
    assert [c.key for c in s.candidates] == ["L1", "L2"]
    for c, (w, h) in zip(s.candidates, SIZES):
        assert c.bbox == (0, 0, w, h)  # drawn on top of each other
        assert c.to_dict()["proposed_offset"] == {"x": 0, "y": 0, "source": "inferred"}


@pytest.mark.parametrize("name", ["fixture_f.dxf", "fixture_f2.dxf"])
def test_non_floor_content_is_reported_with_sources(name):
    s = _split(name)
    by_layer = {i.message.split(":")[0]: i for i in s.issues}
    assert set(by_layer) == {"layer A-ROOF", "layer A-ANNO-TTLB"}
    assert all(i.code == "content_not_reconstructed" and i.severity == "warning" for i in s.issues)
    assert len(by_layer["layer A-ROOF"].sources) == 1  # the roof outline
    assert len(by_layer["layer A-ANNO-TTLB"].sources) == 2  # frame + text
    assert "1 TEXT" in by_layer["layer A-ANNO-TTLB"].message


def test_gap_threshold_boundary():
    # the floors' boxes are exactly GAP apart; "within the gap" merges
    assert len(_split(settings=replace(DEFAULTS, floor_gap_mm=f.GAP)).candidates) == 1
    assert len(_split(settings=replace(DEFAULTS, floor_gap_mm=f.GAP - 1)).candidates) == 2


def test_cluster_without_walls_and_stray_entities_are_reported(tmp_path):
    doc = ezdxf.readfile(INPUT / "fixture_f.dxf")
    msp = doc.modelspace()
    far = 10 * f.GAP
    msp.add_lwpolyline([(far, 0), (far + 1000, 0), (far + 1000, 1000), (far, 1000)], close=True,
                       dxfattribs={"layer": "A-FLOR"})  # boundary only, no walls
    msp.add_line((far, far), (far + 10, far), dxfattribs={"layer": "A-FURN"})  # in no candidate
    s = detect_floors(doc, 1.0)
    assert len(s.candidates) == 2
    msgs = " | ".join(i.message for i in s.issues)
    assert "cluster without walls" in msgs and "outside every floor candidate" in msgs


@pytest.mark.parametrize(
    "name",
    ["fixture_a.dxf", "fixture_b.dxf", "fixture_c.dxf", "fixture_d.dxf", "fixture_g.dxf", "fixture_openings.dxf"],
)
def test_single_floor_files_unchanged(name):
    assert len(_split(name).candidates) <= 1
    p = read_dxf(INPUT / name, 3000, ceiling_height=3000)
    assert "floor_split_unconfirmed" not in _codes(p.issues)
    assert p.buildings[0].floors[0].plan_offset is None


def test_settings_validation():
    with pytest.raises(ValueError):
        Settings(floor_prefix_pattern=r"^L\d+\|")  # no group for the key
    with pytest.raises(ValueError):
        Settings(floor_gap_mm=0)


# --- reading one floor -------------------------------------------------------


def _scope(name, key, offset):
    c = next(c for c in _split(name).candidates if c.key == key)
    return FloorScope(c.handles, offset)


def _extent(floor):
    pts = [p for b in floor.boundaries for p in b.polygon]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


@pytest.mark.parametrize("offset", [(f.FLOOR2_X, 0), (f.FLOOR2_X + 123.5, -77.25)])
def test_scoped_floor_is_translated_and_keeps_its_dimensions(offset):
    p = read_dxf(INPUT / "fixture_f.dxf", 3000, ceiling_height=3000, scope=_scope("fixture_f.dxf", "cluster-2", offset))
    fl = p.buildings[0].floors[0]
    assert [i for i in p.issues if i.severity == "blocking"] == []
    x, y, w, h = _extent(fl)
    # inner boundary: source position minus offset, size untouched (no floor-1 geometry)
    assert (x, y) == pytest.approx((f.FLOOR2_X + f.EXT - offset[0], f.EXT - offset[1]), abs=1e-6)
    assert (w, h) == pytest.approx((f.W2 - 2 * f.EXT, f.H2 - 2 * f.EXT), abs=1e-6)
    assert [t.thickness.value for t in fl.walls] == pytest.approx([f.EXT] * 4, abs=1e-6)
    assert len(fl.boundaries) == 1 and len(fl.walls) == 4
    assert (fl.plan_offset.x, fl.plan_offset.y, fl.plan_offset.source) == (*offset, "user_provided")


def test_prefix_floor_reads_through_the_layer_remainder():
    for key, (w, h) in zip(("L1", "L2"), SIZES):
        p = read_dxf(INPUT / "fixture_f2.dxf", 3000, ceiling_height=3000, scope=_scope("fixture_f2.dxf", key, (0, 0)))
        fl = p.buildings[0].floors[0]
        assert [i for i in p.issues if i.severity == "blocking"] == []
        assert _extent(fl) == pytest.approx((f.EXT, f.EXT, w - 2 * f.EXT, h - 2 * f.EXT), abs=1e-6)
        # sources keep the ORIGINAL prefixed layer name
        assert {s.layer for t in fl.walls for s in t.sources} == {f"{key}|A-WALL"}


def test_unscoped_consolidated_read_blocks():
    for name in ("fixture_f.dxf", "fixture_f2.dxf"):
        p = read_dxf(INPUT / name, 3000, ceiling_height=3000)
        assert _codes(p.issues)[0] == "floor_split_unconfirmed" and p.issues[0].severity == "blocking"
        assert "content_not_reconstructed" in _codes(p.issues)
        assert p.buildings == []


# --- API ---------------------------------------------------------------------


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    return TestClient(app)


def _upload(client, name="fixture_f.dxf"):
    r = client.post("/api/v1/uploads", content=(INPUT / name).read_bytes())
    assert r.status_code == 201
    return r.json()


def _body(pre, names=("Ground", "First"), elevs=(0, 3200), **kw):
    floors = [
        {"key": c["key"], "name": n, "elevation": e,
         "offset_x": c["proposed_offset"]["x"], "offset_y": c["proposed_offset"]["y"]}
        for c, n, e in zip(pre["floor_candidates"], names, elevs)
    ]
    return {"project_name": "House", "floors": floors, **H, **kw}


def _post(client, pre, body):
    return client.post(f"/api/v1/uploads/{pre['upload_id']}/split", json=body)


@pytest.mark.parametrize("name", ["fixture_f.dxf", "fixture_f2.dxf"])
def test_preflight_lists_candidates_and_blocks(client, name):
    pre = _upload(client, name)
    assert [c["key"] for c in pre["floor_candidates"]] == [c.key for c in _split(name).candidates]
    codes = [i["code"] for i in pre["issues"]]
    assert "floor_split_unconfirmed" in codes and "content_not_reconstructed" in codes
    r = generate(client, json={"upload_id": pre["upload_id"], **H})
    assert r.status_code == 409
    assert "floor_split_unconfirmed" in [i["code"] for i in r.json()["issues"]]


def test_preflight_of_single_floor_file_has_no_candidates(client):
    pre = _upload(client, "fixture_a.dxf")
    assert pre["floor_candidates"] == []
    assert "floor_split_unconfirmed" not in [i["code"] for i in pre["issues"]]


def test_split_creates_project_with_one_generation_per_floor(client):
    pre = _upload(client)
    body = _body(pre, elevs=(0, 3200.5))
    body["floors"][1]["offset_x"] += 10  # the user edited a proposed offset
    r = _post(client, pre, body)
    assert r.status_code == 201, r.text
    out = r.json()
    m = client.get(f"/api/v1/projects/{out['project_id']}").json()
    assert [(x["name"], x["elevation"]["value"]) for x in m["floors"]] == [("Ground", 0), ("First", 3200.5)]
    assert {x["elevation"]["source"] for x in m["floors"]} == {"user_provided"}
    assert "content_not_reconstructed" in [i["code"] for i in out["issues"]]
    for fl, (w, h), c in zip(out["floors"], SIZES, body["floors"], strict=True):
        canon = client.get(fl["artifacts"]["canonical"]).json()
        cf = canon["buildings"][0]["floors"][0]
        assert cf["plan_offset"] == {"x": c["offset_x"], "y": c["offset_y"], "unit": "mm", "source": "user_provided"}
        assert "content_not_reconstructed" in [i["code"] for i in canon["issues"]]  # carried into the floor
        scene = trimesh.load(trimesh.util.wrap_as_stream(client.get(fl["artifacts"]["glb"]).content), file_type="glb")
        own = [g.bounds for g in scene.geometry.values() if g.metadata.get("type") != "facade_part"]  # the building; facade parts stand outside it
        ext = np.max([b[1] for b in own], axis=0) - np.min([b[0] for b in own], axis=0)
        top = max(x["elevation"]["value"] for x in m["floors"])
        roofed = fl["floor"]["elevation"]["value"] == top  # only the top floor has a roof: the gable ridge runs along
        # the long side x, so 300 mm verges at both ends and 500 mm eaves with a 120 mm gutter along both sides
        assert (ext[0], ext[2]) == pytest.approx((w / 1000 + 0.6 * roofed, h / 1000 + 1.24 * roofed), abs=1e-6)  # in m


def test_split_prefix_variant(client):
    pre = _upload(client, "fixture_f2.dxf")
    r = _post(client, pre, _body(pre))
    assert r.status_code == 201, r.text
    assert len(r.json()["floors"]) == 2


def test_excluded_candidate_is_reported_not_built(client):
    pre = _upload(client)
    body = _body(pre)
    body["floors"][1] = {"key": body["floors"][1]["key"], "exclude": True}
    r = _post(client, pre, body)
    assert r.status_code == 201
    assert len(r.json()["floors"]) == 1
    assert any("excluded by the user" in i["message"] for i in r.json()["issues"])


def test_split_rejections(client):
    pre = _upload(client)
    k1, k2 = (c["key"] for c in pre["floor_candidates"])
    good = _body(pre)

    def bad(mut, status=422):
        b = _body(pre)
        mut(b)
        assert _post(client, pre, b).status_code == status

    bad(lambda b: b["floors"].pop())  # a candidate neither confirmed nor excluded
    bad(lambda b: b["floors"].append({**good["floors"][0], "key": "nope"}))  # unknown key
    bad(lambda b: b["floors"].append(b["floors"][0]))  # duplicate key
    bad(lambda b: b["floors"][1].update(name=" ground "))  # duplicate name
    bad(lambda b: b["floors"][1].update(elevation=0))  # duplicate elevation
    bad(lambda b: b["floors"][1].update(elevation="inf"))  # not finite
    bad(lambda b: b["floors"][1].update(offset_x="nan"))
    bad(lambda b: b["floors"][1].pop("name"))  # incomplete confirmation
    bad(lambda b: b.__setitem__("floors", [{"key": k1, "exclude": True}, {"key": k2, "exclude": True}]))
    assert _post(client, {"upload_id": "0" * 32}, good).status_code == 404
    single = _upload(client, "fixture_a.dxf")
    assert _post(client, single, good).status_code == 422  # nothing to confirm


def test_blocking_floor_creates_nothing(client, tmp_path, monkeypatch):
    pre = _upload(client)
    body = _body(pre)
    real = uploads.read_project

    def blocked(*a, **kw):  # no fixture floor can block on its own any more
        p = real(*a, **kw)
        p.issues.append(Issue(code="no_walls", severity="blocking", message="forced"))
        return p

    monkeypatch.setattr(uploads, "read_project", blocked)
    r = _post(client, pre, body)
    assert r.status_code == 409
    j = r.json()
    assert set(j["floors"]) == {c["key"] for c in pre["floor_candidates"]}
    assert "no_walls" in [i["code"] for i in j["issues"]]
    for d in ("projects", "generations"):
        assert not (tmp_path / d).exists() or not any((tmp_path / d).iterdir())


def test_empty_elevations_follow_detected_order_times_preset_step(client):
    pre = _upload(client)
    body = _body(pre, building_type="commercial")
    for fl in body["floors"]:
        del fl["elevation"]
    r = _post(client, pre, body)
    assert r.status_code == 201
    got = [client.get(f"/api/v1/projects/{r.json()['project_id']}").json()["floors"]][0]
    assert [(fl["name"], fl["elevation"]["value"], fl["elevation"]["source"]) for fl in got] == [
        ("Ground", 0.0, "defaulted"), ("First", 3600.0, "defaulted")
    ]
    msgs = [i["message"] for fl in r.json()["floors"] for i in fl["issues"] if i["code"] == "elevation_defaulted"]
    assert len(msgs) == 2 and "3600" in msgs[1]


def test_user_elevation_wins_and_mixed_collision_is_422(client):
    pre = _upload(client)
    body = _body(pre, elevs=(0, 3200))
    del body["floors"][0]["elevation"]  # first auto (0), second user-given
    r = _post(client, pre, body)
    assert r.status_code == 201
    got = client.get(f"/api/v1/projects/{r.json()['project_id']}").json()["floors"]
    assert [(fl["elevation"]["value"], fl["elevation"]["source"]) for fl in got] == [
        (0.0, "defaulted"), (3200.0, "user_provided")
    ]
    pre = _upload(client)
    body = _body(pre, elevs=(0, 0))  # user-given duplicate still rejected
    assert _post(client, pre, body).status_code == 422


def test_failure_after_floors_rolls_everything_back(client, monkeypatch):
    from sqlalchemy import func, select

    from api.db import GenerationRow, ProjectRow, ProjectVersionRow, session

    def counts():
        with session() as db:
            return [db.scalar(select(func.count()).select_from(m)) for m in (ProjectRow, ProjectVersionRow, GenerationRow)]

    before = counts()

    def boom(*a, **kw):
        raise RuntimeError("forced failure after the floors were written")

    monkeypatch.setattr(uploads, "record_version", boom)
    pre = _upload(client)
    crashing = TestClient(app, raise_server_exceptions=False)
    crashing.cookies.update(client.cookies)  # same account
    assert _post(crashing, pre, _body(pre)).status_code == 500
    assert counts() == before  # no project, version or generation row persisted
    assert client.get("/api/v1/projects").json() == []
    assert client.get("/api/v1/generations/recent").json() == []


def test_split_writes_a_single_version(client):
    pre = _upload(client)
    r = _post(client, pre, _body(pre))
    assert r.status_code == 201
    vs = client.get(f"/api/v1/projects/{r.json()['project_id']}/versions").json()
    assert [(v["number"], v["floor_count"]) for v in vs] == [(1, 2)]


def test_empty_elevation_message_and_order_follow_request_order(client):
    pre = _upload(client)
    body = _body(pre)
    for fl in body["floors"]:
        del fl["elevation"]
    body["floors"].reverse()  # elevations follow the order the floors are listed
    r = _post(client, pre, body)
    assert r.status_code == 201
    by_name = {fl["floor"]["name"]: fl for fl in r.json()["floors"]}
    assert by_name["First"]["floor"]["elevation"]["value"] == 0.0
    assert by_name["Ground"]["floor"]["elevation"]["value"] == 3000.0  # residential step
    msg = next(i["message"] for i in by_name["Ground"]["issues"] if i["code"] == "elevation_defaulted")
    assert "floor 2 in floor order" in msg and "detected" not in msg


def test_a_wall_anchor_without_an_extent_is_reported_not_a_crash():
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    doc.modelspace().add_lwpolyline([], dxfattribs={"layer": "L1|A-WALL"})
    doc.modelspace().add_line((0, 0), (10, 0), dxfattribs={"layer": "L2|A-WALL"})
    s = detect_floors(doc, 1.0)
    assert [c.key for c in s.candidates] == ["L2"]
    assert "cluster without walls" in " | ".join(i.message for i in s.issues)


def test_lower_case_prefix_and_polyline_only_floors_are_detected():
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (5000, 0)], dxfattribs={"layer": "l1|A-WALL"})  # lower-case prefix
    msp.add_polyline2d([(0, 0), (5000, 0), (5000, 4000)], dxfattribs={"layer": "L2|A-WALL"})  # old-style POLYLINE
    assert sorted(c.key for c in detect_floors(doc, 1.0).candidates) == ["L2", "l1"]
    spatial = ezdxf.new("R2018", setup=False)
    spatial.modelspace().add_circle((0, 0), 1000, dxfattribs={"layer": "A-WALL"})  # a circle is geometry too
    assert len(detect_floors(spatial, 1.0).candidates) == 1


def test_block_inserted_with_zero_scale_does_not_crash_the_reader(tmp_path):
    doc = ezdxf.new("R2018", setup=False)
    doc.units = ezdxf.units.MM
    doc.blocks.new("TITLE").add_line((0, 0), (100, 0))
    msp = doc.modelspace()
    for a, b in (((0, 0), (4000, 0)), ((4000, 0), (4000, 3000)), ((4000, 3000), (0, 3000)), ((0, 3000), (0, 0))):
        msp.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    msp.add_blockref("TITLE", (0, 0), dxfattribs={"layer": "0"})
    path = tmp_path / "zero.dxf"
    doc.saveas(path)
    # ezdxf resets a zero scale to 1 on write, so a file that carries one is made by hand
    text = path.read_text().replace("AcDbBlockReference\n  2\nTITLE\n", "AcDbBlockReference\n  2\nTITLE\n 41\n0.0\n 42\n0.0\n 43\n0.0\n")
    assert " 41\n0.0\n 42\n0.0\n 43\n0.0\n" in text
    path.write_text(text)
    assert detect_floors(load_doc(path), 1.0, DEFAULTS) is not None
    result = read_dxf(path, 3000, ceiling_height=3000)
    assert result.buildings
    (note,) = [i for i in result.issues if i.code == "insert_zero_scale"]
    assert note.severity == "warning" and "TITLE" in note.message and note.sources


def test_the_check_of_a_floor_knows_the_other_built_floors(client, monkeypatch):
    """Also after the project is built again: the floors a split built are not left out, an excluded one is."""
    monkeypatch.setattr(jobs, "submit", lambda job_id: None)  # no pool: `again` runs the job itself
    def outside(pid):
        floors = client.get(f"/api/v1/projects/{pid}").json()["floors"]
        found = [client.get(f"/api/v1/generations/{f['generation_id']}/artifacts/canonical").json()["check"]["findings"] for f in floors]
        return ["outside_floors" in {f["code"] for f in x} for x in found]

    pre = _upload(client)
    both = _post(client, pre, _body(pre))
    pid = both.json()["project_id"]
    assert both.status_code == 201 and outside(pid) == [False, False]
    low = client.get(f"/api/v1/projects/{pid}").json()["floors"][0]["id"]

    def again(height):
        r = client.post(f"/api/v1/jobs/projects/{pid}/parameters", json={"wall_height": height})
        jobs.execute(r.json()["job_id"])
        return outside(pid)
    assert again(3100) == [False, False]
    assert client.delete(f"/api/v1/projects/{pid}/floors/{low}").status_code == 200  # the roof stays
    (left,) = client.get(f"/api/v1/projects/{pid}").json()["floors"]
    assert outside(pid) == [True] and left["check"]["status"] == "to_check"  # at once, not at the next rebuild
    assert again(3200) == [True]  # nothing else looks after the lines of the removed floor
    body = _body(pre)
    body["floors"][1]["exclude"] = True
    one = _post(client, pre, body)
    assert one.status_code == 201 and outside(one.json()["project_id"]) == [True]
