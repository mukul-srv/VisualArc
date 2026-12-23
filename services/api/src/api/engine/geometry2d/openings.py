"""Openings (ADR-002 Option B): door/window markers filling wall gaps.

Input: A-WALL segments and validated opening markers, in mm. Steps (ADR-002 §3-§6):
jamb lines coinciding with marker edges are removed before `pair_walls`; gaps
between consecutive collinear walls are found after pairing; a marker that exactly
fills one gap is an opening as drawn; walls joined by such gaps merge into one host wall.
A drawn marker that does not fit is given its best reading (`_repair`): the wall lines are
measured and stay, the marker gives way. That opening is `inferred` and a warning says what
was assumed; a marker with no reading is not built and a warning says so.
"""

import math
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from shapely.affinity import rotate as rotated
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from shapely.strtree import STRtree

from api.engine.canonical.model import (
    Issue,
    LineGeometry,
    Measured,
    Opening,
    OpeningDetail,
    Point2,
    SourceRef,
    Swing,
)
from api.engine.geom import axis_of
from api.engine.geometry2d.walls import (
    JunctionPiece,
    PairedWall,
    Segment,
    _axial,
    find_junctions,
    pair_walls,
    rotate,
    skewed_groups,
    wall_order,
)
from api.engine.settings import DEFAULTS, Settings

Rect = tuple[float, float, float, float]  # x0, y0, x1, y1


@dataclass(frozen=True)
class Marker:
    kind: str  # "door" | "window": the layer is the kind (ADR-002 §1); "opening": an open passage
    ref: SourceRef
    rect: Rect
    inferred: bool = False  # made from an unmarked gap (kind by rule), not drawn
    quad: tuple[Point2, ...] | None = None  # a turned (diagonal) marker's 4 corners; `rect` is then their bounding box
    pane: bool = False  # one of the flat panes of a window on a curved wall; the panes share the handle
    guessed: bool = False  # the outline is an assumption (a bad outline or a slightly turned one read as a rectangle)
    placed: bool = False  # put onto a gap or wall by `_repair`: the position is an assumption

    def edges(self, axis: str | None = None) -> list[tuple[Point2, Point2]]:
        """All 4 edges, or only those perpendicular to a host running along `axis`."""
        x0, y0, x1, y1 = self.rect
        across_h = [((x0, y0), (x0, y1)), ((x1, y0), (x1, y1))]  # vertical edges
        across_v = [((x0, y0), (x1, y0)), ((x0, y1), (x1, y1))]  # horizontal edges
        if axis is None:
            return across_h + across_v
        return across_h if axis == "h" else across_v


def marker_rect(pts: list[Point2], tol: float) -> Rect | None:
    """Exactly 4 distinct vertices, edges alternately horizontal/vertical, else None."""
    if len(pts) != 4 or any(
        math.dist(a, b) <= tol for i, a in enumerate(pts) for b in pts[i + 1 :]
    ):
        return None
    axes = []
    for a, b in zip(pts, pts[1:] + pts[:1], strict=True):
        i = axis_of(a, b, tol)
        if i is None:
            return None
        axes.append("hv"[i])
    if axes not in (["h", "v"] * 2, ["v", "h"] * 2):
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def marker_quad(pts: list[Point2], tol: float) -> tuple[Point2, ...] | None:
    """Exactly 4 distinct vertices forming a rectangle (right angles within `tol` mm over the edge) that is
    NOT axis-aligned (those are `marker_rect`'s), else None."""
    if len(pts) != 4 or any(math.dist(a, b) <= tol for i, a in enumerate(pts) for b in pts[i + 1 :]):
        return None
    e = [(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:] + pts[:1], strict=True)]
    for u, v in zip(e, e[1:] + e[:1], strict=True):
        if abs(u[0] * v[0] + u[1] * v[1]) > tol * max(math.hypot(*u), math.hypot(*v)):
            return None
    return tuple(pts)


def bounding_marker(pts: list[Point2], settings: Settings) -> tuple[Rect, tuple[Point2, ...] | None] | None:
    """(rect, quad) of the smallest rectangle around the vertices with a side along one of the outline's edges
    (equal areas: along the axes, then along the longest edge); None when it has no usable area."""
    best = None
    for a, b in zip(pts, pts[1:] + pts[:1], strict=True):
        if (length := math.dist(a, b)) <= settings.diagonal_tol_mm:
            continue
        angle = math.atan2(b[1] - a[1], b[0] - a[0])
        off = abs((angle + math.pi / 4) % (math.pi / 2) - math.pi / 4)
        if off <= math.radians(settings.diagonal_angle_tol_deg) or not settings.diagonal_walls:
            angle = off = 0.0
        x0, y0, x1, y1 = box_ = _bbox([rotate(p, -angle) for p in pts]) if angle else _bbox(pts)
        if min(x1 - x0, y1 - y0) <= settings.diagonal_tol_mm:
            return None
        key = (round((x1 - x0) * (y1 - y0)), angle != 0.0, -length)
        if best is None or key < best[0]:
            best = key, angle, box_
    if best is None:
        return None
    _, angle, (x0, y0, x1, y1) = best
    if not angle:
        return (x0, y0, x1, y1), None
    quad = tuple(rotate(p, angle) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)))
    return _bbox(quad), quad


def _bbox(pts) -> Rect:
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def on_marker_boundary(p: Point2, markers: list[Marker], tol: float) -> bool:
    return any(box(*m.rect).exterior.distance(Point(p)) <= tol for m in markers)


def _coincide(s: Segment, edge: tuple[Point2, Point2], tol: float) -> bool:
    a, b = edge
    return (math.dist(s.start, a) <= tol and math.dist(s.end, b) <= tol) or (
        math.dist(s.start, b) <= tol and math.dist(s.end, a) <= tol
    )


def _on(s: Segment, edge: tuple[Point2, Point2], tol: float) -> bool:
    """The segment lies on the edge, inside its length (the whole of it, or a piece of a line drawn in several)."""
    (ax, ay), (bx, by) = edge
    length = math.dist(*edge)
    ux, uy = (bx - ax) / length, (by - ay) / length
    return all(abs((y - ay) * ux - (x - ax) * uy) <= tol and -tol <= (x - ax) * ux + (y - ay) * uy <= length + tol
               for x, y in (s.start, s.end))


def _rank(m: Marker) -> tuple:
    """The order markers are read in, from the drawing's geometry and not from the order it was drawn in: the longer
    first, then a door (a room needs one), then by place."""
    x0, y0, x1, y1 = m.rect
    a, b, c = m.quad[:3] if m.quad else ((x0, y0), (x1, y0), (x1, y1))
    return -round(max(math.dist(a, b), math.dist(b, c)), 3), m.kind != "door", m.rect


def _geom(w: PairedWall) -> tuple[str, float, float, float]:
    """(axis, centreline coordinate, lo, hi), same axis test as PairedWall.rect."""
    (x0, y0), (x1, y1) = w.start, w.end
    return ("h", y0, x0, x1) if y0 == y1 else ("v", x0, y0, y1)


def _box(axis: str, lo: float, hi: float, c0: float, c1: float) -> Polygon:
    return box(lo, c0, hi, c1) if axis == "h" else box(c0, lo, c1, hi)


def _sides(r: Rect, axis: str) -> tuple[float, float, float, float]:
    """(lo, hi) along `axis` and (lo, hi) across it."""
    return (r[0], r[2], r[1], r[3]) if axis == "h" else (r[1], r[3], r[0], r[2])


def _side_rect(axis: str, lo: float, hi: float, c0: float, c1: float) -> Rect:
    return (lo, c0, hi, c1) if axis == "h" else (c0, lo, c1, hi)


def _within(r: Rect, outer: Rect, tol: float) -> bool:
    return (r[0] >= outer[0] - tol and r[1] >= outer[1] - tol and r[2] <= outer[2] + tol and r[3] <= outer[3] + tol)


def _faces_of(w: PairedWall) -> tuple[float, float]:
    c = _geom(w)[1]
    return c - w.thickness / 2, c + w.thickness / 2


def _refs(walls) -> list[SourceRef]:
    return [s.ref for w in walls for s in w.sources]


@dataclass(frozen=True, eq=False)
class _Gap:
    a: PairedWall  # lower-coordinate flanking wall
    b: PairedWall
    axis: str
    lo: float
    hi: float
    host_ok: bool  # equal centreline and thickness (ADR-002 §4.2)
    region: Polygon


def _touches(r: Polygon, other: Polygon, tol: float) -> bool:
    inter = r.intersection(other)
    return inter.area > tol or inter.length > tol


def _crossed(axis: str, lo: float, hi: float, c0: float, c1: float, across: Sequence[Polygon], tol: float) -> bool:
    """A wall of another direction runs through or up to the space. One that lies wholly inside it is no wall but the
    space's own jambs paired up."""
    space = _box(axis, lo + tol, hi - tol, c0 - 2 * tol, c1 + 2 * tol)
    whole = _box(axis, lo - 2 * tol, hi + 2 * tol, c0 - 2 * tol, c1 + 2 * tol)
    return any(p.intersects(space) and p.intersection(space).area > tol and not whole.covers(p) for p in across)


def _gaps(walls: list[PairedWall], tol: float, host_tol: float | None = None, across: Sequence[Polygon] = ()) -> list[_Gap]:
    """Spaces between consecutive collinear walls (ADR-002 §4.2, §4.4).

    A space touched by any other wall rectangle (a perpendicular wall at a T or
    cross, or a wall in between) is junction/wall space, not a gap (§4.4).
    Collinear neighbours with different thickness/centreline are kept with
    host_ok=False so a marker there reports opening_host_mismatch. Pieces of one wall whose centreline or
    thickness differ by at most `host_tol` (default `tol`; drawing rounding, not two walls) have one host.
    `across`: the walls of other directions, which are not in `walls`.
    """
    host_tol = tol if host_tol is None else host_tol
    rects = {id(w): w.rect() for w in walls}
    gaps = []
    for wa in walls:
        ax, ca, _, hi_a = _geom(wa)
        for wb in walls:
            bx, cb, lo_b, _ = _geom(wb)
            if bx != ax or wb is wa or lo_b - hi_a <= tol:
                continue
            ha, hb = wa.thickness / 2, wb.thickness / 2
            c0, c1 = max(ca - ha, cb - hb), min(ca + ha, cb + hb)
            if c1 - c0 <= tol:
                continue
            strip = _box(ax, hi_a, lo_b, c0, c1)
            if any(
                _touches(rects[id(w)], strip, tol)
                for w in walls
                if w is not wa and w is not wb
            ) or (across and _crossed(ax, hi_a, lo_b, c0, c1, across, tol)):
                continue
            host_ok = abs(ca - cb) <= host_tol and abs(wa.thickness - wb.thickness) <= host_tol
            region = (
                strip
                if host_ok
                else _box(ax, hi_a, lo_b, min(ca - ha, cb - hb), max(ca + ha, cb + hb))
            )
            gaps.append(_Gap(wa, wb, ax, hi_a, lo_b, host_ok, region))
    return gaps


