"""POST /api/v1/uploads: store a DXF (a DWG is converted first) and run inventory + interpretation (T15).

The body is the raw DXF (Content-Type application/octet-stream), not
multipart: that keeps the dependency set unchanged. The filename is never
used; the file is stored under a server-generated id.
"""


import os
import uuid
from dataclasses import asdict
from typing import Literal, TypedDict

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator
from sqlalchemy import delete, func, select

from api.access import owned
from api.auth import CurrentUser, current_user, user_rate_limit
from api.db import GenerationRow, JobRow, UploadRow, session
from api.engine.adapters.dwg.convert import convert_in_place, is_dwg
from api.engine.adapters.dxf.inspect import build_inventory
from api.engine.adapters.dxf.reader import InputError, load_doc, read_dxf, read_scale
from api.engine.adapters.dxf.split import Candidate, FloorScope, Split, excluded_issue
from api.engine.adapters.ifc.reader import is_ifc, read_with_storeys
from api.engine.adapters.pdf.reader import convert_pdf, inspect_pdf, is_pdf
from api.engine.adapters.pdf.scale import MM_PER_PT_AT_1, ratio_from_two_points
from api.engine.canonical.model import Issue, Project, SourceRef
from api.engine.isolate import isolated
from api.engine.perceive.reading import floor_split
from api.engine.settings import DEFAULTS
from api.generations import (
    GenerationRequest,
    pdf_scale_note,
    read_project,
    request_settings,
)
from api.layer_conventions import preflight, save_conventions
from api.pipeline import has_blocking
from api.projects import FloorRequest, add_floor, create_project, record_version
from api.storage import data_dir, new_id, upload_key, upload_path

router = APIRouter(prefix="/api/v1", dependencies=[Depends(current_user)])



def _kind(path) -> str:
    return "pdf" if is_pdf(path) else "dwg" if is_dwg(path) else "ifc" if is_ifc(path) else "dxf"


