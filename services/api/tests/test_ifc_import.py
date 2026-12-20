"""IFC import (Phase 1/22): round trip through the IFC exporter, issues for what is not mapped, upload flow."""

import math
from dataclasses import replace
from pathlib import Path

import ifcopenshell
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.unit
import pytest
from fastapi.testclient import TestClient
from jobhelp import generate

from api.engine.adapters.ifc.reader import is_ifc, read_ifc
from api.engine.canonical.model import Measured, Project
from api.engine.exporters.glb import build_scene
from api.engine.exporters.ifc import build_ifc
from api.engine.settings import DEFAULTS
from api.main import app

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
NAMES = ["fixture_a", "fixture_openings", "fixture_stairs", "fixture_roofs", "fixture_columns"]
TOL = 0.01  # mm


def _project(name: str) -> Project:
    return Project.model_validate_json((FIXTURES / "expected" / f"{name}.canonical.json").read_text("utf-8"))


def _roundtrip(p: Project, tmp_path: Path) -> Project:
    path = tmp_path / "rt.ifc"
    path.write_bytes(build_ifc([(p, (0, 0))])[0])
    return read_ifc(path)


def _close(a: list, b: list) -> bool:
    return len(a) == len(b) and all(x == pytest.approx(y, abs=TOL) for x, y in zip(sorted(a), sorted(b), strict=True))


def _wall_dims(f):
    """(length, thickness, height) per wall, junctions as the squares they are (the IFC has IfcWall for both)."""
    out = [(w.centreline.end[0] - w.centreline.start[0] + w.centreline.end[1] - w.centreline.start[1],
            w.thickness.value, w.height.value) for w in f.walls]
    for j in f.junctions:
        xs, ys = [p[0] for p in j.polygon], [p[1] for p in j.polygon]
        h = max(w.height.value for w in f.walls if w.id in j.wall_ids)
        long, short = sorted((max(xs) - min(xs), max(ys) - min(ys)), reverse=True)
        out.append((long, short, h))
    return sorted(out)


@pytest.mark.parametrize("name", NAMES)
def test_round_trip_counts_and_dimensions(name, tmp_path):
    p = _project(name)
    f0 = p.buildings[0].floors[0]
    q = _roundtrip(p, tmp_path)
    f1 = q.buildings[0].floors[0]
    assert not [i for i in q.issues if i.severity == "blocking"]
    assert f1.elevation.value == pytest.approx(f0.elevation.value) and f1.elevation.source == "source_extracted"
    assert f1.finished_level_mm == pytest.approx(f0.finished_level_mm)
    got = sorted((max(abs(w.centreline.end[0] - w.centreline.start[0]), abs(w.centreline.end[1] - w.centreline.start[1])),
                  w.thickness.value, w.height.value) for w in f1.walls)
    want = _wall_dims(f0)
    assert len(got) == len(want)
    for g, w in zip(got, sorted((abs(a), b, c) for a, b, c in want), strict=True):
        assert g == pytest.approx(w, abs=TOL)
    key = lambda o: (o.kind, round(o.width.value), round(o.height.value), round(o.sill_height.value))
    assert sorted(map(key, f1.openings)) == sorted(map(key, f0.openings))
    assert _close([r.area.value for r in f1.rooms], [r.area.value for r in f0.rooms])
    assert sorted(r.name for r in f1.rooms) == sorted(r.name for r in f0.rooms)
    assert _close([s.thickness.value for s in f1.slabs], [s.thickness.value for s in f0.slabs + f0.balconies if s.thickness])
    assert _close([c.height.value for c in f1.columns], [c.height.value for c in f0.columns])
    assert sorted(c.shape for c in f1.columns) == sorted(c.shape for c in f0.columns)
    assert [(s.riser_count, s.direction) for s in f1.stairs] == [(s.riser_count, s.direction) for s in f0.stairs
                                                                  if s.riser_count]
    for a, b in zip(f1.stairs, [s for s in f0.stairs if s.riser_count], strict=False):
        assert a.riser_height.value == pytest.approx(b.riser_height.value, abs=TOL)
        assert a.tread_depth.value == pytest.approx(b.tread_depth.value, abs=TOL)
    assert [r.kind for r in f1.roofs] == [r.kind for r in f0.roofs]
    for a, b in zip(f1.roofs, f0.roofs, strict=True):
        if b.kind == "flat":
            assert a.base_elevation.value == pytest.approx(b.base_elevation.value, abs=TOL)
        else:  # an import has no wall line: its base is the eave edge, which hangs below the wall tops
            tan = math.tan(math.radians(b.pitch.value))
            top = lambda r: r.base_elevation.value + DEFAULTS.roof_edge_mm + DEFAULTS.roof_ridge_cap_h_mm + r.ridge_height.value
            assert a.base_elevation.value == pytest.approx(b.base_elevation.value - b.overhang.value * tan, abs=TOL)
            assert top(a) == pytest.approx(top(b), abs=TOL)
            assert a.pitch.value == pytest.approx(b.pitch.value, abs=0.05)
            assert a.ridge_axis == b.ridge_axis


