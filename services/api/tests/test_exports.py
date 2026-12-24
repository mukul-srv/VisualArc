"""OBJ and IFC exports (Phase 1/21): engine output re-read, and the download endpoints."""

import csv
import io
from pathlib import Path

import ifcopenshell
import ifcopenshell.geom
import pytest
from fastapi.testclient import TestClient
from jobhelp import generate
from PIL import Image

from api.engine.canonical.model import Project
from api.engine.exporters.glb import build_scene
from api.engine.exporters.ifc import build_ifc
from api.engine.exporters.obj import build_obj
from api.engine.exporters.poster import build_poster
from api.engine.exporters.schedule import build_schedule
from api.main import app

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
NAMES = ["fixture_a", "fixture_openings", "fixture_stairs", "fixture_roofs", "fixture_columns"]


def _project(name: str) -> Project:
    return Project.model_validate_json((FIXTURES / "expected" / f"{name}.canonical.json").read_text("utf-8"))


@pytest.mark.parametrize("name", NAMES)
def test_obj_vertex_count_matches_scene(name):
    p = _project(name)
    text, _ = build_obj([(p, (0, 0))])
    assert text.strip()
    assert sum(len(g.vertices) for g in build_scene(p).geometry.values()) == sum(
        1 for ln in text.splitlines() if ln.startswith("v "))


def test_obj_offsets_shift_floors():
    p = _project("fixture_a")
    _, a = build_obj([(p, (0, 0))])
    _, b = build_obj([(p, (1000, 2000))])
    assert (b.bounds - a.bounds == [[1, 0, -2], [1, 0, -2]]).all()  # plan (x, y) -> glTF (x, -y), metres


@pytest.mark.parametrize("name", NAMES)
def test_ifc_reopens_and_counts_match_model(name):
    p = _project(name)
    data, issues = build_ifc([(p, (0, 0))])
    m = ifcopenshell.file.from_string(data.decode())
    floors = [f for b in p.buildings for f in b.floors]
    n = lambda cls: len(m.by_type(cls))
    assert n("IfcBuildingStorey") == len(floors)
    assert n("IfcWall") == sum(len(f.walls) + len(f.junctions) for f in floors)
    assert n("IfcDoor") == sum(o.kind == "door" for f in floors for o in f.openings)
    assert n("IfcWindow") == sum(o.kind == "window" for f in floors for o in f.openings)
    assert n("IfcOpeningElement") == sum(len(f.openings) for f in floors)
    assert n("IfcSpace") == sum(len(f.rooms) for f in floors)  # fixtures carry ceiling heights
    assert n("IfcColumn") == sum(c.height is not None for f in floors for c in f.columns)
    assert n("IfcStair") == sum(s.riser_count is not None for f in floors for s in f.stairs)
    assert n("IfcRoof") == sum(r.base_elevation is not None for f in floors for r in f.roofs)
    # nothing silently dropped: every unmapped element is a proxy with a recorded issue
    assert n("IfcBuildingElementProxy") == len(issues)
    assert {i["code"] for i in issues} <= {
        "ifc_surface_proxy", "ifc_balcony_flat", "ifc_no_height", "ifc_stair_no_steps", "ifc_ramp_incomplete",
        "ifc_roof_no_base", "ifc_railing_no_size", "ifc_room_no_height",
        "ifc_facade_proxy", "ifc_gutter_proxy"}  # facade parts and gutters have no IFC class: proxies, each with its issue
    w = m.by_type("IfcWall")[0]
    assert w.Name and any(ps.Name == "Edifeye_Provenance" for r in w.IsDefinedBy for ps in [r.RelatingPropertyDefinition])
    # every solid is valid geometry a viewer can triangulate
    settings = ifcopenshell.geom.settings()
    for e in m.by_type("IfcElement"):
        if e.Representation and e.Representation.Representations[0].RepresentationIdentifier == "Body":
            assert ifcopenshell.geom.create_shape(settings, e).geometry.verts, e.Name


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    return TestClient(app)


def test_download_endpoints(client):
    up = client.post("/api/v1/uploads", params={"filename": "a.dxf"},
                     content=(FIXTURES / "input" / "fixture_openings.dxf").read_bytes()).json()["upload_id"]
    gid = generate(client, json={"upload_id": up, "wall_height": 3000, "ceiling_height": 3000}).json()["generation_id"]
    pid = client.post("/api/v1/projects/from-generation", json={"generation_id": gid, "name": "My House"}).json()["project_id"]
    for url in (f"/api/v1/generations/{gid}/export", f"/api/v1/projects/{pid}/export"):
        obj, ifc = client.get(f"{url}/obj"), client.get(f"{url}/ifc")
        assert obj.status_code == ifc.status_code == 200
        assert obj.text.count("\nv ") > 100
        assert ifcopenshell.file.from_string(ifc.text).by_type("IfcBuildingStorey")
    assert 'filename="My_House.ifc"' in client.get(f"/api/v1/projects/{pid}/export/ifc").headers["content-disposition"]
    assert client.get(f"/api/v1/projects/{pid}/export/stl").status_code == 422
    other = TestClient(app)  # another user
    assert other.get(f"/api/v1/projects/{pid}/export/ifc").status_code == 404
    assert other.get(f"/api/v1/generations/{gid}/export/obj").status_code == 404


