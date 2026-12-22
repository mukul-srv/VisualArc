"""Normalise: straight edges of LINE, LWPOLYLINE and 2D POLYLINE on any layer become wall segments (mm)."""

import re
from itertools import pairwise

from api.engine.geometry2d.walls import Segment
from api.engine.settings import Settings


def _wcs_xy(e) -> list[tuple[float, float]]:
    """LWPOLYLINE vertices in world XY (applies OCS extrusion and elevation)."""
    return [(v.x, v.y) for v in e.vertices_in_wcs()]


def _poly(e) -> tuple[list[tuple[float, float]], list[float], bool]:
    """World XY vertices, bulges and closed flag of an LWPOLYLINE or a 2D POLYLINE."""
    if e.dxftype() == "LWPOLYLINE":
        return _wcs_xy(e), [b for *_, b in e.get_points("xyb")], bool(e.closed)
    return [(p.x, p.y) for p in e.points_in_wcs()], [v.dxf.bulge for v in e.vertices], bool(e.is_closed)


def _flatten(insert, depth: int) -> list:
    """The virtual entities of an INSERT with nested INSERTs expanded too (depth bounded by `_check_blocks`)."""
    out = []
    for v in insert.virtual_entities():
        if v.dxftype() == "INSERT" and depth > 1:
            out += _flatten(v, depth - 1)
        else:
            out.append(v)
    return out


def floor_prefixes(entities, settings: Settings) -> set[str]:
    return {m.group(1).upper() for e in entities
            if (m := re.match(settings.floor_prefix_pattern, e.dxf.layer, re.IGNORECASE))}


def edges(e, mm, settings: Settings) -> tuple[list[Segment], int] | None:
    """(straight edges, curved edges left out) of an entity, or None when it is not readable as plan lines
    (another type, a 3D or fitted polyline, tilted out of the plan): the reader reports those as before."""
    kind = e.dxftype()
    if kind == "LINE":
        return [Segment(e.dxf.handle, e.dxf.layer, mm(e.dxf.start), mm(e.dxf.end))], 0
    if kind not in ("LWPOLYLINE", "POLYLINE") or (kind == "POLYLINE" and (not e.is_2d_polyline or e.dxf.flags & (2 | 4))):
        return None
    if max(abs(e.dxf.extrusion[0]), abs(e.dxf.extrusion[1])) > settings.extrusion_tolerance:
        return None
    xy, bulges, closed = _poly(e)
    pts = [mm(p) for p in xy]
    ring = pts + pts[:1] if closed else pts
    out = [Segment(e.dxf.handle, e.dxf.layer, a, b) for i, (a, b) in enumerate(pairwise(ring)) if not bulges[i]]
    return out, max(len(ring) - 1, 0) - len(out)
