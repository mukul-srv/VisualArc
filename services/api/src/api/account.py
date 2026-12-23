"""The signed-in user's own data: export (access right) and account deletion (erasure, consent withdrawal).

Deletion is a hard delete of rows and files. The one thing kept: drawings and floors the user added to
SOMEONE ELSE'S project stay with that project (ownership moves to its owner); the privacy notice says so.
"""

import json
import logging
import shutil
import tempfile
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse
from sqlalchemy import delete, or_, select, update
from starlette.background import BackgroundTask

from api.auth import COOKIE, CurrentUser, ReauthRequest, require_reauth, user_rate_limit
from api.bakes import delete_bakes
from api.db import (
    CommentRow,
    EmailCodeRow,
    GenerationRow,
    JobRow,
    OAuthAccountRow,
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
from api.storage import blob_path, data_dir, upload_path

router = APIRouter(prefix="/api/v1/auth")


def _fields(row, *names: str) -> dict:
    return {n: getattr(row, n) for n in names}


def _account_data(db, uid: str) -> dict:
    user = db.get(UserRow, uid)

    def rows(model, *where):
        return db.scalars(select(model).where(*where)).all()

    def email_of(user_id: str) -> str:
        return db.get(UserRow, user_id).email

    projects = []
    for p in rows(ProjectRow, ProjectRow.owner_id == uid):
        conventions = db.get(ProjectConventionsRow, p.id)
        link = db.get(ShareLinkRow, p.id)
        projects.append({
            **_fields(p, "id", "data", "created_at", "deleted_at", "comments_enabled"),
            "versions": [_fields(v, "number", "created_at", "message", "snapshot") for v in db.scalars(
                select(ProjectVersionRow).where(ProjectVersionRow.project_id == p.id)
                .order_by(ProjectVersionRow.number))],
            "shared_with": [{"email": email_of(g.user_id), **_fields(g, "role", "can_comment", "created_at")}
                            for g in rows(ProjectGrantRow, ProjectGrantRow.project_id == p.id)],
            "invites": [_fields(i, "email", "role", "can_comment", "created_at")
                        for i in rows(ProjectInviteRow, ProjectInviteRow.project_id == p.id)],
            "share_link_created_at": link.created_at if link else None,  # the token itself is a secret
            "layer_conventions": _fields(conventions, "preset", "mapping") if conventions else None,
        })
    return {
        "account": _fields(user, "id", "email", "display_name", "created_at", "email_verified_at",
                           "consent_at", "consent_version", "notify_email"),
        "sign_in_providers": [_fields(a, "provider", "provider_user_id")
                              for a in rows(OAuthAccountRow, OAuthAccountRow.user_id == uid)],
        "sessions": [_fields(s, "created_at", "expires_at") for s in rows(SessionRow, SessionRow.user_id == uid)],
        "projects": projects,
        "shared_with_me": [_fields(g, "project_id", "role", "created_at")
                           for g in rows(ProjectGrantRow, ProjectGrantRow.user_id == uid)],
        "comments": [_fields(c, "project_id", "floor_name", "element_id", "body", "created_at")
                     for c in rows(CommentRow, CommentRow.author_id == uid)],
        "uploads": [_fields(u, "id", "filename", "created_at") for u in rows(UploadRow, UploadRow.owner_id == uid)],
        "models": [_fields(g, "id", "name", "request", "created_at", "deleted_at")
                   for g in rows(GenerationRow, GenerationRow.owner_id == uid)],
        "jobs": [_fields(j, "kind", "status", "request", "created_at")
                 for j in rows(JobRow, JobRow.owner_id == uid)],
    }


def _underlay_blobs(floor_lists) -> set[str]:
    return {f["underlay"]["blob"] for floors in floor_lists for f in floors if f.get("underlay")}


def _owned_underlays(db, uid: str) -> set[str]:
    """Pictures traced in any version of the user's projects."""
    current = db.scalars(select(ProjectRow.data).where(ProjectRow.owner_id == uid)).all()
    old = db.scalars(select(ProjectVersionRow.snapshot).join(
        ProjectRow, ProjectRow.id == ProjectVersionRow.project_id).where(ProjectRow.owner_id == uid)).all()
    return _underlay_blobs(d["floors"] for d in [*current, *old])


def _add_upload(z: zipfile.ZipFile, upload_id: str, filename: str | None) -> None:
    path = upload_path(upload_id)
    if not path.is_file():
        return
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]  # a stored name must not leave its zip folder
    if name in ("", ".", ".."):
        name = "drawing"
    original = path.with_name(path.name + ".pdf")  # a converted PDF keeps its original beside the DXF
    if original.is_file():
        z.write(original, f"uploads/{upload_id}/{name}")
        name += ".dxf"
    elif path.with_name(path.name + ".dwg.json").is_file():  # DWG is converted in place
        name += ".dxf"
    z.write(path, f"uploads/{upload_id}/{name}")


