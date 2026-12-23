"""`api sweep`: lists and removes only unreferenced files and expired rows; failed floor writes leave no files."""

import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jobhelp import add_floor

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
    assert add_floor(c, pid, json={"upload_id": up, "floor_name": "G", "elevation": 0, **H}).status_code == 201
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


def test_stale_tmp_of_a_known_upload_goes_and_users_with_references_stay(_data):
    from api.db import CommentRow, ProjectRow, UserRow

    uid = new_id()
    tmp = _data / f"{uid}.dxf.{new_id()}.tmp"
    tmp.write_bytes(b"x")
    _age(tmp, 2)
    old = datetime.now(UTC) - timedelta(days=30)
    free, commenter = new_id(), new_id()
    with session() as db, db.begin():
        db.add_all([UserRow(id=free, email=f"{free}@sweep.example", password_hash="x", display_name="a", created_at=old),
                    UserRow(id=commenter, email=f"{commenter}@sweep.example", password_hash="x", display_name="b", created_at=old)])
        owner = new_id()
        db.add(UserRow(id=owner, email=f"{owner}@sweep.example", password_hash=None, display_name="o"))
        db.flush()
        pid = new_id()
        db.add(ProjectRow(id=pid, owner_id=owner, data={"name": "p", "floors": []}))
        db.flush()
        db.add(CommentRow(id=new_id(), project_id=pid, author_id=commenter, body="hi"))
    found = sweep(apply=True)
    assert tmp.name in found["upload_files"] and not tmp.exists()
    assert free in found["users"] and commenter not in found["users"]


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
    r = add_floor(c, pid, json={"upload_id": up, "floor_name": "G", "elevation": 0, **H})
    assert r.job["status"] == "failed"
    assert _files(_data) == before


def _old_project(c, _data):
    """A project with one floor, soft-deleted 31 days ago; returns (project id, generation id)."""
    from api.db import ProjectRow

    up = c.post("/api/v1/uploads", content=(INPUT / "fixture_a.dxf").read_bytes()).json()["upload_id"]
    pid = c.post("/api/v1/projects", json={"name": "P"}).json()["project_id"]
    assert add_floor(c, pid, json={"upload_id": up, "floor_name": "G", "elevation": 0, **H}).status_code == 201
    gid = c.get(f"/api/v1/projects/{pid}").json()["floors"][0]["generation_id"]
    with session() as db, db.begin():
        db.get(ProjectRow, pid).deleted_at = datetime.now(UTC) - timedelta(days=31)
    return pid, gid


def test_soft_deleted_project_is_purged_after_30_days_with_its_files(_data):
    from api.db import GenerationRow, ProjectRow

    c = TestClient(app)
    pid, gid = _old_project(c, _data)
    bake = _data / "bakes" / gid
    bake.mkdir(parents=True)
    (bake / "bake.json").write_bytes(b"{}")
    found = sweep()  # dry run reports and keeps everything
    assert pid in found["projects"] and gid in found["generations"] and gid in found["generation_dirs"]
    assert (_data / "generations" / gid).exists()
    with session() as db:
        assert db.get(ProjectRow, pid) is not None and db.get(GenerationRow, gid) is not None
    sweep(apply=True)
    assert not (_data / "generations" / gid).exists() and not bake.exists()
    with session() as db:
        assert db.get(ProjectRow, pid) is None and db.get(GenerationRow, gid) is None


def test_recently_deleted_project_and_referenced_data_stay(_data):
    from api.db import ProjectRow

    c = TestClient(app)
    pid, gid = _old_project(c, _data)
    with session() as db, db.begin():
        db.get(ProjectRow, pid).deleted_at = datetime.now(UTC) - timedelta(days=29)
    found = sweep(apply=True)
    assert pid not in found["projects"] and gid not in found["generations"]
    assert (_data / "generations" / gid).exists()


def test_orphan_bakes_and_underlays_go_referenced_ones_stay(_data):
    from api.db import ProjectRow

    c = TestClient(app)
    pid = c.post("/api/v1/projects", json={"name": "U"}).json()["project_id"]
    used, orphan, fresh = new_id(), new_id(), new_id()
    with session() as db, db.begin():
        row = db.get(ProjectRow, pid)
        row.data = {**row.data, "floors": [{"id": "f", "underlay": {"blob": used}}]}
    (_data / "underlays").mkdir()
    for n in (used, orphan, fresh):
        (_data / "underlays" / f"{n}.png").write_bytes(b"x")
    for n in (used, orphan):
        _age(_data / "underlays" / f"{n}.png", 2)
    orphan_bake = _data / "bakes" / new_id()
    orphan_bake.mkdir(parents=True)
    _age(orphan_bake, 2)
    found = sweep(apply=True)
    assert found["underlays"] == [f"{orphan}.png"] and found["bake_dirs"] == [orphan_bake.name]
    assert (_data / "underlays" / f"{used}.png").exists() and (_data / "underlays" / f"{fresh}.png").exists()
    assert not orphan_bake.exists()


