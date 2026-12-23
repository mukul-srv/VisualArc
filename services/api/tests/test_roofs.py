"""Roofs: flat, gable and hip over the building outline (Phase 1/12)."""

import math
from dataclasses import replace
from pathlib import Path

import ezdxf
import numpy as np
import pytest
from fastapi.testclient import TestClient
from jobhelp import add_floor
from roofkit import sheet, z_at

from api import jobs
from api.engine.adapters.dxf.reader import read_dxf
from api.engine.canonical.model import Project
from api.engine.conventions import ROLES, layer_roles, resolve
from api.engine.exporters.glb import build_meta, build_scene
from api.engine.geometry3d.extrude import build_meshes
from api.engine.geometry3d.roof_parts import build_roof_parts
from api.engine.settings import DEFAULTS
from api.main import app

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
ROOFS = FIXTURES / "input" / "fixture_roofs.dxf"
P = "/api/v1/projects"
TAN30 = math.tan(math.radians(30))
H_GABLE = 2200 * TAN30  # fixture: 6400 x 4400 walls, half-span 2200 (the drawn roof edge is 300 outside)


NO_INFER = replace(DEFAULTS, infer_floor_boundary=False)  # the floor-without-an-outline path


def _read(path=ROOFS, **kw):
    kw.setdefault("building_type", "residential")
    return read_dxf(path, 3000, ceiling_height=3000, **kw)


def _floor(p):
    return p.buildings[0].floors[0]


def _codes(p):
    return [i.code for i in p.issues]


def _walls_only(tmp_path, name="w", outer=(6400, 4400)):
    """The fixture's building without the roof-plan layer (or with another size)."""
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    w, h = outer
    for loop in ([(0, 0), (w, 0), (w, h), (0, h)], [(200, 200), (w - 200, 200), (w - 200, h - 200), (200, h - 200)]):
        for i, a in enumerate(loop):
            msp.add_line(a, loop[(i + 1) % 4], dxfattribs={"layer": "A-WALL"})
    doc.saveas(tmp_path / f"{name}.dxf")
    return tmp_path / f"{name}.dxf"


def test_snapshot_matches_expected_fixture():
    expected = Project.model_validate_json(
        (FIXTURES / "expected" / "fixture_roofs.canonical.json").read_text(encoding="utf-8"))
    assert _read() == expected


def test_default_gable_ridge_height_and_volume_match_hand_calculation():
    p = _read()
    (r,) = _floor(p).roofs
    assert (r.kind, r.requested, r.outline_source, r.ridge_axis) == ("gable", "gable", "roof_layer", "x")
    assert (r.type_param.value, r.type_param.source) == ("gable", "defaulted")
    assert (r.pitch.value, r.pitch.source) == (30.0, "defaulted")
    assert r.base_elevation.value == 3200.0  # base 0 + 200 mm slab + 3000 wall height
    # the drawn roof edge (-300..6700 x -300..4700) is 300 outside the walls: that is the overhang
    assert (r.overhang.value, r.overhang.source) == (300.0, "inferred")
    assert (r.verge_overhang.value, r.edge_thickness.value) == (300.0, DEFAULTS.roof_edge_mm)
    assert [list(map(round, c)) for c in (min(r.polygon), max(r.polygon))] == [[0, 0], [6400, 4400]]
    assert r.ridge_height.value == pytest.approx(H_GABLE)  # half the wall span x tan(pitch)
    assert {"roof_type_defaulted"} <= set(_codes(p))
    s = sheet(build_roof_parts(r))
    assert s.is_watertight and s.volume == pytest.approx(7000 * 5000 * DEFAULTS.roof_edge_mm)  # a thin sheet, no wedge
    et = DEFAULTS.roof_edge_mm
    np.testing.assert_allclose(  # the eave edge hangs below the wall tops along the same plane
        s.bounds, [[-300, -300, 3200 - 300 * TAN30], [6700, 4700, 3200 + et + H_GABLE]])