def _caps(w: PairedWall) -> tuple[tuple[Point2, Point2], tuple[Point2, Point2]]:
    ax, c, lo, hi = _geom(w)
    h = w.thickness / 2
    if ax == "h":
        return ((lo, c - h), (lo, c + h)), ((hi, c - h), (hi, c + h))
    return ((c - h, lo), (c + h, lo)), ((c - h, hi), (c + h, hi))


def _plugs(
    walls: list[PairedWall], pair_in: list[Segment], markers: list[Marker], tol: float
) -> list[tuple[PairedWall, _Gap, bool]]:
    """Walls whose two faces are the facing end caps of two flanking collinear equal walls: (wall, the gap it
    closes, solid). They are the outline of an opening, not a wall, unless the drawing shows wall there: another
    wall runs into it (a crossing drawn in pieces), or a face line crosses the gap and no marker lies on it."""
    out = []
    pairs = []  # (wa, wb, end cap of wa, start cap of wb): collinear, equal, a gap apart; independent of p
    for wa in walls:
        for wb in walls:
            if wa is wb:
                continue
            (ax, ca, _, hi_a), (bx, cb, lo_b, _) = _geom(wa), _geom(wb)
            if ax == bx and abs(ca - cb) <= tol and abs(wa.thickness - wb.thickness) <= tol and lo_b - hi_a > tol:
                pairs.append((wa, wb, _caps(wa)[1], _caps(wb)[0]))

    def closes(p: PairedWall, end_a, start_b) -> bool:
        s1, s2 = p.sources[:2]
        return (_on(s1, end_a, tol) and _on(s2, start_b, tol)) or (_on(s2, end_a, tol) and _on(s1, start_b, tol))

    for p in walls:
        for wa, wb, end_a, start_b in pairs:
            if _geom(p)[0] == _geom(wa)[0]:  # jambs run across the wall
                continue
            if closes(p, end_a, start_b):
                ax, _, _, lo = _geom(wa)
                hi = _geom(wb)[2]
                g = _Gap(wa, wb, ax, lo, hi, True, _box(ax, lo, hi, *_faces_of(wa)))
                solid = any(_touches(w.rect(), g.region, tol) for w in walls
                            if w not in (p, wa, wb) and not closes(w, end_a, start_b)) or (
                    bool(_faces(g, pair_in, tol))
                    and not any(box(*m.rect).intersection(g.region).area > tol for m in markers))
                out.append((p, g, solid))
    return out


def _facing_jambs(segments: list[Segment], axis: str, settings: Settings, tol: float, free) -> list[tuple[set[int], Rect]]:
    """The lines that close the ends of two wall pieces facing each other on one line along `axis`, and the space
    between them: the sides of an opening, never the faces of a wall. A wall's two face lines end together there, on
    one side of the space one of them is at least as long as they are apart, and `free(space)` says no other line touches the space."""
    thk_max, widest = settings.wall_thickness_max_mm, settings.bridged_opening_width_mm[1]
    axial = [(i, a) for i, s in enumerate(segments) if (a := _axial(s, tol))]
    sides = sorted(((a.c, i) for i, a in axial if a.axis != axis and a.hi - a.lo <= thk_max + tol))
    at = [c for c, _ in sides]
    ends: tuple[list, list] = ([], [])  # (where, face, face, longer than thick, the lines closing it): of a wall before a gap, after one
    for n in (0, 1):
        tips = sorted((a.lo if n else a.hi, a.c, a.hi - a.lo) for _, a in axial if a.axis == axis)
        for j, (x, c, length) in enumerate(tips):
            for x2, c2, length2 in tips[j + 1 :]:
                if x2 - x > tol:
                    break
                if not settings.wall_thickness_min_mm - tol <= abs(c2 - c) <= thk_max + tol:
                    continue
                c0, c1 = min(c, c2), max(c, c2)
                cap = ((x, c0), (x, c1)) if axis == "h" else ((c0, x), (c1, x))
                ends[n].append((x, c0, c1, max(length, length2) >= c1 - c0 - tol, {i for _, i in sides[bisect_left(at, x - tol) : bisect_right(at, x + tol)]
                                            if _on(segments[i], cap, tol)}))
    out = []
    for x, c0, c1, long, own in ends[0]:
        for x2, d0, d1, long2, own2 in ends[1]:
            if (
                (own or own2) and (long or long2) and tol < x2 - x <= widest and abs(c0 - d0) <= tol and abs(c1 - d1) <= tol
                and free(_box(axis, x + 2 * tol, x2 - 2 * tol, c0 - tol, c1 + tol))
            ):
                out.append((own | own2, _side_rect(axis, x, x2, c0, c1)))
    return out


def _faces(g: _Gap, segments: list[Segment], tol: float) -> list[Segment]:
    """The wall lines that run on across the gap on one of its face lines."""
    c, t = _geom(g.a)[1], g.a.thickness
    return [
        s for s in segments
        if (a := _axial(s, tol)) and a.axis == g.axis
        and min(abs(a.c - c + t / 2), abs(a.c - c - t / 2)) <= tol
        and min(a.hi, g.hi) - max(a.lo, g.lo) > tol
    ]


@dataclass
class _Assoc:
    result: str  # multi | host | material | none | mismatch | match | wall (placed on a wall that runs through)
    gaps: list[_Gap] = field(default_factory=list)
    deltas: list[float] = field(default_factory=list)
    wall: PairedWall | None = None


def _associate(m: Marker, gaps: list[_Gap], walls, tol: float) -> _Assoc:
    r = box(*m.rect)
    hits = [g for g in gaps if r.intersection(g.region).area > tol]
    if m.placed:
        if g := next((g for g in hits if _within(m.rect, g.region.bounds, tol)), None):
            return _Assoc("match", [g])
        if w := next((w for w in walls if _within(m.rect, w.rect().bounds, tol)), None):
            return _Assoc("wall", wall=w)
    if len(hits) >= 2:
        return _Assoc("multi", hits)
    if hits and not hits[0].host_ok:
        return _Assoc("host", hits)
    if any(r.intersection(w.rect()).area > tol for w in walls):
        return _Assoc("material", hits)
    if not hits:
        return _Assoc("none")
    deltas = [a - b for a, b in zip(m.rect, hits[0].region.bounds, strict=True)]
    if any(abs(d) > tol for d in deltas):
        return _Assoc("mismatch", hits, deltas)
    return _Assoc("match", hits)


@dataclass(frozen=True)
class FoundOpening:
    kind: str
    wall_id: str
    axis: str
    c: float  # host centreline coordinate
    lo: float
    hi: float
    offset: float
    marker: Marker
    jambs: tuple[Segment, ...]
    ends: tuple[Point2, Point2] | None = None  # diagonal host: the span's ends in the plan (axis/c/lo/hi are local)
    in_wall: bool = False  # set into a wall whose lines run through: there is no gap in the wall lines to close


@dataclass
class Resolution:
    walls: list[PairedWall]
    junctions: list[JunctionPiece]
    openings: list[FoundOpening]
    segments: list[Segment]  # the wall segments that went into pairing
    issues: list[Issue]
    unmarked: list = field(default_factory=list)  # gaps with no marker at all and nothing across them
    closures: list = field(default_factory=list)  # marker edges that close wall-line loops (for junctions)
    junction_issues: list = field(default_factory=list)  # kept apart so lanes can be re-joined
    fills: list = field(default_factory=list)  # the face lines of gap space beside its openings that was taken as wall


def _analyse(segments, markers, consumed, dropped, settings, across=()):
    tol = settings.tolerance_mm
    pair_in = [s for i, s in enumerate(segments) if i not in consumed and i not in dropped]
    walls, issues = pair_walls(pair_in, settings, [m.rect for m in markers])
    gaps = _gaps(walls, tol, settings.diagonal_tol_mm, across)
    assoc = [_associate(m, gaps, walls, tol) for m in markers]
    confirmed = {
        i
        for i in consumed
        for m, a in zip(markers, assoc, strict=True)
        if a.result == "match"
        and any(_coincide(segments[i], e, tol) for e in m.edges(a.gaps[0].axis))
    }
    return pair_in, walls, issues, gaps, assoc, confirmed


def cut_walls_at_markers(
    segments: list[Segment], markers: list[Marker], settings: Settings = DEFAULTS
) -> tuple[list[Segment], list[Issue]]:
    """A marker lying exactly across a solid wall (its two edges along the wall are the wall's two
    face lines, which run on past both of its ends) cuts the wall there: each face line is split at the
    marker bounds, leaving the gap the marker then fills. Reported as a warning with the wall that was cut.
    A marker that only partly overlaps the wall, sits off the faces, or is at a wall end is left alone
    (the usual issues apply), and so are two lines shorter than they are apart: the jambs of a gap, not the faces
    of a wall. Nothing else is changed. A `guessed` marker (one put back `as_built`) needs no cut: it is placed again,
    and a `placed` one lies in the wall as it is."""
    tol, issues, segs = settings.tolerance_mm, [], list(segments)
    thk_min, thk_max = settings.wall_thickness_min_mm, settings.wall_thickness_max_mm
    for m in sorted((m for m in markers if not (m.guessed or m.placed)), key=_rank):
        x0, y0, x1, y1 = m.rect
        hits = []
        for axis, (c0, c1), (lo, hi) in (("h", (y0, y1), (x0, x1)), ("v", (x0, x1), (y0, y1))):
            if not thk_min - tol <= c1 - c0 <= thk_max + tol:
                continue
            faces = [
                [
                    i
                    for i, s in enumerate(segs)
                    if (a := _axial(s, tol))
                    and a.axis == axis
                    and abs(a.c - c) <= tol
                    and a.lo < lo - tol
                    and a.hi > hi + tol
                    and a.hi - a.lo >= c1 - c0
                ]
                for c in (c0, c1)
            ]
            if all(len(f) == 1 for f in faces):
                inner = [  # a cavity or lined wall: the lines between the faces are cut as well
                    i for i, s in enumerate(segs)
                    if (a := _axial(s, tol)) and a.axis == axis and c0 + tol < a.c < c1 - tol
                    and a.lo < lo - tol and a.hi > hi + tol
                ]
                hits.append((axis, lo, hi, [f[0] for f in faces] + inner))
        if len(hits) != 1:  # none, or a square marker that could cut either way: not guessed
            continue
        axis, lo, hi, idx = hits[0]
        cut = []
        for i in idx:
            s, a = segs[i], _axial(segs[i], tol)
            pieces = [(a.lo, lo), (hi, a.hi)]
            cut.append((i, [
                Segment(s.handle, s.layer, (p, a.c) if axis == "h" else (a.c, p),
                        (q, a.c) if axis == "h" else (a.c, q))
                for p, q in pieces
            ]))
        faces_cut = [segs[i] for i in idx[:2]]
        for i, pieces in sorted(cut, reverse=True):
            segs[i : i + 1] = pieces
        issues.append(
            Issue(
                code="opening_cut_into_wall",
                severity="warning",
                message=f"{m.kind} marker {m.ref.entity_handle} lies across solid wall "
                f"(faces {faces_cut[0].handle}, {faces_cut[1].handle}); the wall was cut at the "
                "marker bounds and the opening made from it",
                sources=[m.ref, *(s.ref for s in faces_cut)],
            )
        )
    return segs, issues


