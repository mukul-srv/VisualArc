"""Plan overlay: the source drawing's linework next to what the engine built from it, for one project floor.

Read-only (viewer role, like the other project reads). Both sides are in the floor's plan coordinates (mm,
the floor's own scope offset applied), so they line up. The source side is a bounded set of segments (wall
layers first); when it is cut, the response says so (`source.truncated`), never silently.
"""

import copy
import itertools
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import ezdxf
from fastapi import HTTPException
from shapely.geometry import Polygon

from api.access import owned
from api.check_status import findings, floor_check
from api.db import GenerationRow, ProjectConventionsRow, ProjectRow, session
from api.engine.adapters.dxf.reader import InputError, load_doc, resolve_scale
from api.engine.adapters.ifc.reader import is_ifc
from api.engine.canonical.model import load_canonical_dict
from api.engine.conventions import resolve
from api.engine.isolate import isolated
from api.engine.settings import DEFAULTS
from api.projects import _floor, public_router
from api.sharing import Principal
from api.storage import blob_path, upload_path


# Caches hold only derived plain data (tuples of segments, a floor dict copied on return). The ezdxf
# Document is never cached: it is large and not proven thread-safe across the threadpool. Bounds are small.
@lru_cache(maxsize=32)
def _segments(path: str, mtime: float, units, override: bool, handles, offset, ratio: float):
    """Source segments of one floor of an upload (immutable input; mtime in the key so a replaced file is
    never served stale), or None when its units cannot be resolved. Errors are not cached."""
    return isolated(_segments_child, path, units, override, handles, offset, ratio,
                    decode=lambda v: None if v is None else tuple(tuple(s) for s in v))


def _segments_child(path: str, units, override: bool, handles, offset, ratio: float):
    return segments_in_doc(load_doc(Path(path)), units, override, handles, offset, ratio)


def segments_in_doc(doc, units, override: bool, handles, offset, ratio: float = 1.0) -> tuple | None:
    """Uncached: for a caller (one draft job) that holds the Document on its own thread for a few floors."""
    k = resolve_scale(doc, units, override)
    if k is None:
        return None
    return tuple(segments_of(doc, None if handles is None else set(handles), k * ratio, offset))


def source_segments(upload_id: str, units, override: bool, scope, ratio: float = 1.0) -> tuple | None:
    """Cached `segments_of` for a floor (scope = FloorScope or None). InputError/DXFError when unreadable."""
    p = upload_path(upload_id)
    return _segments(str(p), p.stat().st_mtime if p.is_file() else 0.0, units, bool(override),
                     None if scope is None else tuple(sorted(scope.handles)),
                     (0.0, 0.0) if scope is None else tuple(scope.offset), ratio)


@lru_cache(maxsize=16)
def _canonical_floor(path: str) -> tuple[dict, dict]:
    """First floor of a stored canonical model (generations are immutable) and the model's check; a ModelTooNew is not cached."""
    canon = load_canonical_dict(Path(path).read_text("utf-8"))
    return canon["buildings"][0]["floors"][0], {"check": canon.get("check")}


def segments_of(doc, handles: set[str] | None, k: float, off: tuple[float, float]) -> list[tuple]:
    """(layer, x0, y0, x1, y1, handle) in plan mm for LINEs and the edges of LWPOLYLINEs on the floor's entities."""
    out = []
    ox, oy = off
    for e in doc.modelspace():
        if handles is not None and e.dxf.handle not in handles:
            continue
        t, layer = e.dxftype(), e.dxf.layer
        if t == "LINE":
            out.append((layer, e.dxf.start.x * k - ox, e.dxf.start.y * k - oy, e.dxf.end.x * k - ox, e.dxf.end.y * k - oy, e.dxf.handle))
        elif t == "LWPOLYLINE":
            pts = [(p.x * k - ox, p.y * k - oy) for p in e.vertices_in_wcs()]
            ring = pts + pts[:1] if e.closed else pts
            out += [(layer, a[0], a[1], b[0], b[1], e.dxf.handle) for a, b in itertools.pairwise(ring)]
    return out


