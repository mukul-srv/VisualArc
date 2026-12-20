"""Server-side file storage for uploads and generated artifacts (T15/T16).

Files live under one data directory and are addressed ONLY by server-generated
ids, so no client-supplied string ever becomes a filesystem path.
Blobs are addressed by key (relative, "/"-separated) through put_blob/
blob_path; the only implementation is local disk. shortcut: retention is the by-hand `api sweep` and there is no
object storage yet (Render's disk is ephemeral); add an S3 implementation and a
retention policy before deployment. Metadata lives in Postgres (api.db).
"""

import os
import re
import uuid
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[4]


def default_dir(root: Path = _ROOT) -> Path:
    """<repo>/var/data; in a linked git worktree (`.git` is a file) the MAIN checkout's, so all worktrees share one."""
    git = root / ".git"
    if git.is_file():
        for line in git.read_text(encoding="utf-8").splitlines():
            if line.startswith("gitdir:"):
                gitdir = (root / line.split(":", 1)[1].strip()).resolve()  # <main>/.git/worktrees/<name>
                common = gitdir.parent.parent  # <main>/.git
                if gitdir.parent.name == "worktrees" and common.name == ".git" and common.parent.is_dir():
                    return common.parent / "var" / "data"
    return root / "var" / "data"


_ID = re.compile(r"[0-9a-f]{32}")


def data_dir() -> Path:
    d = Path(os.environ.get("API_DATA_DIR") or default_dir())
    d.mkdir(parents=True, exist_ok=True)
    return d


def new_id() -> str:
    return uuid.uuid4().hex


def valid_id(value: str) -> bool:
    return bool(_ID.fullmatch(value))


def blob_path(key: str) -> Path:
    """Disk location of a blob key; creates nothing (writers make their directories)."""
    if any(p in ("", ".", "..") or "\\" in p or ":" in p for p in key.split("/")):
        raise ValueError("invalid blob key")
    return data_dir() / key


def put_blob(key: str, data: bytes) -> None:
    p = blob_path(key)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{new_id()}.tmp")  # a concurrent reader sees the old file or the whole new one
    tmp.write_bytes(data)
    os.replace(tmp, p)


def upload_key(upload_id: str) -> str:
    if not valid_id(upload_id):
        raise ValueError("invalid id")
    return f"{upload_id}.dxf"


def upload_path(upload_id: str) -> Path:
    return blob_path(upload_key(upload_id))