async def _save(request: Request, limit: int, caps: dict[str, int] | None = None) -> int:
    """Stream the body to disk; reject as soon as it exceeds `limit` bytes. With `caps` (cap per kind) the limit
    drops to the kind's own cap once the first KB shows what the file is: no streaming 50 MB of junk to a 20 MB kind."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise HTTPException(413, f"file exceeds the {limit / 2**20:g} MB limit")
    size = 0
    sniffed = caps is None
    path = request.state.path
    with path.open("wb") as f:
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise HTTPException(413, f"file exceeds the {limit / 2**20:g} MB limit")
            f.write(chunk)
            if not sniffed and size >= 1024:  # every sniff reads at most 1 KB
                f.flush()
                kind = _kind(path)
                sniffed, limit = True, min(limit, caps[kind])
                if size > limit:
                    raise HTTPException(413, f"a {kind.upper()} file is limited to {limit / 2**20:g} MB")
    return size


def _refuse_containers(path) -> None:
    """ifcZIP and ifcXML are never unpacked or parsed (zip and XML entity bombs): refused by their first bytes."""
    with path.open("rb") as f:
        head = f.read(64)
    if head.startswith(b"PK\x03\x04") or head.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<"):
        raise InputError("zip and XML files (ifcZIP, ifcXML) are not accepted; upload the plain .ifc, .dxf or .pdf")


@router.get("/presets")
def get_presets() -> dict:
    """Nominal values per building type (mm), so the web never duplicates them."""
    return {k: asdict(v) for k, v in DEFAULTS.building_presets}


def _dxf_preflight_child(path) -> tuple[dict, dict]:
    doc = load_doc(path)
    project = read_dxf(path, building_type="residential", doc=doc)
    return build_inventory(path, doc=doc), preflight(path, project, DEFAULTS, doc=doc)


def _dxf_preflight(path) -> tuple[dict, dict]:
    """Inventory + read + preflight of a stored DXF, parsing the file once, in a parser child (time and
    memory limit, parser slot). Sync: run in a thread."""
    return isolated(_dxf_preflight_child, path, decode=tuple)


def _split_read(path, req, scale_from_user: bool) -> dict:
    """Child side of `split_plan`: the floor split of a DXF as plain data (`error` = a refusal to show)."""
    doc = load_doc(path)
    settings = request_settings(req)
    k, reading = read_scale(doc, settings, req.units, req.units_override, req.scale_ratio, scale_from_user=scale_from_user)
    if k is None:
        return {"error": "units missing, conflicting or unsupported; supply units"}
    if reading.blocked:
        return {"error": reading.blocked.message}
    split = floor_split(doc, k, settings, reading)
    return {"issues": split.issues, "cands": [
        {"key": c.key, "bbox": list(c.bbox), "entity_counts": c.entity_counts, "sources": c.sources,
         "handles": sorted(c.handles), "title": c.title} for c in split.candidates]}


def _split_result(v: dict) -> dict:
    if "error" in v:
        return v
    cands = [Candidate(key=c["key"], bbox=tuple(c["bbox"]), entity_counts=c["entity_counts"],
                       sources=[SourceRef.model_validate(s) for s in c["sources"]],
                       handles=frozenset(c["handles"]), title=c["title"]) for c in v["cands"]]
    return {"split": Split(cands, [Issue.model_validate(i) for i in v["issues"]])}


def _check_quota(user_id: str) -> None:
    with session() as db:
        # only uploads no model was built from yet: used ones are history, not a lifetime cap
        if db.scalar(select(func.count()).select_from(UploadRow).where(_unused(user_id))) >= int(os.environ.get("MAX_USER_UPLOADS", "100")):
            raise HTTPException(429, "too many uploads stored for this account")


def _unused(user_id: str):
    """Uploads no model was built from yet: the ones that count towards the quota."""
    used = select(1).where(GenerationRow.request["upload_id"].astext == UploadRow.id)
    return (UploadRow.owner_id == user_id) & ~used.exists()


@router.get("/uploads")
def list_uploads(user: CurrentUser) -> dict:
    """The caller's stored uploads that still count towards the quota, newest first."""
    with session() as db:
        rows = db.scalars(select(UploadRow).where(_unused(user.id)).order_by(UploadRow.created_at.desc()))
        return {"uploads": [{"id": r.id, "filename": r.filename, "created_at": r.created_at.isoformat()} for r in rows]}


@router.delete("/uploads/{upload_id}", status_code=204)
def delete_upload(upload_id: str, user: CurrentUser) -> Response:
    """Free a quota slot: remove the upload row and its files (the DXF/PDF and sidecars)."""
    with session() as db, db.begin():
        owned(db, UploadRow, upload_id, user.id, "unknown upload_id", lock=True)  # a job start waits for this row
        if db.scalar(select(1).where(GenerationRow.request["upload_id"].astext == upload_id).limit(1)):
            raise HTTPException(409, "a model was built from this upload")
        if db.scalar(select(func.count()).select_from(JobRow).where(
                JobRow.request["upload_id"].astext == upload_id, JobRow.status.in_(("queued", "running")))):
            raise HTTPException(409, "this upload is being used by a running job")
        db.execute(delete(UploadRow).where(UploadRow.id == upload_id))
    for f in data_dir().glob(f"{upload_id}.dxf*"):
        f.unlink(missing_ok=True)
    return Response(status_code=204)


def _record_upload(upload_id: str, user_id: str, filename: str | None) -> None:
    """Sync (DB): run in a thread. The name is display only: the base name the client claims, never a path."""
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()[:255] or None
    with session() as db:
        db.add(UploadRow(id=upload_id, blob_key=upload_key(upload_id), owner_id=user_id, filename=name))
        db.commit()


class _Storey(TypedDict):
    key: str
    name: str
    elevation: float | None


# what the parser child's JSON must be, per call (engine/isolate.py)
_ifc_result = TypeAdapter(tuple[Project, list[_Storey]]).validate_python
_issues = TypeAdapter(list[Issue]).validate_python


