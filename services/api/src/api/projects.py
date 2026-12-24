"""Projects: an ordered set of floors, each one a generation (B7), with immutable versions.

`projects.data` holds the current manifest ({id, name, floors, params}); every mutation (create,
add floor, restore) also appends a `project_versions` row, so the latest version always equals the
current state. Versions that change the floor set are pinned (`snapshot.pinned`): never edited or pruned.
Cosmetic saves by the same user and kind within COALESCE_MINUTES update the newest version in place, and
only cosmetic versions are pruned past MAX_PROJECT_VERSIONS. Restoring copies an old snapshot into a new
version (none when it equals the current state). Plain Python helpers (`create_project`, `add_floor`) let the floor-split flow build
projects without HTTP.
"""

import json
import math
import os
import re
import shutil
from contextlib import contextmanager
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import cast, delete, func, or_, select
from sqlalchemy.dialects.postgresql import JSONPATH, distinct_on
from sqlalchemy.orm import Session

from api import notify
from api.access import owned, project_role, via_link_only
from api.auth import CurrentUser, current_user, mutation_rate_limit
from api.bakes import delete_bakes
from api.check_status import findings, floor_check, project_check
from api.db import (
    CommentRow,
    GenerationRow,
    ProjectConventionsRow,
    ProjectGenerationRow,
    ProjectGrantRow,
    ProjectRow,
    ProjectVersionRow,
    UserRow,
    link_generations,
    session,
)
from api.engine.adapters.dxf.reader import InputError, load_doc, read_scale
from api.engine.adapters.dxf.split import FloorScope
from api.engine.adapters.ifc.reader import is_ifc
from api.engine.canonical.model import Issue, Measured, load_canonical_dict
from api.engine.edits import EditsRequest, rescale, unbuilt_walls
from api.engine.parameters import PARAMS
from api.engine.settings import DEFAULTS
from api.generations import (
    ConventionsSpec,
    GenerationRequest,
    ParamFields,
    blocked_response,
    pdf_scale_note,
    request_settings,
    result,
    run_generation,
)
from api.layer_conventions import scale_of
from api.sharing import Principal
from api.storage import blob_path, new_id, upload_path

router = APIRouter(prefix="/api/v1", dependencies=[Depends(current_user), Depends(mutation_rate_limit)])
# read-only endpoints a share link may open (no session required)
public_router = APIRouter(prefix="/api/v1")

# request fields recorded per floor with provenance (None = the preset fills it, `defaulted`)
_PARAMS = ("building_type", "door_height", "window_height", "units", *PARAMS)


_Version = Annotated[int, Query(ge=1, le=2**31 - 1)]  # int4: a larger number would reach Postgres and give 500
_VersionPath = Annotated[int, Path(ge=1, le=2**31 - 1)]


class ProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)


class FloorRequest(GenerationRequest):
    model_config = ConfigDict(str_strip_whitespace=True)
    floor_name: str = Field(min_length=1, max_length=100)
    # None: next elevation = highest existing floor + the preset floor-to-floor, tagged `defaulted`
    elevation: float | None = Field(None, allow_inf_nan=False, ge=-1e7, le=1e7, description="mm")


def _params(req: GenerationRequest) -> dict:
    return {
        k: {"value": getattr(req, k), "source": "user_provided" if k in req.model_fields_set
            and getattr(req, k) is not None else "defaulted"}
        for k in _PARAMS
    }


NO_LIGHTING = {"location": None, "north_deg": 0.0, "lights": []}  # lighting setting when none was saved


# the project state besides floors; absent in old snapshots, which read as these (so they are not differences)
_SNAPSHOT_DEFAULTS = {"params": {}, "parameters": {}, "pairings": [], "materials": {}, "lighting": NO_LIGHTING,
                      "furnish_as": {}, "furniture": {}, "viewpoints": []}


def _state(data: dict) -> dict:
    """`_SNAPSHOT_DEFAULTS` keys from a project row's data or a snapshot (fresh defaults when absent)."""
    return {k: data[k] if k in data else deepcopy(d) for k, d in _SNAPSHOT_DEFAULTS.items()}


COALESCE_MINUTES = 10


def _floor_sig(floors: list[dict]) -> list:
    return [[f["id"], f["generation_id"], f.get("name"), (f.get("elevation") or {}).get("value")] for f in floors]


def _kind(message: str) -> str:
    # shortcut: the first two words of the message ("Materials set", "Saved view"); give versions a real kind field if messages change
    return " ".join(message.split()[:2])


def _version(db: Session, row: ProjectRow, user_id: str | None, message: str) -> ProjectVersionRow:
    """Append a version holding the row's current manifest. Coalescing (owner decision): a cosmetic save of the
    same kind by the same user within COALESCE_MINUTES overwrites the newest version in place (same number, new
    message, snapshot and time), so that number's content can change; floor changes always append.
    Caller holds the project row lock."""
    floors = row.data["floors"]
    snap = {"floors": floors, "generation_ids": [f["generation_id"] for f in floors], **_state(row.data)}
    last = _latest(db, row.id)
    pinned = last is None or _floor_sig(floors) != _floor_sig(last.snapshot["floors"])
    if (not pinned and not last.snapshot.get("pinned") and last.number != 1 and last.created_by == user_id
            and _kind(last.message) == _kind(message)
            and datetime.now(UTC) - last.created_at < timedelta(minutes=COALESCE_MINUTES)):
        last.message, last.snapshot, last.created_at = message, snap, func.now()
        db.flush()
        db.refresh(last)
        return last
    if pinned:
        cap_pinned = int(os.environ.get("MAX_PINNED_VERSIONS", "100"))  # pinned versions are never pruned
        if last is not None and db.scalar(select(func.count()).where(
                ProjectVersionRow.project_id == row.id,
                ProjectVersionRow.snapshot["pinned"].astext.is_not(None))) >= cap_pinned:
            raise HTTPException(422, f"a project can have at most {cap_pinned} floor-set versions")
        snap["pinned"] = True
    count = db.scalar(select(func.count()).where(ProjectVersionRow.project_id == row.id))
    cap = max(int(os.environ.get("MAX_PROJECT_VERSIONS", "200")), 2)
    if count >= cap:  # prune the oldest cosmetic versions; pinned ones, version 1 and the newest stay
        old = db.scalars(select(ProjectVersionRow.number).where(
            ProjectVersionRow.project_id == row.id, ProjectVersionRow.number != 1,
            ProjectVersionRow.number != last.number,
            ProjectVersionRow.snapshot["pinned"].astext.is_(None)).order_by(ProjectVersionRow.number)
            .limit(count - cap + 1)).all()
        db.execute(delete(ProjectVersionRow).where(
            ProjectVersionRow.project_id == row.id, ProjectVersionRow.number.in_(old)))
    v = ProjectVersionRow(id=new_id(), project_id=row.id, number=(last.number if last else 0) + 1,
                          created_by=user_id, message=message, snapshot=snap)
    db.add(v)
    db.flush()
    link_generations(db, v)
    db.refresh(v)  # loads the server-side created_at
    return v