@dataclass
class _State:
    """The wall lines paired around the current markers."""
    pair_in: list[Segment]
    walls: list[PairedWall]
    issues: list[Issue]
    gaps: list[_Gap]
    assoc: list[_Assoc]
    jambs: set[int]  # indices of the segments that are opening outlines, not wall faces
    dropped: set[int]  # those of them that would pair into a false wall in a gap
    plugs: dict[tuple, Issue]
    across: Sequence[Polygon] = ()  # the walls of other directions


def _settle(segments: list[Segment], markers: list[Marker], settings: Settings, before: _State | None = None,
            across: Sequence[Polygon] = ()) -> _State:
    """§3: consume segments on any marker edge, then keep only the jambs of markers that fill a gap (edges
    perpendicular to the host); shrinks to a fixpoint. Jamb pairs that would wall a gap up are taken out as well."""
    tol = settings.tolerance_mm
    dropped, plugs = (set(before.dropped), dict(before.plugs)) if before else (set(), {})
    across = before.across if before else across
    tree = STRtree([LineString([s.start, s.end]) for s in segments])
    jambs = set() if before else {i for axis in "hv" for own, _ in _facing_jambs(
        segments, axis, settings, tol, lambda space: not len(tree.query(space, predicate="intersects"))) for i in own}
    while True:
        consumed = _on_edges(segments, markers, tol)
        while True:
            pair_in, walls, issues, gaps, assoc, confirmed = _analyse(segments, markers, consumed, dropped, settings, across)
            if confirmed == consumed:
                break
            consumed = confirmed
        more = set(jambs)
        for p, g, solid in _plugs(walls, pair_in, markers, tol):
            s1, s2 = p.sources[:2]
            plugs[s1.handle, s2.handle, g.lo] = Issue(
                code="gap_closed_by_jamb_pair", severity="warning",
                message=f"jamb lines {s1.handle} and {s2.handle} close the {p.thickness:g} mm gap "
                f"{g.lo:g}..{g.hi:g} between two walls on one line; " + (
                    "wall lines cross it or run into it, so it was kept as solid wall. Mark an opening there if it is one"
                    if solid else
                    "read as the sides of an opening, not as a wall. Draw the wall lines through if it is solid"),
                sources=_refs([p, g.a, g.b]))
            if not solid:
                caps = (_caps(g.a)[1], _caps(g.b)[0])
                more |= {i for i, s in enumerate(segments) if any(_on(s, e, tol) for e in caps)}
        if more <= dropped:
            return _State(pair_in, walls, issues, gaps, assoc, consumed | dropped, dropped, plugs, across)
        dropped |= more


def _host(g: _Gap, rect: Rect, tol: float) -> PairedWall:
    """The wall of a gap between two differing walls that an opening there belongs to: the one whose faces the
    marker's edges match, else the longer."""
    faces = _sides(rect, g.axis)[2:]
    fits = [w for w in (g.a, g.b) if all(abs(p - q) <= tol for p, q in zip(faces, _faces_of(w), strict=True))]
    return fits[0] if len(fits) == 1 else max((g.a, g.b), key=lambda w: _geom(w)[3] - _geom(w)[2])


def _slipped(g: _Gap, settings: Settings) -> bool:
    """The walls either side are one wall drawn with a slip: line and thickness differ by no more than that."""
    return max(abs(_geom(g.a)[1] - _geom(g.b)[1]), abs(g.a.thickness - g.b.thickness)) <= settings.heal_gap_max_mm


def _claimed_gaps(rect: Rect, gaps: list[_Gap], tol: float) -> list[_Gap]:
    """The gaps on one line that a marker outline stands for: it covers half of the gap, or half of it lies there
    (a marker standing across the line must cover half of the gap)."""
    by_axis: dict[str, list[tuple[float, _Gap]]] = {}
    for g in gaps:
        lo, hi, c0, c1 = _sides(rect, g.axis)
        over = min(hi, g.hi) - max(lo, g.lo)
        area = box(*rect).intersection(g.region).area if over > tol else 0.0
        f0, f1 = _sides(g.region.bounds, g.axis)[2:]
        along = hi - lo >= c1 - c0 - tol or c1 - c0 <= f1 - f0 + tol
        need = min(hi - lo, g.hi - g.lo) if along else g.hi - g.lo
        if area > tol and over >= need / 2 - tol:
            by_axis.setdefault(g.axis, []).append((area, g))
    best = max(by_axis.values(), key=lambda hits: sum(a for a, _ in hits), default=[])
    return sorted((g for _, g in best), key=lambda g: g.lo)


def _wall_under(rect: Rect, walls: list[PairedWall], tol: float) -> PairedWall | None:
    """The one wall a marker outline lies along; None when there is none or two are as likely."""
    hits = []
    for w in walls:
        area = box(*rect).intersection(w.rect()).area
        ax, _, wlo, whi = _geom(w)
        lo, hi, c0, c1 = _sides(rect, ax)
        if area > tol and (hi - lo >= c1 - c0 - tol or c1 - c0 <= w.thickness + tol):
            hits.append((area, (min(hi, whi) - max(lo, wlo)) / (hi - lo), w))
    hits.sort(key=lambda h: -h[0])
    if not hits or (len(hits) > 1 and hits[0][1] <= 0.5 + 1e-6):
        return None
    return hits[0][2]


def _nearby(rect: Rect, gaps: list[_Gap], walls: list[PairedWall], settings: Settings) -> Rect | None:
    """The outline moved square onto the one wall line parallel to it within `opening_marker_reach_mm`; None when
    there is no such line or more than one."""
    tol, lines = settings.tolerance_mm, []  # lines: [axis, face, face, overlap along the wall, its faces]
    for axis in "hv":
        lo, hi, c0, c1 = _sides(rect, axis)
        if hi - lo < c1 - c0 - tol:
            continue
        for r, ax in [(g.region.bounds, g.axis) for g in gaps] + [(w.rect().bounds, _geom(w)[0]) for w in walls]:
            a, b, f0, f1 = _sides(r, axis)
            over = min(hi, b) - max(lo, a)
            if ax != axis or over <= 2 * settings.opening_frame_width_mm or max(f0 - c1, c0 - f1) > settings.opening_marker_reach_mm:
                continue
            line = next((x for x in lines if x[0] == axis and min(x[2], f1) - max(x[1], f0) > tol), None)
            if line is None:
                lines.append([axis, f0, f1, over, (f0, f1)])
            else:
                line[1], line[2] = min(line[1], f0), max(line[2], f1)
                if over > line[3]:
                    line[3:] = over, (f0, f1)
    if len(lines) != 1:
        return None
    axis, *_, faces = lines[0]
    return _side_rect(axis, *_sides(rect, axis)[:2], *faces)


def _end_on(rect: Rect, st: _State, settings: Settings) -> bool:
    """A long outline whose short end stands against a wall or gap running across it: how an open door leaf is drawn."""
    axis = "h" if rect[2] - rect[0] >= rect[3] - rect[1] else "v"
    lo, hi, c0, c1 = _sides(rect, axis)
    ends = [LineString([(x, c0), (x, c1)] if axis == "h" else [(c0, x), (c1, x)]) for x in (lo, hi)]
    lines = [*(w.rect() for w in st.walls if _geom(w)[0] != axis), *(g.region for g in st.gaps if g.axis != axis), *st.across]
    return any(e.distance(p) <= settings.heal_gap_max_mm for e in ends for p in lines)


def _name(m: Marker) -> str:
    return f"{m.kind} marker {m.ref.entity_handle}"