def _pdf_info(value: dict) -> dict:
    if not all(isinstance(p["raster_only"], bool) for p in value["pages"]):
        raise ValueError("raster_only is not a flag")
    return {"kind": "pdf", "pages": value["pages"]}


async def _ifc_upload(path, upload_id: str, user, filename: str | None) -> dict:
    """An IFC body: read once for the issues and the storeys; the project is made by POST /uploads/{id}/ifc."""
    project, floors = await run_in_threadpool(isolated, read_with_storeys, path, decode=_ifc_result)
    await run_in_threadpool(_record_upload, upload_id, user.id, filename)
    return {"upload_id": upload_id, "kind": "ifc", "storeys": floors,
            "inventory": {"layers": [], "entity_counts": {}},  # DXF-only parts of the contract: empty
            "issues": [i.model_dump(mode="json") for i in project.issues], "needs": [],
            "floor_candidates": []}


async def _pdf_upload(path, upload_id: str, user, filename: str | None) -> dict:
    """A PDF body: describe its pages (vector groups, scale suggestions); POST /uploads/{id}/pdf converts it."""
    info = await run_in_threadpool(isolated, inspect_pdf, path, decode=_pdf_info)
    if all(p["raster_only"] for p in info["pages"]):
        raise InputError("this PDF is a scanned image with no vector drawing. A scan can be traced by hand "
                         "instead (trace-assist: on the project Floors tab, Trace a floor from an image); a PDF exported from CAD converts directly.")
    await run_in_threadpool(_record_upload, upload_id, user.id, filename)
    return {"upload_id": upload_id, **info, "inventory": {"layers": [], "entity_counts": {}}, "issues": [],
            "needs": ["scale"], "floor_candidates": []}


@router.post("/uploads", status_code=201, dependencies=[Depends(user_rate_limit("upload", "UPLOAD_RATE_LIMIT_PER_MIN", 30))])
async def create_upload(request: Request, user: CurrentUser, filename: str | None = None) -> dict:
    await run_in_threadpool(_check_quota, user.id)
    upload_id = new_id()
    path = request.state.path = upload_path(upload_id)
    try:
        # kind is known only from the content: stream to the largest cap, then hold the file to its own kind's cap
        caps = {"dxf": DEFAULTS.max_dxf_bytes, "dwg": DEFAULTS.max_dwg_bytes,
                "pdf": DEFAULTS.max_pdf_bytes, "ifc": DEFAULTS.max_ifc_bytes}
        size = await _save(request, max(caps.values()), caps)
        if not size:
            raise HTTPException(422, "empty upload: send the file as the request body")
        _refuse_containers(path)
        kind = _kind(path)
        if size > caps[kind]:
            raise HTTPException(413, f"a {kind.upper()} file is limited to {caps[kind] / 2**20:g} MB; "
                                     f"this one is {size / 2**20:.1f} MB")
        if is_pdf(path):  # the scale is the user's to confirm: nothing is converted yet
            return await _pdf_upload(path, upload_id, user, filename)
        if converted := is_dwg(path):  # converted to DXF in place; everything after is the DXF pipeline
            await run_in_threadpool(convert_in_place, path)
        if is_ifc(path):
            return await _ifc_upload(path, upload_id, user, filename)
        inventory, pre = await run_in_threadpool(_dxf_preflight, path)
    except InputError as e:
        path.unlink(missing_ok=True)
        raise HTTPException(422, str(e).replace(str(path), "the uploaded file")) from e
    except BaseException:
        path.unlink(missing_ok=True)  # size limit, client disconnect, bug: no orphan
        raise
    try:
        await run_in_threadpool(_record_upload, upload_id, user.id, filename)
    except BaseException:
        path.unlink(missing_ok=True)  # no blob without its metadata row
        raise
    if converted:
        note = Issue(code="dwg_converted", severity="warning", message=(
            "converted from DWG; the conversion is not always reliable, so check the plan against your drawing "
            "(a DXF saved from your CAD program reads best)"))
        path.with_name(path.name + ".dwg.json").write_text(note.model_dump_json(), "utf-8")
    return {"upload_id": upload_id, "inventory": inventory, **pre}


