from pathlib import Path

import pytest
import trimesh
from fastapi.testclient import TestClient
from jobhelp import add_floor, generate

from api.engine.adapters.dxf.reader import read_dxf
from api.main import app

INPUT = Path(__file__).resolve().parents[3] / "fixtures" / "input"
P = "/api/v1/projects"
H = {"wall_height": 3000, "ceiling_height": 3000}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    return TestClient(app)


def _upload(client, name):
    return client.post("/api/v1/uploads", content=(INPUT / name).read_bytes()).json()["upload_id"]


def _add(client, pid, name="fixture_a.dxf", floor="Ground", elev=0, **kw):
    body = {"upload_id": _upload(client, name), "floor_name": floor, "elevation": elev, **H, **kw}
    return add_floor(client, pid, json=body)


def _pid(client):
    r = client.post(P, json={"name": "House"})
    assert r.status_code == 201
    return r.json()["project_id"]


def test_two_floors_manifest_and_glb_at_elevation(client):
    pid = _pid(client)
    a = _add(client, pid, "fixture_a.dxf", "Ground", 0)
    b = _add(client, pid, "fixture_openings.dxf", "First", 3200.5)
    assert a.status_code == b.status_code == 201
    assert b.json()["floor"]["id"] == "floor-1"
    m = client.get(f"{P}/{pid}").json()
    assert m["name"] == "House"
    assert [f["id"] for f in m["floors"]] == ["floor-0", "floor-1"]
    assert m["floors"][1]["elevation"] == {"value": 3200.5, "unit": "mm", "source": "user_provided"}
    assert m["floors"][1]["generation_id"] == b.json()["generation_id"]
    # elevation provenance is user_provided: no elevation_defaulted warning
    assert "elevation_defaulted" not in {i["code"] for i in b.json()["issues"]}
    canon = client.get(b.json()["artifacts"]["canonical"]).json()["buildings"][0]["floors"][0]
    assert (canon["id"], canon["name"]) == ("floor-1", "First")
    assert canon["elevation"]["source"] == "user_provided"
    glb = client.get(b.json()["artifacts"]["glb"]).content
    scene = trimesh.load(trimesh.util.wrap_as_stream(glb), file_type="glb")
    assert scene.bounds[0][1] == pytest.approx(3.2005, abs=1e-6)  # the base (slab underside, walls start) is the elevation


def test_duplicate_name_and_elevation_rejected_nothing_appended(client):
    pid = _pid(client)
    assert _add(client, pid).status_code == 201
    dup_name = _add(client, pid, floor=" ground ", elev=3000)
    dup_elev = _add(client, pid, floor="Other", elev=0)
    assert dup_name.status_code == dup_elev.status_code == 422
    assert "name" in dup_name.json()["detail"] and "elevation" in dup_elev.json()["detail"]
    assert len(client.get(f"{P}/{pid}").json()["floors"]) == 1


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_elevation_rejected_nothing_appended(client, token):
    pid = _pid(client)
    uid = _upload(client, "fixture_a.dxf")
    # raw body: the test client's json= cannot encode NaN/inf
    body = f'{{"upload_id": "{uid}", "floor_name": "G", "elevation": {token}, "wall_height": 3000, "ceiling_height": 3000}}'
    r = add_floor(client, pid, content=body, headers={"content-type": "application/json"})
    assert r.status_code == 422
    assert client.get(f"{P}/{pid}").json()["floors"] == []


def test_non_finite_bounded_height_rejected_on_generations(client):
    uid = _upload(client, "fixture_a.dxf")
    body = f'{{"upload_id": "{uid}", "wall_height": Infinity}}'
    r = generate(client, content=body, headers={"content-type": "application/json"})
    assert r.status_code == 422
    assert r.json()["detail"][0]["input"] == "inf"


def test_blocking_issue_is_409_and_nothing_appended(client):
    pid = _pid(client)
    r = add_floor(client, pid, json={"upload_id": _upload(client, "fixture_f.dxf"), "floor_name": "G",
              "elevation": 0},  # two plans on one sheet, not split yet
    )
    assert r.status_code == 409 and r.json()["issues"]
    assert client.get(f"{P}/{pid}").json()["floors"] == []


