"""Orphan and expired-record sweep (`api sweep`, dry run unless --apply). Run by hand; schedule it at deploy time.

Removes: generation and upload files with no database row older than a day, expired sessions and
email codes, unverified users that never owned anything (7 days), finished job rows (30 days).
A generation any project version used (project_generations) is never touched.
Also: projects and standalone models soft-deleted over 30 days ago are purged with their rows and files, along
with generations no project links any more, bake directories and underlay pictures nothing references, and
invites older than 30 days (AD-06, SA-08). Uploads no model was built from and no job uses, over 30 days old,
are dropped (their files follow as orphans); export cache files go with their model or after 30 days unread-by-rebuild
(an export is rebuilt on demand). Counts are logged.
"""

import logging
import re
import shutil
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select

from api.access import INVITE_DAYS
from api.bakes import delete_bakes
from api.db import (
    CommentRow,
    EmailCodeRow,
    GenerationRow,
    JobRow,
    ProjectConventionsRow,
    ProjectGenerationRow,
    ProjectGrantRow,
    ProjectInviteRow,
    ProjectRow,
    ProjectVersionRow,
    SessionRow,
    ShareLinkRow,
    UploadRow,
    UserRow,
    session,
)
from api.storage import blob_path, data_dir, valid_id

_UPLOAD_FILE = re.compile(r"[0-9a-f]{32}\.dxf.*")
_STALE_TMP = re.compile(r"[0-9a-f]{32}\.dxf\.[0-9a-f]{32}\.tmp")  # PDF conversion temp files


def _old(path, cutoff: datetime) -> bool:
    return datetime.fromtimestamp(path.stat().st_mtime, UTC) < cutoff


class _DryRun(Exception):
    """Raised after a dry run has done its deletes, to roll them back."""


def _purge(db, now: datetime, found: dict[str, list[str]]) -> None:
    """Delete rows past retention. Files are listed in `found` for the caller to remove after the commit."""
    cutoff = now - timedelta(days=30)
    invite_cutoff = now - timedelta(days=INVITE_DAYS)
    busy = select(JobRow.project_id).where(JobRow.status.in_(("queued", "running")) & JobRow.project_id.is_not(None))
    # a project with a queued or running job waits for the next sweep: its rows and files stay under the job
    pids = list(db.scalars(select(ProjectRow.id).where((ProjectRow.deleted_at < cutoff) & ProjectRow.id.not_in(busy))))
    linked = set(db.scalars(select(ProjectGenerationRow.generation_id).where(ProjectGenerationRow.project_id.in_(pids))))
    if pids:
        db.execute(delete(CommentRow).where(CommentRow.project_id.in_(pids)))
        db.execute(delete(JobRow).where(JobRow.project_id.in_(pids)))
        db.execute(delete(ProjectInviteRow).where(ProjectInviteRow.project_id.in_(pids)))
        for model in (ProjectGrantRow, ShareLinkRow, ProjectConventionsRow, ProjectGenerationRow, ProjectVersionRow):
            db.execute(delete(model).where(model.project_id.in_(pids)))
        db.execute(delete(ProjectRow).where(ProjectRow.id.in_(pids)))
    # a generation goes when no project links it any more and it is a purged project's or soft-deleted long ago
    still_linked = select(ProjectGenerationRow.generation_id)
    gids = list(db.scalars(select(GenerationRow.id).where(
        GenerationRow.id.not_in(still_linked) & ((GenerationRow.deleted_at < cutoff) | GenerationRow.id.in_(linked)))))
    if gids:
        db.execute(delete(GenerationRow).where(GenerationRow.id.in_(gids)))
    invites = [f"{p}/{e}" for p, e in db.execute(select(ProjectInviteRow.project_id, ProjectInviteRow.email).where(
        ProjectInviteRow.created_at < invite_cutoff))]
    if invites:
        db.execute(delete(ProjectInviteRow).where(ProjectInviteRow.created_at < invite_cutoff))
    found["projects"], found["generations"], found["invites"] = pids, gids, invites
    # abandoned uploads (G8): no model built from them, no job running on them; the files go as orphans below
    used = select(1).where(GenerationRow.request["upload_id"].astext == UploadRow.id)
    in_job = select(1).where(JobRow.request["upload_id"].astext == UploadRow.id, JobRow.status.in_(("queued", "running")))
    # legacy generations (no stored request) cannot say which upload they came from: their owner's uploads stay
    legacy = select(1).where((GenerationRow.owner_id == UploadRow.owner_id) & (
        GenerationRow.request.is_(None) | (func.jsonb_typeof(GenerationRow.request) == "null")))
    in_floor = _floor_uploads(db)
    stale = ((UploadRow.created_at < cutoff) & ~used.exists() & ~in_job.exists() & ~legacy.exists()
             & UploadRow.id.not_in(in_floor))
    found["uploads"] = list(db.scalars(select(UploadRow.id).where(stale)))
    if found["uploads"]:
        db.execute(delete(UploadRow).where(stale))