def _latest(db: Session, pid: str) -> ProjectVersionRow | None:
    return db.scalars(select(ProjectVersionRow).where(ProjectVersionRow.project_id == pid)
                      .order_by(ProjectVersionRow.number.desc()).limit(1)).first()


@contextmanager
def _tx(db: Session | None):
    """The caller's session as is, or a fresh one in a committed transaction."""
    if db is not None:
        yield db
    else:
        with session() as own:
            yield own
            own.commit()


def create_project(name: str, owner_id: str | None = None, version: bool = True,
                   db: Session | None = None) -> str:
    """`version=False`: the caller (floor split) writes the first version after adding floors.
    `db`: the caller's transaction (it commits)."""
    pid = new_id()
    with _tx(db) as db:  # noqa: PLR1704
        row = ProjectRow(id=pid, data={"id": pid, "name": name.strip(), "floors": [], "params": {}},
                         owner_id=owner_id)
        db.add(row)
        db.flush()
        if version:
            _version(db, row, owner_id, "Project created")
    return pid


def record_version(db: Session, pid: str, user_id: str, message: str) -> None:
    """In the caller's transaction, which it commits."""
    _version(db, owned(db, ProjectRow, pid, user_id, "unknown project", lock=True, need="editor"),
             user_id, message)


class _Conflict(HTTPException):
    """The project changed while a generation ran outside its row lock."""

    def __init__(self):
        super().__init__(409, "This project changed while the model was being built. Try again.")


def _unchanged(row: ProjectRow, seen: dict) -> None:
    """Optimistic check under the row lock: floors and parameters (all a generation reads) are as it saw them."""
    if row.data["floors"] != seen["floors"] or row.data.get("parameters") != seen.get("parameters"):
        raise _Conflict


def _stored_model(gid: str) -> dict:
    return load_canonical_dict(blob_path(f"generations/{gid}/model.canonical.json").read_text("utf-8"))


def _model_entries(gid: str, edits: list[dict] = ()) -> dict:
    """What the floor manifest keeps from its model: `check` {status, open, confirmed} with the user's answers in
    `edits`, `scale` {ratio, source, units} (absent when the file's units stand) and `style`, the house style its own
    room labels tell (absent when they tell none)."""
    canon = _stored_model(gid)
    scale = scale_of(canon.get("parameters", {}))
    style = canon.get("parameters", {}).get("house_style", {})
    return {"check": floor_check(canon, edits), **({"scale": scale} if scale else {}),
            **({"style": style["value"]} if style.get("source") == "inferred" else {})}


def _hint(floors, fid: str | None = None) -> str | None:
    """The house style that the labels of a building's other floors tell: the lowest floor that tells one."""
    return next((f["style"] for f in sorted(floors, key=lambda g: g["elevation"]["value"])
                 if f["id"] != fid and f.get("style")), None)


def add_floor(*args, **kw):
    """`_add_floor`; when it generated outside the lock and the project changed meanwhile, build again
    (a few times) before giving up with 409."""
    last = None
    for _ in range(3):
        try:
            return _add_floor(*args, **kw)
        except _Conflict as e:
            last = e
    raise last


def _add_floor(
    pid: str,
    req: FloorRequest,
    scope: FloorScope | None = None,
    owner_id: str | None = None,
    assumed: str | None = None,  # set by the split flow when it filled the elevation
    version: bool = True,  # False: the split flow records one version for all its floors
    db: Session | None = None,  # the caller's transaction (it commits); default: our own
    progress=None,  # job stage callback, see api.jobs
    roof: bool | None = None,  # None: this floor gets the roof if it is the highest (the old top
    # floor then gives its roof up); the split flow knows every elevation and passes it
    style_hint: str | None = None,  # the house style of a floor the split flow has read but not added yet
):
    """Generate and append a floor (a new version). HTTPException 404 (unknown or foreign ids)
    / 422 (duplicate name or elevation); returns the 409 response when blocking issues stop it."""
    # Own transaction (`db` None): generation runs outside the row lock; the write re-locks and checks that
    # floors and parameters are unchanged (else _Conflict). With the caller's `db` (floor split) the lock is
    # held throughout, as that flow builds several floors in one transaction.
    detached = db is None
    gid = None  # set once run_generation wrote its directory; removed again if this call then fails
    made: list[str] = []  # the old top floor's regenerated generation, likewise
    try:
        with _tx(db) as db:  # noqa: PLR1704
            row = owned(db, ProjectRow, pid, owner_id or "", "unknown project", lock=not detached, need="editor")
            manifest = row.data
            # project parameters the user set apply to every floor unless this request gives its own
            req = req.model_copy(update={k: v for k, v in manifest.get("parameters", {}).items()
                                         if k not in req.model_fields_set})
            stored = req.model_dump(mode="json")  # what regeneration replays (project conventions apply then)
            saved = db.get(ProjectConventionsRow, pid)
            if req.conventions is None and saved is not None:  # the project's conventions apply
                req = req.model_copy(update={
                    "conventions": ConventionsSpec(preset=saved.preset, mapping=saved.mapping)})
            name = req.floor_name.strip()
            if any(f["name"].casefold() == name.casefold() for f in manifest["floors"]):
                raise HTTPException(422, f"floor name {name!r} already exists in this project")
            elevation = req.elevation
            if elevation is None:
                step = DEFAULTS.preset(req.building_type).floor_to_floor
                top = max((f["elevation"]["value"] for f in manifest["floors"]), default=None)
                elevation = 0.0 if top is None else top + step
                assumed = f"Floor elevation assumed {elevation:g} mm " + (
                    "(first floor of the project)"
                    if top is None
                    else f"(highest floor {top:g} mm + {step:g} mm {req.building_type} floor-to-floor)"
                )
            if any(f["elevation"]["value"] == elevation for f in manifest["floors"]):
                raise HTTPException(
                    422, f"a floor at elevation {elevation:g} mm already exists in this project"
                )
            # id = creation index: deterministic, stable when the viewer sorts by elevation,
            # unique within a version (a restore may reuse an id for a different generation)
            # (next after the highest existing index, so ids stay unique after a floor was removed)
            fid = f"floor-{1 + max((_floor_index(f['id']) for f in manifest['floors']), default=-1)}"
            # a roof belongs to the highest floor only (an equal elevation is rejected above)
            auto = roof is None
            if auto:
                roof = all(elevation > f["elevation"]["value"] for f in manifest["floors"])
            stairs = _stairs_below(db, manifest["floors"], {"elevation": {"value": elevation}})
            if detached:
                db.rollback()  # release the connection while generating
            gid, issues = run_generation(
                req, owner_id, db=None if detached else db, floor_id=fid, floor_name=name,
                floor_elevation=elevation, elevation_assumed=assumed, scope=scope, progress=progress,
                roof=roof, stairs_below=stairs, style_hint=_hint(manifest["floors"]) or style_hint,
            )
            if gid is None:
                return blocked_response(issues)
            floors = list(manifest["floors"])
            if auto and roof and floors:
                prev = max(floors, key=lambda f: f["elevation"]["value"])
                if prev.get("roof"):  # the old top floor gives its roof up
                    new = {"id": fid, "elevation": {"value": elevation}, "request": stored,
                           "scope": scope and {"handles": scope.handles}}
                    moved = _replay(db, pid, prev, {}, False, owner_id, floors=[*manifest["floors"], new], detached=detached)[0]
                    if moved is None:
                        issues = [*issues, {
                            "code": "roof_on_lower_floor", "severity": "warning", "sources": [],
                            "message": f"floor {prev['name']!r} still has a roof; it could not be regenerated"}]
                    else:
                        made.append(moved["generation_id"])
                        floors = [moved if f["id"] == prev["id"] else f for f in floors]
            floor = {
                "id": fid,
                "name": name,
                "elevation": Measured(
                    value=elevation, source="defaulted" if assumed else "user_provided"
                ).model_dump(mode="json"),
                "generation_id": gid,
                "roof": roof,
                "request": stored,
                "elevation_assumed": assumed,
                **_model_entries(gid),
                "scope": None if scope is None else {
                    "handles": sorted(scope.handles), "offset": list(scope.offset),
                    "notes": [i.model_dump(mode="json") for i in scope.notes]},
            }
            if detached:  # the floor above it, if any, opens over its stairs
                floors, found = _settle(db, pid, manifest["floors"], [*floors, floor], owner_id, made, detached=True)
                floors, issues = [f for f in floors if f["id"] != fid], [*issues, *found]
                row = owned(db, ProjectRow, pid, owner_id or "", "unknown project", lock=True, need="editor")
                _unchanged(row, manifest)
            row.data = {
                **row.data,
                "floors": [*floors, floor],
                "params": {**row.data.get("params", {}), fid: _params(req)},
            }
            if version:
                _version(db, row, owner_id, f"Added floor {name}")
    except BaseException:
        _discard(([gid] if gid is not None else []) + made, rows=detached)
        raise
    return {"floor": floor, **result(gid, issues)}


