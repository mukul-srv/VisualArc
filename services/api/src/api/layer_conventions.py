"""Layer conventions API: the presets, a project's saved mapping and an upload's layer inventory.

Viewers read a project's conventions; owners and editors change them (same rules as floors).
"""

from collections import Counter
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from api.access import owned
from api.auth import CurrentUser, current_user, mutation_rate_limit
from api.db import ProjectConventionsRow, ProjectRow, UploadRow, session
from api.engine.adapters.dxf.reader import (
    USER_UNITS,
    InputError,
    load_doc,
    read_dxf,
    read_scale,
)
from api.engine.conventions import PRESETS, ROLES, known_roles, layer_roles, resolve
from api.engine.isolate import isolated
from api.engine.perceive.reading import floor_split
from api.generations import ConventionsSpec
from api.storage import upload_path

# preflight issues that mean "the user must supply this parameter"
# heights are never asked: presets fill them, tagged
_NEEDS = {"units_missing": "units", "scale_unconfirmed": "scale"}


router = APIRouter(prefix="/api/v1", dependencies=[Depends(current_user), Depends(mutation_rate_limit)])


def save_conventions(db: Session, pid: str, spec: ConventionsSpec) -> None:
    """Upsert in the caller's transaction (the caller checked editor access)."""
    row = db.get(ProjectConventionsRow, pid)
    if row is None:
        db.add(ProjectConventionsRow(project_id=pid, preset=spec.preset, mapping=spec.mapping))
    else:
        row.preset, row.mapping = spec.preset, spec.mapping


def scale_of(parameters: dict) -> dict | None:
    """{ratio, source, units} of a reading that scaled the drawing; None when the file's units stand."""
    ratio = parameters.get("scale_ratio")
    if ratio is None:
        return None
    return {"ratio": ratio["value"], "source": ratio["source"],
            "units": parameters.get("units_read", {}).get("value")}


def preflight(path, project, settings, units: str | None = None, units_override: bool = False, doc=None,
              scale_ratio: float | None = None) -> dict:
    """What the form needs from a read of the upload: issues, required params, floor candidates."""
    codes = {i.code for i in project.issues}
    candidates = []
    if "floor_split_unconfirmed" in codes:  # read_dxf already checked the units
        try:
            doc = load_doc(path) if doc is None else doc
        except InputError as e:
            raise HTTPException(422, str(e)) from e
        k, reading = read_scale(doc, settings, units, units_override, scale_ratio)
        candidates = [c.to_dict() for c in floor_split(doc, k, settings, reading).candidates]
    return {
        "scale": scale_of(project.model_dump(mode="json")["parameters"]),
        "issues": [i.model_dump(mode="json") for i in project.issues],
        "needs": sorted(v for k, v in _NEEDS.items() if k in codes),
        "floor_candidates": candidates,
    }


@router.get("/conventions")
def get_presets() -> dict:
    return {
        "roles": list(ROLES),
        "presets": [{"id": p.id, "label": p.label, "source": p.source,
                     "layers": dict(sorted(known_roles(p.settings).items()))}
                    for p in PRESETS.values()],
    }


@router.get("/projects/{pid}/conventions")
def get_project_conventions(pid: str, user: CurrentUser):
    with session() as db:
        owned(db, ProjectRow, pid, user.id, "unknown project", need="viewer")
        row = db.get(ProjectConventionsRow, pid)
        return {"preset": row.preset, "mapping": row.mapping} if row else {"preset": "aia", "mapping": {}}


@router.put("/projects/{pid}/conventions")
def put_project_conventions(pid: str, spec: ConventionsSpec, user: CurrentUser):
    with session() as db, db.begin():
        owned(db, ProjectRow, pid, user.id, "unknown project", lock=True, need="editor")
        save_conventions(db, pid, spec)
    return spec.model_dump()


@router.post("/uploads/{upload_id}/layers")
def upload_layers(upload_id: str, spec: ConventionsSpec, user: CurrentUser,
                  units: str | None = None, units_override: bool = False,
                  scale_ratio: Annotated[float | None, Query(gt=0, le=100_000, allow_inf_nan=False)] = None):
    """Every layer of the upload with its entity count and role under these conventions;
    `role: null` = unmapped (the engine will report it, never drop it silently)."""
    with session() as db:
        owned(db, UploadRow, upload_id, user.id, "unknown upload_id")
    path = upload_path(upload_id)
    if not path.is_file():
        raise HTTPException(404, "unknown upload_id")
    resolve(spec.preset, spec.mapping)  # a bad preset or mapping is refused here, before the child starts
    if units is not None and units not in USER_UNITS:
        raise HTTPException(422, f"unknown units {units!r}")
    try:
        counts, pre = isolated(_layers_read, path, spec.preset, spec.mapping, units, units_override, scale_ratio, decode=tuple)
    except InputError as e:
        raise HTTPException(422, str(e).replace(str(path), "the uploaded file")) from e
    roles = layer_roles(spec.preset, spec.mapping, sorted(counts))
    return {"layers": [{**r, "entities": counts[r["layer"]]} for r in roles], **pre}


def _layers_read(path, preset, mapping, units, units_override, scale_ratio) -> tuple[dict, dict]:
    """Child side of `upload_layers`: layer counts and the preflight under these conventions, so the form sees
    the issues the mapping resolves."""
    settings = resolve(preset, mapping)
    doc = load_doc(path, settings=settings)  # parsed once; the read and the preflight reuse it
    counts = Counter(e.dxf.layer for e in doc.modelspace())
    project = read_dxf(path, building_type="residential", settings=settings,
                       user_units=units, units_override=units_override, doc=doc, scale_ratio=scale_ratio)
    return dict(counts), preflight(path, project, settings, units, units_override, doc=doc, scale_ratio=scale_ratio)
