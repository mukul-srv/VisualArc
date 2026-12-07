"""Light bake: upload checks, the external command (stubbed: CI has no bpy), access, cleanup."""

import io
import json
import struct
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from api import bakes, jobs
from api.main import app
from api.storage import blob_path

INPUT = Path(__file__).resolve().parents[3] / "fixtures" / "input"
KEY = "a" * 64

# stands in for blender_bake.py: same arguments, same output files
STUB = """
import json, pathlib, sys, time
work = pathlib.Path(sys.argv[sys.argv.index("--") + 1])
mode = (work.parent.parent / "mode").read_text()
assert (work / "input.glb").is_file() and (work / "canonical.json").is_file()
print("STAGE unwrapping", flush=True)
if mode == "hang":
    time.sleep(60)
if mode == "crash":
    sys.exit(3)
for s in ("baking-day", "baking-evening", "exporting"):
    print("STAGE " + s, flush=True)
out = work / "out"
out.mkdir()
for f in ("model.glb", "day.webp", "eve.webp"):
    (out / f).write_bytes(b"x" * 10)
(out / "bake.json").write_text(json.dumps({"day_scale": 2.0, "eve_scale": 1.0}))
"""


@pytest.fixture(autouse=True)
def server(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    (data / "mode").write_text("ok")
    (tmp_path / "stub.py").write_text(STUB)
    monkeypatch.setenv("API_DATA_DIR", str(data))
    monkeypatch.setenv("BAKE_BLENDER", sys.executable)
    monkeypatch.setattr(bakes, "SCRIPT", tmp_path / "stub.py")
    monkeypatch.setattr(jobs, "submit", lambda job_id: None)
    monkeypatch.setattr(jobs, "submit_bake", lambda job_id: None)
    return data


def glb(change=None, image: bytes | None = None) -> bytes:
    binary = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    views = [{"buffer": 0, "byteOffset": 0, "byteLength": 36}]
    doc = {"asset": {"version": "2.0"}, "nodes": [{"mesh": 0}], "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}], "bufferViews": views}
    if image:
        views.append({"buffer": 0, "byteOffset": 36, "byteLength": len(image)})
        doc["images"] = [{"bufferView": 1, "mimeType": "image/png"}]
        binary += image
    binary += b"\0" * (-len(binary) % 4)
    doc["buffers"] = [{"byteLength": len(binary)}]
    if change:
        change(doc)
    js = json.dumps(doc).encode()
    js += b" " * (-len(js) % 4)
    return (b"glTF" + struct.pack("<II", 2, 28 + len(js) + len(binary)) + struct.pack("<II", len(js), 0x4E4F534A) + js
            + struct.pack("<II", len(binary), 0x004E4942) + binary)


def _generation(c) -> str:
    up = c.post("/api/v1/uploads", content=(INPUT / "fixture_a.dxf").read_bytes()).json()["upload_id"]
    return c.post("/api/v1/generations", json={"upload_id": up, "wall_height": 3000, "ceiling_height": 3000}).json()["generation_id"]


def _start(c, gid, body=None, key=KEY):
    return c.post(f"/api/v1/jobs/generations/{gid}/bake", params={"key": key}, content=body or glb())


def test_bake_runs_and_is_served(server):
    c = TestClient(app)
    gid = _generation(c)
    url = f"/api/v1/generations/{gid}/bakes/{KEY}"
    assert c.get(url).json() == {"enabled": True, "bake": None}
    r = _start(c, gid)
    assert r.status_code == 202, r.text
    jid = r.json()["job_id"]
    assert _start(c, gid).json()["job_id"] == jid  # pressed twice: one job
    jobs.execute(jid)
    s = c.get(f"/api/v1/jobs/{jid}").json()
    assert (s["status"], s["stage"], s["progress"]) == ("succeeded", "done", 100), s
    assert c.get(url).json()["bake"] == {"day_scale": 2.0, "eve_scale": 1.0, "bytes": {"glb": 10, "day": 10, "eve": 10}}
    assert c.get(f"{url}/day").content == b"x" * 10
    assert c.get(f"{url}/bake.json").status_code == 404
    assert c.get(f"/api/v1/generations/{gid}/bakes/{'b' * 64}").json()["bake"] is None  # an edited scene
    assert not list((server / "bake-work").iterdir())
    assert c.delete(f"/api/v1/generations/{gid}").status_code == 204
    assert not (server / "bakes" / gid).exists()


@pytest.mark.parametrize(("mode", "word"), [("crash", "failed"), ("hang", "longer than")])
def test_bake_failure_is_reported(server, monkeypatch, mode, word):
    (server / "mode").write_text(mode)
    monkeypatch.setenv("BAKE_TIMEOUT_S", "2")
    c = TestClient(app)
    gid = _generation(c)
    jid = _start(c, gid).json()["job_id"]
    jobs.execute(jid)
    s = c.get(f"/api/v1/jobs/{jid}").json()
    assert s["status"] == "failed" and word in s["error"], s
    assert not (server / "bakes").exists() and not list((server / "bake-work").iterdir())


def test_feature_off(monkeypatch):
    c = TestClient(app)
    gid = _generation(c)
    monkeypatch.delenv("BAKE_BLENDER")
    assert c.get(f"/api/v1/generations/{gid}/bakes/{KEY}").json() == {"enabled": False, "bake": None}
    assert _start(c, gid).status_code == 503


def _png(w, h) -> bytes:
    out = io.BytesIO()
    Image.new("1", (w, h)).save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize("body", [
    b"not a glb",
    glb()[:-4],
    glb(lambda d: d["buffers"][0].update(uri="file:///etc/passwd")),
    glb(lambda d: d["accessors"][0].update(count=10**9)),
    glb(lambda d: d["accessors"][0].pop("bufferView")),
    glb(lambda d: d.update(extensionsRequired=["KHR_draco_mesh_compression"])),
    glb(lambda d: d.update(nodes=[{"mesh": 7}])),
    glb(image=_png(20000, 8000)),
])
def test_untrusted_upload_is_rejected(server, body):
    c = TestClient(app)
    gid = _generation(c)
    assert _start(c, gid, body).status_code == 422
    assert not list((server / "bake-work").iterdir())


def test_textured_upload_and_limits(monkeypatch):
    c = TestClient(app)
    gid = _generation(c)
    assert _start(c, gid, key="../x").status_code == 422
    monkeypatch.setenv("BAKE_MAX_BYTES", "100")
    assert _start(c, gid).status_code == 413
    monkeypatch.delenv("BAKE_MAX_BYTES")
    assert _start(c, gid, glb(image=_png(64, 64))).status_code == 202
    for k in "bcd":
        assert _start(c, gid, key=k * 64).status_code == 202
    assert _start(c, gid, key="e" * 64).status_code == 429
    jobs.recover_jobs()
    assert not blob_path("bake-work").exists()


def test_viewers_and_share_links_load_but_cannot_bake():
    owner, other, link = TestClient(app), TestClient(app), TestClient(app)
    link.cookies.clear()
    gid = _generation(owner)
    pid = owner.post("/api/v1/projects/from-generation", json={"generation_id": gid, "name": "p"}).json()["project_id"]
    jobs.execute(_start(owner, gid).json()["job_id"])
    url = f"/api/v1/generations/{gid}/bakes/{KEY}"
    assert other.get(url).status_code == 404 and _start(other, gid).status_code == 404

    email = other.get("/api/v1/auth/me").json()["email"]
    owner.put(f"/api/v1/projects/{pid}/access", json={"email": email, "role": "viewer"})
    assert other.get(url).json()["bake"] and _start(other, gid).status_code == 404
    token = owner.post(f"/api/v1/projects/{pid}/link").json()["token"]
    assert link.get(url, params={"share": token}).json()["bake"]
    assert link.post(f"/api/v1/jobs/generations/{gid}/bake", params={"key": KEY, "share": token}, content=glb()).status_code == 401

    owner.put(f"/api/v1/projects/{pid}/access", json={"email": email, "role": "editor"})
    assert _start(other, gid, key="f" * 64).status_code == 202
    folder = blob_path(f"bakes/{gid}")
    assert folder.is_dir()
    assert owner.delete(f"/api/v1/projects/{pid}").status_code == 204
    assert not folder.exists()


def test_only_the_newest_bakes_are_kept(server):
    folder = server / "bakes" / "x"
    for i in range(bakes.KEEP_PER_GENERATION + 3):
        (folder / str(i)).mkdir(parents=True)
    bakes._prune(folder)
    assert len(list(folder.iterdir())) == bakes.KEEP_PER_GENERATION


def test_command_forms(tmp_path):
    blender = bakes.command("/usr/bin/blender", tmp_path)
    assert blender[:3] == ["/usr/bin/blender", "-b", "--factory-startup"] and "--disable-autoexec" in blender
    assert blender[blender.index("-P") + 1] == str(bakes.SCRIPT)
    python = bakes.command("/venv/bin/python", tmp_path)
    assert python[:3] == ["/venv/bin/python", str(bakes.SCRIPT), "--"]