def test_provenance_and_the_imported_model_builds(tmp_path):
    q = _roundtrip(_project("fixture_openings"), tmp_path)
    f = q.buildings[0].floors[0]
    assert all(s.format == "ifc" and s.layer.startswith("Ifc") and len(s.entity_handle) == 22
               for w in f.walls for s in w.sources)
    assert {w.thickness.source for w in f.walls} == {"source_extracted"}
    assert {o.detail.frame_width.source for o in f.openings if o.detail} == {"defaulted"}  # nominal, never in an IFC
    assert all(r.name_source == "source_extracted" for r in f.rooms)
    assert build_scene(q).geometry  # the GLB pipeline takes it


def test_unmapped_entities_are_issues_not_silence(tmp_path):
    """The exporter's footprint-only proxies (boundary, ceiling) come back as one recorded issue per type."""
    q = _roundtrip(_project("fixture_columns"), tmp_path)
    issues = [i for i in q.issues if i.code == "ifc_unsupported_entity"]
    assert issues and issues[0].sources and all(s.format == "ifc" for s in issues[0].sources)
    assert "IfcBuildingElementProxy" in " ".join(i.message for i in issues)


def _bare(tmp_path, units=True, storey=True, beam=False, elevation=0.0, wall_outside=False, area_unit_only=False) -> Path:
    f = ifcopenshell.file(schema="IFC4")
    ifcopenshell.api.root.create_entity(f, ifc_class="IfcProject", name="p")
    if units:
        ifcopenshell.api.unit.assign_unit(f)
    if area_unit_only:  # a unit assignment without a LENGTHUNIT
        ifcopenshell.api.unit.assign_unit(f, units=[ifcopenshell.api.unit.add_si_unit(f, unit_type="AREAUNIT")])
    if wall_outside:
        ifcopenshell.api.root.create_entity(f, ifc_class="IfcWall", name="loose")
    if storey:
        st = ifcopenshell.api.root.create_entity(f, ifc_class="IfcBuildingStorey", name="G")
        st.Elevation = elevation
        if beam:
            b = ifcopenshell.api.root.create_entity(f, ifc_class="IfcBeam", name="b")
            ifcopenshell.api.spatial.assign_container(f, products=[b], relating_structure=st)
    path = tmp_path / "bare.ifc"
    f.write(str(path))
    return path


def test_blocking_and_unsupported_cases(tmp_path):
    assert [i.code for i in read_ifc(_bare(tmp_path, units=False)).issues] == ["ifc_units_missing"]
    assert [i.code for i in read_ifc(_bare(tmp_path, storey=False)).issues] == ["ifc_no_storeys"]
    q = read_ifc(_bare(tmp_path, beam=True))
    assert {i.code for i in q.issues} >= {"ifc_unsupported_entity"}
    assert not is_ifc(FIXTURES / "input" / "fixture_a.dxf") and is_ifc(_bare(tmp_path))


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    return TestClient(app)


def _two_storeys() -> bytes:
    p = _project("fixture_openings")
    f = p.buildings[0].floors[0]
    up = f.model_copy(update={"id": "floor-1", "name": "Upper", "elevation": Measured(value=3200, source="user_provided")})
    return build_ifc([(p.model_copy(update={"buildings": [p.buildings[0].model_copy(update={"floors": [f, up]})]}), (0, 0))])[0]


def test_upload_and_import_flow(client):
    r = client.post("/api/v1/uploads", params={"filename": "house.ifc"}, content=_two_storeys())
    assert r.status_code == 201
    body = r.json()
    assert body["kind"] == "ifc" and [s["elevation"] for s in body["storeys"]] == [0.0, 3200.0] and body["floor_candidates"] == []
    r = client.post(f"/api/v1/uploads/{body['upload_id']}/ifc", json={"project_name": "From IFC"})
    assert r.status_code == 201, r.text
    pid = r.json()["project_id"]
    m = client.get(f"/api/v1/projects/{pid}").json()
    assert [f["elevation"]["value"] for f in m["floors"]] == [0.0, 3200.0]
    for f in m["floors"]:
        assert client.get(f"/api/v1/generations/{f['generation_id']}/artifacts/glb").status_code == 200
        canon = client.get(f"/api/v1/generations/{f['generation_id']}/artifacts/canonical").json()
        assert canon["buildings"][0]["floors"][0]["walls"][0]["sources"][0]["format"] == "ifc"
    # IFC floors are not DXF floors: no edits, and the export round-trips
    assert client.get(f"/api/v1/projects/{pid}/export/ifc").status_code == 200
    # the whole file as one standalone model also works through the normal generation call
    g = generate(client, json={"upload_id": body["upload_id"]})
    assert g.status_code == 201 and len(client.get(g.json()["artifacts"]["canonical"]).json()["buildings"][0]["floors"]) == 2