def _repair(
    markers: list[Marker], st: _State, segments: list[Segment], settings: Settings
) -> tuple[list[Marker], list[tuple[list[Marker], Issue]], list[Marker]] | None:
    """The best reading of the drawn markers that do not each fill one gap exactly: (markers with those replaced
    by `placed` ones, [(the markers a note is about, the note)], the markers with no reading). The walls are measured
    and stay: a marker is moved to the wall, never the other way. None = every drawn marker fits.
    `inferred` markers are our own proposals, so they stay strict and give way to drawn ones."""
    tol, slip = settings.tolerance_mm, settings.heal_gap_max_mm
    least = 2 * settings.opening_frame_width_mm  # no opening is narrower than its two frame sides
    faces = {id(g): [s for s in _faces(g, st.pair_in, tol) if not _frames(s, g, segments, tol)]
             for a in st.assoc for g in a.gaps if g.host_ok}
    crowd = Counter(id(g) for a in st.assoc for g in a.gaps)

    def exact(m: Marker, a: _Assoc) -> bool:
        return a.result == "match" and not m.placed and not faces.get(id(a.gaps[0]))

    if all(m.inferred or m.placed or (exact(m, a) and crowd[id(a.gaps[0])] == 1)
           for m, a in zip(markers, st.assoc, strict=True)):
        return None

    def covered(g: _Gap) -> float:
        spans = [_sides(m.rect, g.axis)[:2] for m in markers
                 if not m.inferred and box(*m.rect).intersection(g.region).area > tol]
        return unary_union([box(max(a, g.lo), 0, min(b, g.hi), 1) for a, b in spans]).area if spans else 0.0

    # a space wider than an opening can be is no gap for a small marker that happens to lie in it
    gaps = [g for g in st.gaps if g.hi - g.lo <= settings.bridged_opening_width_mm[1] or covered(g) >= (g.hi - g.lo) / 2]

    outline: dict[int, Rect] = {}  # marker index -> its outline, moved onto the wall line when it lay beside it
    claims: dict[int, list[int]] = {}  # id(gap) -> marker indices
    mine: dict[int, list[_Gap]] = {}
    on_wall: list[tuple[int, PairedWall]] = []
    taken: list[tuple[str, float, float, float, int]] = []  # openings so far: (axis, centreline, lo, hi, marker)
    lost: list[int] = []
    leaves: list[int] = []
    for k, (m, a) in enumerate(zip(markers, st.assoc, strict=True)):
        if m.placed:
            w = a.wall or (a.gaps and _host(a.gaps[0], m.rect, settings.diagonal_tol_mm))
            if w:
                taken.append((*_geom(w)[:2], *_sides(m.rect, _geom(w)[0])[:2], k))
        if m.inferred or m.placed:
            continue
        for rect in (m.rect, _nearby(m.rect, gaps, st.walls, settings)):
            if rect is None:
                continue
            if rect != m.rect and _end_on(m.rect, st, settings):
                leaves.append(k)
                break
            outline[k] = rect
            if hit := a.gaps if a.result == "match" else _claimed_gaps(rect, gaps, tol):
                mine[k] = hit
                for g in hit:
                    claims.setdefault(id(g), []).append(k)
                break
            if w := _wall_under(rect, st.walls, tol):
                on_wall.append((k, w))
                break
        else:
            lost.append(k)

    # a gap nobody claims is where a marker that reaches into it belongs, before solid wall is cut for it
    free = [g for g in gaps if id(g) not in claims and not any(m.placed and g in a.gaps for m, a in zip(markers, st.assoc, strict=True))]
    into = []
    for i, (k, w) in enumerate(on_wall):
        for j, g in enumerate(free):
            lo, hi = _sides(outline[k], g.axis)[:2]
            over = min(hi, g.hi) - max(lo, g.lo)
            if g.axis == _geom(w)[0] and over > slip and box(*outline[k]).intersection(g.region).area > tol:
                into.append((-round(over, 6), k, j, i))
    for _, k, j, _ in sorted(into):
        if k not in mine and id(free[j]) not in claims:
            mine[k], claims[id(free[j])] = [free[j]], [k]
    on_wall = [(k, w) for k, w in on_wall if k not in mine]

    new: dict[int, list[Marker]] = {}
    keep: set[int] = set()  # drawn markers that stay as they are
    out: set[int] = {*leaves}
    notes: list[tuple[list[Marker], Issue]] = []

    def note(code: str, message: str, about: list[Marker], marks: list[int], walls=()) -> None:
        notes.append((about, Issue(code=code, severity="warning", message=message,
                                   sources=[markers[k].ref for k in marks] + _refs(walls))))

    def place(k: int, axis: str, lo: float, hi: float, f0: float, f1: float) -> Marker:
        m = replace(markers[k], rect=_side_rect(axis, lo, hi, f0, f1), placed=True)
        new.setdefault(k, []).append(m)
        return m

    for k in leaves:
        note("opening_marker_outside_wall", f"{_name(markers[k])} stands with its end against a wall that runs across it, as an "
             "open door leaf is drawn; no opening made from it", [], [k])

    def beside(m: int) -> str:
        return (f"{_name(markers[m])} does not lie on a wall; moved onto the one wall line beside it "
                f"(within {settings.opening_marker_reach_mm:g} mm)")

    for g in st.gaps:
        ks = claims.get(id(g))
        if not ks:
            continue

        def fill(k: int, g=g) -> float:
            lo, hi = _sides(outline[k], g.axis)[:2]
            return (min(hi, g.hi) - max(lo, g.lo)) / (max(hi, g.hi) - min(lo, g.lo))

        fixed = [t for t in taken if t[0] == g.axis and t[2] < g.hi - tol and t[3] > g.lo + tol
                 and any(abs(t[1] - _geom(w)[1]) <= settings.diagonal_tol_mm for w in (g.a, g.b))]
        kept: list[tuple[float, float, int]] = [(t[2], t[3], t[4]) for t in fixed]
        gone = []
        for k in sorted(ks, key=lambda k: (-round(fill(k), 6), markers[k].kind != "door", k)):  # a room needs its door
            lo, hi = _sides(outline[k], g.axis)[:2]
            lo, hi = max(lo, g.lo), min(hi, g.hi)
            for a, b, _ in kept:  # edges that cross by a drawing slip are side by side
                if 0 < b - lo <= slip and hi > b:
                    lo = b
                elif 0 < hi - a <= slip and lo < a:
                    hi = a
            if any(min(hi, b) - max(lo, a) > tol for a, b, _ in kept) or (kept and hi - lo <= least):
                gone.append(k)
            else:
                kept.append((lo, hi, k))
        out |= {*gone}
        # give way to drawn ones, except one put beside the drawn marker in its gap
        guests = [k for k, a in enumerate(st.assoc) if markers[k].inferred and not markers[k].placed and g in a.gaps]
        out |= {*guests}
        where = f"gap {g.lo:g}..{g.hi:g} ({g.hi - g.lo:g} mm)"
        host = g.a if g.host_ok else _host(g, outline[kept[0][2]] if kept[0][2] in outline else markers[kept[0][2]].rect,
                                           settings.diagonal_tol_mm)
        f0, f1 = _sides(g.region.bounds, g.axis)[2:] if g.host_ok else _faces_of(host)
        built = []
        if len(kept) == 1 and not fixed:
            k = kept[0][2]
            if exact(markers[k], st.assoc[k]):
                keep.add(k)
                built = [markers[k]]
            else:
                built = [place(k, g.axis, g.lo, g.hi, f0, f1)]
            spans = [(g.lo, g.hi, k)]
        else:
            built = [place(k, g.axis, lo, hi, f0, f1) for lo, hi, k in kept[len(fixed):]]
            spans = sorted(kept)
        taken += [(g.axis, _geom(host)[1], *s) for s in spans[:] if s[2] not in {t[4] for t in fixed}]
        marks, walls = [k for *_, k in kept] + gone + guests, [g.a, g.b]
        if len(marks) > 1:
            note("multiple_opening_markers",
                 f"{where} has {len(marks)} opening markers ({', '.join(markers[k].ref.entity_handle for k in marks)}); built: "
                 + ", ".join(f"{markers[k].kind} {markers[k].ref.entity_handle} at {lo:g}..{hi:g}" for lo, hi, k in spans)
                 + ("; the space beside them in the gap was taken as wall" if len(spans) > 1
                    and sum(b - a for a, b, _ in spans) < g.hi - g.lo - tol else "")
                 + (f"; not built, because they overlap those: {', '.join(_name(markers[k]) for k in gone + guests)}"
                    if gone or guests else ""),
                 built, marks, walls)
        if not g.host_ok:
            note("opening_host_mismatch",
                 f"{_name(markers[kept[0][2]])} sits between walls on one line that differ in thickness ({g.a.thickness:g} vs "
                 f"{g.b.thickness:g} mm) or centreline ({_geom(g.a)[1]:g} vs {_geom(g.b)[1]:g}); the opening was put in the "
                 f"{host.thickness:g} mm wall, which was run across the {where}", built, marks, walls)
        if len(marks) == 1 and len(mine[marks[0]]) == 1 and built and built[0].placed:
            k = marks[0]
            if outline[k] != markers[k].rect:
                note("opening_marker_outside_wall", f"{beside(k)}, into the {where}", built, marks, walls)
            elif g.host_ok and any(abs(p - q) > tol for p, q in zip(markers[k].rect, built[0].rect, strict=True)):
                d = ", ".join(f"{n} {p - q:+g} mm" for n, p, q in
                              zip(("x0", "y0", "x1", "y1"), markers[k].rect, built[0].rect, strict=True))
                note("opening_marker_mismatch",
                     f"{_name(markers[k])} does not exactly fill its wall gap (marker - gap: {d}); the opening "
                     f"takes the {where}, because the wall lines are measured and the marker is a symbol", built, marks, walls)
    for k, hit in mine.items():
        if len(hit) > 1 and k in new:
            at = ", ".join("{:g}..{:g}".format(*_sides(m.rect, hit[0].axis)[:2]) for m in new[k])
            note("opening_spans_multiple_gaps",
                 f"{_name(markers[k])} overlaps {len(hit)} wall gaps; one {markers[k].kind} was built in each ({at}) and "
                 "the wall between them stays", new[k], [k], [w for g in hit for w in (g.a, g.b)])

    def reach(item) -> float:
        k, w = item
        ax, _, wlo, whi = _geom(w)
        lo, hi = _sides(outline[k], ax)[:2]
        return min(hi, whi) - max(lo, wlo)

    def drawn_across(item) -> bool:
        """The outline runs from face to face inside the wall, as `cut_walls_at_markers` asks: it goes first here too."""
        k, w = item
        lo, hi, *sides = _sides(outline[k], ax := _geom(w)[0])
        *_, wlo, whi = _geom(w)
        return (outline[k] == markers[k].rect and wlo < lo - tol and hi < whi - tol
                and all(abs(p - q) <= tol for p, q in zip(sides, _sides(w.rect().bounds, ax)[2:], strict=True)))

    def sashes(k: int, j: int, axis: str) -> bool:
        """Two outlines side by side at different depths of one wall, each its own half: the sashes of one slider."""
        (a, b, c, d), (e, f, g, h) = (_sides(markers[i].rect, axis) for i in (k, j))
        return (markers[k].kind == markers[j].kind and outline[k] == markers[k].rect and outline[j] == markers[j].rect
                and min(b, f) - max(a, e) >= -tol and min(d, h) - max(c, g) <= tol
                and not e <= (a + b) / 2 <= f and not a <= (e + f) / 2 <= b)

    mates = {k: [j for j, v in on_wall if j != k and v is w and sashes(k, j, _geom(w)[0])] for k, w in on_wall}
    # sash -> the other sash of its slider; three in a row say no such thing
    pair = {k: js[0] for k, js in mates.items() if len(js) == 1 and k < js[0] and mates[js[0]] == [k]}
    for k, j in pair.items():
        outline[k] = box(*outline[k]).union(box(*outline[j])).bounds
    out |= {*pair.values()}
    on_wall = [(k, w) for k, w in on_wall if k not in out]

    for k, w in sorted(on_wall, key=lambda i: (not drawn_across(i), -round(reach(i), 6), markers[i[0]].kind != "door", i[0])):
        ax, c, wlo, whi = _geom(w)
        a, b = _sides(outline[k], ax)[:2]
        line = [t for t in taken if t[0] == ax and abs(t[1] - c) <= w.thickness / 2]
        clash = [t for t in line if min(b, t[3]) - max(a, t[2]) > slip]
        if clash:
            out.add(k)
            note("multiple_opening_markers",
                 f"{_name(markers[k])} overlaps {', '.join(_name(markers[t[4]]) for t in clash)} on one wall, where "
                 f"only one can be; {_name(markers[k])} was not built", [], [k, *(t[4] for t in clash)], [w])
            continue
        lo = max([a, wlo, *(t[3] for t in line if a < t[3] < b and t[2] < a)])
        hi = min([b, whi, *(t[2] for t in line if a < t[2] < b and t[3] > b)])
        if lo - wlo <= tol and whi - hi <= tol:  # the whole wall: its ends stay, or no wall would be left at all
            lo, hi = lo + settings.opening_frame_width_mm, hi - settings.opening_frame_width_mm
        if hi - lo <= least:
            lost.append(k)
            continue
        built = [place(k, ax, lo, hi, *_faces_of(w))]
        taken.append((ax, c, lo, hi, k))
        at = f"at {lo:g}..{hi:g} ({hi - lo:g} mm)"
        if k in pair:
            note("opening_marker_without_gap",
                 f"{_name(markers[k])} and {_name(markers[pair[k]])} lie side by side at different depths on a wall that runs "
                 f"through, read as the two sashes of one {markers[k].kind}; the opening was cut into that wall {at}",
                 built, [k, pair[k]], [w])
        elif outline[k] != markers[k].rect:
            note("opening_marker_outside_wall", f"{beside(k)}, {at}", built, [k], [w])
        else:
            note("opening_marker_without_gap",
                 f"{_name(markers[k])} lies on a wall that runs through; the opening was cut into that wall {at}",
                 built, [k], [w])
    result: list[Marker] = []
    for k, m in enumerate(markers):
        if k in new:
            result += new[k]
        elif k in keep or (k not in out and k not in lost):
            result.append(m)
    return result, notes, [markers[k] for k in lost]


