"""Server light bake (R2 S4). The browser uploads its furnished scene, Blender (an external command,
never a dependency) bakes day and evening light maps, and anyone who can view the model can load them.

Off unless `BAKE_BLENDER` names Blender or a Python with bpy. Results are files only:
`bakes/<generation id>/<scene key>/`, the key being the browser's hash of the furnished scene, so any
furniture, finish or geometry change asks for a different bake. They are a rebuildable cache: removed
with their project or model, and only the newest `KEEP_PER_GENERATION` per generation are kept.

The upload is untrusted: `check_glb` rejects anything not self-contained or able to blow up in memory,
and no client string reaches a path except a validated hex id or key.
"""

import hashlib
import io
import json
import logging
import os
import re
import shutil
import struct
import subprocess
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from PIL import Image
from sqlalchemy import select

from api.access import can_access, owned
from api.db import GenerationRow, ProjectGenerationRow, ProjectRow, session
from api.sharing import Principal
from api.storage import blob_path, valid_id

log = logging.getLogger(__name__)
public_router = APIRouter(prefix="/api/v1/generations")  # readable via a share link too

SCRIPT = Path(__file__).with_name("blender_bake.py")
KEY = re.compile(r"[0-9a-f]{64}")
FILES = {"glb": ("model.glb", "model/gltf-binary"), "day": ("day.webp", "image/webp"),
         "eve": ("eve.webp", "image/webp")}
KEEP_PER_GENERATION = 6  # three styles, twice over
MAX_PENDING = 4  # queued + running bakes; each holds an upload on disk
MAX_NODES, MAX_TRIANGLES, MAX_TEXTURE_PIXELS = 5000, 1_500_000, 64 * 1024 * 1024
# what Blender gets from the API's environment: enough to start on Windows and Linux and to find a GPU.
# Everything else (database, mail, OAuth, cloud keys) stays here.
_ENV = {"PATH", "PATHEXT", "COMSPEC", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "TMPDIR",
        "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
        "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "LANG", "LC_ALL", "LC_CTYPE", "LD_LIBRARY_PATH"}
_ENV_PREFIXES = ("CUDA_", "NVIDIA_", "BLENDER_", "CYCLES_")
_EXTENSIONS = {"KHR_texture_transform"}  # all that the viewer's GLTFExporter writes for this scene
# integer fields that are sizes or indexes: negative ones would wrap around in Python or in the importer
_UNSIGNED = {"buffer", "bufferView", "byteLength", "byteOffset", "byteStride", "camera", "children", "count",
             "index", "indices", "material", "mesh", "nodes", "sampler", "scene", "skin", "source", "texCoord"}
# bytes per accessor element
_COMPONENT = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
_ARITY = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}


def blender() -> str | None:
    """The Blender to run, or None when unset or not on this machine (the Dock then hides Bake lighting)."""
    path = os.environ.get("BAKE_BLENDER")
    return path if path and shutil.which(path) else None


def setting(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name) or default)
    except ValueError:
        log.warning("%s is not a number; using %s", name, default)
        return default
    return value if value > 0 else default


def max_upload_bytes() -> int:
    return setting("BAKE_MAX_BYTES", 32 * 2**20)


def _reject(why: str):
    raise HTTPException(422, f"the scene upload was rejected: {why}")


def _has_uri(node) -> bool:
    if isinstance(node, dict):
        return "uri" in node or any(_has_uri(v) for k, v in node.items() if k != "extras")
    return isinstance(node, list) and any(_has_uri(v) for v in node)


def _has_bad_index(node, key: str = "") -> bool:
    if isinstance(node, dict):
        return any(_has_bad_index(v, key if key == "attributes" else k) for k, v in node.items() if k != "extras")
    if isinstance(node, list):
        return any(_has_bad_index(v, key) for v in node)
    return (key in _UNSIGNED or key == "attributes") and (type(node) is not int or node < 0)


def check_glb(path: Path) -> None:
    """422 unless the file is a self-contained binary glTF of a bounded size once decoded."""
    data = path.read_bytes()
    if len(data) < 20 or data[:4] != b"glTF":
        _reject("not a binary glTF file")
    version, length, json_len, kind = struct.unpack_from("<IIII", data, 4)
    if version != 2 or length != len(data) or kind != 0x4E4F534A or 20 + json_len > len(data):
        _reject("bad glTF header")
    try:
        doc = json.loads(data[20:20 + json_len])
        # exactly one BIN chunk, filling the rest of the file
        bin_len, bin_kind = struct.unpack_from("<II", data, 20 + json_len) if 28 + json_len <= len(data) else (0, 0)
        if bin_kind != 0x004E4942 or 28 + json_len + bin_len != len(data):
            _reject("bad binary chunk")
        _check_doc(doc, data[28 + json_len:])
    # wrong types, indexes out of range, unreadable or bomb images (HTTPException passes through)
    except (ArithmeticError, AttributeError, LookupError, OSError, RecursionError, TypeError, ValueError,
            struct.error, Image.DecompressionBombError):
        _reject("malformed glTF content")