def _export_orphans(root, known_gens: set[str], day: datetime, month: datetime) -> list[str]:
    """exports/{generation_id}/{key}.{fmt}: the folder of a gone model, and cache files last written over a month ago
    (age is the file's mtime, the write time; reads do not refresh it).
    Loose files directly in exports/ are the old flat layout; they go after a day."""
    out: list[str] = []
    for e in root.iterdir() if root.is_dir() else []:
        if e.is_file():
            if _old(e, day):
                out.append(e.name)
        elif e.is_dir():
            if e.name not in known_gens and _old(e, day):
                out.append(e.name)
            else:
                out += [f"{e.name}/{f.name}" for f in e.iterdir() if f.is_file() and _old(f, month)]
    return out


def _floor_uploads(db) -> set[str]:
    """Upload ids that a project floor (current or in a saved version) still regenerates from."""
    docs = [*db.scalars(select(ProjectRow.data)), *db.scalars(select(ProjectVersionRow.snapshot))]
    return {u for d in docs for f in d.get("floors", []) if (u := (f.get("request") or {}).get("upload_id"))}


def _used_underlays(db) -> set[str]:
    docs = [*db.scalars(select(ProjectRow.data)), *db.scalars(select(ProjectVersionRow.snapshot))]
    return {f["underlay"]["blob"] for d in docs for f in d.get("floors", []) if f.get("underlay")}


def sweep(apply: bool = False, now: datetime | None = None) -> dict[str, list[str]]:
    """What was (apply) or would be (dry run) removed, by kind. Rows are deleted and committed first;
    files go only after that, so a database failure never leaves rows pointing at deleted files."""
    now = now or datetime.now(UTC)
    day = now - timedelta(days=1)
    found: dict[str, list[str]] = {k: [] for k in
                                   ("generation_dirs", "upload_files", "sessions", "email_codes", "users", "jobs",
                                    "projects", "generations", "invites", "bake_dirs", "underlays", "uploads", "export_files")}
    try:
        with session() as db, db.begin():
            _sweep_db(db, apply, now, day, found)
            if not apply:
                raise _DryRun  # the purge deleted rows to see what that frees; undo it
    except _DryRun:
        pass
    # the transaction committed: now the files
    if apply:
        for name in found["generation_dirs"]:
            shutil.rmtree(blob_path("generations") / name, ignore_errors=True)
        for name in found["upload_files"]:
            (data_dir() / name).unlink(missing_ok=True)
        delete_bakes(found["bake_dirs"])
        for rel in found["export_files"]:
            p = blob_path(f"exports/{rel}")
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
        for name in found["underlays"]:
            blob_path(f"underlays/{name}").unlink(missing_ok=True)
        logging.getLogger("uvicorn.error").info("sweep applied: %s", {k: len(v) for k, v in found.items() if v})
    return found


def _sweep_db(db, apply: bool, now: datetime, day: datetime, found: dict[str, list[str]]) -> None:
    _purge(db, now, found)
    known_gens = set(db.scalars(select(GenerationRow.id))) | set(db.scalars(select(ProjectGenerationRow.generation_id)))
    known_uploads = set(db.scalars(select(UploadRow.id)))
    gen_root = blob_path("generations")
    dirs = [d for d in gen_root.iterdir()] if gen_root.is_dir() else []
    found["generation_dirs"] = [d.name for d in dirs if d.is_dir() and valid_id(d.name)
                                and d.name not in known_gens and (_old(d, day) or d.name in found["generations"])]
    bake_root, under_root = blob_path("bakes"), blob_path("underlays")
    found["bake_dirs"] = [d.name for d in (bake_root.iterdir() if bake_root.is_dir() else []) if d.is_dir()
                          and valid_id(d.name) and d.name not in known_gens and (_old(d, day) or d.name in found["generations"])]
    found["export_files"] = _export_orphans(blob_path("exports"), known_gens, day, now - timedelta(days=30))
    used = _used_underlays(db)
    found["underlays"] = [f.name for f in (under_root.iterdir() if under_root.is_dir() else [])
                          if f.is_file() and f.suffix == ".png" and f.stem not in used and _old(f, day)]
    files = [f for f in data_dir().iterdir() if f.is_file() and _old(f, day) and (
        (_UPLOAD_FILE.fullmatch(f.name) and f.name[:32] not in known_uploads) or _STALE_TMP.fullmatch(f.name))]
    found["upload_files"] = [f.name for f in files]
    # a user is removable only when nothing references it (every non-cascading FK to users)
    in_use = [select(col).where(col.is_not(None)) for col in (
        ProjectRow.owner_id, UploadRow.owner_id, GenerationRow.owner_id, ProjectVersionRow.created_by,
        CommentRow.author_id, JobRow.owner_id)]
    users_where = (UserRow.email_verified_at.is_(None)) & (UserRow.created_at < now - timedelta(days=7))
    for q in in_use:
        users_where &= UserRow.id.not_in(q)
    queries = {
        "sessions": (SessionRow, SessionRow.id, SessionRow.expires_at < now),
        "email_codes": (EmailCodeRow, EmailCodeRow.email, EmailCodeRow.expires_at < now),
        "users": (UserRow, UserRow.id, users_where),
        "jobs": (JobRow, JobRow.id, JobRow.status.in_(("succeeded", "failed")) & (JobRow.updated_at < now - timedelta(days=30))),
    }
    for kind, (model, key, where) in queries.items():
        found[kind] = [str(k) for k in db.scalars(select(key).where(where))]
        if apply and found[kind]:
            db.execute(delete(model).where(where))