class FloorConfirm(BaseModel):
    """The user's decision for one candidate: build it (all fields) or exclude it."""

    model_config = ConfigDict(extra="forbid")
    key: str
    exclude: bool = False
    name: str | None = Field(None, min_length=1, max_length=100)
    elevation: float | None = Field(None, allow_inf_nan=False, description="mm")  # None: assumed
    offset_x: float | None = Field(None, allow_inf_nan=False, description="mm")
    offset_y: float | None = Field(None, allow_inf_nan=False, description="mm")

    @model_validator(mode="after")
    def _complete(self) -> "FloorConfirm":
        if not self.exclude and None in (self.name, self.offset_x, self.offset_y):
            raise ValueError(f"{self.key}: name, offset_x and offset_y are required")
        return self


class SplitRequest(GenerationRequest):
    model_config = ConfigDict(str_strip_whitespace=True)
    upload_id: str = ""  # unused: the path names the upload
    project_name: str = Field(min_length=1, max_length=100)
    floors: list[FloorConfirm]


def split_plan(upload_id: str, req: GenerationRequest, rows: list[FloorConfirm], user_id: str):
    """Validate the floor rows against the upload's candidates. Returns (jobs, notes, elev) where
    jobs = [(key, FloorRequest, FloorScope, assumed)]; shared by the split and the draft review."""
    with session() as db:
        owned(db, UploadRow, upload_id, user_id, "unknown upload_id")
    path = upload_path(upload_id)
    if not path.is_file():
        raise HTTPException(404, "unknown upload_id")
    try:
        got = isolated(_split_read, path, req, pdf_scale_note(path) is not None, decode=_split_result)
    except InputError as e:
        raise HTTPException(422, str(e).replace(str(path), "the uploaded file")) from e
    if "error" in got:
        raise HTTPException(422, got["error"])
    split = got["split"]
    cands = {c.key: c for c in split.candidates}
    if len(cands) < 2:
        raise HTTPException(422, "this upload has no floor split to confirm")
    keys = [f.key for f in rows]
    if sorted(keys) != sorted(cands):  # every candidate confirmed or excluded, once
        raise HTTPException(
            422, f"confirm or exclude exactly the candidates {sorted(cands)}; got {sorted(keys)}"
        )
    kept = [f for f in rows if not f.exclude]
    if not kept:
        raise HTTPException(422, "at least one floor must be built")
    if len({f.name.strip().casefold() for f in kept}) < len(kept):
        raise HTTPException(422, "floor names must be unique")
    # empty elevation: position among the built floors in request order x floor-to-floor, tagged
    step = DEFAULTS.preset(req.building_type).floor_to_floor
    elev, assumed = {}, {}
    for n, f in enumerate(kept):
        if f.elevation is None:
            elev[f.key] = n * step
            assumed[f.key] = (
                f"Floor elevation assumed {n * step:g} mm (floor {n + 1} in floor order "
                f"x {step:g} mm {req.building_type} floor-to-floor)"
            )
        else:
            elev[f.key] = f.elevation
    if len(set(elev.values())) < len(kept):
        raise HTTPException(422, "floor elevations must be unique")
    notes = (*split.issues, *(excluded_issue(cands[f.key]) for f in rows if f.exclude))
    params = req.model_dump(exclude={"upload_id", "project_name", "floors"})
    built = frozenset().union(*(cands[f.key].handles for f in kept))
    jobs = [
        (
            f.key,
            FloorRequest(upload_id=upload_id, floor_name=f.name, elevation=elev[f.key], **params),
            FloorScope(cands[f.key].handles, (f.offset_x, f.offset_y), notes, built - cands[f.key].handles),
            assumed.get(f.key),
        )
        for f in sorted(kept, key=lambda f: elev[f.key])  # lowest first: each floor opens over the stairs below it
    ]
    return jobs, notes, elev