def overlay_of(fl: dict, segs: list[tuple], settings) -> dict:
    """Pure: the plan overlay (source linework + model footprints) of one canonical floor dict and its
    source segments. Wall layers come first so a cut keeps the walls."""
    walls = settings.wall_layers
    segs = sorted(segs, key=lambda s: s[0].upper() not in walls)
    cap = settings.plan_overlay_max_segments
    return {
        "source": {
            "segments": [{"layer": s[0], "wall": s[0].upper() in walls, "p": [s[1], s[2], s[3], s[4]], "handle": s[5]} for s in segs[:cap]],
            "total": len(segs),
            "truncated": len(segs) > cap,
        },
        "model": {
            "walls": [{"id": w["id"], "start": w["centreline"]["start"], "end": w["centreline"]["end"], "thickness": w["thickness"]["value"],
                       "handles": [s["entity_handle"] for s in w["sources"]], "provenance": w["thickness"]["source"]} for w in fl["walls"]],
            "junctions": [j["polygon"] for j in fl["junctions"]],
            "openings": [{"id": o["id"], "kind": o["kind"], "start": o["span"]["start"], "end": o["span"]["end"], "inferred": o["width"]["source"] == "inferred",
                          "wall_id": o["wall_id"], "width": o["width"]["value"], "height": o["height"]["value"], "sill": o["sill_height"]["value"],
                          "provenance": o["width"]["source"], "handles": [s["entity_handle"] for s in o["sources"]],
                          "swing": o.get("swing") and {k: o["swing"].get(k) for k in ("hinge", "opens_toward", "side", "second_leaf", "provenance")}} for o in fl["openings"]],
            "rooms": [{"id": r["id"], "polygon": r["polygon"], "name": r["name"], "name_source": r["name_source"], "area": r["area"]["value"],
                       "label_point": list(Polygon(r["polygon"], r.get("holes") or []).representative_point().coords[0])} for r in fl.get("rooms", [])],
            "boundaries": [{"polygon": b["polygon"], "inferred": b.get("source") == "inferred"} for b in fl["boundaries"]],
        },
    }


@public_router.get("/projects/{pid}/floors/{floor_id}/plan")
def get_plan_overlay(pid: str, floor_id: str, who: Principal):
    with session() as db:
        row = owned(db, ProjectRow, pid, who, "unknown project", need="viewer")
        f = _floor(row, floor_id)
        g = db.get(GenerationRow, f["generation_id"])
        saved = db.get(ProjectConventionsRow, pid)
        if g is None or "request" not in f:
            raise HTTPException(409, "this floor has no stored source drawing (made before requests were kept)")
        prefix = g.blob_prefix
    req = f["request"]
    edits = f.get("edits", [])
    conv = req.get("conventions") or ({"preset": saved.preset, "mapping": saved.mapping} if saved else None)
    settings = DEFAULTS if conv is None else resolve(conv["preset"], conv["mapping"])
    u = f.get("underlay")
    under = None if u is None else {"url": f"/api/v1/projects/{pid}/floors/{floor_id}/underlay", "width_px": u["width_px"],
                                    "height_px": u["height_px"], "calibration": u.get("calibration")}
    try:
        fl, canon = copy.deepcopy(_canonical_floor(str(blob_path(f"{prefix}/model.canonical.json"))))
    except (OSError, ValueError, KeyError, IndexError) as e:
        raise HTTPException(409, "this floor's model data is missing or unreadable") from e
    check = {**floor_check(canon, edits), "findings": findings(canon, edits)}
    up = upload_path(req["upload_id"])
    if up.is_file() and is_ifc(up):  # IFC floors have no 2D source drawing yet (IM-09): empty overlay, not 409
        empty = {"walls": [], "junctions": [], "openings": [], "rooms": [], "boundaries": []}
        return {"floor_id": floor_id, "unit": "mm", **overlay_of(empty, [], settings), "edits": edits, "underlay": under, "check": check}
    sc = f.get("scope")
    try:
        segs = source_segments(req["upload_id"], req.get("units"), bool(req.get("units_override")),
                               None if sc is None else SimpleNamespace(handles=sc["handles"], offset=sc["offset"]),
                               (f.get("scale") or {}).get("ratio", 1.0))
    except (InputError, ezdxf.DXFError) as e:
        raise HTTPException(409, "the source drawing of this floor is missing or unreadable") from e
    if segs is None:
        raise HTTPException(409, "the source drawing's units could not be resolved")
    return {"floor_id": floor_id, "unit": "mm", **overlay_of(fl, segs, settings), "edits": edits, "underlay": under, "check": check}