def test_ifc_upload_rejects_garbage_and_blocked(client, tmp_path):
    assert client.post("/api/v1/uploads", content=b"ISO-10303-21;\nnot really\n").status_code == 422
    up = client.post("/api/v1/uploads", content=_bare(tmp_path, units=False).read_bytes()).json()
    assert up["storeys"] == [] and up["issues"][0]["code"] == "ifc_units_missing"
    r = client.post(f"/api/v1/uploads/{up['upload_id']}/ifc", json={"project_name": "x"})
    assert r.status_code == 409 and r.json()["issues"][0]["severity"] == "blocking"


def test_no_length_unit_is_blocking_even_with_a_unit_assignment(tmp_path):
    q = read_ifc(_bare(units=False, area_unit_only=True, tmp_path=tmp_path))
    assert [(i.code, i.severity) for i in q.issues] == [("ifc_units_missing", "blocking")]


def test_element_outside_any_storey_is_an_issue(tmp_path):
    q = read_ifc(_bare(tmp_path, wall_outside=True))
    assert [i.code for i in q.issues if i.sources and i.sources[0].layer == "IfcWall"] == ["ifc_not_in_storey"]


def test_too_many_elements_is_an_input_error(tmp_path):
    from api.engine.adapters.dxf.reader import InputError

    with pytest.raises(InputError, match="limit 0"):
        read_ifc(_bare(tmp_path, wall_outside=True), settings=replace(DEFAULTS, max_ifc_elements=0))


def test_storey_without_elevation_is_inferred_and_reported(tmp_path):
    q = read_ifc(_bare(tmp_path, elevation=None))
    f = q.buildings[0].floors[0]
    assert f.elevation.source == "inferred" and f.elevation.value == 0.0
    assert "ifc_elevation_inferred" in {i.code for i in q.issues}


def test_low_walls_in_the_file_are_reported_not_raised(tmp_path):
    p = _project("fixture_a")
    f = p.buildings[0].floors[0]
    low = [w.model_copy(update={"height": Measured(value=2000.0, source="user_provided")}) for w in f.walls]
    p = p.model_copy(update={"buildings": [p.buildings[0].model_copy(update={"floors": [f.model_copy(update={"walls": low})]})]})
    q = _roundtrip(p, tmp_path)
    (i,) = [i for i in q.issues if i.code == "wall_height_below_standard"]
    assert "2000" in i.message and "2400" in i.message
    assert {w.height.value for w in q.buildings[0].floors[0].walls} == {2000.0}
    assert not [i for i in _roundtrip(_project("fixture_a"), tmp_path).issues if i.code == "wall_height_below_standard"]


# --- R6: fidelity and robustness -------------------------------------------------------------------------


def _with_floor(name: str, tmp_path: Path, **update) -> Project:
    p = _project(name)
    b = p.buildings[0]
    f = b.floors[0].model_copy(update=update)
    return _roundtrip(p.model_copy(update={"buildings": [b.model_copy(update={"floors": [f]})]}), tmp_path)


def _codes(q: Project) -> set[str]:
    return {i.code for i in q.issues}


def test_a_slab_opening_is_imported_as_a_hole(tmp_path):
    f = _project("fixture_stairs").buildings[0].floors[0]
    s = f.slabs[0]
    xs, ys = [p[0] for p in s.polygon], [p[1] for p in s.polygon]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    hole = [(cx - 500, cy - 500), (cx + 500, cy - 500), (cx + 500, cy + 500), (cx - 500, cy + 500)]
    q = _with_floor("fixture_stairs", tmp_path, slabs=[s.model_copy(update={"holes": [hole]}), *f.slabs[1:]])
    slab = q.buildings[0].floors[0].slabs[0]
    assert len(slab.holes) == 1
    from shapely.geometry import Polygon

    from api.engine.geometry3d.extrude import build_meshes

    mesh = build_meshes(q.buildings[0].floors[0])[slab.id]  # the 3D slab has the opening cut
    solid = Polygon(slab.polygon).area * slab.thickness.value
    assert mesh.volume == pytest.approx(solid - Polygon(slab.holes[0]).area * slab.thickness.value, rel=1e-3)