def _lane(
    segments: list[Segment],
    markers: list[Marker],
    settings: Settings = DEFAULTS,
    door_hints: tuple[Point2, ...] = (),
    id_start: int = 1,
    across: Sequence[Polygon] = (),
) -> Resolution:
    """The walls settled around the markers (`_repair` gives the drawn ones that do not fit their best reading) and
    resolved, then each unmarked gap of a plausible width becomes an opening and the walls are resolved
    again with it. Kind: a door when a door-swing arc is centred at the gap (`door_hints`: arc centres, mm),
    otherwise an open passage (nothing is drawn in it), and the report says which and why. Gaps outside the width range stay
    unmarked gaps; nothing is bridged that has a face line across it or differing walls either side."""
    markers = drawn = sorted(markers, key=_rank)
    st = _settle(segments, markers, settings, across=across)
    notes: list[tuple[list[Marker], Issue]] = []
    lost: list[Marker] = []
    for _ in range(3):  # placing a marker frees its jamb lines, which can open the gap of another one
        if (fixed := _repair(markers, st, segments, settings)) is None:
            break
        markers, more, gone = fixed
        notes += more
        lost += gone
        st = _settle(segments, markers, settings, st)
    res = _resolve(segments, markers, st, settings, id_start, lost)
    lo_w, hi_w = settings.bridged_opening_width_mm
    todo = [g for g in res.unmarked if lo_w <= g.hi - g.lo <= hi_w] if settings.bridge_unmarked_gaps else []
    new, why = [], {}
    for g in todo:
        t = g.a.thickness
        rect = g.region.bounds  # the strip both pieces share (a marker must fill it exactly)
        if not g.host_ok:  # in one of the two walls, which is run on across the gap
            rect = _side_rect(g.axis, g.lo, g.hi, *_faces_of(_host(g, rect, settings.diagonal_tol_mm)))
        swing = next((p for p in door_hints if box(*rect).buffer(t / 2).covers(Point(p))), None)
        kind = "door" if swing else "opening"
        m = Marker(kind, g.a.sources[0].ref, rect, inferred=True, placed=not g.host_ok)
        new.append(m)
        why[id(m)] = (
            f"a door-swing arc is centred at ({swing[0]:g}, {swing[1]:g})" if swing
            else "no swing, leaf or glass is drawn in it"
        )
    if new:
        markers = [*markers, *new]
        res = _resolve(segments, markers, _settle(segments, markers, settings, st), settings, id_start, lost)
    for m in new:
        o = next((o for o in res.openings if o.marker is m), None)
        if o is None:
            continue  # did not resolve to an exact gap: the usual issues for it are in the result
        res.issues.append(
            Issue(
                code="unmarked_gap_bridged",
                severity="warning",
                message=f"unmarked gap {o.lo:g}..{o.hi:g} ({o.hi - o.lo:g} mm) on {o.wall_id} bridged as "
                f"{'a door' if m.kind == 'door' else 'an open passage'} (inferred, not drawn): {why[id(m)]}. Mark it on the door or window "
                "layer to say otherwise",
                sources=[m.ref, *(j.ref for j in o.jambs)],
            )
        )
    built = {id(o.marker) for o in res.openings}
    res.issues += [i for about, i in notes if not about or any(id(m) in built for m in about)]
    said = {o.marker.ref for o in res.openings} | {r for i in res.issues for r in i.sources}
    res.issues += [Issue(
        code="opening_marker_without_gap", severity="warning",
        message=f"{_name(m)} has no gap or wall left to itself beside the other openings; no opening made from it",
        sources=[m.ref]) for m in drawn if m.ref not in said]
    return res


def cut_walls_at_turned_markers(
    segments: list[Segment], markers: list[Marker], settings: Settings = DEFAULTS
) -> tuple[list[Segment], list[Issue]]:
    """cut_walls_at_markers for markers turned to a diagonal wall (`Marker.quad`): when the marker's two long
    edges are the wall's two face lines, which run on past both of its ends, each face line is split at the
    marker bounds. Same reporting; a marker that fits no wall that way (or could cut either way) is left alone.
    A marker both of whose edges could run along the wall is skipped, except a curved wall's pane, which is
    tried both ways."""
    tol = settings.diagonal_tol_mm
    thk_min, thk_max = settings.wall_thickness_min_mm, settings.wall_thickness_max_mm
    segs, issues = list(segments), []
    for m in sorted((m for m in markers if m.quad is not None and not (m.guessed or m.placed)), key=_rank):
        q = m.quad
        edges = [math.dist(q[i], q[(i + 1) % 4]) for i in (0, 1)]
        fits = [k for k in (0, 1) if thk_min - tol <= edges[1 - k] <= thk_max + tol]  # k: the edge along the wall
        if len(fits) != 1 and not m.pane:
            continue
        ways = []  # the cuts for each edge that fits
        for k in fits:
            a, b = q[k], q[k + 1]
            length = math.dist(a, b)
            u = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
            n = (-u[1], u[0])

            def local(p, a=a, u=u, n=n):
                return ((p[0] - a[0]) * u[0] + (p[1] - a[1]) * u[1], (p[0] - a[0]) * n[0] + (p[1] - a[1]) * n[1])

            pts = [local(p) for p in q]
            lo, hi = min(p[0] for p in pts), max(p[0] for p in pts)
            faces = (min(p[1] for p in pts), max(p[1] for p in pts))
            hits = []
            for v in faces:
                found = []
                for i, sg in enumerate(segs):
                    (s0, v0), (s1, v1) = local(sg.start), local(sg.end)
                    if abs(v1 - v0) <= tol and abs(v - (v0 + v1) / 2) <= tol and min(s0, s1) < lo - tol and max(s0, s1) > hi + tol:
                        found.append(i)
                hits.append(found)
            if not all(len(h) == 1 for h in hits):
                continue
            cut = []
            for (i,), v in zip(hits, faces, strict=True):
                sg = segs[i]
                s0, s1 = sorted((local(sg.start)[0], local(sg.end)[0]))
                at = lambda x, v=v, a=a, u=u, n=n: (a[0] + x * u[0] + v * n[0], a[1] + x * u[1] + v * n[1])
                cut.append((i, [Segment(sg.handle, sg.layer, at(p), at(q2)) for p, q2 in ((s0, lo), (hi, s1))]))
            ways.append(cut)
        if len(ways) != 1:  # none, or it could cut either way: not guessed
            continue
        cut = ways[0]
        faces_cut = [segs[i] for i, _ in cut]
        for i, pieces in sorted(cut, reverse=True):
            segs[i : i + 1] = pieces
        issues.append(Issue(
            code="opening_cut_into_wall", severity="warning",
            message=f"{m.kind} marker {m.ref.entity_handle} lies across solid wall "
            f"(faces {faces_cut[0].handle}, {faces_cut[1].handle}); the wall was cut at the "
            "marker bounds and the opening made from it",
            sources=[m.ref, *(x.ref for x in faces_cut)]))
    return segs, issues