@router.post("/uploads/{upload_id}/split", status_code=201)
def split_upload(upload_id: str, req: SplitRequest, user: CurrentUser):
    """Confirm the floors of a consolidated DXF: one project, one generation per floor."""
    jobs, notes, elev = split_plan(upload_id, req, req.floors, user.id)
    # Read every floor first so a blocking floor leaves nothing behind. shortcut: each
    # floor is read twice (check, then generate); share the Project if it gets slow.
    blocked, style = {}, None  # style: the house style the first floor whose labels tell one gives them all
    for n, (key, freq, scope, why) in enumerate(jobs):
        p = read_project(freq, user.id, floor_id=f"floor-{n}", floor_name=freq.floor_name.strip(),
                         floor_elevation=freq.elevation, elevation_assumed=why, scope=scope)
        if has_blocking(p):
            blocked[key] = [i.model_dump(mode="json") for i in p.issues]
        told = p.parameters.get("house_style")
        style = style or (told.value if told and told.source == "inferred" else None)
    if blocked:
        return JSONResponse(
            status_code=409,
            content={
                "detail": "blocking issues; no project generated",
                "issues": [i for v in blocked.values() for i in v],
                "floors": blocked,
            },
        )
    floors = []
    # one transaction: project, floors, generation rows and its single version commit together
    with session() as db, db.begin():
        pid = create_project(req.project_name, user.id, version=False, db=db)
        if req.conventions is not None:
            save_conventions(db, pid, req.conventions)
        for key, freq, scope, why in jobs:
            out = add_floor(pid, freq, scope, user.id, why, version=False, db=db,
                            roof=elev[key] == max(elev.values()), style_hint=style)
            if isinstance(out, JSONResponse):  # cannot happen after the check above
                raise HTTPException(500, "floor blocked after the pre-check")
            floors.append({"key": key, **out})
        record_version(db, pid, user.id, f"Created from floor split ({len(floors)} floors)")
    return {
        "project_id": pid,
        "floors": floors,
        "issues": [i.model_dump(mode="json") for i in notes],
    }