def _check_doc(doc: dict, binary: bytes) -> None:
    if _has_uri(doc):
        _reject("external or data URIs are not allowed")
    if set(doc.get("extensionsRequired", [])) - _EXTENSIONS or set(doc.get("extensionsUsed", [])) - _EXTENSIONS:
        _reject("unsupported glTF extension")
    if _has_bad_index(doc):
        _reject("negative or non-integer size or index")
    if any(p.get("mode", 4) != 4 for m in doc.get("meshes", []) for p in m["primitives"]):
        _reject("only triangle lists are allowed")
    nodes, accessors, views = doc.get("nodes", []), doc.get("accessors", []), doc.get("bufferViews", [])
    if len(nodes) > MAX_NODES or len(accessors) > 8 * MAX_NODES:
        _reject("too many objects")
    for v in views:
        if v["buffer"] != 0 or v.get("byteOffset", 0) + v["byteLength"] > len(binary):
            _reject("a buffer view is out of range")
    for a in accessors:  # no sparse or zero-filled accessors: their size would not be bounded by the file
        if "sparse" in a or "bufferView" not in a:
            _reject("sparse accessors are not allowed")
        view = views[a["bufferView"]]
        size = _COMPONENT[a["componentType"]] * _ARITY[a["type"]]
        stride = view.get("byteStride") or size
        if a["count"] < 1 or a.get("byteOffset", 0) + stride * (a["count"] - 1) + size > view["byteLength"]:
            _reject("an accessor is out of range")
    triangles = 0
    for n in nodes:  # counted per node: a mesh used by many nodes is copied for each
        if "mesh" in n:
            for p in doc["meshes"][n["mesh"]]["primitives"]:
                triangles += accessors[p.get("indices", p["attributes"]["POSITION"])]["count"] // 3
    if not triangles or triangles > MAX_TRIANGLES:
        _reject("no geometry, or too much of it")
    pixels = 0
    for image in doc.get("images", []):
        view = views[image["bufferView"]]
        start = view.get("byteOffset", 0)
        with Image.open(io.BytesIO(binary[start:start + view["byteLength"]]), formats=("PNG", "JPEG")) as im:
            pixels += im.width * im.height
    if pixels > MAX_TEXTURE_PIXELS:
        _reject("textures are too large")


def command(exe: str, work: Path) -> list[str]:
    """`blender` runs the script with `-P`; anything else is taken as a Python that can import bpy."""
    head = [exe]
    if Path(exe).stem.lower().startswith("blender"):
        head += ["-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1", "-P"]
    device = "cuda" if (os.environ.get("BAKE_DEVICE") or "").lower() == "cuda" else "cpu"
    return [*head, str(SCRIPT), "--", str(work), str(setting("BAKE_RESOLUTION", 1024)),
            str(setting("BAKE_SAMPLES", 128)), device]


def work_dir(job_id: str) -> Path:
    return blob_path(f"bake-work/{job_id}")


def bake_dir(generation_id: str, key: str) -> Path:
    if not valid_id(generation_id) or not KEY.fullmatch(key):
        raise ValueError("invalid bake id")
    return blob_path(f"bakes/{generation_id}/{key}")


def projects_of(db, generation_id: str) -> list:
    """(project id, deleted_at) of every project whose versions use the generation."""
    return db.execute(select(ProjectRow.id, ProjectRow.deleted_at).join(
        ProjectGenerationRow, ProjectGenerationRow.project_id == ProjectRow.id).where(
        ProjectGenerationRow.generation_id == generation_id)).all()


def _still_wanted(generation_id: str) -> bool:
    with session() as db:
        g = db.get(GenerationRow, generation_id)
        used = projects_of(db, generation_id)
    return g is not None and g.deleted_at is None and (not used or any(deleted is None for _, deleted in used))