def resolve_openings(
    segments: list[Segment],
    markers: list[Marker],
    settings: Settings = DEFAULTS,
    door_hints: tuple[Point2, ...] = (),
) -> Resolution:
    """Openings and merged host walls. Orthogonal wall lines and axis-aligned markers are resolved as one lane
    (`_lane`); each direction group of diagonal wall lines is resolved in its own lane, turned so its lines are
    horizontal, with the turned markers (`Marker.quad`) that fit it, and the results are turned back. Junction
    fills are then found once over all lanes, so a diagonal wall meeting an orthogonal one is joined."""
    ortho, groups = skewed_groups(segments, settings)
    if groups and (found := _turned_jambs(segments, groups, settings)):
        sides = {id(s) for own, *_ in found for s in own}
        res = resolve_openings([s for s in segments if id(s) not in sides], markers, settings, door_hints)
        res.issues += [Issue(
            code="gap_closed_by_jamb_pair", severity="warning",
            message=f"jamb lines {', '.join(s.handle for s in own)} close the {width:g} mm gap between two walls on one line; "
            "read as the sides of an opening, not as a wall. Draw the wall lines through if it is solid",
            sources=[s.ref for s in own]) for own, width, space in found
            if width <= settings.wall_thickness_max_mm and not any(
                Polygon(m.quad or box(*m.rect).exterior.coords).intersection(space).area > settings.diagonal_tol_mm for m in markers)]
        return res
    plain = [m for m in markers if m.quad is None]
    turned = [m for m in markers if m.quad is not None]
    local = replace(settings, tolerance_mm=settings.diagonal_tol_mm, diagonal_walls=False)
    lines = [[LineString([g.start, g.end]) for g in group] for _, group in groups]
    every = [(math.atan2(w.end[1] - w.start[1], w.end[0] - w.start[0]), _strip(w.start, w.end, w.thickness))
             for w in pair_walls(segments, settings, [m.rect for m in markers])[0]] if groups else []

    def across(angle: float) -> list[Polygon]:
        """The walls of every other direction, in the frame turned by `angle`."""
        return [rotated(p, -angle, origin=(0, 0), use_radians=True) for a, p in every
                if abs(math.sin(a - angle)) > math.sin(math.radians(settings.diagonal_angle_tol_deg))]
    fits: list[list[tuple[Marker, Marker]]] = [[] for _ in groups]  # per group: (marker in its frame, the drawn one)

    def assign(m: Marker) -> bool:
        """Give the marker to the one group it belongs to: both its faces on the group's lines, then lying along them,
        then nearest (curved walls hold many directions side by side, and a corner has a group each way). For a
        marker standing across, lines shorter than it is deep are the jambs of its gap: they count last."""
        ways = []
        for n, (angle, _) in enumerate(groups):
            rect = marker_rect([rotate(p, -angle) for p in m.quad], local.tolerance_mm)
            if rect is None or min(map(Polygon(m.quad).distance, lines[n])) > settings.wall_thickness_max_mm:
                continue
            x0, y0, x1, y1 = rect
            stands = x1 - x0 < y1 - y0
            walls_ = [s for s in lines[n] if not stands or s.length >= y1 - y0]
            sides = [LineString([rotate((x0, y), angle), rotate((x1, y), angle)]) for y in (y0, y1)]
            d = max(min(map(s.distance, walls_ or lines[n])) for s in sides)
            ways.append((not walls_, d > local.tolerance_mm, stands, d, n, rect))
        if ways:
            *_, n, rect = min(ways)
            fits[n].append((replace(m, rect=rect, quad=None), m))
        return bool(ways)

    squared, stray = [], []  # (the marker turned square to a wall direction, by how much); markers with none
    for m in turned:
        if assign(m):
            continue
        if (way := _squared(m, ortho, groups, settings)) is None:
            stray.append(m)
            continue
        squared.append(way)
        if way[0].quad is None:
            plain.append(way[0])
        elif not assign(way[0]):
            stray.append(m)
    res = _lane(ortho, plain, settings, door_hints, across=across(0.0))
    if not groups and not turned:
        res.issues += res.junction_issues
        return res
    walls, openings, segs, closures = list(res.walls), list(res.openings), list(res.segments), list(res.closures)
    issues, unmarked, fills = list(res.issues), list(res.unmarked), list(res.fills)
    spots: list[tuple[Polygon, bool]] = []  # (the space of an opening or a gap in a turned wall, a drawn marker names it)

    def back(seg: Segment, a: float) -> Segment:
        return replace(seg, start=rotate(seg.start, a), end=rotate(seg.end, a))

    for (angle, group), own in zip(groups, fits, strict=True):
        lm = {id(mine): m for mine, m in own}  # id(marker in the turned frame) -> the drawn one
        orig: dict[int, Segment] = {}  # a line in the turned frame -> the line as drawn (exact coordinates)
        local_in = []
        for g in group:
            local_in.append(t := back(g, -angle))
            orig[id(t)] = g

        def drawn(x: Segment, a=angle, orig=orig) -> Segment:
            return orig.get(id(x)) or back(x, a)

        lres = _lane(local_in, [mine for mine, _ in own],
                     local, tuple(rotate(p, -angle) for p in door_hints), len(walls) + 1, across(angle))
        walls += [PairedWall(w.id, rotate(w.start, angle), rotate(w.end, angle), w.thickness,
                             tuple(drawn(x) for x in w.sources), w.cavity) for w in lres.walls]
        for o in lres.openings:
            world = lm.get(id(o.marker)) or _world_marker(o.marker, angle)
            ends = tuple(rotate(p, angle) for p in ((o.lo, o.c), (o.hi, o.c)))
            openings.append(replace(o, marker=world, jambs=tuple(drawn(j) for j in o.jambs), ends=ends))
            if not o.in_wall:
                closures += _across_edges(world, ends)
                spots.append((_strip(*ends, next(w.thickness for w in walls if w.id == o.wall_id)), not o.marker.inferred))
        spots += [(Polygon([rotate(p, angle) for p in g.region.exterior.coords]), False) for g in lres.unmarked]
        segs += [drawn(x) for x in lres.segments]
        fills += [back(x, angle) for x in lres.fills]
        issues += lres.issues + lres.junction_issues  # the turned wall pairs' own junction checks included
        unmarked += lres.unmarked
    if outline := _turned_plugs(walls[len(res.walls):], spots, settings):
        # the jambs of a turned gap run in another direction, so they paired in another lane: read again without them
        jambs = [(s.start, s.end) for w, _ in outline for s in w.sources[:2]]
        again = resolve_openings([s for s in segments if not any(_on(s, j, local.tolerance_mm) for j in jambs)],
                                 markers, settings, door_hints)
        again.issues += [Issue(
            code="gap_closed_by_jamb_pair", severity="warning",
            message=f"jamb lines {w.sources[0].handle} and {w.sources[1].handle} close the {w.thickness:g} mm gap between "
            "two walls on one line; read as the sides of an opening, not as a wall. Draw the wall lines through if it is solid",
            sources=_refs([w])) for w, marked in outline if not marked]
        return again
    for m, turn in squared:
        if any(o.marker.ref == m.ref for o in openings):
            issues.append(Issue(
                code="opening_marker_outside_wall", severity="warning",
                message=f"{_name(m)} is turned {turn:.2g} deg off the wall beside it; read as lying along that wall",
                sources=[m.ref]))
    for m in stray:
        issues.append(Issue(
            code="opening_marker_outside_wall", severity="warning",
            message=f"{_name(m)} is turned off the axes and not along any wall near it; no opening made from it",
            sources=[m.ref]))
    junctions, jissues = find_junctions(segs + closures, walls, settings)
    return Resolution(walls, junctions, openings, segs, issues + jissues, unmarked, closures, fills=fills)


def _turned_jambs(
    segments: list[Segment], groups: list[tuple[float, list[Segment]]], settings: Settings
) -> list[tuple[list[Segment], float, Polygon]]:
    """`_facing_jambs` over the diagonal walls: (the jamb lines, the width of their gap, its space). They run in another
    direction than the wall, so they would pair in a lane that knows nothing of the gap."""
    out, tree = [], STRtree([LineString([s.start, s.end]) for s in segments])
    for angle, group in groups:
        lines = [*group, *(s for a, g in groups if abs(math.cos(a - angle)) <= math.sin(math.radians(settings.diagonal_angle_tol_deg))
                           for s in g)]
        if len(lines) == len(group):
            continue
        plan = lambda p, a=angle: rotated(p, a, origin=(0, 0), use_radians=True)
        own = [replace(s, start=rotate(s.start, -angle), end=rotate(s.end, -angle)) for s in lines]
        for idx, rect in _facing_jambs(own, "h", settings, settings.diagonal_tol_mm,
                                       lambda space, plan=plan: not len(tree.query(plan(space), predicate="intersects"))):
            out.append(([lines[i] for i in sorted(idx)], round(rect[2] - rect[0], 3), plan(box(*rect))))
    return out


def _strip(a: Point2, b: Point2, thickness: float) -> Polygon:
    return LineString([a, b]).buffer(thickness / 2, cap_style="flat")


def _turned_plugs(
    walls: list[PairedWall], spots: list[tuple[Polygon, bool]], settings: Settings
) -> list[tuple[PairedWall, bool]]:
    """`_plugs` over the turned lanes: the walls that lie in the space of an opening or gap in a wall of another
    direction and reach from end to end of it, unless a wall on their own line runs into that space (a crossing drawn in pieces)."""
    tol, out = settings.diagonal_tol_mm, []
    short = [w for w in walls if math.dist(w.start, w.end) <= settings.wall_thickness_max_mm + tol]
    for w in short if spots else []:
        body = _strip(w.start, w.end, w.thickness)
        ux, uy = w.end[0] - w.start[0], w.end[1] - w.start[1]
        wide = lambda s, ux=ux, uy=uy: max(v := [(x * uy - y * ux) / math.hypot(ux, uy) for x, y in s.exterior.coords]) - min(v)
        hit = next(((s, marked) for s, marked in spots
                    if s.buffer(tol).covers(body) and wide(s) - w.thickness <= 2 * tol), None)
        if hit is None:
            continue
        near = hit[0].buffer(tol)
        if not any(
            v is not w and not near.covers(_strip(v.start, v.end, v.thickness))
            and abs((v.end[0] - v.start[0]) * uy - (v.end[1] - v.start[1]) * ux) <= tol * math.dist(v.start, v.end)
            and _strip(v.start, v.end, v.thickness).intersection(near).area > tol * settings.wall_thickness_min_mm / 2
            for v in walls
        ):
            out.append((w, hit[1]))
    return out


def _squared(
    m: Marker, ortho: list[Segment], groups: list[tuple[float, list[Segment]]], settings: Settings
) -> tuple[Marker, float] | None:
    """(a turned marker turned about its centre onto the nearest wall direction, by how many degrees), when that is
    at most `opening_marker_turn_deg` and a wall line of that direction is within `opening_marker_reach_mm`."""
    q, shape = m.quad, Polygon(m.quad)
    edge = math.atan2(q[1][1] - q[0][1], q[1][0] - q[0][0])
    ways = []
    for n, (angle, lines) in enumerate([(0.0, ortho), *groups]):
        turn = (angle - edge + math.pi / 4) % (math.pi / 2) - math.pi / 4
        if abs(turn) <= math.radians(settings.opening_marker_turn_deg) and any(
            shape.distance(LineString([s.start, s.end])) <= settings.opening_marker_reach_mm for s in lines
        ):
            ways.append((abs(turn), n, turn))
    if not ways:
        return None
    _, n, turn = min(ways)
    cx, cy = (q[0][0] + q[2][0]) / 2, (q[0][1] + q[2][1]) / 2
    quad = tuple((cx + x, cy + y) for x, y in (rotate((p[0] - cx, p[1] - cy), turn) for p in q))
    return replace(m, rect=_bbox(quad), quad=quad if n else None, guessed=True), abs(math.degrees(turn))


def _middle(m: Marker) -> Point2:
    x0, y0, x1, y1 = m.rect
    return (x0 + x1) / 2, (y0 + y1) / 2


