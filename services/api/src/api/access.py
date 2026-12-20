"""One access check for every owned row (project, upload, generation).

Roles: owner > editor > viewer. A share link is a read-only (viewer) principal for one project.
Uploads and generations belong to their creator; a generation used by a project's versions follows
the project's roles instead for anything short of `owner`. Non-accessible, NULL-owner and soft-deleted rows
all give the same 404 so ids cannot be probed. Callers pass `need` (default owner = strictest).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.db import (
    GenerationRow,
    ProjectGenerationRow,
    ProjectGrantRow,
    ProjectInviteRow,
    ProjectRow,
    ProjectVersionRow,
    UserRow,
)
from api.storage import valid_id

INVITE_DAYS = 30  # an invite older than this is never claimed (the sweep deletes it)

RANK = {"viewer": 1, "editor": 2, "owner": 3}
MAX_COLLABORATORS = 8  # grants + pending invites per project


@dataclass(frozen=True)
class Who:
    """The caller: a signed-in user and/or the project a valid share link opens."""

    user_id: str | None = None
    link_project: str | None = None


def _who(who: "str | Who") -> Who:
    return who if isinstance(who, Who) else Who(user_id=who)


def project_role(db: Session, p: ProjectRow, who: "str | Who") -> str | None:
    who = _who(who)
    if p.deleted_at or p.owner_id is None:
        return None
    if who.user_id:
        if p.owner_id == who.user_id:
            return "owner"
        g = db.get(ProjectGrantRow, (p.id, who.user_id))
        if g:
            return g.role
    return "viewer" if who.link_project == p.id else None


def via_link_only(db: Session, p: ProjectRow, who: "str | Who") -> bool:
    """True when the share link is the caller's only way in: such a viewer sees the latest version only."""
    who = _who(who)
    if who.link_project != p.id:
        return False
    return not who.user_id or (p.owner_id != who.user_id and db.get(ProjectGrantRow, (p.id, who.user_id)) is None)


def _latest_generation_ids(db: Session, pid: str) -> list[str]:
    ids = db.scalar(select(ProjectVersionRow.snapshot["generation_ids"]).where(
        ProjectVersionRow.project_id == pid).order_by(ProjectVersionRow.number.desc()).limit(1))
    return ids or []


def can_access(db: Session, row, who: "str | Who", need: str = "owner") -> bool:
    who = _who(who)
    if getattr(row, "deleted_at", None) is not None:  # soft-deleted: the same 404 as unknown
        return False
    if isinstance(row, ProjectRow):
        r = project_role(db, row, who)
        return r is not None and RANK[r] >= RANK[need]
    if isinstance(row, GenerationRow) and need != "owner":
        ps = db.scalars(select(ProjectRow).join(
            ProjectGenerationRow, ProjectGenerationRow.project_id == ProjectRow.id).where(
            ProjectGenerationRow.generation_id == row.id)).all()
        if ps:  # project roles decide, so a removed editor loses the floors they generated
            return any(RANK.get(project_role(db, p, who), 0) >= RANK[need]
                       and (not via_link_only(db, p, who) or row.id in _latest_generation_ids(db, p.id)) for p in ps)
    return row.owner_id is not None and row.owner_id == who.user_id


def owned(db: Session, model, id: str, who: "str | Who", what: str, lock: bool = False,
          need: str = "owner"):
    """The row, or HTTPException 404 `what` when missing, not accessible at `need` or deleted."""
    row = db.get(model, id, with_for_update=lock) if valid_id(id) else None
    if row is None or not can_access(db, row, who, need):
        raise HTTPException(404, what)
    return row


def claim_invites(db: Session, user: UserRow) -> None:
    """Turn pending invites for the user's VERIFIED email (OAuth only) into grants. Caller commits."""
    fresh = ProjectInviteRow.created_at >= datetime.now(UTC) - timedelta(days=INVITE_DAYS)
    for inv in db.scalars(select(ProjectInviteRow).where(ProjectInviteRow.email == user.email, fresh)).all():
        db.add(ProjectGrantRow(project_id=inv.project_id, user_id=user.id, role=inv.role,
                               can_comment=inv.can_comment))
        db.delete(inv)