def test_old_invites_expire_after_30_days(_data):
    from api.db import ProjectInviteRow

    c = TestClient(app)
    pid = c.post("/api/v1/projects", json={"name": "I"}).json()["project_id"]
    with session() as db, db.begin():
        db.add(ProjectInviteRow(project_id=pid, email="old@x.example", role="viewer",
                                created_at=datetime.now(UTC) - timedelta(days=31)))
        db.add(ProjectInviteRow(project_id=pid, email="new@x.example", role="viewer"))
    assert sweep()["invites"] == [f"{pid}/old@x.example"]
    sweep(apply=True)
    with session() as db:
        assert db.get(ProjectInviteRow, (pid, "old@x.example")) is None
        assert db.get(ProjectInviteRow, (pid, "new@x.example")) is not None


def test_project_with_a_running_job_is_not_purged(_data):
    from api.db import JobRow, ProjectRow

    c = TestClient(app)
    pid, _gid = _old_project(c, _data)
    with session() as db, db.begin():
        owner = db.get(ProjectRow, pid).owner_id
        db.add(JobRow(id=new_id(), owner_id=owner, project_id=pid, kind="floor", status="running",
                      stage="read", progress=10, request={}))
    found = sweep(apply=True)
    assert pid not in found["projects"]
    with session() as db:
        assert db.get(ProjectRow, pid) is not None


def test_export_cache_goes_with_its_model_or_after_a_month(_data):
    from api.db import GenerationRow
    gone, kept = new_id(), new_id()
    with session() as db, db.begin():
        db.add(GenerationRow(id=kept, blob_prefix=f"generations/{kept}", request={}))
    ex = _data / "exports"
    for d, name in ((gone, "a.obj"), (kept, "new.obj"), (kept, "old.obj")):
        (ex / d).mkdir(parents=True, exist_ok=True)
        (ex / d / name).write_bytes(b"x")
    (ex / "flat.obj").write_bytes(b"x")  # the old flat layout
    for p in (ex / gone, ex / "flat.obj"):
        _age(p, 3)
    _age(ex / kept / "old.obj", 40)
    got = sweep()["export_files"]
    assert sorted(got) == sorted([gone, "flat.obj", f"{kept}/old.obj"])
    assert (ex / gone / "a.obj").exists()  # dry run
    sweep(apply=True)
    assert {f.replace("\\", "/") for f in _files(ex)} == {f"{kept}/new.obj"}


def test_abandoned_uploads_are_swept_after_30_days_used_ones_stay(_data):
    from api.db import GenerationRow
    old, young, used = new_id(), new_id(), new_id()
    with session() as db, db.begin():
        for u, days in ((old, 31), (young, 5), (used, 31)):
            db.add(UploadRow(id=u, blob_key=f"{u}.dxf", filename="a", created_at=datetime.now(UTC) - timedelta(days=days)))
        db.add(GenerationRow(id=new_id(), blob_prefix="generations/x", request={"upload_id": used}))
    for u in (old, young, used):
        f = _data / f"{u}.dxf"
        f.write_bytes(b"x")
        _age(f, 40)
    assert sweep()["uploads"] == [old]
    sweep(apply=True)
    assert _files(_data) == {f"{young}.dxf", f"{used}.dxf"}


def test_uploads_behind_legacy_generations_or_project_floors_are_not_swept(_data):
    from api.db import GenerationRow, ProjectRow, UserRow
    legacy_owner, floor_owner, other, in_floor, plain = (new_id() for _ in range(5))
    old = datetime.now(UTC) - timedelta(days=40)
    with session() as db, db.begin():
        for uid in (legacy_owner, floor_owner, other):
            db.add(UserRow(id=uid, email=f"{uid}@example.com", display_name="u"))
        db.flush()
        db.add(UploadRow(id=in_floor, blob_key=f"{in_floor}.dxf", owner_id=floor_owner, created_at=old))
        db.add(UploadRow(id=plain, blob_key=f"{plain}.dxf", owner_id=other, created_at=old))
        legacy_up = new_id()
        db.add(UploadRow(id=legacy_up, blob_key=f"{legacy_up}.dxf", owner_id=legacy_owner, created_at=old))
        db.add(GenerationRow(id=new_id(), blob_prefix="generations/x", owner_id=legacy_owner, request=None))
        db.add(ProjectRow(id=new_id(), owner_id=floor_owner,
                          data={"floors": [{"request": {"upload_id": in_floor}}]}))
    assert sweep()["uploads"] == [plain]