def as_built(markers: list[Marker], res: Resolution, new_walls: bool = False, spots: Sequence[Point2] = (),
             tol: float = 0.0) -> tuple[list[Marker], list[Issue], list[Issue]]:
    """The markers with each one that was given a best reading in `res` replaced by the outline(s) built from it (still
    marked as an assumption), the notes that say what was assumed, and a note for each marker left out: one that made
    no opening beside the others must not turn up when one of those is edited. With `new_walls` (an edit draws or
    moves a wall) a marker on no wall stays: that wall may be its own. An opening made from an unmarked gap has no
    marker of its own; one with its middle at one of the `spots` (what the edits act on) gets one."""
    built: dict[SourceRef, list[Marker]] = {}
    for m in (o.marker for o in res.openings):
        if (m.placed or m.guessed) and not (m.pane or m.inferred):  # one read from a symbol is in its place as it is
            built.setdefault(m.ref, []).append(replace(m, placed=False, guessed=True))
    made = {o.marker.ref for o in res.openings}
    code = {r: i.code for i in reversed(res.issues) for r in i.sources[1:]} | {i.sources[0]: i.code for i in reversed(res.issues) if i.sources}
    gone = {id(m): m for m in markers
            if m.ref not in made and not m.pane and not (new_walls and code.get(m.ref) == "opening_marker_outside_wall")}
    out = [b for m in markers if id(m) not in gone for b in built.get(m.ref, [m])]
    out += [m for m in (o.marker for o in res.openings) if m.inferred and any(math.dist(_middle(m), p) <= tol for p in spots)
            and not any(x.ref == m.ref and math.dist(_middle(x), _middle(m)) <= tol for x in out)]
    left = [Issue(code=code.get(m.ref, "opening_marker_without_gap"), severity="warning", sources=[m.ref],
                  message=f"{_name(m)} made no opening when the drawing was read, and none was made after the edits; add the "
                  "opening in the plan if it is wanted") for m in gone.values()]
    return out, [i for i in res.issues if i.severity == "warning" and i.sources and i.sources[0] in built], left


def _across_edges(m: Marker, ends: tuple[Point2, Point2]) -> list[Segment]:
    """The marker's two edges across its host (they close the wall-line loops for junctions), exact as drawn."""
    ux, uy = ends[1][0] - ends[0][0], ends[1][1] - ends[0][1]
    out = []
    for a, b in zip(m.quad, m.quad[1:] + m.quad[:1], strict=True):
        if abs((b[0] - a[0]) * ux + (b[1] - a[1]) * uy) <= 1e-6 * math.hypot(ux, uy) * max(1.0, math.dist(a, b)):
            out.append(Segment(m.ref.entity_handle, m.ref.layer, a, b))
    return out


def _world_marker(m: Marker, angle: float) -> Marker:
    """A marker made in a turned frame (an unmarked gap bridged there), as a plan marker."""
    x0, y0, x1, y1 = m.rect
    quad = tuple(rotate(p, angle) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)))
    return replace(m, rect=_bbox(quad), quad=quad)


def _frames(s: Segment, g: _Gap, segments: list[Segment], tol: float) -> bool:
    """The line `s` is one side of an outline drawn as one polyline that closes the gap at both its ends (a window
    frame set into the wall), not a wall face that runs on through the gap."""
    ends = {g.lo: False, g.hi: False}
    for t in segments:
        if t.handle == s.handle and (b := _axial(t, tol)) and b.axis != g.axis:
            for e in ends:
                ends[e] |= abs(b.c - e) <= tol
    return all(ends.values())


def _on_edges(segments: list[Segment], markers: list[Marker], tol: float) -> set[int]:
    """Indices of the segments that run on an edge of some marker (an STRtree over the markers, not all pairs)."""
    if not segments or not markers:
        return set()
    tree = STRtree([box(m.rect[0] - tol, m.rect[1] - tol, m.rect[2] + tol, m.rect[3] + tol) for m in markers])
    out = set()
    for i, s in enumerate(segments):
        for k in tree.query(LineString([s.start, s.end])):
            if any(_coincide(s, e, tol) for e in markers[int(k)].edges()):
                out.add(i)
                break
    return out


def _resolve(
    segments: list[Segment], markers: list[Marker], st: _State, settings: Settings = DEFAULTS, id_start: int = 1,
    lost: Sequence[Marker] = (),  # drawn markers with no reading: reported, nothing built
) -> Resolution:
    tol = settings.tolerance_mm
    pair_in, walls, gaps, assoc = st.pair_in, st.walls, st.gaps, st.assoc
    issues = [*st.issues, *st.plugs.values()]
    on_gap: dict[int, list[int]] = {}  # id(gap) -> marker indices overlapping it
    for k, a in enumerate(assoc):
        for g in a.gaps:
            on_gap.setdefault(id(g), []).append(k)

    unmarked: list[_Gap] = []
    valid: dict[int, list[int]] = {}  # id(gap) -> its single exact marker, or the placed ones
    for g in gaps:
        ks = on_gap.get(id(g), [])
        placed = [k for k in ks if markers[k].placed and assoc[k].result == "match"]
        if placed:
            valid[id(g)] = placed
        if not g.host_ok:
            if not ks and _slipped(g, settings) and not _faces(g, pair_in, settings.heal_gap_max_mm):
                unmarked.append(g)
            continue
        mrefs = [markers[k].ref for k in ks]
        faces = [s for s in _faces(g, pair_in, tol) if not _frames(s, g, segments, tol)]
        where = f"{g.lo:g}..{g.hi:g} on {g.axis}-wall at {_geom(g.a)[1]:g}"
        if faces:
            issues.append(
                Issue(
                    code="partial_wall_gap",
                    severity="warning",
                    message=f"gap {where}: face line(s) "
                    f"{', '.join(s.handle for s in faces)} continue across it while "
                    "the other face is broken; " + (
                        "the opening was built through the wall, as its marker says" if placed
                        else "left open, no opening made. Break both faces or neither"),
                    sources=mrefs + _refs([g.a, g.b]) + [s.ref for s in faces],
                )
            )
        if not ks:
            if not faces:
                unmarked.append(g)
            issues.append(
                Issue(
                    code="unmarked_wall_gap",
                    severity="warning",
                    message=f"gap {where} ({g.hi - g.lo:g} mm) has no opening marker; "
                    "left as a full-height void, walls not merged",
                    sources=_refs([g.a, g.b]),
                )
            )
        elif placed:
            continue
        elif len(ks) >= 2:  # only markers we inferred ourselves: `_repair` settles the drawn ones
            issues.append(
                Issue(
                    code="multiple_opening_markers",
                    severity="warning",
                    message=f"gap {where} has {len(ks)} opening markers "
                    f"({', '.join(r.entity_handle for r in mrefs)}); left open, no opening made",
                    sources=mrefs + _refs([g.a, g.b]),
                )
            )
        elif assoc[ks[0]].result == "match" and not faces:
            valid[id(g)] = ks

    # §4.5 merge: walls joined only by valid marked gaps become one host wall
    nxt = {id(g.a): g.b for g in gaps if id(g) in valid and g.host_ok}
    has_prev = {id(g.b) for g in gaps if id(g) in valid and g.host_ok}
    # between two differing walls the opening's host runs on across the gap; the other wall stays as it is
    side: dict[int, PairedWall] = {}  # id(gap) -> the wall that hosts its openings
    grown: dict[int, list[float]] = {}  # id(wall) -> [its new low end, its new high end]
    for g in gaps:
        if id(g) in valid:
            side[id(g)] = w = g.a if g.host_ok else _host(g, markers[valid[id(g)][0]].rect, settings.diagonal_tol_mm)
            if not g.host_ok:
                ends = grown.setdefault(id(w), [*_geom(w)[2:]])
                ends[1 if w is g.a else 0] = g.hi if w is g.a else g.lo
    merged, host_of = [], {}
    for w in walls:
        if id(w) in has_prev:
            continue
        chain = [w]
        while id(chain[-1]) in nxt:
            chain.append(nxt[id(chain[-1])])
        start, end = chain[0].start, chain[-1].end
        along = 0 if _geom(chain[0])[0] == "h" else 1
        if id(chain[0]) in grown:
            start = (grown[id(chain[0])][0], start[1]) if along == 0 else (start[0], grown[id(chain[0])][0])
        if id(chain[-1]) in grown:
            end = (grown[id(chain[-1])][1], end[1]) if along == 0 else (end[0], grown[id(chain[-1])][1])
        # one line: the end takes the start's constant coordinate (walls on a line can differ by float noise,
        # and a wall whose ends differ at all would be read as running the other way)
        end = (end[0], chain[0].start[1]) if _geom(chain[0])[0] == "h" else (chain[0].start[0], end[1])
        m = PairedWall(
            "", start, end, w.thickness,
            tuple(s for c in chain for s in c.sources), any(c.cavity for c in chain),
        )  # fmt: skip
        merged.append(m)
        host_of.update({id(c): m for c in chain})
    merged.sort(key=lambda w: wall_order(w.start, w.end))
    final = {
        id(m): PairedWall(f"wall-{n:03d}", m.start, m.end, m.thickness, m.sources, m.cavity)
        for n, m in enumerate(merged, id_start)
    }
    out_walls = [final[id(m)] for m in merged]

    found, closures, fills = [], [], []
    for g in gaps:
        if id(g) not in valid:
            continue
        host = final[id(host_of[id(side[id(g)])])]
        ax, c, wlo, _ = _geom(host)
        mine = [markers[k] for k in valid[id(g)]]
        for m in mine:
            jambs = tuple(
                segments[i]
                for i in sorted(st.jambs)
                if any(_on(segments[i], e, tol) for e in m.edges(ax))
            )
            lo, hi = (g.lo, g.hi) if len(mine) == 1 and not m.placed else _sides(m.rect, ax)[:2]
            found.append(FoundOpening(m.kind, host.id, ax, c, lo, hi, max(lo - wlo, 0.0), m, jambs))
        ends = [g.lo, *(v for o in sorted(found[-len(mine):], key=lambda o: o.lo) for v in (o.lo, o.hi)), g.hi]
        for lo, hi in zip(ends[::2], ends[1::2], strict=True):
            if hi - lo > tol:
                for s in side[id(g)].sources[:2]:
                    at = _axial(s, tol).c
                    fills.append(Segment(s.handle, s.layer, *(((v, at) if ax == "h" else (at, v)) for v in (lo, hi))))
        # the marker's edges on the face lines close the wall-line loops for junctions (from end to end of the gap)
        m = mine[0]
        whole = replace(m, rect=_side_rect(ax, g.lo, g.hi, *_sides(m.rect, ax)[2:])) if len(mine) > 1 else m
        closures += [
            Segment(m.ref.entity_handle, m.ref.layer, a, b)
            for a, b in whole.edges("v" if ax == "h" else "h")
        ]
    for m, a in zip(markers, assoc, strict=True):
        if a.result == "wall":
            host = final[id(host_of[id(a.wall)])]
            ax, c, wlo, _ = _geom(host)
            lo, hi = _sides(m.rect, ax)[:2]
            found.append(FoundOpening(m.kind, host.id, ax, c, lo, hi, max(lo - wlo, 0.0), m, (), in_wall=True))

    junctions, junction_issues = find_junctions(pair_in + closures, out_walls, settings)
    jpolys = [Polygon(j.polygon) for j in junctions]

    # what is left has no reading (or is our own proposal, which must fit): said, nothing built
    for m, a in [*zip(markers, assoc, strict=True), *((m, _associate(m, gaps, walls, tol)) for m in lost)]:
        gwalls = [w for g in a.gaps for w in (g.a, g.b)]
        code = {"multi": "opening_spans_multiple_gaps", "host": "opening_host_mismatch",
                "material": "opening_marker_without_gap", "none": "opening_marker_outside_wall",
                "mismatch": "opening_marker_mismatch"}.get(a.result)
        why = {"multi": f"overlaps {len(a.gaps)} wall gaps", "host": "sits between two walls that differ in thickness or centreline",
               "material": "lies on wall where no single wall or gap fits it", "none": "lies on no wall and no single wall is close to it",
               "mismatch": "does not fill the space between the walls it lies in"}.get(a.result)
        if a.result == "none" and any(box(*m.rect).intersection(p).area > tol for p in jpolys):
            code, why = "opening_marker_without_gap", "lies on a wall junction, not on one wall"
        if code:
            issues.append(Issue(code=code, severity="warning", message=f"{_name(m)} {why}; no opening made from it",
                                sources=[m.ref] + _refs(gwalls)))
    return Resolution(out_walls, junctions, found, pair_in, issues, unmarked, closures, junction_issues, fills)