def test_obj_has_no_dangling_mtllib():
    text, _ = build_obj([(_project(NAMES[0]), (0, 0))])
    assert "mtllib" not in text


def _project_id(client, name="My House"):
    up = client.post("/api/v1/uploads", params={"filename": "a.dxf"},
                     content=(FIXTURES / "input" / "fixture_a.dxf").read_bytes()).json()["upload_id"]
    gid = generate(client, json={"upload_id": up, "wall_height": 3000, "ceiling_height": 3000}).json()["generation_id"]
    return client.post("/api/v1/projects/from-generation", json={"generation_id": gid, "name": name}).json()["project_id"]


def test_export_cached_etag_utf8_name(client, monkeypatch):
    import api.exports as ex
    pid = _project_id(client, "Café Zürich")
    calls = []
    real = ex.build_obj
    monkeypatch.setattr(ex, "build_obj", lambda f: calls.append(1) or real(f))
    a = client.get(f"/api/v1/projects/{pid}/export/obj")
    b = client.get(f"/api/v1/projects/{pid}/export/obj")
    assert a.status_code == b.status_code == 200 and a.content == b.content
    assert len(calls) == 1  # second export served from the cache
    assert "filename*=UTF-8''Caf%C3%A9%20Z%C3%BCrich.obj" in a.headers["content-disposition"]
    c = client.get(f"/api/v1/projects/{pid}/export/obj", headers={"If-None-Match": a.headers["etag"]})
    assert c.status_code == 304 and len(calls) == 1


def test_anonymous_export_rate_limited(client, monkeypatch):
    monkeypatch.setenv("EXPORT_RATE_LIMIT_PER_MIN", "2")
    pid = _project_id(client)
    tok = client.post(f"/api/v1/projects/{pid}/link").json()["token"]
    anon = TestClient(app)
    anon.cookies.clear()
    codes = [anon.get(f"/api/v1/projects/{pid}/export/obj", params={"share": tok}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert client.get(f"/api/v1/projects/{pid}/export/obj").status_code == 200  # signed-in not limited


def test_export_version_is_part_of_the_cache_key(client, monkeypatch):
    import api.exports as ex
    pid = _project_id(client)
    a = client.get(f"/api/v1/projects/{pid}/export/obj")
    monkeypatch.setattr(ex, "EXPORT_VERSION", ex.EXPORT_VERSION + 1)
    b = client.get(f"/api/v1/projects/{pid}/export/obj")
    assert a.headers["etag"] != b.headers["etag"]  # a fixed exporter is never answered from the old cache


def _rows(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text.removeprefix("\ufeff"))))


def test_schedule_lists_every_room_with_its_area():
    p = _project("fixture_openings")
    rooms = [r for b in p.buildings for f in b.floors for r in f.rooms]
    rows = _rows(build_schedule([(p, (0, 0))], ["Ground"]))
    assert rooms and len(rows) == len(rooms) + 1
    assert [(r[0], r[1], float(r[2])) for r in rows[1:]] == [("Ground", r.name, round(r.area.value / 1e6, 2)) for r in rooms]


@pytest.mark.parametrize("bad", ["=1+1", "+cmd", "-2", "@SUM(A1)", " =1", "\t=1"])
def test_schedule_never_starts_a_cell_with_a_formula(bad):
    data = _project("fixture_openings").model_dump()
    data["buildings"][0]["floors"][0]["rooms"][0]["name"] = bad
    p = Project.model_validate(data)
    row = _rows(build_schedule([(p, (0, 0))], [bad]))[1]
    assert row[0] == row[1] == f"'{bad}"


@pytest.mark.parametrize("name", NAMES)
def test_poster_shows_the_model(name):
    im = Image.open(io.BytesIO(build_poster([(_project(name), (0, 0))])))
    assert im.format == "PNG" and im.size == (1200, 630)
    assert im.getpixel((0, 0)) == (0x17, 0x18, 0x1A) and len(im.getcolors(1 << 20)) > 20


def test_schedule_and_poster_downloads(client):
    pid = _project_id(client)
    url = f"/api/v1/projects/{pid}/export"
    a = client.get(f"{url}/csv")
    assert a.status_code == 200 and a.headers["content-type"].startswith("text/csv")
    fid = client.get(f"/api/v1/projects/{pid}").json()["floors"][0]["id"]
    assert client.patch(f"/api/v1/projects/{pid}/floors/{fid}", json={"name": "Garden level"}).status_code == 200
    assert "Garden level" in client.get(f"{url}/csv").text  # a rename is not served from the cache
    token = client.post(f"/api/v1/projects/{pid}/link").json()["token"]
    anon = TestClient(app, headers={})
    anon.cookies.clear()
    png = anon.get(f"{url}/png", params={"share": token})
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"
    assert png.headers["content-disposition"].startswith("inline")
    assert client.delete(f"/api/v1/projects/{pid}/link").status_code == 204
    assert anon.get(f"{url}/png", params={"share": token}).status_code == 404