class IfcImport(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    project_name: str = Field(min_length=1, max_length=100)


@router.post("/uploads/{upload_id}/ifc", status_code=201)
def import_ifc(upload_id: str, req: IfcImport, user: CurrentUser):
    """An uploaded IFC as one project, one floor per storey (name, elevation and every value from the file)."""
    with session() as db:
        owned(db, UploadRow, upload_id, user.id, "unknown upload_id")
    path = upload_path(upload_id)
    if not path.is_file() or not is_ifc(path):
        raise HTTPException(422, "this upload is not an IFC file")
    try:
        whole, levels = isolated(read_with_storeys, path, decode=_ifc_result)
    except InputError as e:
        raise HTTPException(422, str(e).replace(str(path), "the uploaded file")) from e
    issues = [i.model_dump(mode="json") for i in whole.issues]
    if has_blocking(whole):
        return JSONResponse(status_code=409, content={"detail": "blocking issues; no project generated",
                                                      "issues": issues})
    elevs = [s["elevation"] for s in levels if s["elevation"] is not None]
    if len(set(elevs)) < len(elevs):
        raise HTTPException(422, "two storeys share an elevation; floors need unique elevations")
    floors, used = [], set()
    with session() as db, db.begin():
        pid = create_project(req.project_name, user.id, version=False, db=db)
        for s in levels:
            name, n = s["name"][:100], 2
            while name.casefold() in used:  # floor names are unique within a project
                name = f"{s['name'][:92]} ({n})"
                n += 1
            used.add(name.casefold())
            freq = FloorRequest(upload_id=upload_id, floor_name=name, elevation=s["elevation"])
            out = add_floor(pid, freq, FloorScope(frozenset({s["key"]}), (0.0, 0.0), ()), user.id, None,
                            version=False, db=db, roof=False)
            if isinstance(out, JSONResponse):
                raise HTTPException(409, f"storey {name!r} is blocked")
            floors.append({"key": s["key"], **out})
        record_version(db, pid, user.id, f"Imported from IFC ({len(floors)} storeys)")
    return {"project_id": pid, "floors": floors, "issues": issues}


class ScaleSpec(BaseModel):
    """The scale the user confirmed: a ratio (100 = 1:100) or two points (PDF points) a known real distance apart."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["ratio", "two_points"]
    ratio: float | None = Field(None, gt=0, le=100_000, allow_inf_nan=False)
    p1: tuple[float, float] | None = None
    p2: tuple[float, float] | None = None
    distance_mm: float | None = Field(None, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _complete(self) -> "ScaleSpec":
        need = (self.ratio,) if self.kind == "ratio" else (self.p1, self.p2, self.distance_mm)
        if any(v is None for v in need):
            raise ValueError(f"scale kind {self.kind!r} needs " + ("ratio" if self.kind == "ratio" else "p1, p2 and distance_mm"))
        return self


class PdfConvert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: int = Field(1, ge=1, le=1000)
    scale: ScaleSpec
    confirmed: bool  # the user ticked "this scale is right"; a suggestion alone never converts

    @model_validator(mode="after")
    def _confirmed(self) -> "PdfConvert":
        if not self.confirmed:
            raise ValueError("the scale must be confirmed by the user")
        return self


@router.post("/uploads/{upload_id}/pdf", status_code=201)
def convert_upload_pdf(upload_id: str, req: PdfConvert, user: CurrentUser) -> dict:
    """Turn one page of an uploaded PDF into the upload's DXF at the confirmed scale, then answer like the DXF
    upload (inventory, issues, needs, floors) so the layer-mapping step follows. Each call makes a NEW upload (id in the answer); the PDF and floors built from earlier conversions stay as they were."""
    with session() as db:
        owned(db, UploadRow, upload_id, user.id, "unknown upload_id")
    _check_quota(user.id)  # each conversion stores a new upload, so it counts like one
    src = upload_path(upload_id)  # the PDF upload stays as uploaded; every conversion is a new upload
    if not src.is_file():
        raise HTTPException(404, "unknown upload_id")
    try:
        if not is_pdf(src):
            raise HTTPException(422, "this upload is not a PDF")
        s = req.scale
        ratio = s.ratio if s.kind == "ratio" else ratio_from_two_points(s.p1, s.p2, s.distance_mm)
        new_uid = new_id()
        path = upload_path(new_uid)
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
        side = path.with_name(path.name + ".pdfscale.json")
        side_tmp = side.with_name(f"{side.name}.tmp")
        try:
            notes = isolated(convert_pdf, src, tmp, req.page, ratio * MM_PER_PT_AT_1,
                             decode=_issues)
            scale = Issue(code="pdf_scale_applied", severity="warning", message=(
                f"PDF converted at your scale 1:{ratio:g} ({ratio * MM_PER_PT_AT_1:.4f} mm per PDF point, "
                f"{'the ratio you entered' if s.kind == 'ratio' else 'two points a known distance apart'}); "
                "every length of this plan depends on it, so wall thickness and openings are marked user provided"))
            notes = [*notes, scale]
            try:
                inventory, pre = _dxf_preflight(tmp)  # before anything is stored: a refusal leaves no upload behind
            except InputError as e:
                raise InputError(f"page {req.page} of the PDF is too complex to use: {e}") from e
            side_tmp.write_text(scale.model_dump_json(), "utf-8")
            side_tmp.replace(side)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
            side_tmp.unlink(missing_ok=True)
        with session() as db:
            name = db.get(UploadRow, upload_id).filename
        _record_upload(new_uid, user.id, name)
    except ValueError as e:  # InputError is one; so is a bad two-point scale
        raise HTTPException(422, str(e).replace(str(src), "the uploaded file")) from e
    return {"upload_id": new_uid, "kind": "dxf", "inventory": inventory, "scale_ratio": ratio,
            **pre, "issues": [*(i.model_dump(mode="json") for i in notes), *pre["issues"]]}