def build_openings(
    found: list[FoundOpening],
    wall_height: float | None,
    heights: dict[str, tuple[float | None, float | None]],
    from_user: bool,
    settings: Settings = DEFAULTS,
    edited: dict[str, tuple[float | None, float | None, bool, bool]] | None = None,
) -> tuple[list[Opening], list[Issue]]:
    """Canonical Openings with ADR-002 §5/§7 provenance.

    `heights`: kind -> (height flag, sill flag); None = use the Settings default.
    Door and open passage sills have no flag (always defaulted).
    `edited`: marker handle -> (height, sill the user gave in an edit (None = not given), width changed, offset
    changed). Only those values are `user_modified`; the rest keep their provenance.
    """
    edited = edited or {}
    s, cap = settings, settings.unmapped_ref_cap
    defaults = {
        "door": (s.default_door_height_mm, s.default_door_sill_mm),
        "window": (s.default_window_height_mm, s.default_window_sill_mm),
        "opening": (s.default_door_height_mm, 0.0),  # its floor runs through
    }
    measured_default = "user_provided" if from_user else "source_extracted"
    # span start (y, x): the opening id order, also used for issue refs
    found = sorted(found, key=lambda o: (o.ends[0][1], o.ends[0][0]) if o.ends else
                   (o.c, o.lo) if o.axis == "h" else (o.lo, o.c))
    openings, issues = [], []
    for kind in ("door", "window", "opening"):
        mine = [o for o in found if o.kind == kind]
        # openings whose height and sill were both given in an edit are not "defaulted"
        mine_d = [o for o in mine if None in edited.get(o.marker.ref.entity_handle, (None, None))[:2]]
        given = heights.get(kind, (None, None))
        (h0, h0_src), (sill0, sill0_src) = (
            (v, "user_provided") if v is not None else (d, "defaulted")
            for v, d in zip(given, defaults[kind], strict=True)
        )
        dflt = [
            f"{name} {v:g} mm"
            for name, v, src in (("height", h0, h0_src), ("sill", sill0, sill0_src))
            if src == "defaulted"
        ]
        if mine_d and dflt:
            more = f"; first {cap} of {len(mine_d)} listed" if len(mine_d) > cap else ""
            issues.append(
                Issue(
                    code="opening_dimension_defaulted",
                    severity="warning",
                    message=f"{len(mine_d)} {'open passage' if kind == 'opening' else f'{kind} opening'}(s): {', '.join(dflt)} from "
                    f"provisional Settings defaults (not in the DXF){more}",
                    sources=[o.marker.ref for o in mine_d[:cap]],
                )
            )
        for o in mine:
            ov = edited.get(o.marker.ref.entity_handle, (None, None))[:2]
            h, h_src = (ov[0], "user_modified") if ov[0] is not None else (h0, h0_src)
            sill, sill_src = (ov[1], "user_modified") if ov[1] is not None else (sill0, sill0_src)
            if wall_height is not None and sill + h > wall_height + s.tolerance_mm:
                was, least = f"sill {sill:g} + height {h:g} = {sill + h:g} mm", 2 * s.opening_frame_width_mm
                if wall_height - sill > least:  # the sill stays, the head comes down to the top of the wall
                    h, h_src = wall_height - sill, "inferred"
                else:
                    if h > wall_height:
                        h, h_src = wall_height, "inferred"
                    sill, sill_src = wall_height - h, "inferred"
                issues.append(
                    Issue(
                        code="opening_exceeds_wall_height",
                        severity="warning",
                        message=f"{_name(o.marker)}: {was} exceeds wall height {wall_height:g} mm; "
                        f"built to fit under the top of the wall, with sill {sill:g} and height {h:g} mm",
                        sources=[o.marker.ref] + [j.ref for j in o.jambs],
                    )
                )
            ends = o.ends or (
                ((o.lo, o.c), (o.hi, o.c))
                if o.axis == "h"
                else ((o.c, o.lo), (o.c, o.hi))
            )
            openings.append((o, ends, h, h_src, sill, sill_src))
    openings.sort(key=lambda t: (t[1][0][1], t[1][0][0]))
    details = [_detail(o, h, sill, s) for o, _, h, _, sill, _ in openings]
    bare = [t[0] for t, d in zip(openings, details, strict=True) if d is None and t[0].kind != "opening"]
    if bare:
        issues.append(
            Issue(
                code="opening_detail_skipped",
                severity="warning",
                message=f"{len(bare)} opening(s) too small for a {s.opening_frame_width_mm:g} mm "
                f"frame around a panel; modelled as a plain hole, no frame or leaf/glass: "
                + ", ".join(o.marker.ref.entity_handle for o in bare[:cap]),
                sources=[o.marker.ref for o in bare[:cap]],
            )
        )
    return [
        Opening(
            id=f"opening-{n:03d}",
            kind=o.kind,
            wall_id=o.wall_id,
            span=LineGeometry(start=ends[0], end=ends[1]),
            offset=Measured(value=0.0 if abs(o.offset) <= s.tolerance_mm else o.offset, source=_span_source(o, measured_default, edited, 3)),
            width=Measured(value=o.hi - o.lo, source=_span_source(o, measured_default, edited, 2)),
            height=Measured(value=h, source=h_src),
            sill_height=Measured(value=sill, source=sill_src),
            sources=[o.marker.ref] + [j.ref for j in o.jambs],
            detail=d,
        )
        for n, ((o, ends, h, h_src, sill, sill_src), d) in enumerate(zip(openings, details, strict=True), 1)
    ], issues


def _span_source(o: FoundOpening, measured_default: str, edited: dict, flag: int) -> str:
    if o.marker.inferred or o.marker.guessed or o.marker.placed:
        return "inferred"
    changed = edited.get(o.marker.ref.entity_handle, (None, None, False, False))[flag]
    return "user_modified" if changed else measured_default


def _detail(o: FoundOpening, height: float, sill: float, s: Settings) -> OpeningDetail | None:
    """Frame + panel sizes; None for an open passage and when the frame leaves no room for the panel (no guessing)."""
    fw = s.opening_frame_width_mm
    if o.kind == "opening" or o.hi - o.lo <= 2 * fw or height <= (fw if o.kind == "door" else 2 * fw):
        return None
    door = o.kind == "door"
    return OpeningDetail(
        frame_width=Measured(value=fw, source="defaulted"),
        panel="leaf" if door else "glass",
        panel_thickness=Measured(
            value=s.door_leaf_thickness_mm if door else s.window_glass_thickness_mm,
            source="defaulted",
        ),
    )


@dataclass(frozen=True)
class SwingArc:
    centre: Point2
    mid: Point2  # a point on the arc halfway along its sweep
    ref: SourceRef


def door_swings(
    found: list[FoundOpening], arcs: list[SwingArc], settings: Settings = DEFAULTS
) -> tuple[dict[str, Swing], list[Issue]]:
    """Swing per door marker handle from the door-layer arc centred on one of its corners
    (the hinge). A door with no such arc, or with several, gets no swing and an issue."""
    tol, cap = settings.tolerance_mm, settings.unmapped_ref_cap
    out: dict[str, Swing] = {}
    missing, clashes = [], []
    shared = Counter(f.marker.ref.entity_handle for f in found)
    for o in (f for f in found if f.kind == "door"):
        if shared[o.marker.ref.entity_handle] > 1:  # one marker read as several doors: an arc cannot say which
            missing.append(o)
            continue
        x0, y0, x1, y1 = o.marker.rect
        corners = list(o.marker.quad) if o.ends and o.marker.quad else [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        mine = [a for a in arcs if any(math.dist(a.centre, c) <= tol for c in corners)]
        if len(mine) != 1:
            (clashes if mine else missing).append(o)
            continue
        if o.ends:  # a diagonal host: hinge = the span end nearest the arc centre, side = left/right of start -> end
            (sx, sy), (ex, ey) = o.ends
            ux, uy = ex - sx, ey - sy
            a, length = mine[0], math.hypot(ux, uy)
            along = ((a.centre[0] - sx) * ux + (a.centre[1] - sy) * uy) / length
            across = (ux * (a.mid[1] - sy) - uy * (a.mid[0] - sx)) / length
            if min(abs(along), abs(along - length)) > tol or abs(across) <= tol:
                missing.append(o)  # not centred on a span end, or no side to read
                continue
            out[o.marker.ref.entity_handle] = Swing(
                hinge="start" if abs(along) <= tol else "end",
                side="left" if across > 0 else "right",
                source=a.ref,
            )
            continue
        a, i = mine[0], 0 if o.axis == "h" else 1
        hinge_at = a.centre[i]
        if abs(hinge_at - o.lo) > tol and abs(hinge_at - o.hi) > tol:
            missing.append(o)  # centred on a corner but not at a span end: not read
            continue
        n = 1 - i  # axis across the wall
        side = "+" if a.mid[n] > o.c else "-"
        out[o.marker.ref.entity_handle] = Swing(
            hinge="start" if abs(hinge_at - o.lo) <= tol else "end",
            opens_toward=f"{side}{'xy'[n]}",
            source=a.ref,
        )
    issues = []
    for code, severity, group, why in (
        ("door_swing_not_found", "warning", missing,
         "no swing arc on the door layer centred on a marker corner; swing and hinge left unset"),
        ("door_swing_ambiguous", "warning", clashes,
         "several swing arcs centred on its corners; swing and hinge left unset"),
    ):
        if group:
            more = f"; first {cap} of {len(group)} listed" if len(group) > cap else ""
            issues.append(Issue(
                code=code, severity=severity,
                message=f"{len(group)} door(s): {why}{more}",
                sources=[g.marker.ref for g in group[:cap]],
            ))
    return out, issues