def _floor_index(floor_id: str) -> int:
    """N of `floor-N`; -1 for any other id (legacy or imported), so it never breaks the next id."""
    m = re.fullmatch(r"floor-(\d+)", floor_id)
    return int(m[1]) if m else -1


def _manifest(row: ProjectRow, v: ProjectVersionRow, role: str) -> dict:
    return {"role": role,
        "id": row.id, "name": row.data["name"], "floors": v.snapshot["floors"],
        "check": project_check([f.get("check") for f in v.snapshot["floors"]]),
        **_state(v.snapshot),
        "version": v.number,
        "updated_at": v.created_at.isoformat(),
    }


def _info(v, floor_count: int | None = None) -> dict:
    """`v`: a version row, or a column row with `floor_count` given."""
    return {"number": v.number, "created_at": v.created_at.isoformat(), "created_by": v.created_by,
            "message": v.message,
            "floor_count": len(v.snapshot["floors"]) if floor_count is None else floor_count}


def _version_row(db: Session, pid: str, n: int) -> ProjectVersionRow:
    v = db.scalars(select(ProjectVersionRow).where(
        ProjectVersionRow.project_id == pid, ProjectVersionRow.number == n)).first()
    if v is None:
        raise HTTPException(404, "unknown version")
    return v


@router.post("/projects", status_code=201)
def post_project(req: ProjectRequest, user: CurrentUser):
    return {"project_id": create_project(req.name, user.id)}


