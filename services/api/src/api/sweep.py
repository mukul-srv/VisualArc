"""Orphan and expired-record sweep (`api sweep`, dry run unless --apply). Run by hand; schedule it at deploy time.

Removes: generation and upload files with no database row older than a day, expired sessions and
email codes, unverified users that never owned anything (7 days), finished job rows (30 days).
A generation any project version used (project_generations) is never touched.
"""

import re
import shutil
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

from api.db import (
    EmailCodeRow,
    GenerationRow,
    JobRow,
    ProjectGenerationRow,
    ProjectRow,
    SessionRow,
    UploadRow,
    UserRow,
    session,
)
from api.storage import blob_path, data_dir

_UPLOAD_FILE = re.compile(r"[0-9a-f]{32}\.dxf.*")
_ID = re.compile(r"[0-9a-f]{32}")


def _old(path, cutoff: datetime) -> bool:
    return datetime.fromtimestamp(path.stat().st_mtime, UTC) < cutoff


def sweep(apply: bool = False, now: datetime | None = None) -> dict[str, list[str]]:
    """What was (apply) or would be (dry run) removed, by kind."""
    now = now or datetime.now(UTC)
    day = now - timedelta(days=1)
    found: dict[str, list[str]] = {k: [] for k in
                                   ("generation_dirs", "upload_files", "sessions", "email_codes", "users", "jobs")}
    with session() as db, db.begin():
        known_gens = set(db.scalars(select(GenerationRow.id))) | set(db.scalars(select(ProjectGenerationRow.generation_id)))
        known_uploads = set(db.scalars(select(UploadRow.id)))
        gen_root = blob_path("generations")
        if gen_root.is_dir():
            for d in gen_root.iterdir():
                if d.is_dir() and _ID.fullmatch(d.name) and d.name not in known_gens and _old(d, day):
                    found["generation_dirs"].append(d.name)
                    if apply:
                        shutil.rmtree(d, ignore_errors=True)
        for f in data_dir().iterdir():
            if f.is_file() and _UPLOAD_FILE.fullmatch(f.name) and f.name[:32] not in known_uploads and _old(f, day):
                found["upload_files"].append(f.name)
                if apply:
                    f.unlink(missing_ok=True)
        queries = {
            "sessions": (SessionRow, SessionRow.id, SessionRow.expires_at < now),
            "email_codes": (EmailCodeRow, EmailCodeRow.email, EmailCodeRow.expires_at < now),
            "users": (UserRow, UserRow.id, (UserRow.email_verified_at.is_(None)) & (UserRow.created_at < now - timedelta(days=7))
                      & UserRow.id.not_in(select(ProjectRow.owner_id).where(ProjectRow.owner_id.is_not(None)))
                      & UserRow.id.not_in(select(UploadRow.owner_id).where(UploadRow.owner_id.is_not(None)))),
            "jobs": (JobRow, JobRow.id, JobRow.status.in_(("succeeded", "failed")) & (JobRow.updated_at < now - timedelta(days=30))),
        }
        for kind, (model, key, where) in queries.items():
            found[kind] = [str(k) for k in db.scalars(select(key).where(where))]
            if apply and found[kind]:
                db.execute(delete(model).where(where))
    return found
