"""`api sweep`: lists and removes only unreferenced files and expired rows; failed floor writes leave no files."""

import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import projects
from api.db import EmailCodeRow, SessionRow, UploadRow, session
from api.main import app
from api.storage import new_id
from api.sweep import sweep

INPUT = Path(__file__).resolve().parents[3] / "fixtures" / "input"
H = {"wall_height": 3000, "ceiling_height": 3000}


@pytest.fixture(autouse=True)
def _data(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    return tmp_path


def _age(p: Path, days: float) -> None:
    t = time.time() - days * 86400
    os.utime(p, (t, t))


def _files(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()}


def test_sweep_dry_run_lists_only_unreferenced_and_apply_removes_them(_data):
    c = TestClient(app)
    up = c.post("/api/v1/uploads", content=(INPUT / "fixture_a.dxf").read_bytes()).json()["upload_id"]
    pid = c.post("/api/v1/projects", json={"name": "P"}).json()["project_id"]
    assert c.post(f"/api/v1/projects/{pid}/floors", json={"upload_id": up, "floor_name": "G", "elevation": 0, **H}).status_code == 201
    kept = _files(_data)
    orphan_gen, orphan_up = _data / "generations" / new_id(), _data / f"{new_id()}.dxf"
    orphan_gen.mkdir(parents=True)
    (orphan_gen / "model.glb").write_bytes(b"x")
    orphan_up.write_bytes(b"x")
    fresh = _data / f"{new_id()}.dxf"  # younger than a day: an upload still being processed
    fresh.write_bytes(b"x")
    for p in (orphan_gen, orphan_up):
        _age(p, 2)
    sid = new_id() + new_id()
    with session() as db, db.begin():
        db.add(SessionRow(id=sid, user_id=c.get("/api/v1/auth/me").json()["id"], expires_at=datetime.now(UTC) - timedelta(days=1)))
        db.add(EmailCodeRow(email="old@sweep.example", code_hash="x", attempts=0, sent_at=datetime.now(UTC) - timedelta(hours=2),
                            expires_at=datetime.now(UTC) - timedelta(hours=1)))

    found = sweep()
    assert found["generation_dirs"] == [orphan_gen.name] and found["upload_files"] == [orphan_up.name]
    assert sid in found["sessions"] and "old@sweep.example" in found["email_codes"]  # the DB is shared with other tests
    assert orphan_gen.exists() and orphan_up.exists()  # dry run deletes nothing

    sweep(apply=True)
    assert not orphan_gen.exists() and not orphan_up.exists() and fresh.exists()
    assert kept <= _files(_data)  # referenced upload and generation untouched
    assert sweep()["email_codes"] == [] and sweep()["sessions"] == []


def test_upload_row_protects_its_file(_data):
    uid = new_id()
    f = _data / f"{uid}.dxf"
    f.write_bytes(b"x")
    _age(f, 3)
    with session() as db, db.begin():
        db.add(UploadRow(id=uid, blob_key=f"{uid}.dxf", filename="a"))
    assert sweep()["upload_files"] == []


def test_failed_floor_write_leaves_the_data_dir_unchanged(_data, monkeypatch):
    c = TestClient(app, raise_server_exceptions=False)
    up = c.post("/api/v1/uploads", content=(INPUT / "fixture_a.dxf").read_bytes()).json()["upload_id"]
    pid = c.post("/api/v1/projects", json={"name": "P"}).json()["project_id"]
    before = _files(_data)

    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(projects, "_version", boom)
    r = c.post(f"/api/v1/projects/{pid}/floors", json={"upload_id": up, "floor_name": "G", "elevation": 0, **H})
    assert r.status_code == 500
    assert _files(_data) == before