def test_roof_from_the_walls_adds_the_eave_overhang(tmp_path):
    p = _read(_walls_only(tmp_path), settings=NO_INFER)
    (r,) = _floor(p).roofs
    assert r.outline_source == "walls" and r.sources == []
    assert (r.overhang.value, r.overhang.source) == (500.0, "defaulted")
    assert (r.verge_overhang.value, r.verge_overhang.source) == (300.0, "defaulted")
    assert r.ridge_height.value == pytest.approx(H_GABLE)  # 4400 / 2 x tan 30
    s = sheet(build_roof_parts(r))  # no floor boundary: no slab
    et = DEFAULTS.roof_edge_mm
    np.testing.assert_allclose(s.bounds, [[-300, -500, 3000 - 500 * TAN30], [6700, 4900, 3000 + et + H_GABLE]])


def test_roof_from_the_walls_sits_on_the_inferred_slab(tmp_path):
    # without a floor outline the closed wall perimeter gives one (reported), so there is a slab under the walls
    p = _read(_walls_only(tmp_path))
    assert "floor_boundary_inferred" in _codes(p)
    (r,) = _floor(p).roofs
    s = sheet(build_roof_parts(r))
    np.testing.assert_allclose(s.bounds[:, 2], [3200 - 500 * TAN30, 3200 + DEFAULTS.roof_edge_mm + H_GABLE])


def test_hip_with_user_type_and_pitch(tmp_path):
    p = _read(params={"roof_type": "hip", "roof_pitch": 20})
    (r,) = _floor(p).roofs
    h = 2200 * math.tan(math.radians(20))
    assert (r.kind, r.type_param.source, r.pitch.source) == ("hip", "user_provided", "user_provided")
    assert r.ridge_axis is None and r.ridge_height.value == pytest.approx(h)
    assert not {"roof_type_defaulted", "roof_pitch_defaulted"} & set(_codes(p))
    s = sheet(build_roof_parts(r))
    top_z = 3200 + DEFAULTS.roof_edge_mm + h
    assert s.is_watertight and s.volume == pytest.approx(7000 * 5000 * DEFAULTS.roof_edge_mm)
    # the ridge is the long side minus the short side of the roof edge, centred on y = 2200
    top = s.vertices[s.vertices[:, 2] > top_z - 1e-6]
    assert sorted(set(top[:, 0].round(6))) == [2200.0, 4200.0] and set(top[:, 1].round(6)) == {2200.0}


def test_hip_over_a_square_is_a_pyramid(tmp_path):
    p = _read(_walls_only(tmp_path, outer=(4400, 4400)), params={"roof_type": "hip"})
    (r,) = _floor(p).roofs
    s = sheet(build_roof_parts(r))
    top = s.vertices[s.vertices[:, 2] > s.bounds[1][2] - 1e-6]
    assert r.kind == "hip" and s.is_watertight and len(top) == 1 and top[0][:2].tolist() == [2200.0, 2200.0]
    assert s.volume == pytest.approx(5400 * 5400 * DEFAULTS.roof_edge_mm)


def test_commercial_default_is_a_flat_slab():
    p = _read(building_type="commercial", path=ROOFS)
    (r,) = _floor(p).roofs
    assert (r.kind, r.type_param.source) == ("flat", "defaulted") and r.pitch is None
    assert (r.thickness.value, r.thickness.source) == (200.0, "defaulted")
    parts = build_roof_parts(r)
    assert (r.parapet_height.value, r.parapet_height.source) == (DEFAULTS.roof_parapet_mm, "defaulted")
    assert build_meshes(_floor(p))[r.id].volume == pytest.approx(7000 * 5000 * 200)
    assert parts["surface"].bounds[:, 2].tolist() == [3250, 3450]  # 250 mm slab + 3000 walls, then 200 mm of roof
    # the parapet stands on the slab (its finish covers the slab's edge), the coping caps it: 600 mm in all
    assert parts["parapet"].bounds[:, 2].tolist() == [3250, 3450 + 600 - DEFAULTS.roof_coping_mm]
    assert parts["coping"].bounds[:, 2].tolist() == [3450 + 600 - DEFAULTS.roof_coping_mm, 4050]
    assert all(m.is_watertight for m in parts.values())