def _l_footprints(monkeypatch, classes):
    """Make the plan footprint of these IFC classes an L (a quarter cut off): what a non-rectangular file gives."""
    from shapely.geometry import box

    from api.engine.adapters.ifc import reader

    real = reader._Ctx.footprint

    def l_shaped(self, el):
        fp = real(self, el)
        if fp is None or el.is_a() not in classes:
            return fp
        x0, y0, x1, y1 = fp[0].bounds
        return fp[0].difference(box((x0 + x1) / 2, (y0 + y1) / 2, x1 + 1, y1 + 1)), fp[1], fp[2]

    monkeypatch.setattr(reader._Ctx, "footprint", l_shaped)


@pytest.mark.parametrize("name, cls, code", [("fixture_roofs", "IfcRoof", "ifc_roof_approximated"),
                                             ("fixture_stairs", "IfcStair", "ifc_stair_approximated")])
def test_an_l_shaped_roof_or_stair_is_reported_as_approximated(tmp_path, monkeypatch, name, cls, code):
    assert code not in _codes(_with_floor(name, tmp_path))  # rectangular: no issue
    _l_footprints(monkeypatch, {cls, "IfcSlab"} if cls == "IfcRoof" else {cls})
    assert code in _codes(_with_floor(name, tmp_path))


def test_a_failure_inside_the_reader_is_an_input_error(tmp_path, monkeypatch):
    from api.engine.adapters.dxf.reader import InputError
    from api.engine.adapters.ifc import reader

    monkeypatch.setattr(reader, "_floor", lambda *a, **k: 1 / 0)
    with pytest.raises(InputError, match="could not be read"):
        read_ifc(_bare(tmp_path))
    with pytest.raises(InputError):
        reader.storeys(tmp_path / "missing.ifc")


def test_ifc2x3_roof_with_shape_type_is_read():
    from types import SimpleNamespace

    from api.engine.adapters.ifc.reader import _ptype

    assert _ptype(SimpleNamespace(ShapeType="GABLE_ROOF")) == "GABLE_ROOF"
    assert _ptype(SimpleNamespace(PredefinedType="HIP_ROOF", ShapeType="x")) == "HIP_ROOF"
    assert _ptype(SimpleNamespace()) is None


def test_the_upload_route_gives_422_when_the_reader_fails(client, monkeypatch):
    from api.engine.adapters.ifc import reader

    monkeypatch.setattr(reader, "_floor", lambda *a, **k: 1 / 0)
    monkeypatch.setattr("api.uploads.isolated", lambda fn, *args, **_: fn(*args))  # the patch is in this process
    assert client.post("/api/v1/uploads", content=_two_storeys()).status_code == 422


def test_a_flat_roof_with_an_opening_says_the_opening_is_ignored():
    from types import SimpleNamespace

    from shapely.geometry import Polygon

    from api.engine.adapters.ifc.reader import _roof

    poly = Polygon([(0, 0), (4000, 0), (4000, 4000), (0, 4000)], [[(1000, 1000), (2000, 1000), (2000, 2000), (1000, 2000)]])
    seen = []
    ctx = SimpleNamespace(footprint=lambda e: (poly, 3000.0, 3200.0), s=DEFAULTS,
                          issue=lambda code, *a, **k: seen.append(code))
    e = SimpleNamespace(PredefinedType="FLAT_ROOF", GlobalId="g", is_a=lambda c=None: "IfcRoof" if c is None else c == "IfcRoof")
    assert _roof(ctx, e).kind == "flat" and seen == ["ifc_roof_holes_ignored"]


def test_a_busy_server_gives_429_not_a_bad_file(client, monkeypatch):
    import threading

    from api.engine import limits

    full = threading.BoundedSemaphore(1)
    full.acquire()
    monkeypatch.setattr(limits, "_SLOTS", full)
    monkeypatch.setattr(limits, "DEFAULTS", replace(DEFAULTS, parser_wait_s=0.01))
    r = client.post("/api/v1/uploads", params={"filename": "house.ifc"}, content=_two_storeys())
    assert r.status_code == 429 and "busy" in r.json()["detail"]
    full.release()
    assert client.post("/api/v1/uploads", params={"filename": "house.ifc"}, content=_two_storeys()).status_code == 201


def test_double_read_is_equal_and_own_ifc_has_a_floor_outline(tmp_path):
    p = _project("fixture_a")
    path = tmp_path / "own.ifc"
    path.write_bytes(build_ifc([(p, (0, 0))])[0])
    a, b = read_ifc(path), read_ifc(path)
    assert a.model_dump_json() == b.model_dump_json()
    assert all(f.boundaries for f in a.buildings[0].floors)  # walkable: the plan has an outline
