"""Normalise: straight edges of LINE, LWPOLYLINE and 2D POLYLINE on any layer become wall segments (mm)."""

import math
import re
from bisect import bisect_left
from collections import Counter
from itertools import pairwise

from api.engine.geometry2d.walls import Segment, rotate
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
    return [v for v, _ in _nested(insert, depth)]


def _nested(insert, depth: int, path: tuple[int, ...] = ()) -> list:
    """As `_flatten`, each with the way down to it: which INSERT of the block, which one in that, and so on."""
    out = []
    for i, v in enumerate(insert.virtual_entities()):
        if v.dxftype() == "INSERT" and depth > 1:
            out += _nested(v, depth - 1, (*path, i))
        else:
            out.append((v, path))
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


def _main_angle(lines: list[Segment], settings: Settings) -> float:
    """The direction (radians, within 45 degrees of level) most of the drawn length runs along or square to."""
    step, quarter = math.radians(settings.diagonal_angle_tol_deg), math.pi / 2
    ways = [((math.atan2(s.end[1] - s.start[1], s.end[0] - s.start[0]) + quarter / 2) % quarter - quarter / 2,
             math.dist(s.start, s.end)) for s in lines]
    drawn: Counter[int] = Counter()
    for angle, length in ways:
        drawn[round(angle / step)] += length
    main = max(drawn, key=lambda k: (drawn[k], -abs(k), k), default=0)
    if not main:
        return 0.0
    near = [(a, n * n) for a, n in ways if abs(a - main * step) <= step]  # noise turns a long line the least
    return sum(a * w for a, w in near) / sum(w for _, w in near)


def steady(entities, mm, settings: Settings):
    """`mm` without the coordinate noise of the file: the x of the upright edges (and the y of the level ones) within
    `coordinate_noise_mm` of each other become one value, the commonest (else the middle one), so walls that meet
    share their corners again. Whatever lies on such a line is put on it too; nothing else moves. In a plan with
    noise these values are whole multiples of 2^-20 mm (under a millionth), so that the centre line and thickness of
    a wall give its faces back exactly: a face off by the last digit leaves a hairline round every room.
    A turned plan is steadied in its own frame.
    shortcut: one frame per plan, a wing at another angle keeps its noise; add a frame per direction if one is met."""
    noise = settings.coordinate_noise_mm
    drawn = [s for e in entities for s in (edges(e, mm, settings) or ((), 0))[0]]
    angle = _main_angle(drawn, settings)
    turn = (lambda p, a: rotate(p, a)) if angle else (lambda p, a: p)
    seen: tuple[list[float], list[float]] = ([], [])
    for s in drawn:
        a, b = turn(s.start, -angle), turn(s.end, -angle)
        for axis in (0, 1):
            if abs(b[axis] - a[axis]) <= noise < abs(b[1 - axis] - a[1 - axis]):
                seen[axis].extend((a[axis], b[axis]))
    lines: list[list[float]] = []  # per axis: the one value of each group, in order
    spread = 0.0
    for values in seen:
        groups: list[list[float]] = []
        for v in sorted(values):
            if groups and v - groups[-1][0] <= noise:
                groups[-1].append(v)
            else:
                groups.append([v])
        lines.append([Counter([g[len(g) // 2], *g]).most_common(1)[0][0] for g in groups])
        spread = max([spread, *(g[-1] - g[0] for g in groups)])
    if angle and spread <= settings.tolerance_mm / 1000:  # turned exactly: the turned rules take round-off as it is
        return mm
    if spread:
        lines = [[round(v * 2**20) / 2**20 for v in values] for values in lines]

    def on_line(v: float, axis: int) -> float:
        i = bisect_left(lines[axis], v)
        near = min(lines[axis][max(i - 1, 0):i + 1], key=lambda x: abs(x - v), default=v)
        return near if abs(near - v) <= noise else v

    def steadied(p) -> tuple[float, float]:
        x, y = turn(mm(p), -angle)
        return turn((on_line(x, 0), on_line(y, 1)), angle)

    return steadied