def test_empty_elevation_is_highest_floor_plus_preset_step_tagged_defaulted(client):
    pid = _pid(client)
    first = add_floor(client, pid, json={"upload_id": _upload(client, "fixture_a.dxf"), "floor_name": "G"})
    assert first.status_code == 201
    assert first.json()["floor"]["elevation"] == {"value": 0.0, "unit": "mm", "source": "defaulted"}
    _add(client, pid, "fixture_openings.dxf", "Top", 7000)  # user floor above
    r = add_floor(client, pid, json={"upload_id": _upload(client, "fixture_a.dxf"), "floor_name": "Next", "building_type": "commercial"},
    )
    assert r.status_code == 201
    assert r.json()["floor"]["elevation"] == {"value": 10600.0, "unit": "mm", "source": "defaulted"}
    warn = [i["message"] for i in r.json()["issues"] if i["code"] == "elevation_defaulted"]
    assert warn and "10600" in warn[0] and "3600" in warn[0]
    canon = client.get(r.json()["artifacts"]["canonical"]).json()["buildings"][0]["floors"][0]
    assert canon["elevation"] == {"value": 10600.0, "unit": "mm", "source": "defaulted"}
    assert client.get(f"{P}/{pid}").json()["floors"][2]["elevation"]["value"] == 10600.0


def test_invalid_and_unknown_ids(client):
    assert client.get(f"{P}/../x").status_code in (404, 422)
    assert client.get(f"{P}/nothex").status_code == 404
    assert client.get(f"{P}/{'0' * 32}").status_code == 404
    r = add_floor(client, '00000000000000000000000000000000', json={"upload_id": "0" * 32, "floor_name": "G", "elevation": 0, **H},
    )
    assert r.status_code == 404
    pid = _pid(client)
    assert _add(client, pid).status_code == 201
    bad = add_floor(client, pid, json={"upload_id": "0" * 32, "floor_name": "X", "elevation": 5, **H})
    assert bad.status_code == 404
    assert client.post(P, json={"name": ""}).status_code == 422


def test_standalone_generation_unchanged(client):
    r = generate(client, json={"upload_id": _upload(client, "fixture_a.dxf"), **H})
    assert r.status_code == 201
    assert "elevation_defaulted" in {i["code"] for i in r.json()["issues"]}
    f = client.get(r.json()["artifacts"]["canonical"]).json()["buildings"][0]["floors"][0]
    assert (f["id"], f["name"], f["elevation"]["source"]) == ("floor-0", "Level 0", "defaulted")


def test_reader_floor_params():
    p = read_dxf(INPUT / "fixture_a.dxf", 3000, ceiling_height=3000, floor_id="floor-2", floor_name="Top", floor_elevation=6400)
    f = p.buildings[0].floors[0]
    assert (f.id, f.name, f.elevation.value, f.elevation.source) == ("floor-2", "Top", 6400, "user_provided")
    assert f.ceilings[0].elevation.value == 9400
    assert "elevation_defaulted" not in {i.code for i in p.issues}