def run_bake(job_id: str, request: dict, progress) -> dict:
    """The bake job: run Blender with a timeout, then publish its files under the scene key."""
    generation_id, key = request["generation_id"], request["key"]
    work = work_dir(job_id)
    try:
        exe = blender()
        if exe is None:
            raise HTTPException(503, "Lighting bake is not set up on this server.")
        shutil.copyfile(blob_path(f"generations/{generation_id}/model.canonical.json"), work / "canonical.json")
        _run(command(exe, work), setting("BAKE_TIMEOUT_S", 1800), progress, job_id)
        out = work / "out"
        sizes = {name: (out / f).stat().st_size for name, (f, _) in FILES.items()}
        record = {**json.loads((out / "bake.json").read_text()), "bytes": sizes}
        (out / "bake.json").write_text(json.dumps(record))
        target = bake_dir(generation_id, key)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(target, ignore_errors=True)
        out.rename(target)
        # asked after publishing: a delete commits before it removes files, so neither order leaves a bake behind
        if not _still_wanted(generation_id):
            delete_bakes([generation_id])
            raise HTTPException(404, "The model was deleted while baking.")
        _prune(target.parent)
        return {"generation_id": generation_id, "key": key, **record}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _run(cmd: list[str], timeout: int, progress, job_id: str) -> None:
    env = {k: v for k, v in os.environ.items() if k.upper() in _ENV or k.upper().startswith(_ENV_PREFIXES)}
    try:
        # `errors=` needs Python 3.6; this project requires 3.12
        # nosemgrep: python.lang.compatibility.python36.python36-compatibility-Popen1
        proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors="replace")
    except OSError as e:
        log.error("bake %s: cannot start %s: %s", job_id, cmd[0], e)
        raise HTTPException(500, "Baking failed: the server's Blender command could not be started.") from e
    expired = threading.Event()
    timer = threading.Timer(timeout, lambda: (expired.set(), proc.kill()))
    timer.start()
    tail: list[str] = []
    try:
        for line in proc.stdout:
            tail = [*tail[-30:], line]
            if line.startswith("STAGE "):
                parts = line.split(maxsplit=1)
                if len(parts) == 2:
                    progress(parts[1].strip())
        proc.wait()
    finally:
        timer.cancel()
        proc.kill()  # no-op when it already ended; never leave Blender running
        proc.stdout.close()
    if expired.is_set():
        raise HTTPException(500, f"Baking took longer than {timeout} s and was stopped.")
    if proc.returncode != 0:
        log.error("bake %s exited %s:\n%s", job_id, proc.returncode, "".join(tail))
        raise HTTPException(500, "Baking failed. The viewer keeps its live lighting.")


def _prune(folder: Path) -> None:
    for old in sorted(folder.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP_PER_GENERATION:]:
        shutil.rmtree(old, ignore_errors=True)


def delete_bakes(generation_ids) -> None:
    for gid in generation_ids:
        if valid_id(gid):
            shutil.rmtree(blob_path(f"bakes/{gid}"), ignore_errors=True)


def _stored(generation_id: str, key: str, who) -> Path | None:
    with session() as db:
        owned(db, GenerationRow, generation_id, who, "not found", need="viewer")
    if blender() is None or not KEY.fullmatch(key):
        return None
    folder = bake_dir(generation_id, key)
    return folder if (folder / "bake.json").is_file() else None


@public_router.get("/{generation_id}/bakes/{key}")
def get_bake(generation_id: str, key: str, who: Principal) -> dict:
    """Whether baking is on and this caller may start one, and the bake for this exact scene if any."""
    folder = _stored(generation_id, key, who)
    with session() as db:
        may = can_access(db, db.get(GenerationRow, generation_id), who, "editor")
    return {"enabled": blender() is not None, "can_bake": may,
            "bake": json.loads((folder / "bake.json").read_text()) if folder else None}


def revalidated(request: Request, path: Path, media: str) -> Response:
    """Id-keyed files never change, but access can be revoked: no-cache makes the browser ask each time,
    and the ETag makes the answer a 304 while access holds."""
    st = path.stat()
    etag = '"' + hashlib.md5(f"{st.st_mtime}-{st.st_size}".encode(), usedforsecurity=False).hexdigest() + '"'
    headers = {"Cache-Control": "private, no-cache", "ETag": etag}
    if etag in request.headers.get("if-none-match", ""):
        return Response(status_code=304, headers=headers)
    return FileResponse(path, media_type=media, headers=headers)  # NOSONAR: `path` comes from storage.blob_path, which rejects ".." and separators


@public_router.get("/{generation_id}/bakes/{key}/{name}")
def get_bake_file(generation_id: str, key: str, name: str, who: Principal, request: Request):
    folder = _stored(generation_id, key, who)
    if folder is None or name not in FILES:
        raise HTTPException(404, "not found")
    filename, media = FILES[name]
    return revalidated(request, folder / filename, media)
