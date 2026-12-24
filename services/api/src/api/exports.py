"""OBJ / IFC / room schedule (CSV) downloads and the link-preview picture (PNG), built on demand from the stored canonical models.

A project exports all its floors (stacked by their own elevation, each shifted by its plan offset like
the viewer does); a standalone generation exports its one floor. Same access as the GLB artifact:
viewer role or the share link. Blocked generations have no canonical model stored, so they give 404.
"""

import hashlib
import json
import os
import re
from typing import Literal
from urllib.parse import quote

from fastapi import HTTPException, Request, Response
from sqlalchemy import select

from api.access import owned
from api.auth import _client_ip, _hit
from api.db import GenerationRow, ProjectRow, session
from api.engine.canonical.model import Project, load_project
from api.engine.exporters.ifc import build_ifc
from api.engine.exporters.obj import build_obj
from api.engine.exporters.poster import build_poster
from api.engine.exporters.schedule import build_schedule
from api.engine.limits import parser_slot
from api.generations import public_router as generations_public
from api.projects import _latest
from api.projects import public_router as projects_public
from api.sharing import Principal
from api.storage import blob_path, put_blob

Format = Literal["obj", "ifc", "csv", "png"]
EXPORT_VERSION = 2  # bump when an exporter fix must reach files already cached (part of the cache key)
MEDIA = {"obj": "model/obj", "ifc": "application/x-step", "csv": "text/csv; charset=utf-8", "png": "image/png"}


def _canonical(prefix: str) -> Project:
    try:
        return load_project(blob_path(f"{prefix}/model.canonical.json").read_text("utf-8"))
    except (OSError, ValueError) as e:
        raise HTTPException(404, "not found") from e


def _anon_limit(request: Request, who) -> None:
    """Share-link (anonymous) exports are the expensive public route: cap them per IP."""
    if who.user_id is None:
        _hit(f"export:{_client_ip(request)}", int(os.environ.get("EXPORT_RATE_LIMIT_PER_MIN", "20")),
             "too many exports; try again in a minute")


@parser_slot  # builds are CPU-heavy: share the parser/compute cap; Busy -> 429
def _build(fmt: Format, floors, names: list[str | None]) -> bytes:
    if fmt == "csv":
        return build_schedule(floors, names).encode()
    if fmt == "png":
        return build_poster(floors)
    return build_obj(floors)[0].encode() if fmt == "obj" else build_ifc(floors)[0]


def _export(request: Request, fmt: Format, prefixes: list[str], key_parts: list, load, name: str, gid: str,
            floor_names: list[str | None]) -> Response:
    """Serve from the disk cache (keyed by what the bytes depend on) with an ETag; build once otherwise."""
    if not all(blob_path(f"{p}/model.canonical.json").is_file() for p in prefixes):
        raise HTTPException(404, "not found")  # a cached export never outlives its stored model
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")[:60] or "model"
    if fmt == "csv":  # the only format that prints the floor names
        key_parts = [*key_parts, floor_names]
    key = hashlib.sha256(json.dumps([EXPORT_VERSION, fmt, key_parts], sort_keys=True).encode()).hexdigest()
    etag = f'"{key[:32]}"'
    cache = {"ETag": etag, "Cache-Control": "private, max-age=300"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=cache)
    blob = f"exports/{gid}/{key}.{fmt}"  # under the first model: sweep and account erasure remove it with that model
    try:
        body = blob_path(blob).read_bytes()
    except OSError:
        floors = load()
        if not any(b.floors for p, _ in floors for b in p.buildings):
            raise HTTPException(404, "nothing to export")
        body = _build(fmt, floors, floor_names)
        put_blob(blob, body)
    disp = f'{"inline" if fmt == "png" else "attachment"}; filename="{stem}.{fmt}"; filename*=UTF-8\'\'{quote(name.strip()[:60] or "model")}.{fmt}'
    return Response(body, media_type=MEDIA[fmt], headers={"Content-Disposition": disp, **cache})


@projects_public.get("/projects/{pid}/export/{fmt}")
def export_project(pid: str, fmt: Format, who: Principal, request: Request):
    _anon_limit(request, who)
    with session() as db:
        row = owned(db, ProjectRow, pid, who, "unknown project", need="viewer")
        mfs = sorted(_latest(db, pid).snapshot["floors"], key=lambda f: f["elevation"]["value"])
        gens = {g.id: g for g in db.scalars(select(GenerationRow).where(
            GenerationRow.id.in_({mf["generation_id"] for mf in mfs})))}
        spec = []
        for mf in mfs:
            g = gens.get(mf["generation_id"])
            o = mf.get("offset") or {}
            if g is None:  # never export a partial building without saying so
                raise HTTPException(409, f"floor {mf['id']} has no stored model; export blocked")
            spec.append((g.id, g.blob_prefix, (o.get("x", 0.0), o.get("y", 0.0))))
        name = row.data["name"]
    return _export(request, fmt, [p for _, p, _ in spec], [[i, list(off)] for i, _, off in spec],
                   lambda: [(_canonical(prefix), off) for _, prefix, off in spec], name, spec[0][0] if spec else "none",
                   [mf["name"] for mf in mfs])


@generations_public.get("/generations/{generation_id}/export/{fmt}")
def export_generation(generation_id: str, fmt: Format, who: Principal, request: Request):
    _anon_limit(request, who)
    with session() as db:
        g = owned(db, GenerationRow, generation_id, who, "not found", need="viewer")
        prefix, name, gid = g.blob_prefix, g.name or generation_id, g.id
    return _export(request, fmt, [prefix], [[gid, [0.0, 0.0]]], lambda: [(_canonical(prefix), (0.0, 0.0))], name, gid, [None])