@router.get("/export", dependencies=[Depends(user_rate_limit("export", "EXPORT_RATE_LIMIT_PER_MIN", 5))])
def export_data(user: CurrentUser) -> FileResponse:
    """A zip: data.json (everything stored about the account) plus the uploaded drawings and pictures."""
    with session() as db:
        data = _account_data(db, user.id)
        underlays = _owned_underlays(db, user.id)
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
        out = Path(tmp.name)
    try:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("data.json", json.dumps(jsonable_encoder(data), indent=2, ensure_ascii=False))
            for u in data["uploads"]:
                _add_upload(z, u["id"], u["filename"])
            for blob in sorted(underlays):
                path = blob_path(f"underlays/{blob}.png")
                if path.is_file():
                    z.write(path, f"pictures/{blob}.png")
    except BaseException:
        out.unlink(missing_ok=True)
        raise
    return FileResponse(out, media_type="application/zip", filename="edifeye-my-data.zip",
                        headers={"Cache-Control": "no-store"}, background=BackgroundTask(out.unlink, missing_ok=True))


def _delete_rows(db, uid: str) -> tuple[list[str], list[str], set[str], int]:
    """Delete the account's rows. Returns (upload ids, generation ids, underlay blobs, project count),
    whose files the caller removes after the commit."""
    user = db.get(UserRow, uid, with_for_update=True)
    mine = list(db.scalars(select(ProjectRow.id).where(ProjectRow.owner_id == uid).with_for_update()))
    busy = select(JobRow.id).where(or_(JobRow.owner_id == uid, JobRow.project_id.in_(mine)),
                                   JobRow.status.in_(("queued", "running"))).limit(1)
    if db.scalar(busy):  # includes jobs editors started on this user's projects
        raise HTTPException(409, "A job is still running. Delete your account when it has finished.")
    underlays = _owned_underlays(db, uid)

    # what other people's projects use stays, and moves to that project's owner
    keep_gens: dict[str, str] = {}
    keep_uploads: dict[str, str] = {}
    for gid, owner, request in db.execute(
            select(GenerationRow.id, ProjectRow.owner_id, GenerationRow.request)
            .join(ProjectGenerationRow, ProjectGenerationRow.generation_id == GenerationRow.id)
            .join(ProjectRow, ProjectRow.id == ProjectGenerationRow.project_id)
            .where(ProjectRow.owner_id.is_not(None), ProjectRow.owner_id != uid)):
        keep_gens[gid] = owner
        if request and request.get("upload_id"):
            keep_uploads[request["upload_id"]] = owner
    gens = list(db.scalars(select(GenerationRow.id).where(GenerationRow.owner_id == uid)))
    uploads = list(db.scalars(select(UploadRow.id).where(UploadRow.owner_id == uid)))
    for gid in gens:
        if gid in keep_gens:
            db.execute(update(GenerationRow).where(GenerationRow.id == gid).values(owner_id=keep_gens[gid]))
    for upload_id in uploads:
        if upload_id in keep_uploads:
            db.execute(update(UploadRow).where(UploadRow.id == upload_id).values(owner_id=keep_uploads[upload_id]))
    gens = [g for g in gens if g not in keep_gens]
    uploads = [u for u in uploads if u not in keep_uploads]

    db.execute(delete(CommentRow).where(or_(CommentRow.author_id == uid, CommentRow.project_id.in_(mine))))
    db.execute(delete(JobRow).where(or_(JobRow.owner_id == uid, JobRow.project_id.in_(mine))))
    db.execute(delete(ProjectInviteRow).where(
        or_(ProjectInviteRow.email == user.email, ProjectInviteRow.project_id.in_(mine))))
    for model in (ProjectGrantRow, ShareLinkRow, ProjectConventionsRow, ProjectGenerationRow, ProjectVersionRow):
        db.execute(delete(model).where(model.project_id.in_(mine)))
    db.execute(update(ProjectVersionRow).where(ProjectVersionRow.created_by == uid).values(created_by=None))
    db.execute(delete(ProjectRow).where(ProjectRow.id.in_(mine)))
    db.execute(delete(GenerationRow).where(GenerationRow.id.in_(gens)))
    db.execute(delete(UploadRow).where(UploadRow.id.in_(uploads)))
    db.execute(delete(EmailCodeRow).where(EmailCodeRow.email == user.email))
    db.execute(delete(UserRow).where(UserRow.id == uid))  # sessions, sign-in links, grants cascade
    return uploads, gens, underlays, len(mine)


@router.delete("/account", status_code=204,
               dependencies=[Depends(user_rate_limit("account-delete", "PROFILE_RATE_LIMIT_PER_MIN", 5))])
def delete_account(user: CurrentUser, req: ReauthRequest | None = None) -> Response:
    req = req or ReauthRequest()
    require_reauth(user, req.password, req.code)
    with session() as db, db.begin():
        uploads, gens, underlays, projects = _delete_rows(db, user.id)
    for upload_id in uploads:
        for f in data_dir().glob(f"{upload_id}.dxf*"):  # the upload and its sidecars
            f.unlink(missing_ok=True)
    for gid in gens:
        shutil.rmtree(blob_path(f"generations/{gid}"), ignore_errors=True)
    delete_bakes(gens)
    for gid in gens:
        shutil.rmtree(blob_path(f"exports/{gid}"), ignore_errors=True)  # cached OBJ/IFC of the erased models
    for blob in underlays:
        blob_path(f"underlays/{blob}.png").unlink(missing_ok=True)
    # the erasure record carries no id, email or name
    logging.getLogger("uvicorn.error").info(
        "account erased: projects=%d uploads=%d models=%d", projects, len(uploads), len(gens))
    resp = Response(status_code=204)
    resp.delete_cookie(COOKIE, path="/")
    return resp
