"""Openings (ADR-002 Option B, strict): door/window markers filling wall gaps.

Input: A-WALL segments and validated opening markers, in mm. Steps (ADR-002 §3-§6):
jamb lines coinciding with marker edges are removed before `pair_walls`; gaps
between consecutive collinear walls are found after pairing; each marker must fill
exactly one gap; walls joined only by validly marked gaps merge into one host wall.
Exact matching only (`tolerance_mm`, no snapping). Every mismatch is an Issue.
"""

import math
from dataclasses import dataclass, field, replace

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
    kind: str  # "door" | "window": the layer is the kind (ADR-002 §1)
    ref: SourceRef
    rect: Rect
    inferred: bool = False  # made from an unmarked gap (kind by rule), not drawn
    quad: tuple[Point2, ...] | None = None  # a turned (diagonal) marker's 4 corners; `rect` is then their bounding box
    pane: bool = False  # one of the flat panes of a window on a curved wall; the panes share the handle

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


def _geom(w: PairedWall) -> tuple[str, float, float, float]:
    """(axis, centreline coordinate, lo, hi), same axis test as PairedWall.rect."""
    (x0, y0), (x1, y1) = w.start, w.end
    return ("h", y0, x0, x1) if y0 == y1 else ("v", x0, y0, y1)


def _box(axis: str, lo: float, hi: float, c0: float, c1: float) -> Polygon:
    return box(lo, c0, hi, c1) if axis == "h" else box(c0, lo, c1, hi)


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


def _gaps(walls: list[PairedWall], tol: float, host_tol: float | None = None) -> list[_Gap]:
    """Spaces between consecutive collinear walls (ADR-002 §4.2, §4.4).

    A space touched by any other wall rectangle (a perpendicular wall at a T or
    cross, or a wall in between) is junction/wall space, not a gap (§4.4).
    Collinear neighbours with different thickness/centreline are kept with
    host_ok=False so a marker there reports opening_host_mismatch. Pieces of one wall whose centreline or
    thickness differ by at most `host_tol` (default `tol`; drawing rounding, not two walls) have one host.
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
            ):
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


def _plugs(walls: list[PairedWall], tol: float) -> list[Issue]:
    """gap_closed_by_jamb_pair: a wall whose two faces are the facing end caps of
    two flanking collinear equal walls (ADR-002 §6, probe 2)."""
    issues = []
    pairs = []  # (wa, wb, end cap of wa, start cap of wb): collinear, equal, a gap apart; independent of p
    for wa in walls:
        for wb in walls:
            if wa is wb:
                continue
            (ax, ca, _, hi_a), (bx, cb, lo_b, _) = _geom(wa), _geom(wb)
            if ax == bx and abs(ca - cb) <= tol and abs(wa.thickness - wb.thickness) <= tol and lo_b - hi_a > tol:
                pairs.append((wa, wb, _caps(wa)[1], _caps(wb)[0]))
    for p in walls:
        s1, s2 = p.sources[:2]
        for wa, wb, end_a, start_b in pairs:
            if p is wa or p is wb:
                continue
            if (_coincide(s1, end_a, tol) and _coincide(s2, start_b, tol)) or (
                _coincide(s2, end_a, tol) and _coincide(s1, start_b, tol)
            ):
                issues.append(
                    Issue(
                        code="gap_closed_by_jamb_pair",
                        severity="blocking",
                        message=f"jamb lines {s1.handle} and {s2.handle} pair into "
                        f"a {p.thickness:g} mm wall closing the gap between "
                        f"{_geom(wa)[3]:g} and {_geom(wb)[2]:g}; ambiguous: solid "
                        "plug or opening. Mark an opening or remove the jambs",
                        sources=_refs([p, wa, wb]),
                    )
                )
    return issues


@dataclass
class _Assoc:
    result: str  # multi | host | material | none | mismatch | match
    gaps: list[_Gap] = field(default_factory=list)
    deltas: list[float] = field(default_factory=list)


def _associate(m: Marker, gaps: list[_Gap], walls, tol: float) -> _Assoc:
    r = box(*m.rect)
    hits = [g for g in gaps if r.intersection(g.region).area > tol]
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


def _analyse(segments, markers, consumed, settings):
    tol = settings.tolerance_mm
    pair_in = [s for i, s in enumerate(segments) if i not in consumed]
    walls, issues = pair_walls(pair_in, settings, [m.rect for m in markers])
    gaps = _gaps(walls, tol, settings.diagonal_tol_mm)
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
    (the usual issues apply). Nothing else is changed."""
    tol, issues, segs = settings.tolerance_mm, [], list(segments)
    thk_min, thk_max = settings.wall_thickness_min_mm, settings.wall_thickness_max_mm
    for m in markers:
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