def test_concurrent_floor_adds_keep_both_floors(client, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from api import jobs

    # the helper swaps jobs.submit per call; two threads doing that race, so fix it once (jobs run inline)
    monkeypatch.setattr(jobs, "submit", lambda job_id: None)

    pid = _pid(client)
    ups = [_upload(client, "fixture_a.dxf") for _ in range(2)]

    def add(i):
        body = {"upload_id": ups[i], "floor_name": f"F{i}", "elevation": i * 3000, **H}
        return add_floor(client, pid, json=body).status_code

    with ThreadPoolExecutor(2) as ex:
        assert list(ex.map(add, range(2))) == [201, 201]
    floors = client.get(f"{P}/{pid}").json()["floors"]
    assert sorted(f["id"] for f in floors) == ["floor-0", "floor-1"]
    assert len({f["generation_id"] for f in floors}) == 2


def _spy_generation(monkeypatch, during):
    """Run `during()` once, inside the first generation of a project floor (the pipeline has no row lock then)."""
    from api import projects

    real, calls = projects.run_generation, []

    def wrapped(*a, **kw):
        calls.append(1)
        if len(calls) == 1:
            during()
        return real(*a, **kw)

    monkeypatch.setattr(projects, "run_generation", wrapped)
    return calls


def test_generation_does_not_hold_the_project_row_lock(client, monkeypatch):
    from sqlalchemy import text

    from api.db import session

    pid = _pid(client)
    seen = []

    def probe():
        with session() as s:  # NOWAIT fails at once if the generation still held FOR UPDATE
            s.execute(text("SET LOCAL lock_timeout = '500ms'"))
            s.execute(text("SELECT id FROM projects WHERE id = :p FOR UPDATE NOWAIT"), {"p": pid})
            seen.append(True)

    _spy_generation(monkeypatch, probe)
    assert _add(client, pid).status_code == 201
    assert seen == [True]


def test_edit_during_generation_rebuilds_instead_of_losing_it(client, monkeypatch):
    pid = _pid(client)
    assert _add(client, pid, floor="Ground", elev=0).status_code == 201
    uid = _upload(client, "fixture_a.dxf")
    calls = _spy_generation(
        monkeypatch, lambda: client.patch(f"{P}/{pid}/floors/floor-0", json={"name": "Renamed"}))
    body = {"upload_id": uid, "floor_name": "Upper", "elevation": 3000, **H}
    assert add_floor(client, pid, json=body).status_code == 201
    assert len(calls) > 2  # the first attempt (floor + old roof replay) was stale, so both were built again
    floors = client.get(f"{P}/{pid}").json()["floors"]
    assert sorted(f["name"] for f in floors) == ["Renamed", "Upper"]  # both writes survive


def test_edit_during_generation_every_time_gives_409(client, monkeypatch):
    from api import projects

    pid = _pid(client)
    assert _add(client, pid, floor="Ground", elev=0).status_code == 201
    uid = _upload(client, "fixture_a.dxf")
    real, n = projects.run_generation, []

    def always_edit(*a, **kw):
        n.append(1)
        client.patch(f"{P}/{pid}/floors/floor-0", json={"name": f"R{len(n)}"})
        return real(*a, **kw)

    monkeypatch.setattr(projects, "run_generation", always_edit)
    r = add_floor(client, pid, json={"upload_id": uid, "floor_name": "Upper", "elevation": 3000, **H})
    assert r.job["status"] == "failed" and "changed" in r.job["error"]
    names = [f["name"] for f in client.get(f"{P}/{pid}").json()["floors"]]
    assert len(names) == 1 and names[0].startswith("R")  # the new floor was not half-written


def test_version_bounds_names_elevation_and_remove_floor_shape(client):
    pid = _pid(client)
    up = _upload(client, "fixture_a.dxf")
    assert client.get(f"{P}/{pid}?version=99999999999999999999").status_code == 422
    assert client.get(f"{P}/{pid}?version=0").status_code == 422
    assert client.get(f"{P}/{pid}/versions/99999999999999999999").status_code == 422
    assert client.get(f"{P}/{pid}/versions/1/diff/99999999999999999999").status_code == 422
    assert client.post(f"{P}/{pid}/versions/99999999999999999999/restore").status_code == 422
    assert client.post(P, json={"name": "   "}).status_code == 422
    assert client.post(P, json={"name": "  Padded  "}).status_code == 201
    r = add_floor(client, pid, json={"upload_id": up, "floor_name": "G", "elevation": 1e300, **H})
    assert r.status_code == 422
    ok = add_floor(client, pid, json={"upload_id": up, "floor_name": "  G  ", "elevation": 0, **H})
    assert ok.status_code == 201 and ok.json()["floor"]["name"] == "G"
    r = client.delete(f"{P}/{pid}/floors/{ok.json()['floor']['id']}")
    assert r.status_code == 200 and r.json() == {"issues": []}


def test_project_list_is_paged_in_sql_newest_first(client):
    ids = [client.post(P, json={"name": f"L{i}"}).json()["project_id"] for i in range(3)]
    full = client.get(P).json()
    mine = [p["id"] for p in full if p["id"] in ids]
    assert mine == ids[::-1]  # newest first
    assert all({"id", "role", "name", "floor_count", "version", "updated_at", "thumbnail", "check"} == set(p) for p in full)
    first = client.get(f"{P}?limit=1").json()
    assert [p["id"] for p in first] == [full[0]["id"]]
    assert [p["id"] for p in client.get(f"{P}?limit=1&offset=1").json()] == [full[1]["id"]]
    assert client.get(f"{P}?limit=0").status_code == 422 and client.get(f"{P}?limit=501").status_code == 422


def test_pinned_versions_have_a_hard_cap(client, monkeypatch):
    monkeypatch.setenv("MAX_PINNED_VERSIONS", "2")
    pid = _pid(client)
    assert _add(client, pid, floor="G").status_code == 201
    r = _add(client, pid, floor="First", elev=3000)
    assert r.status_code == 422 and "floor-set versions" in r.text
