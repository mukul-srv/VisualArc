"""Postgres metadata store (SQLAlchemy). Blobs stay on disk via api.storage."""

import os
from datetime import datetime
from functools import lru_cache

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    create_engine,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

# compose credentials from docker-compose.yml / .env.example (local dev only)
DEFAULT_URL = "postgresql+psycopg://visual_arc:visual_arc@127.0.0.1:5432/visual_arc"  # NOSONAR local dev default from docker-compose; production sets DATABASE_URL


def database_url() -> str:
    return os.environ.get("DATABASE_URL") or DEFAULT_URL


class Base(DeclarativeBase):
    pass


class UserRow(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)  # stored lowercased
    password_hash: Mapped[str | None] = mapped_column(String(255))  # None: OAuth-only account
    display_name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # None: code not yet entered
    # accepted the privacy notice and terms (18+); None: account made before consent was recorded
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consent_version: Mapped[str | None] = mapped_column(String(20))
    notify_email: Mapped[bool] = mapped_column(Boolean, server_default=true())  # optional emails (api.notify)


class EmailCodeRow(Base):
    """One pending sign-up code per email; only a keyed hash is stored."""

    __tablename__ = "email_codes"
    email: Mapped[str] = mapped_column(String(254), primary_key=True)
    purpose: Mapped[str] = mapped_column(String(10), primary_key=True, server_default="verify")  # 'verify' | 'reset'
    code_hash: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(default=0)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # code sends since send_window_start (hourly cap per email)
    send_count: Mapped[int] = mapped_column(default=0, server_default="0")
    send_window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OAuthAccountRow(Base):
    __tablename__ = "oauth_accounts"
    __table_args__ = (UniqueConstraint("provider", "provider_user_id"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32))
    provider_user_id: Mapped[str] = mapped_column(String(255))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))


class SessionRow(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # SHA-256 hex of the cookie token
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProjectRow(Base):
    __tablename__ = "projects"
    __table_args__ = (Index("ix_projects_owner_created", "owner_id", "created_at"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    # the project manifest ({id, name, floors}) as served by GET /projects/{id}
    data: Mapped[dict] = mapped_column(JSONB)
    # nullable: legacy rows have no owner and stay inaccessible
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    comments_enabled: Mapped[bool] = mapped_column(Boolean, server_default=true())


class ProjectVersionRow(Base):
    """Immutable history entry; the project's current state is its highest number."""

    __tablename__ = "project_versions"
    __table_args__ = (UniqueConstraint("project_id", "number"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    number: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    message: Mapped[str] = mapped_column(String(200))
    # {floors, generation_ids, params: {floor_id: {name: {value, source}}}}
    snapshot: Mapped[dict] = mapped_column(JSONB)


class ProjectGenerationRow(Base):
    """Every generation any version of a project used (kept in step with project_versions.snapshot)."""

    __tablename__ = "project_generations"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    generation_id: Mapped[str] = mapped_column(ForeignKey("generations.id"), primary_key=True, index=True)


def link_generations(db: Session, version: ProjectVersionRow) -> None:
    """Record the version's generations; call after the generation rows exist (flushes)."""
    ids = set(version.snapshot.get("generation_ids", []))
    if ids:
        db.flush()
        db.execute(insert(ProjectGenerationRow).values(
            [{"project_id": version.project_id, "generation_id": g} for g in ids]).on_conflict_do_nothing())


class ProjectGrantRow(Base):
    """A collaborator's role on a project ('viewer' | 'editor'); the owner is projects.owner_id."""

    __tablename__ = "project_grants"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(10))
    can_comment: Mapped[bool] = mapped_column(Boolean, server_default=true())  # restricts viewers only
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProjectInviteRow(Base):
    """Role waiting for an unregistered email; becomes a grant when that email registers."""

    __tablename__ = "project_invites"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), primary_key=True, index=True)  # lowercased
    role: Mapped[str] = mapped_column(String(10))
    can_comment: Mapped[bool] = mapped_column(Boolean, server_default=true())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CommentRow(Base):
    """A note on a project, floor or element; floor name and generation are as they were when written."""

    __tablename__ = "comments"
    __table_args__ = (Index("ix_comments_author_id", "author_id"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    floor_id: Mapped[str | None] = mapped_column(String(100))
    floor_name: Mapped[str | None] = mapped_column(String(100))
    generation_id: Mapped[str | None] = mapped_column(String(32))
    element_id: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(String(2000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ShareLinkRow(Base):
    """The project's one read-only link; revoking deletes the row."""

    __tablename__ = "share_links"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    token: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProjectConventionsRow(Base):
    """Per-project layer conventions: a preset name plus the user's layer -> role mapping."""

    __tablename__ = "project_conventions"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    preset: Mapped[str] = mapped_column(String(20))
    mapping: Mapped[dict] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class JobRow(Base):
    """A background generation (kind 'generation' | 'floor'); see api.jobs."""

    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_status", "status"),
        Index("ix_jobs_project_id", "project_id"),
        Index("ix_jobs_owner_active", "owner_id", postgresql_where=text("status IN ('queued','running')")),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(10))  # queued | running | succeeded | failed
    stage: Mapped[str] = mapped_column(String(20))
    progress: Mapped[int] = mapped_column(Integer)  # 0-100
    request: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)  # success body, or {issues} on failure
    error: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UploadRow(Base):
    __tablename__ = "uploads"
    __table_args__ = (Index("ix_uploads_owner_id", "owner_id"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    blob_key: Mapped[str] = mapped_column(String(255))
    filename: Mapped[str | None] = mapped_column(String(255), nullable=True)  # as uploaded, for display
    # nullable: legacy rows and CLI imports have no owner; enforcement is a later subtask
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GenerationRow(Base):
    __tablename__ = "generations"
    __table_args__ = (Index("ix_generations_owner_created", "owner_id", "created_at"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    blob_prefix: Mapped[str] = mapped_column(String(255))  # artifacts live under this key prefix
    # display name of a standalone model: the uploaded file name unless the owner renamed it
    name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # the GenerationRequest it was built from (None: made before requests were stored)
    request: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # nullable: legacy rows and CLI imports have no owner; enforcement is a later subtask
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


@lru_cache
def _engine(url: str):
    return create_engine(url, pool_pre_ping=True)


def session() -> Session:
    return Session(_engine(database_url()), expire_on_commit=False)