class FromGeneration(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    generation_id: str
    name: str = Field(min_length=1, max_length=100, description="project name")


@router.post("/projects/from-generation", status_code=201)
def project_from_generation(req: FromGeneration, user: CurrentUser):
    """Turn one of my standalone models into a project (so it can be shared, versioned and
    extended). One floor whose name and elevation (with its provenance) are those recorded in the
    model's own canonical data, so nothing is restated; the model itself is not regenerated."""
    with session() as db, db.begin():
        g = owned(db, GenerationRow, req.generation_id, user.id, "unknown generation", lock=True)  # serialises concurrent saves of one model
        used = db.scalar(select(ProjectGenerationRow.project_id).where(
            ProjectGenerationRow.generation_id == g.id).limit(1))
        if used is not None:
            raise HTTPException(409, "this model already belongs to a project")
        try:
            canon = load_canonical_dict(blob_path(f"{g.blob_prefix}/model.canonical.json").read_text("utf-8"))
            src = canon["buildings"][0]["floors"][0]
            elevation = Measured.model_validate(src["elevation"]).model_dump(mode="json")
            name = src["name"]
            elevation_assumed = (
                f"Floor elevation assumed {elevation['value']:g} mm (standalone model)"
                if elevation["source"] == "defaulted" else None)
        except (OSError, ValueError, KeyError, IndexError) as e:
            raise HTTPException(409, "this model's data is missing or unreadable") from e
        pid = create_project(req.name, user.id, version=False, db=db)
        row = db.get(ProjectRow, pid)
        floor = {"id": "floor-0", "name": name, "elevation": elevation, "generation_id": g.id,
                 "roof": True,  # the only floor is the top one
                 **_model_entries(g.id)}
        params = {}
        if g.request:  # regenerable: the request the model was built from, now as a floor request
            req_floor = {**g.request, "floor_name": name, "elevation": elevation["value"]}
            floor.update(request=FloorRequest(**req_floor).model_dump(mode="json"),
                         elevation_assumed=elevation_assumed, scope=None)
            params = {"floor-0": _params(FloorRequest(**req_floor))}
        row.data = {**row.data, "floors": [floor], "params": params}
        _version(db, row, user.id, "Created from a standalone model")
    return {"project_id": pid}


@router.get("/projects")
def list_projects(user: CurrentUser, limit: Annotated[int, Query(ge=1, le=500)] = 100,
                  offset: Annotated[int, Query(ge=0, le=100_000)] = 0):
    """Newest first; the page is cut in SQL and only the needed columns are read (not the project documents)."""
    with session() as db:
        latest = (select(ProjectVersionRow.project_id, ProjectVersionRow.number, ProjectVersionRow.created_at)
                  .ext(distinct_on(ProjectVersionRow.project_id))
                  .order_by(ProjectVersionRow.project_id, ProjectVersionRow.number.desc()).subquery())
        updated = func.coalesce(latest.c.created_at, ProjectRow.created_at)
        rows = db.execute(
            select(ProjectRow.id, ProjectRow.owner_id, ProjectRow.data["name"].astext,
                   func.jsonb_array_length(ProjectRow.data["floors"]), latest.c.number, updated,
                   func.jsonb_path_query_array(ProjectRow.data, cast("$.floors[*].check", JSONPATH)))
            .outerjoin(latest, latest.c.project_id == ProjectRow.id)
            .where(ProjectRow.deleted_at.is_(None), or_(
                ProjectRow.owner_id == user.id,
                ProjectRow.id.in_(select(ProjectGrantRow.project_id).where(ProjectGrantRow.user_id == user.id))))
            .order_by(updated.desc(), ProjectRow.id).limit(limit).offset(offset)).all()
        roles = dict(db.execute(select(ProjectGrantRow.project_id, ProjectGrantRow.role).where(
            ProjectGrantRow.user_id == user.id, ProjectGrantRow.project_id.in_([r[0] for r in rows]))).all())
    return [{"id": pid, "role": "owner" if owner == user.id else roles.get(pid), "name": name, "floor_count": n_floors,
             "version": number or 0, "updated_at": at.isoformat(), "thumbnail": None,
             "check": project_check([*checks, *[None] * (n_floors - len(checks))])}  # a floor saved without one: not checked
            for pid, owner, name, n_floors, number, at, checks in rows]


@public_router.get("/projects/{pid}")
def get_project(pid: str, who: Principal, version: _Version | None = None):
    """Current manifest, or the snapshot of `?version=N` (read-only history)."""
    with session() as db:
        row = owned(db, ProjectRow, pid, who, "unknown project", need="viewer")
        if via_link_only(db, row, who):
            version = None  # a share link shows the current state only, never history
        v = _latest(db, pid) if version is None else _version_row(db, pid, version)
        return _manifest(row, v, project_role(db, row, who))


@router.patch("/projects/{pid}")
def rename_project(pid: str, req: ProjectRequest, user: CurrentUser):
    """Names are metadata, not versioned: every version shows the current name."""
    with session() as db, db.begin():
        row = owned(db, ProjectRow, pid, user.id, "unknown project", lock=True, need="editor")
        row.data = {**row.data, "name": req.name.strip()}
    return {"id": pid, "name": req.name.strip()}


class FloorRename(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)


def _floor(row: ProjectRow, floor_id: str) -> dict:
    f = next((f for f in row.data["floors"] if f["id"] == floor_id), None)
    if f is None:
        raise HTTPException(404, "unknown floor")
    return f


@router.patch("/projects/{pid}/floors/{floor_id}")
def rename_floor(pid: str, floor_id: str, req: FloorRename, user: CurrentUser):
    """Rename a floor; a new version (editor or owner). Geometry is not editable here."""
    name = req.name.strip()
    with session() as db, db.begin():
        row = owned(db, ProjectRow, pid, user.id, "unknown project", lock=True, need="editor")
        old = _floor(row, floor_id)
        if any(f["id"] != floor_id and f["name"].casefold() == name.casefold()
               for f in row.data["floors"]):
            raise HTTPException(422, f"floor name {name!r} already exists in this project")
        row.data = {**row.data, "floors": [{**f, "name": name} if f["id"] == floor_id else f
                                            for f in row.data["floors"]]}
        _version(db, row, user.id, f"Renamed floor {old['name']} to {name}")
    return {"id": floor_id, "name": name}


@router.delete("/projects/{pid}/floors/{floor_id}")
def remove_floor(pid: str, floor_id: str, user: CurrentUser):
    """Remove a floor from the current state; a new version. Older versions and the generated
    files stay, so a restore brings the floor back."""
    made: list[str] = []
    try:
        return _remove_floor(pid, floor_id, user, made)
    except BaseException:
        _discard(made)
        raise


def _remove_floor(pid: str, floor_id: str, user, made: list[str]) -> dict:
    with session() as db, db.begin():
        row = owned(db, ProjectRow, pid, user.id, "unknown project", lock=True, need="editor")
        gone = _floor(row, floor_id)
        params = {k: v for k, v in row.data.get("params", {}).items() if k != floor_id}
        left = [f for f in row.data["floors"] if f["id"] != floor_id]
        new_top = max(left, key=lambda f: f["elevation"]["value"], default=None) if gone.get("roof") else None
        roof_to = new_top["id"] if new_top and not new_top.get("roof") else None  # the roof moves down to the new highest floor
        left, issues = _settle(db, pid, row.data["floors"], left, user.id, made, roof_to=roof_to)
        if roof_to and not next(f for f in left if f["id"] == roof_to).get("roof"):  # legacy floor without a stored request, or blocked
            issues.append({
                "code": "roof_on_lower_floor", "severity": "warning", "sources": [],
                "message": f"the roof of the removed floor could not move to {new_top['name']!r} "
                "(it cannot be regenerated); that floor has no roof"})
        pairings = [p for p in row.data.get("pairings", []) if floor_id not in (
            p["lower_floor"], p["upper_floor"])]
        materials = {k: m for k, m in row.data.get("materials", {}).items() if not k.startswith(f"{floor_id}/")}
        lighting = row.data.get("lighting", NO_LIGHTING)
        lighting = {**lighting, "lights": [x for x in lighting["lights"] if x["floor_id"] != floor_id]}
        furnish_as = {k: c for k, c in row.data.get("furnish_as", {}).items() if not k.startswith(f"{floor_id}/")}
        furniture = {k: v for k, v in row.data.get("furniture", {}).items() if k != floor_id}
        viewpoints = [x for x in row.data.get("viewpoints", []) if x["floor_id"] != floor_id]
        row.data = {**row.data, "params": params, "floors": left, "pairings": pairings,
                    "materials": materials, "lighting": lighting, "furnish_as": furnish_as,
                    "furniture": furniture, "viewpoints": viewpoints}
        _version(db, row, user.id, f"Removed floor {gone['name']}")
    return {"issues": issues}  # always this shape; a warning means the removal went through, the roof did not move


@router.delete("/projects/{pid}", status_code=204)
def delete_project(pid: str, user: CurrentUser):
    """Soft delete: the row, versions and blobs stay; the project disappears for everyone.
    Its light bakes (a rebuildable cache) are removed."""
    with session() as db, db.begin():
        owned(db, ProjectRow, pid, user.id, "unknown project", lock=True).deleted_at = datetime.now(UTC)
        snapshots = db.scalars(select(ProjectVersionRow.snapshot).where(ProjectVersionRow.project_id == pid))
        used = {gid for s in snapshots for gid in s.get("generation_ids", [])}
    delete_bakes(used)
    return Response(status_code=204)


@router.get("/projects/{pid}/versions")
def list_versions(pid: str, user: CurrentUser):
    with session() as db:
        owned(db, ProjectRow, pid, user.id, "unknown project", need="viewer")
        vs = db.execute(select(  # columns only: the snapshot itself is not needed for the list
            ProjectVersionRow.number, ProjectVersionRow.created_at, ProjectVersionRow.created_by,
            ProjectVersionRow.message,
            func.jsonb_array_length(ProjectVersionRow.snapshot["floors"]).label("floor_count"))
            .where(ProjectVersionRow.project_id == pid).order_by(ProjectVersionRow.number.desc())).all()
        return [_info(v, v.floor_count) for v in vs]


@router.get("/projects/{pid}/versions/{number}")
def get_version(pid: str, number: _VersionPath, user: CurrentUser):
    with session() as db:
        owned(db, ProjectRow, pid, user.id, "unknown project", need="viewer")
        v = _version_row(db, pid, number)
        return {**_info(v), "snapshot": v.snapshot}


def _by_id(items) -> dict | None:
    """A list of objects with unique ids (floors, lights) keyed by id; None for any other list."""
    if not isinstance(items, list) or not all(isinstance(x, dict) and isinstance(x.get("id"), str) for x in items):
        return None
    keyed = {x["id"]: x for x in items}
    return keyed if len(keyed) == len(items) else None


def _canon(v) -> str:
    """JSON text, so a type change is a difference (`True == 1` and `1 == 1.0` in Python)."""
    return json.dumps(v, sort_keys=True)


def _diff(a, b, path: tuple = ()) -> list[dict]:
    """Every difference between two JSON values, whatever the fields are. Objects and id lists are
    walked; any other value that differs is reported whole."""
    if _canon(a) == _canon(b):
        return []
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in dict.fromkeys([*a, *b]):
            if k not in b:
                out.append({"path": [*path, k], "kind": "removed", "before": a[k]})
            elif k not in a:
                out.append({"path": [*path, k], "kind": "added", "after": b[k]})
            else:
                out += _diff(a[k], b[k], (*path, k))
        return out
    ka, kb = _by_id(a), _by_id(b)
    if ka is not None and kb is not None:
        out = _diff(ka, kb, path)
        before, after = [i for i in ka if i in kb], [i for i in kb if i in ka]
        if before != after:
            out.append({"path": [*path, "(order)"], "kind": "changed", "before": list(ka), "after": list(kb)})
        return out
    return [{"path": list(path), "kind": "changed", "before": a, "after": b}]


@router.get("/projects/{pid}/versions/{a}/diff/{b}")
def diff_versions(pid: str, a: _VersionPath, b: _VersionPath, user: CurrentUser):
    """What version `b` records differently from `a` (the snapshots only: the canonical models in the
    generation blobs are not compared)."""
    with session() as db:
        owned(db, ProjectRow, pid, user.id, "unknown project", need="viewer")
        old, new = _version_row(db, pid, a), _version_row(db, pid, b)
        return {"from": _info(old), "to": _info(new), "changes": _diff(
            *({**_SNAPSHOT_DEFAULTS, **{k: v for k, v in s.snapshot.items() if k != "pinned"}} for s in (old, new)))}


@router.post("/projects/{pid}/versions/{number}/restore", status_code=201)
def restore_version(pid: str, number: _VersionPath, user: CurrentUser, response: Response):
    """New version copying an old snapshot; history is never rewritten. The current state: no new version."""
    with session() as db, db.begin():
        row = owned(db, ProjectRow, pid, user.id, "unknown project", lock=True, need="editor")
        old = _version_row(db, pid, number)
        restored = {**row.data, "floors": old.snapshot["floors"], **_state(old.snapshot)}
        if old.snapshot["floors"] == row.data["floors"] and _state(old.snapshot) == _state(row.data):
            response.status_code = 200
            return _info(_latest(db, pid))
        row.data = restored
        return _info(_version(db, row, user.id, f"Restored version {number}"))


class CommentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    body: str = Field(min_length=1, max_length=2000, pattern=r"^[^\x00]*$")
    floor_id: str | None = Field(None, max_length=100)
    element_id: str | None = Field(None, min_length=1, max_length=200)
    # the floor's generation the author was looking at; a mismatch is refused, not re-anchored
    generation_id: str | None = Field(None, max_length=32)


def _comment_block(db: Session, row: ProjectRow, user_id: str) -> str | None:
    """Why this member may not comment: 'project_off', 'user_off' (viewers only) or None."""
    if not row.comments_enabled:
        return "project_off"
    if project_role(db, row, user_id) == "viewer" and not db.get(ProjectGrantRow, (row.id, user_id)).can_comment:
        return "user_off"
    return None


def _comment(c: CommentRow, author: str, floors: dict) -> dict:
    f = floors.get(c.floor_id)
    state = ("current" if c.floor_id is None or (f and f["generation_id"] == c.generation_id)
             else "floor_changed" if f else "floor_removed")
    return {"id": c.id, "author": author, "body": c.body, "created_at": c.created_at.isoformat(),
            "floor_id": c.floor_id,
            "floor_name": f["name"] if f and state == "current" else c.floor_name,  # a rename keeps the model
            "element_id": c.element_id,
            "anchor_state": state}


def _element_ids(db: Session, generation_id: str) -> set[str]:
    """Ids a viewer can select in a generation's canonical model."""
    g = db.get(GenerationRow, generation_id)
    try:
        canon = load_canonical_dict(blob_path(f"{g.blob_prefix}/model.canonical.json").read_text("utf-8"))
    except (AttributeError, OSError, ValueError) as e:
        raise HTTPException(503, "this floor's model data could not be read; try again later") from e
    ids: set[str] = set()
    todo = [canon]
    while todo:
        v = todo.pop()
        if isinstance(v, dict):
            if isinstance(v.get("id"), str):
                ids.add(v["id"])
                if v.get("type") == "balcony":
                    ids.add(f"{v['id']}-railing")  # its own selectable mesh (exporters/glb.py)
            todo += v.values()
        elif isinstance(v, list):
            todo += v
    return ids


# session only (no share link): comments are for members of the project
@router.get("/projects/{pid}/comments")
def list_comments(pid: str, user: CurrentUser):
    with session() as db:
        row = owned(db, ProjectRow, pid, user.id, "unknown project", need="viewer")
        floors = {f["id"]: f for f in row.data["floors"]}
        # shortcut: no pagination; add it when a project collects thousands of comments
        found = db.execute(select(CommentRow, UserRow.display_name).join(
            UserRow, UserRow.id == CommentRow.author_id).where(CommentRow.project_id == pid)
            .order_by(CommentRow.created_at, CommentRow.id)).all()
        return {"comments": [_comment(c, name, floors) for c, name in found],
                "blocked_reason": _comment_block(db, row, user.id),
                "can_manage": project_role(db, row, user.id) == "owner"}


@router.post("/projects/{pid}/comments", status_code=201)
def post_comment(pid: str, req: CommentRequest, user: CurrentUser):
    """Any member may comment unless commenting is off (see `_comment_block`)."""
    with session() as db, db.begin():
        # the row lock orders this against the owner switching comments off
        row = owned(db, ProjectRow, pid, user.id, "unknown project", lock=True, need="viewer")
        blocked = _comment_block(db, row, user.id)
        if blocked:
            raise HTTPException(403, "comments are turned off for this project" if blocked == "project_off"
                                else "commenting is turned off for your access to this project")
        if req.element_id is not None and req.floor_id is None:
            raise HTTPException(422, "an element comment needs its floor_id")
        f = None if req.floor_id is None else _floor(row, req.floor_id)
        if f and req.generation_id is not None and req.generation_id != f["generation_id"]:
            raise HTTPException(409, "this floor changed since you opened it; reopen it and post again")
        if req.element_id is not None and req.element_id not in _element_ids(db, f["generation_id"]):
            raise HTTPException(422, "that element is not in the floor's current model")
        c = CommentRow(id=new_id(), project_id=pid, author_id=user.id, body=req.body,
                       floor_id=req.floor_id, floor_name=f and f["name"],
                       generation_id=f and f["generation_id"], element_id=req.element_id)
        db.add(c)
        db.flush()
        db.refresh(c)
        out = _comment(c, user.display_name, {f["id"]: f} if f else {})
    notify.commented(pid, user.id)
    return out


class ParametersRequest(ParamFields):
    """Fields present in the body are set (a value) or reset to the preset default (null)."""

    # floor id -> mm (the underside of its slab). Not a project parameter: it belongs to the floor.
    elevations: dict[str, Annotated[float, Field(allow_inf_nan=False, ge=-1e7, le=1e7)]] | None = Field(None, max_length=200)


def parameter_overrides(req: ParametersRequest) -> dict:
    return {k: getattr(req, k) for k in req.model_fields_set}


def effective_parameters(manifest: dict) -> dict:
    """Every parameter with value, unit and provenance: the user's (set here, or given when a
    floor was added) else the building-type preset's, tagged `defaulted`."""
    floors = manifest["floors"]
    first = manifest.get("params", {}).get(floors[0]["id"], {}) if floors else {}
    preset = DEFAULTS.preset(first.get("building_type", {}).get("value") or "residential")
    told = _hint(floors)
    own = first.get("house_style", {})
    given = manifest.get("parameters", {}).get("house_style") or (own.get("value") if own.get("source") == "user_provided" else None)
    style = DEFAULTS.house_style(given or told or preset.house_style)
    assumed = {"roof_type": style.roof_type, "roof_pitch": style.roof_pitch, "house_style": told}
    out = {}
    for name, unit in PARAMS.items():
        v = manifest.get("parameters", {}).get(name)
        if v is None and first.get(name, {}).get("source") == "user_provided":
            v = first[name]["value"]
        out[name] = ({"value": v, "unit": unit, "source": "user_provided"} if v is not None else
                     {"value": assumed.get(name) or getattr(preset, name), "unit": unit,
                      "source": "inferred" if name == "house_style" and told else "defaulted"})
    # floors without a stored request (made before requests were kept) cannot be regenerated
    out["_legacy_floors"] = [f["name"] for f in floors if "request" not in f]
    return out


@public_router.get("/projects/{pid}/parameters")
def get_parameters(pid: str, who: Principal):
    with session() as db:
        row = owned(db, ProjectRow, pid, who, "unknown project", need="viewer")
        return effective_parameters(row.data)


def check_regenerable(db: Session, pid: str, user_id: str) -> None:
    """404/403 like any editor write; 422 when a floor predates stored requests."""
    row = owned(db, ProjectRow, pid, user_id, "unknown project", need="editor")
    old = [f["name"] for f in row.data["floors"] if "request" not in f]
    if old:
        raise HTTPException(422, "cannot regenerate floors created before parameters were "
                                 f"editable: {', '.join(old)}. Add them again from their DXF (Add floor), "
                                 "then remove the old ones.")


def _stairs_below(db: Session, floors: list[dict], f: dict) -> list[tuple[str, list]]:
    """(id, polygon) of the stairs of the floor just below `f`, in `f`'s drawing frame: they arrive on `f`, so its
    slab is opened over them. Unreadable or missing floors give none (no opening, nothing guessed)."""
    z = f["elevation"]["value"]
    below = max((g for g in floors if g["elevation"]["value"] < z), key=lambda g: g["elevation"]["value"], default=None)
    row = db.get(GenerationRow, below["generation_id"]) if below and below.get("generation_id") else None
    if row is None:
        return []
    off = lambda m: (m.get("offset", {}).get("x", 0.0), m.get("offset", {}).get("y", 0.0))
    dx, dy = off(below)[0] - off(f)[0], off(below)[1] - off(f)[1]
    try:
        canon = load_canonical_dict(blob_path(f"{row.blob_prefix}/model.canonical.json").read_text("utf-8"))
        stairs = canon["buildings"][0]["floors"][0]["stairs"]
    except (OSError, ValueError, KeyError, IndexError):
        return []
    return [(s["id"], [(x + dx, y + dy) for x, y in s["polygon"]]) for s in stairs if not s.get("roof_id")]


def _rescaled(f: dict, req: FloorRequest) -> dict:
    """`f` with its split offset and edits (both mm) following the scale `req` will be read at."""
    factor = _scale_factor(f, req)
    if math.isclose(factor, 1.0):
        return f
    out = {**f, "edits": rescale(f.get("edits", []), factor)}
    if sc := f.get("scope"):
        out["scope"] = {**sc, "offset": [v * factor for v in sc["offset"]]}
    return out


def _scale_factor(f: dict, req: FloorRequest) -> float:
    """How much the scale `req` will be read at changes the floor's stored millimetres (1.0: not at all)."""
    path = upload_path(req.upload_id)
    if not path.is_file() or is_ifc(path):
        return 1.0
    try:
        _, reading = read_scale(load_doc(path), request_settings(req), req.units, req.units_override,
                                req.scale_ratio, scale_from_user=pdf_scale_note(path) is not None)
    except InputError as e:
        raise HTTPException(422, str(e).replace(str(path), "the uploaded file")) from e
    return reading.factor / (f.get("scale") or {}).get("ratio", 1.0)


def _geometry(edits: list[dict]) -> list[dict]:
    """The edits the engine applies: an answer to a finding changes nothing in the model."""
    return [e for e in edits if e["op"] != "ignore_finding"]


def _replay(db: Session, pid: str, f: dict, overrides: dict, roof: bool, user_id: str, progress=None, floors=(),
            detached: bool = False):
    """Regenerate one floor from its stored request (+ overrides). (new floor dict, issues), or
    None when blocking issues stopped it. 422 when the floor predates stored requests.
    `detached`: `db` holds no row lock; it is rolled back (connection freed) and the generation row commits on its own."""
    if "request" not in f:
        raise HTTPException(422, f"floor {f['name']!r} cannot be regenerated; re-add it")
    req = FloorRequest(**{**f["request"], **overrides})
    saved = db.get(ProjectConventionsRow, pid)
    if req.conventions is None and saved is not None:
        req = req.model_copy(update={"conventions": ConventionsSpec(
            preset=saved.preset, mapping=saved.mapping)})
    if "scale_ratio" in overrides:
        f = _rescaled(f, req)
    sc = f.get("scope")
    scope = None if sc is None else FloorScope(
        frozenset(sc["handles"]), tuple(sc["offset"]),
        tuple(Issue.model_validate(i) for i in sc["notes"]),
        _others(floors, f))
    stairs = _stairs_below(db, list(floors), f)
    if detached:
        db.rollback()
    gid, found = run_generation(
        req, user_id, db=None if detached else db, floor_id=f["id"], floor_name=f["name"],
        floor_elevation=f["elevation"]["value"], elevation_assumed=f.get("elevation_assumed"),
        scope=scope, progress=progress, roof=roof, edits=EditsRequest.model_validate({"edits": _geometry(f.get("edits", []))}, context={"stored": True}).edits,
        stairs_below=stairs, style_hint=_hint(floors, f["id"]), check_upload=False)  # editor access to the project covers its stored uploads
    if gid is None:
        return None, found
    kept = {k: v for k, v in f.items() if k not in ("scale", "style")}
    return {**kept, "generation_id": gid, "roof": roof, "request": {**f["request"], **overrides},
            **_model_entries(gid, f.get("edits", []))}, found


def _others(floors, f: dict) -> frozenset[str]:
    """What the other floors of `f`'s file that stand now hold: a removed one no longer looks after its lines."""
    return frozenset(h for g in floors if g["id"] != f["id"] and g.get("scope") and "request" in g
                     and g["request"]["upload_id"] == f["request"]["upload_id"] for h in g["scope"]["handles"])


def _settle(db: Session, pid: str, before: list[dict], floors: list[dict], user_id: str, made: list[str],
            roof_to: str | None = None, detached: bool = False) -> tuple[list[dict], list[dict]]:
    """`floors` (the project after a change; `before`: as it was) with each floor built again whose model or check rests
    on another floor that changed: the stairs that arrive on it, the lines the other floors of its file hold, or the house style they tell.
    `roof_to` also gets the roof. A floor that cannot be built again keeps its model, which is then not checked.
    New generations are added to `made`; also returns the issues."""
    old, issues = {f["id"]: f for f in before}, []
    for f in sorted(floors, key=lambda g: g["elevation"]["value"]):  # lowest first: each sees the fresh stairs below it
        was = old.get(f["id"])
        if was is None:
            continue
        ifc = "request" in f and (path := upload_path(f["request"]["upload_id"])).is_file() and is_ifc(path)  # its values come from the file alone
        rests = not ifc and (_stairs_below(db, before, was) != _stairs_below(db, floors, f)
                             or (not f.get("style") and _hint(before, was["id"]) != _hint(floors, f["id"]))
                             or ("request" in f and _others(before, was) != _others(floors, f)))
        if not rests and f["id"] != roof_to:
            continue
        new = None
        if "request" in f:
            try:
                new = _replay(db, pid, f, {}, bool(f.get("roof")) or f["id"] == roof_to, user_id, floors=floors, detached=detached)[0]
            except HTTPException as e:
                if e.status_code not in (404, 422):  # the upload is gone or cannot be read; anything else can be tried again
                    raise
        if new is not None:
            made.append(new["generation_id"])
        elif rests:
            new = {**f, "check": {"status": "not_checked", "open": 0, "confirmed": 0}}
            issues.append({"code": "floor_not_rebuilt", "severity": "warning", "sources": [],
                           "message": f"floor {f['name']!r} depends on a floor that changed, but could not be built again"})
        else:
            continue
        floors = [new if g["id"] == f["id"] else g for g in floors]
    return floors, issues


def _discard(gids, rows: bool = False) -> None:
    """Delete generation directories whose transaction failed. `rows`: their rows were committed on their own."""
    gids = list(gids)
    for g in gids:
        shutil.rmtree(blob_path(f"generations/{g}"), ignore_errors=True)
    if rows and gids:
        with session() as s:
            s.execute(delete(GenerationRow).where(GenerationRow.id.in_(gids)))
            s.commit()


def _replay_losses(f: dict, moved: dict, found: list[dict], req: FloorRequest) -> list[Issue]:
    """The `unbuilt_walls` guard for a scale-change replay: the stored floor `f` against its replay `moved`, both
    in the new scale's millimetres. The old walls follow the scale as `rescale` moves the stored edits: a wall
    made by an edit that carries a thickness the user typed keeps it."""
    factor = _scale_factor(f, req)  # the factor _replay used
    edits = rescale(f.get("edits", []), factor)
    typed = {o["id"] for o, n in zip(f["edits"], edits, strict=True) if "thickness" in o and n["thickness"] == o["thickness"]}
    before, after = (_stored_model(g["generation_id"])["buildings"][0]["floors"][0] for g in (f, moved))

    def scaled(w: dict) -> dict:
        t = w["thickness"]["value"] * (1.0 if any(s["entity_handle"] in typed for s in w["sources"]) else factor)
        return {**w, "centreline": {**w["centreline"], "start": [c * factor for c in w["centreline"]["start"]],
                                    "end": [c * factor for c in w["centreline"]["end"]]},
                "thickness": {**w["thickness"], "value": t}}

    def ring(points: list) -> list:
        return [[c * factor for c in p] for p in points]

    before = {**before, "walls": [scaled(w) for w in before["walls"]],
              "rooms": [{**r, "polygon": ring(r["polygon"]), "holes": [ring(h) for h in r["holes"]]}
                        for r in before["rooms"]]}
    missing = {r["entity_handle"] for i in found if i["code"] == "edit_target_missing" for r in i["sources"]}
    return unbuilt_walls(before, after, edits, edits, missing)


def _elevated(floors: list[dict], elevations: dict[str, float]) -> list[dict]:
    """`floors` with the user's elevations; 404 for an unknown floor, 422 when two floors would share one."""
    if set(elevations) - {f["id"] for f in floors}:
        raise HTTPException(404, "unknown floor")
    out = [f if f["id"] not in elevations else {
        **f, "elevation": Measured(value=elevations[f["id"]], source="user_provided").model_dump(mode="json"),
        "elevation_assumed": None} for f in floors]
    if len({f["elevation"]["value"] for f in out}) < len(out):
        raise HTTPException(422, "floor elevations must be unique")
    return out


def regenerate(pid: str, overrides: dict, user_id: str, progress=None):
    """Apply parameter overrides (None resets one) to the project and regenerate every floor from
    its stored request, as one new version. All-or-nothing: a blocking floor changes nothing and
    returns the 409 response."""
    class _Blocked(Exception):
        pass

    overrides = dict(overrides)
    elevations = overrides.pop("elevations", None) or {}
    made: list[str] = []  # generations written by this attempt
    try:
        with session() as db:  # no row lock while generating; the write re-locks and checks (_unchanged)
            seen = owned(db, ProjectRow, pid, user_id, "unknown project", need="editor").data
            manifest = seen
            if elevations:
                manifest = {**manifest, "floors": _elevated(manifest["floors"], elevations)}
            params = {k: v for k, v in {**manifest.get("parameters", {}), **overrides}.items()
                      if v is not None and k != "scale_ratio"}
            # a scale belongs to a drawing: it goes to the floors read at a scale, or to all when none was
            scaled = {f["id"] for f in manifest["floors"] if f.get("scale")}
            floors, issues = [], []
            top = max(f["elevation"]["value"] for f in manifest["floors"]) if manifest["floors"] else None
            current = list(manifest["floors"])  # lowest first, so each floor sees the fresh stairs below it
            for f in sorted(manifest["floors"], key=lambda g: g["elevation"]["value"]):
                # a traced floor's walls are already real millimetres (its picture is calibrated): never rescaled
                own = overrides if (not scaled or f["id"] in scaled) and not f.get("underlay") else {
                    k: v for k, v in overrides.items() if k != "scale_ratio"}
                moved, found = _replay(db, pid, f, own, f["elevation"]["value"] == top,
                                       user_id, progress, floors=current, detached=True)
                issues += found
                if moved is not None:
                    made.append(moved["generation_id"])
                    if "scale_ratio" in own and f.get("edits") and (lost := _replay_losses(f, moved, found, FloorRequest(**{**f["request"], **own}))):  # as a plan-edit save
                        issues = [*(i.model_dump(mode="json") for i in lost), *issues]
                        raise _Blocked
                    floors.append(moved)
                    current = [moved if g["id"] == f["id"] else g for g in current]
            floors.sort(key=lambda g: [h["id"] for h in manifest["floors"]].index(g["id"]))  # manifest order
            if len(floors) < len(manifest["floors"]):
                raise _Blocked
            row = owned(db, ProjectRow, pid, user_id, "unknown project", lock=True, need="editor")
            _unchanged(row, seen)
            row.data = {**row.data, "floors": floors, "parameters": params,
                        "params": {f["id"]: _params(FloorRequest(**f["request"])) for f in floors}}
            names = ", ".join(sorted([*overrides, *(["elevations"] if elevations else [])])) or "none"
            v = _version(db, row, user_id, f"Parameters changed: {names}"[:200])
            number = v.number
            db.commit()
    except _Blocked:
        _discard(made, rows=True)
        return blocked_response(issues)
    except BaseException:
        _discard(made, rows=True)
        raise
    return {"project_id": pid, "version": number, "floors": floors, "issues": issues}


def _answer(db: Session, pid: str, floor_id: str, edits: list[dict], user_id: str, base: list[str] | None) -> dict | None:
    """Save edits that differ from the stored ones only in the answered findings: the model stays, so nothing is
    generated. None when the geometry edits differ. 422 when a new answer fits no finding (the check changed)."""
    row = owned(db, ProjectRow, pid, user_id, "unknown project", lock=True, need="editor")
    f = _floor(row, floor_id)
    old = f.get("edits", [])
    if edits == old or _geometry(edits) != _geometry(old):
        return None
    if base is not None and base != [e["id"] for e in old]:
        raise HTTPException(409, "This floor changed. Check it again.")
    canon = _stored_model(f["generation_id"])
    fits = {x["confirmed_by"] for x in findings(canon, edits)}
    if any(e not in old and e["id"] not in fits for e in edits if e["op"] == "ignore_finding"):
        raise HTTPException(422, "This finding is no longer there. Reload the plan.")
    new = {**f, "edits": edits, "check": floor_check(canon, edits)}
    row.data = {**row.data, "floors": [new if g["id"] == floor_id else g for g in row.data["floors"]]}
    v = _version(db, row, user_id, f"Answered findings on {f['name']}"[:200])
    return {"project_id": pid, "version": v.number, "floor": new, "issues": canon.get("issues", [])}


def apply_edits(pid: str, floor_id: str, edits: list[dict], user_id: str, progress=None, base: list[str] | None = None):
    """Replace one floor's stored edits and regenerate that floor (and one that rests on what changed), as one new version. A blocking
    result (e.g. an edit that makes a bad opening, or walls that would be lost) changes nothing and returns
    the 409 response."""
    class _Blocked(Exception):
        pass

    with session() as db, db.begin():
        if done := _answer(db, pid, floor_id, edits, user_id, base):
            return done
    moved = None
    made: list[str] = []  # the floors built again because they rest on this one
    try:
        with session() as db:  # no row lock while generating; the write re-locks and checks (_unchanged)
            row = owned(db, ProjectRow, pid, user_id, "unknown project", need="editor")
            manifest = row.data
            f = _floor(row, floor_id)
            if base is not None and base != [e["id"] for e in f.get("edits", [])]:
                raise HTTPException(409, "This floor changed. Check the rooms again.")
            top = max(g["elevation"]["value"] for g in manifest["floors"])
            moved, issues = _replay(db, pid, {**f, "edits": edits}, {}, f["elevation"]["value"] == top,
                                    user_id, progress, floors=manifest["floors"], detached=True)
            if moved is None:
                raise _Blocked  # leaving the transaction by exception rolls it back
            old_model, new_model = (_stored_model(g["generation_id"]) for g in (f, moved))
            before, after = (m["buildings"][0]["floors"][0] for m in (old_model, new_model))
            was, now = (any(i["code"] == "room_closed_over_gaps" for i in m["issues"]) for m in (old_model, new_model))
            missing = {r["entity_handle"] for i in issues if i["code"] == "edit_target_missing" for r in i["sources"]}
            if found := unbuilt_walls(before, after, f.get("edits", []), edits, missing, closed_over=now, had_closed=was):
                issues = [*(i.model_dump(mode="json") for i in found), *issues]
                raise _Blocked
            floors, found = _settle(db, pid, manifest["floors"], [moved if g["id"] == floor_id else g for g in manifest["floors"]],
                                    user_id, made, detached=True)
            issues = [*issues, *found]
            row = owned(db, ProjectRow, pid, user_id, "unknown project", lock=True, need="editor")
            _unchanged(row, manifest)
            row.data = {**row.data, "floors": floors}
            v = _version(db, row, user_id, f"Edited {f['name']}: {len(edits)} changes"[:200])
            number = v.number
            db.commit()
    except _Blocked:
        if moved is not None:  # built, then refused
            _discard([moved["generation_id"]], rows=True)
        return blocked_response(issues)
    except BaseException:
        _discard([*made, *([moved["generation_id"]] if moved is not None else [])], rows=True)
        raise
    return {"project_id": pid, "version": number, "floor": moved, "issues": issues}