def _lane(
    segments: list[Segment],
    markers: list[Marker],
    settings: Settings = DEFAULTS,
    door_hints: tuple[Point2, ...] = (),
    id_start: int = 1,
) -> Resolution:
    """`_resolve`, then each unmarked gap of a plausible width becomes an opening and the walls are resolved
    again with it. Kind: a door when a door-swing arc is centred at the gap (`door_hints`: arc centres, mm),
    otherwise a window (default sill), and the report says which and why. Gaps outside the width range stay
    unmarked gaps; nothing is bridged that has a face line across it or differing walls either side."""
    res = _resolve(segments, markers, settings, id_start)
    lo_w, hi_w = settings.bridged_opening_width_mm
    todo = [g for g in res.unmarked if lo_w <= g.hi - g.lo <= hi_w] if settings.bridge_unmarked_gaps else []
    if not todo:
        return res
    new, why = [], {}
    for g in todo:
        t = g.a.thickness
        rect = g.region.bounds  # the strip both pieces share (a marker must fill it exactly)
        swing = next((p for p in door_hints if box(*rect).buffer(t / 2).covers(Point(p))), None)
        kind = "door" if swing else "window"
        m = Marker(kind, g.a.sources[0].ref, rect, inferred=True)
        new.append(m)
        why[id(m)] = (
            f"a door-swing arc is centred at ({swing[0]:g}, {swing[1]:g})" if swing
            else "no door-swing arc at the gap, so assumed a window (default sill)"
        )
    res = _resolve(segments, [*markers, *new], settings, id_start)
    for m in new:
        o = next((o for o in res.openings if o.marker is m), None)
        if o is None:
            continue  # did not resolve to an exact gap: the usual issues for it are in the result
        res.issues.append(
            Issue(
                code="unmarked_gap_bridged",
                severity="warning",
                message=f"unmarked gap {o.lo:g}..{o.hi:g} ({o.hi - o.lo:g} mm) on {o.wall_id} bridged as a "
                f"{m.kind} opening (inferred, not drawn): {why[id(m)]}. Mark it on the door or window "
                "layer to say otherwise",
                sources=[m.ref, *(j.ref for j in o.jambs)],
            )
        )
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
    for m in (m for m in markers if m.quad is not None):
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
    plain = [m for m in markers if m.quad is None]
    turned = [m for m in markers if m.quad is not None]
    res = _lane(ortho, plain, settings, door_hints)
    if not groups and not turned:
        res.issues += res.junction_issues
        return res
    local = replace(settings, tolerance_mm=settings.diagonal_tol_mm, diagonal_walls=False)
    used: set[int] = set()
    walls, openings, segs, closures = list(res.walls), list(res.openings), list(res.segments), list(res.closures)
    issues, unmarked = list(res.issues), list(res.unmarked)

    def back(seg: Segment, a: float) -> Segment:
        return replace(seg, start=rotate(seg.start, a), end=rotate(seg.end, a))

    for angle, group in groups:
        lm_list: list[Marker] = []
        lm: dict[int, Marker] = {}  # id(marker in the turned frame) -> the drawn one
        reach = unary_union([LineString([g.start, g.end]) for g in group])
        for m in turned:
            rect = marker_rect([rotate(p, -angle) for p in m.quad], local.tolerance_mm)
            # a marker turned a quarter off this group's direction also fits its frame, but belongs to this group
            # only where it touches the group's walls (curved walls hold many directions side by side)
            if rect is not None and Polygon(m.quad).distance(reach) <= settings.wall_thickness_max_mm:
                lm[id(mine := Marker(m.kind, m.ref, rect, m.inferred))] = m
                lm_list.append(mine)
                used.add(id(m))
        orig: dict[int, Segment] = {}  # a line in the turned frame -> the line as drawn (exact coordinates)
        local_in = []
        for g in group:
            local_in.append(t := back(g, -angle))
            orig[id(t)] = g

        def drawn(x: Segment, a=angle, orig=orig) -> Segment:
            return orig.get(id(x)) or back(x, a)

        lres = _lane(local_in, lm_list,
                     local, tuple(rotate(p, -angle) for p in door_hints), len(walls) + 1)
        walls += [PairedWall(w.id, rotate(w.start, angle), rotate(w.end, angle), w.thickness,
                             tuple(drawn(x) for x in w.sources), w.cavity) for w in lres.walls]
        for o in lres.openings:
            world = lm.get(id(o.marker)) or _world_marker(o.marker, angle)
            ends = tuple(rotate(p, angle) for p in ((o.lo, o.c), (o.hi, o.c)))
            openings.append(replace(o, marker=world, jambs=tuple(drawn(j) for j in o.jambs), ends=ends))
            closures += _across_edges(world, ends)
        segs += [drawn(x) for x in lres.segments]
        issues += lres.issues + lres.junction_issues  # the turned wall pairs' own junction checks included
        unmarked += lres.unmarked
    for m in turned:
        if id(m) not in used:
            issues.append(Issue(
                code="opening_marker_outside_wall", severity="blocking",
                message=f"{m.kind} marker {m.ref.entity_handle} is turned off the axes but is not aligned "
                "with any group of parallel diagonal wall lines; no opening made from it",
                sources=[m.ref]))
    junctions, jissues = find_junctions(segs + closures, walls, settings)
    return Resolution(walls, junctions, openings, segs, issues + jissues, unmarked, closures)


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
    return Marker(m.kind, m.ref, _bbox(quad), m.inferred, quad)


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
    segments: list[Segment], markers: list[Marker], settings: Settings = DEFAULTS, id_start: int = 1
) -> Resolution:
    tol = settings.tolerance_mm
    # §3: consume segments on any marker edge, then keep only the jambs of markers
    # that exactly fill a gap (edges perpendicular to the host). Shrinks to a fixpoint.
    consumed = _on_edges(segments, markers, tol)
    while True:
        pair_in, walls, issues, gaps, assoc, confirmed = _analyse(
            segments, markers, consumed, settings
        )
        if confirmed == consumed:
            break
        consumed = confirmed

    issues += _plugs(walls, tol)
    on_gap: dict[int, list[int]] = {}  # id(gap) -> marker indices overlapping it
    for k, a in enumerate(assoc):
        for g in a.gaps:
            on_gap.setdefault(id(g), []).append(k)

    unmarked: list[_Gap] = []
    valid: dict[int, int] = {}  # id(gap) -> its single exact marker
    for g in gaps:
        if not g.host_ok:
            continue
        ks = on_gap.get(id(g), [])
        mrefs = [markers[k].ref for k in ks]
        c, t = _geom(g.a)[1], g.a.thickness
        faces = [
            s
            for s in pair_in
            if (a := _axial(s, tol))
            and a.axis == g.axis
            and min(abs(a.c - c + t / 2), abs(a.c - c - t / 2)) <= tol
            and min(a.hi, g.hi) - max(a.lo, g.lo) > tol
            and not _frames(s, g, segments, tol)
        ]
        where = f"{g.lo:g}..{g.hi:g} on {_geom(g.a)[0]}-wall at {c:g}"
        if faces:
            issues.append(
                Issue(
                    code="partial_wall_gap",
                    severity="blocking",
                    message=f"gap {where}: face line(s) "
                    f"{', '.join(s.handle for s in faces)} continue across it while "
                    "the other face is broken; break both faces or neither",
                    sources=mrefs + _refs([g.a, g.b]) + [s.ref for s in faces],
                )
            )
        if not ks:
            if not faces and g.host_ok:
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
        elif len(ks) >= 2:
            issues.append(
                Issue(
                    code="multiple_opening_markers",
                    severity="blocking",
                    message=f"gap {where} has {len(ks)} opening markers "
                    f"({', '.join(r.entity_handle for r in mrefs)}); one gap = one "
                    "opening",
                    sources=mrefs + _refs([g.a, g.b]),
                )
            )
        elif assoc[ks[0]].result == "match" and not faces:
            valid[id(g)] = ks[0]

    # §4.5 merge: walls joined only by valid marked gaps become one host wall
    nxt = {id(g.a): g.b for g in gaps if id(g) in valid}
    has_prev = {id(g.b) for g in gaps if id(g) in valid}
    merged, host_of = [], {}
    for w in walls:
        if id(w) in has_prev:
            continue
        chain = [w]
        while id(chain[-1]) in nxt:
            chain.append(nxt[id(chain[-1])])
        end = chain[-1].end
        # one line: the end takes the start's constant coordinate (walls on a line can differ by float noise,
        # and a wall whose ends differ at all would be read as running the other way)
        end = (end[0], chain[0].start[1]) if _geom(chain[0])[0] == "h" else (chain[0].start[0], end[1])
        m = PairedWall(
            "", chain[0].start, end, w.thickness,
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

    found, closures = [], []
    for g in gaps:
        if id(g) not in valid:
            continue
        m = markers[valid[id(g)]]
        host = final[id(host_of[id(g.a)])]
        ax, c, lo, _ = _geom(host)
        jambs = tuple(
            segments[i]
            for i in sorted(consumed)
            if any(_coincide(segments[i], e, tol) for e in m.edges(ax))
        )
        found.append(
            FoundOpening(m.kind, host.id, ax, c, g.lo, g.hi, g.lo - lo, m, jambs)
        )
        # the marker's edges on the face lines close the wall-line loops for junctions
        closures += [
            Segment(m.ref.entity_handle, m.ref.layer, a, b)
            for a, b in m.edges("v" if ax == "h" else "h")
        ]

    junctions, junction_issues = find_junctions(pair_in + closures, out_walls, settings)
    jpolys = [Polygon(j.polygon) for j in junctions]

    for m, a in zip(markers, assoc, strict=True):
        name = f"{m.kind} marker {m.ref.entity_handle}"
        gwalls = [w for g in a.gaps for w in (g.a, g.b)]
        if a.result == "multi":
            issues.append(
                Issue(
                    code="opening_spans_multiple_gaps",
                    severity="blocking",
                    message=f"{name} overlaps {len(a.gaps)} wall gaps; one marker "
                    "must fill exactly one gap",
                    sources=[m.ref] + _refs(gwalls),
                )
            )
        elif a.result == "host":
            g = a.gaps[0]
            issues.append(
                Issue(
                    code="opening_host_mismatch",
                    severity="blocking",
                    message=f"{name} sits between collinear walls that differ in "
                    f"thickness ({g.a.thickness:g} vs {g.b.thickness:g} mm) or "
                    f"centreline ({_geom(g.a)[1]:g} vs {_geom(g.b)[1]:g})",
                    sources=[m.ref] + _refs(gwalls),
                )
            )
        elif a.result == "material" or (
            a.result == "none"
            and any(box(*m.rect).intersection(p).area > tol for p in jpolys)
        ):
            issues.append(
                Issue(
                    code="opening_marker_without_gap",
                    severity="blocking",
                    message=f"{name} overlaps wall or junction material; break the "
                    "wall lines so the marker exactly fills a gap",
                    sources=[m.ref],
                )
            )
        elif a.result == "none":
            issues.append(
                Issue(
                    code="opening_marker_outside_wall",
                    severity="blocking",
                    message=f"{name} overlaps no wall or wall gap",
                    sources=[m.ref],
                )
            )
        elif a.result == "mismatch":
            d = ", ".join(
                f"{k} {v:+g} mm"
                for k, v in zip(("x0", "y0", "x1", "y1"), a.deltas, strict=True)
            )
            issues.append(
                Issue(
                    code="opening_marker_mismatch",
                    severity="blocking",
                    message=f"{name} does not exactly fill its wall gap "
                    f"(marker - gap: {d}); no snapping",
                    sources=[m.ref] + _refs(gwalls),
                )
            )
    return Resolution(out_walls, junctions, found, pair_in, issues, unmarked, closures, junction_issues)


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
    Door sill has no flag (always defaulted).
    `edited`: marker handle -> (height, sill the user gave in an edit (None = not given), width changed, offset
    changed). Only those values are `user_modified`; the rest keep their provenance.
    """
    edited = edited or {}
    s, cap = settings, settings.unmapped_ref_cap
    defaults = {
        "door": (s.default_door_height_mm, s.default_door_sill_mm),
        "window": (s.default_window_height_mm, s.default_window_sill_mm),
    }
    measured_default = "user_provided" if from_user else "source_extracted"
    # span start (y, x): the opening id order, also used for issue refs
    found = sorted(found, key=lambda o: (o.ends[0][1], o.ends[0][0]) if o.ends else
                   (o.c, o.lo) if o.axis == "h" else (o.lo, o.c))
    openings, issues = [], []
    for kind in ("door", "window"):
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
                    message=f"{len(mine_d)} {kind} opening(s): {', '.join(dflt)} from "
                    f"provisional Settings defaults (not in the DXF){more}",
                    sources=[o.marker.ref for o in mine_d[:cap]],
                )
            )
        for o in mine:
            ov = edited.get(o.marker.ref.entity_handle, (None, None))[:2]
            h, h_src = (ov[0], "user_modified") if ov[0] is not None else (h0, h0_src)
            sill, sill_src = (ov[1], "user_modified") if ov[1] is not None else (sill0, sill0_src)
            if wall_height is not None and sill + h > wall_height + s.tolerance_mm:
                issues.append(
                    Issue(
                        code="opening_exceeds_wall_height",
                        severity="blocking",
                        message=f"{kind} marker {o.marker.ref.entity_handle}: sill "
                        f"{sill:g} + height {h:g} = {sill + h:g} mm exceeds wall "
                        f"height {wall_height:g} mm; opening omitted",
                        sources=[o.marker.ref] + [j.ref for j in o.jambs],
                    )
                )
                continue
            ends = o.ends or (
                ((o.lo, o.c), (o.hi, o.c))
                if o.axis == "h"
                else ((o.c, o.lo), (o.c, o.hi))
            )
            openings.append((o, ends, h, h_src, sill, sill_src))
    openings.sort(key=lambda t: (t[1][0][1], t[1][0][0]))
    details = [_detail(o, h, sill, s) for o, _, h, _, sill, _ in openings]
    bare = [t[0] for t, d in zip(openings, details, strict=True) if d is None]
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
            offset=Measured(value=o.offset, source=_span_source(o, measured_default, edited, 3)),
            width=Measured(value=o.hi - o.lo, source=_span_source(o, measured_default, edited, 2)),
            height=Measured(value=h, source=h_src),
            sill_height=Measured(value=sill, source=sill_src),
            sources=[o.marker.ref] + [j.ref for j in o.jambs],
            detail=d,
        )
        for n, ((o, ends, h, h_src, sill, sill_src), d) in enumerate(zip(openings, details, strict=True), 1)
    ], issues


def _span_source(o: FoundOpening, measured_default: str, edited: dict, flag: int) -> str:
    if o.marker.inferred:
        return "inferred"
    changed = edited.get(o.marker.ref.entity_handle, (None, None, False, False))[flag]
    return "user_modified" if changed else measured_default


def _detail(o: FoundOpening, height: float, sill: float, s: Settings) -> OpeningDetail | None:
    """Frame + panel sizes; None when the frame leaves no room for the panel (no guessing)."""
    fw = s.opening_frame_width_mm
    if o.hi - o.lo <= 2 * fw or height <= (fw if o.kind == "door" else 2 * fw):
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
    for o in (f for f in found if f.kind == "door"):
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