@pytest.mark.parametrize(
    ("kw", "code"),
    [
        ({"params": {"roof_type": "hip", "roof_pitch": 0}}, "roof_pitch_invalid"),
        ({"building_type": None, "params": {"roof_type": "gable"}}, "roof_pitch_unknown"),
    ],
)
def test_bad_or_missing_pitch_falls_back_to_a_reported_flat_roof(kw, code):
    p = _read(**kw)
    (r,) = _floor(p).roofs
    assert r.kind == "flat" and r.requested in ("hip", "gable")  # never silently the requested type
    assert code in _codes(p)


def test_outlines_that_are_not_a_clear_rectangle_get_a_hip_roof_with_an_issue(tmp_path):
    b = FIXTURES / "input" / "fixture_b.dxf"  # L-shaped building
    p = _read(b)  # the type is the preset's: hip for a non-rectangle, recorded at info level
    (r,) = _floor(p).roofs
    assert (r.kind, r.requested, r.type_param.source) == ("hip", "gable", "defaulted")
    assert "roof_shape_unsupported" not in _codes(p) and "roof_shape_fallback" in _codes(p)  # recorded, not silent
    p = _read(b, params={"roof_type": "gable"})  # the user asked for it: told
    assert _floor(p).roofs[0].kind == "hip" and "roof_shape_unsupported" in _codes(p)
    d = _read(_walls_only(tmp_path, outer=(4400, 4400)))  # no roof_type given: hip, recorded as info-level fallback
    assert _floor(d).roofs[0].kind == "hip" and "roof_shape_fallback" in _codes(d) and "roof_ridge_ambiguous" not in _codes(d)
    sq = _read(_walls_only(tmp_path, outer=(4400, 4400)), params={"roof_type": "gable"})  # square gable: no ridge axis
    assert _floor(sq).roofs[0].kind == "hip" and "roof_ridge_ambiguous" in _codes(sq)


def test_no_building_type_and_no_roof_type_builds_nothing_but_says_so():
    p = read_dxf(ROOFS, 3000, ceiling_height=3000)
    assert not _floor(p).roofs and "roof_type_unknown" in _codes(p)


def test_missing_wall_height_records_the_roof_without_a_base(tmp_path):
    p = read_dxf(ROOFS, params={"roof_type": "gable", "roof_pitch": 30})  # no heights, no preset
    (r,) = _floor(p).roofs
    assert r.base_elevation is None and "roof_base_unknown" in _codes(p)
    assert build_roof_parts(r) == {}  # nothing invented


def test_no_walls_means_no_roof_and_a_reported_outline(tmp_path):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    doc.modelspace().add_lwpolyline([(0, 0), (5000, 0), (5000, 4000), (0, 4000)], close=True,
                                    dxfattribs={"layer": "A-ROOF"})
    doc.saveas(tmp_path / "r.dxf")
    p = read_dxf(tmp_path / "r.dxf", building_type="residential")
    assert not _floor(p).roofs and {"no_walls", "roof_without_walls"} <= set(_codes(p))
    build_scene(p)  # nothing to extrude, and no crash


def test_roof_not_on_the_top_floor_is_reported():
    p = read_dxf(ROOFS, 3000, ceiling_height=3000, building_type="residential", roof=False)
    assert not _floor(p).roofs and "roof_not_top_floor" in _codes(p)


def test_roof_nodes_export_in_the_glb():
    for kw, parts in (({}, {"fascia", "soffit", "ridge", "gable_wall", "gutter"}), ({"params": {"roof_type": "hip"}}, {"fascia", "soffit", "ridge", "gutter"}),
                      ({"params": {"roof_type": "shed"}}, {"fascia", "soffit", "gable_wall", "gutter"}),
                      ({"building_type": "commercial"}, {"parapet", "coping"})):
        p = _read(**kw)
        el = build_meta(p, build_scene(p))["elements"]
        assert el["roof-001"]["type"] == "roof" and (el["roof-001"]["kind"] == "flat") == el["roof-001"]["watertight"]
        found = {v["part"] for k, v in el.items() if v["type"] == "roof_part"}
        assert found == parts and all(el[f"roof-001-{k}"]["roof_id"] == "roof-001" for k in parts)
        assert all(el[f"roof-001-{k}"]["watertight"] for k in parts if k not in ("fascia", "soffit"))


def test_roof_role_in_conventions():
    assert "roof" in ROLES
    assert "OVERHEAD" in resolve("custom", {"OVERHEAD": "roof"}).roof_layers
    assert {r["layer"]: r["role"] for r in layer_roles("aia", None, ["A-ROOF"])} == {"A-ROOF": "roof"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(jobs, "submit", lambda job_id: None)
    return TestClient(app)


def _canon(c, gid):
    return c.get(f"/api/v1/generations/{gid}/artifacts/canonical").json()["buildings"][0]["floors"][0]


def _add(c, pid, name, elevation):
    up = c.post("/api/v1/uploads", content=ROOFS.read_bytes()).json()["upload_id"]
    r = add_floor(c, pid, json={"upload_id": up, "floor_name": name, "elevation": elevation,
                                          "wall_height": 3000, "ceiling_height": 3000})
    assert r.status_code == 201, r.text


def _roofs(c, pid):
    return {f["name"]: len(_canon(c, f["generation_id"])["roofs"]) for f in c.get(f"{P}/{pid}").json()["floors"]}


def test_only_the_top_floor_has_a_roof_through_add_remove_and_regenerate(client):
    c = client
    pid = c.post(P, json={"name": "H"}).json()["project_id"]
    _add(c, pid, "Ground", 0)
    assert _roofs(c, pid) == {"Ground": 1}
    _add(c, pid, "First", 3200)  # the new top floor takes the roof, the old one gives it up
    assert _roofs(c, pid) == {"Ground": 0, "First": 1}
    _add(c, pid, "Cellar", -3200)  # a floor below changes nothing
    assert _roofs(c, pid) == {"Ground": 0, "First": 1, "Cellar": 0}
    # an editor changes the roof type through the job route: only the top floor's roof follows
    editor = TestClient(app)
    email = editor.get("/api/v1/auth/me").json()["email"]
    assert c.put(f"{P}/{pid}/access", json={"email": email, "role": "editor"}).status_code in (200, 201)
    r = editor.post(f"/api/v1/jobs/projects/{pid}/parameters", json={"roof_type": "hip", "roof_pitch": 25})
    jobs.execute(r.json()["job_id"])
    assert editor.get(f"/api/v1/jobs/{r.json()['job_id']}").json()["status"] == "succeeded"
    floors = {f["name"]: _canon(c, f["generation_id"]) for f in c.get(f"{P}/{pid}").json()["floors"]}
    assert {n: len(f["roofs"]) for n, f in floors.items()} == {"Ground": 0, "First": 1, "Cellar": 0}
    roof = floors["First"]["roofs"][0]
    assert roof["kind"] == "hip" and roof["pitch"] == {"value": 25.0, "unit": "deg", "source": "user_provided"}
    # removing the top floor moves the roof down to the new highest floor
    fid = next(f["id"] for f in c.get(f"{P}/{pid}").json()["floors"] if f["name"] == "First")
    assert c.delete(f"{P}/{pid}/floors/{fid}").status_code == 200
    assert _roofs(c, pid) == {"Ground": 1, "Cellar": 0}


@pytest.mark.parametrize("kind", ["gable", "hip"])
def test_ridge_along_y_on_a_tall_building(tmp_path, kind):
    # 4400 x 6400 walls: the long side is y, so the ridge runs along y; roof edge 5000 x 7000 (500 eaves, 300 verges)
    p = _read(_walls_only(tmp_path, outer=(4400, 6400)), params={"roof_type": kind})
    (r,) = _floor(p).roofs
    assert r.kind == kind and r.ridge_axis == ("y" if kind == "gable" else None)
    s = sheet(build_roof_parts(r))
    et = DEFAULTS.roof_edge_mm
    assert s.is_watertight
    top = s.vertices[s.vertices[:, 2] > 3000 + et + H_GABLE - 1e-6]
    assert set(top[:, 0].round(6)) == {2200.0}  # the ridge sits on x = 2200
    if kind == "gable":
        assert sorted(set(top[:, 1].round(6))) == [-300.0, 6700.0]  # to the verges
        assert s.volume == pytest.approx(5400 * 7000 * et)
    else:
        assert sorted(set(top[:, 1].round(6))) == [2200.0, 4200.0]  # hips pull the ends in by the half span
        assert s.volume == pytest.approx(5400 * 7400 * et)


def test_removing_the_top_floor_reports_a_roof_that_cannot_move(client):
    from api.db import ProjectRow, session

    c = client
    pid = c.post(P, json={"name": "H"}).json()["project_id"]
    _add(c, pid, "Ground", 0)
    _add(c, pid, "First", 3200)
    with session() as db, db.begin():  # make the lower floor a legacy one (no stored request)
        row = db.get(ProjectRow, pid)
        row.data = {**row.data, "floors": [
            {k: v for k, v in f.items() if k != "request"} if f["name"] == "Ground" else f
            for f in row.data["floors"]]}
    fid = next(f["id"] for f in c.get(f"{P}/{pid}").json()["floors"] if f["name"] == "First")
    r = c.delete(f"{P}/{pid}/floors/{fid}")
    assert r.status_code == 200 and r.json()["issues"][0]["code"] == "roof_on_lower_floor"
    assert [f["name"] for f in c.get(f"{P}/{pid}").json()["floors"]] == ["Ground"]  # removed regardless
    # a normal removal stays a plain 204
    pid2 = c.post(P, json={"name": "H2"}).json()["project_id"]
    _add(c, pid2, "Ground", 0)
    _add(c, pid2, "First", 3200)
    fid2 = next(f["id"] for f in c.get(f"{P}/{pid2}").json()["floors"] if f["name"] == "First")
    assert c.delete(f"{P}/{pid2}/floors/{fid2}").status_code == 200


@pytest.mark.parametrize("which", ["fixture", "synthetic"])
def test_default_gable_sits_on_the_wall_tops_with_filled_ends(tmp_path, which):
    p = _read() if which == "fixture" else _read(_walls_only(tmp_path))
    f = _floor(p)
    (r,) = f.roofs
    m = build_meshes(f)
    tops = [m[w.id].bounds[1][2] for w in f.walls]
    hi, lo, ceil = max(tops), min(tops), max(c.elevation.value for c in f.ceilings)
    assert r.kind == "gable" and r.type_param.source == "defaulted"
    assert hi - lo == 0 and hi <= ceil + DEFAULTS.tolerance_mm and r.base_elevation.value == hi  # interior walls stop at the ceiling
    parts = build_roof_parts(r)
    (x0, y0), (x1, y1) = min(r.polygon), max(r.polygon)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    soffit = parts["soffit"]
    assert z_at(soffit, cx, y0, up=False) == pytest.approx(hi) and z_at(soffit, cx, y1, up=False) == pytest.approx(hi)  # eaves = wall tops
    assert z_at(soffit, cx, cy, up=False) == pytest.approx(hi + r.ridge_height.value)
    s = sheet(parts)
    assert s.bounds[0][0] <= x0 and s.bounds[1][0] >= x1 and s.bounds[0][1] <= y0 and s.bounds[1][1] >= y1  # covers the walls
    # gable ends: a full triangle from the wall top up to the ridge, one at each end wall
    g = parts["gable_wall"]
    assert g.is_watertight and g.bounds[0][2] == pytest.approx(hi) and g.bounds[1][2] == pytest.approx(hi + r.ridge_height.value)
    k = DEFAULTS.facade_skin_mm  # flush with the finish of the walls below
    assert g.bounds[:, 0].tolist() == [x0 - k, x1 + k]
    assert g.volume == pytest.approx(2 * 0.5 * (y1 - y0) * r.ridge_height.value * (DEFAULTS.roof_gable_wall_mm + k))
