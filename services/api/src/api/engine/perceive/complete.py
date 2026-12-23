"""Complete intent (inferred walls only): straighten traced lines, read windows from lines inside a wall,
join wall ends that almost meet and close rooms across doorways. Every change is inferred and
reported; nothing here runs for a drawing whose layers are mapped."""

import math
from bisect import bisect_left, bisect_right
from collections.abc import Sequence

from shapely import STRtree, set_precision
from shapely.geometry import Point, Polygon, box

from api.engine.adapters.dxf.split import strip_floor_prefix
from api.engine.canonical.model import Issue
from api.engine.conventions import known_roles, layer_hint_role
from api.engine.geometry2d.openings import Marker
from api.engine.geometry2d.rooms import RoomPiece, free_ends
from api.engine.geometry2d.union import unary_union
from api.engine.geometry2d.walls import (
    JunctionPiece,
    PairedWall,
    Segment,
    _axial,
    _ring,
)
from api.engine.settings import Settings


def _near_axis(s: Segment, jitter: float, settings: Settings) -> tuple[str, float] | None:
    """(axis, how far off it) of a line that is straight but for tracing wobble."""
    dx, dy = abs(s.end[0] - s.start[0]), abs(s.end[1] - s.start[1])
    axis, major, minor = ("h", dx, dy) if dx >= dy else ("v", dy, dx)
    slope = math.tan(math.radians(settings.trace_axis_tol_deg))
    return (axis, minor) if major > 0 and (minor <= major * slope or (minor <= jitter and major > 2 * minor)) else None


def traced(segments: list[Segment], settings: Settings) -> bool:
    """Vectorised from a picture: many long nearly-straight lines are not exactly straight (CAD lines are)."""
    off = [got[1] for s in segments if math.dist(s.start, s.end) >= settings.wall_thickness_min_mm
           and (got := _near_axis(s, min(settings.trace_jitter_mm), settings))]
    return bool(off) and sum(v > settings.diagonal_tol_mm for v in off) >= settings.trace_jitter_share * len(off)


def straighten(segments: list[Segment], jitter: float, settings: Settings) -> tuple[list[Segment], list[Segment], float]:
    """(segments with the traced pieces made straight lines, the drawn pieces that changed, largest shift in mm).
    A joined line keeps its longest piece's handle."""
    lines, out = {"h": [], "v": []}, []
    for s in segments:
        if got := _near_axis(s, jitter, settings):
            i = 0 if got[0] == "h" else 1
            lo, hi = sorted((s.start[i], s.end[i]))
            lines[got[0]].append(((s.start[1 - i] + s.end[1 - i]) / 2, lo, hi, s))
        else:
            out.append(s)

    clusters, cs = {}, {}  # axis -> [(coordinate, pieces)], its coordinates
    for axis, found in lines.items():
        groups: list[list] = []
        for p in sorted(found, key=lambda p: p[0]):
            if groups and p[0] - groups[-1][0][0] <= jitter:
                groups[-1].append(p)
            else:
                groups.append([p])
        clusters[axis] = [(sum(c * (hi - lo) for c, lo, hi, _ in g) / sum(hi - lo for _, lo, hi, _ in g), g)
                          for g in groups]
        cs[axis] = [c for c, _ in clusters[axis]]

    def snap(v: float, other: str) -> float:  # an end onto the crossing line it nearly reaches: exact corners
        near = cs[other][max(bisect_left(cs[other], v) - 1, 0):][:2]
        best = min(near, key=lambda c: abs(c - v), default=v)
        return best if abs(best - v) <= jitter else v

    changed, shift = [], 0.0
    for axis, groups in clusters.items():
        for c, g in groups:
            chains: list[list] = []
            reach = -math.inf
            for p in sorted(g, key=lambda p: p[1]):
                if p[1] - reach <= settings.trace_join_gap_mm:
                    chains[-1].append(p)
                else:
                    chains.append([p])
                reach = max(reach, p[2])
            for chain in chains:
                s = max(chain, key=lambda p: p[2] - p[1])[3]
                lo = snap(min(p[1] for p in chain), "v" if axis == "h" else "h")
                hi = snap(max(p[2] for p in chain), "v" if axis == "h" else "h")
                if hi <= lo:  # both ends snap to one line: a tick, kept as drawn
                    out += [p[3] for p in chain]
                    continue
                a, b = ((lo, c), (hi, c)) if axis == "h" else ((c, lo), (c, hi))
                new = Segment(s.handle, s.layer, a, b)
                if len(chain) > 1 or max(min(math.dist(p, a), math.dist(p, b)) for p in (s.start, s.end)) > settings.tolerance_mm:
                    changed += [p[3] for p in chain]
                    shift = max(shift, *(abs(p[0] - c) for p in chain))
                out.append(new)
    return out, changed, shift


def short_strokes(segments: list[Segment], settings: Settings) -> tuple[list[Segment], list[Segment]]:
    """(kept, left out) of straightened traced lines: short ones are lettering and symbol fragments, except jambs."""
    tol, least = settings.diagonal_tol_mm, settings.trace_min_line_mm
    axial = [a for s in segments if math.dist(s.start, s.end) >= least and (a := _axial(s, tol))]
    long = {axis: sorted((a for a in axial if a.axis == axis), key=lambda a: a.c) for axis in "hv"}
    cs = {axis: [a.c for a in found] for axis, found in long.items()}

    def on_long(p, axis: str) -> bool:  # p lies on a long line crossing a stroke of this axis
        i, other = (1, "v") if axis == "h" else (0, "h")
        first, last = bisect_left(cs[other], p[1 - i] - tol), bisect_right(cs[other], p[1 - i] + tol)
        return any(a.lo - tol <= p[i] <= a.hi + tol for a in long[other][first:last])

    kept, out = [], []
    for s in segments:
        keep = math.dist(s.start, s.end) >= least or (
            (a := _axial(s, tol)) is not None and a.hi - a.lo <= settings.wall_thickness_max_mm
            and on_long(s.start, a.axis) and on_long(s.end, a.axis))
        (kept if keep else out).append(s)
    return kept, out


def _rect(axis: str, lo: float, hi: float, c0: float, c1: float) -> tuple[float, float, float, float]:
    return (lo, c0, hi, c1) if axis == "h" else (c0, lo, c1, hi)


def windows(segments: list[Segment], settings: Settings, skip=(), only=None) -> tuple[list[Segment], list[Marker]]:
    """A line inside a wall, between faces that run on past both of its ends (the third line of a window symbol),
    is a window: the line leaves the pairing, the faces are cut at its ends and an inferred marker fills the gap.
    `skip` = marker rects that did not resolve into an opening: their lines stay as drawn. `only` (when given) =
    the rects to read, every other candidate stays as drawn too."""
    tol = settings.tolerance_mm
    lo_w, hi_w = settings.bridged_opening_width_mm
    t_min, t_max = settings.wall_thickness_min_mm, settings.wall_thickness_max_mm
    axial = [a for s in segments if (a := _axial(s, tol))]
    drop, found = set(), []  # inner lines; (axis, lo, hi, c0, c1, line)
    by_axis = {axis: sorted((a for a in axial if a.axis == axis), key=lambda a: a.c) for axis in "hv"}
    cs = {axis: [a.c for a in v] for axis, v in by_axis.items()}
    for m in sorted((a for a in axial if lo_w <= a.hi - a.lo <= hi_w), key=lambda a: (a.axis, a.c, a.lo)):
        runs: dict[float, list] = {}
        first, last = bisect_right(cs[m.axis], m.c - t_max), bisect_left(cs[m.axis], m.c + t_max)
        for a in by_axis[m.axis][first:last]:
            if abs(a.c - m.c) > tol:
                runs.setdefault(a.c, []).append((a.lo, a.hi))

        def past(c, m=m, runs=runs):  # the line at c is unbroken from before the window to after it
            reach = m.lo - t_min
            for lo, hi in sorted(runs[c]):
                if lo <= reach + tol:
                    reach = max(reach, hi)
            return reach >= m.hi + t_min - tol

        faces = [c for c in runs if past(c)]
        below, above = max((c for c in faces if c < m.c), default=None), min((c for c in faces if c > m.c), default=None)
        if below is None or above is None or not t_min <= above - below <= t_max:
            continue
        if abs(m.c - (above + below) / 2) > (above - below) / 4:
            continue
        rect = _rect(m.axis, m.lo, m.hi, below, above)
        if rect in skip or (only is not None and rect not in only):
            continue
        drop.add(m.seg)
        if not any(w[0] == m.axis and w[3:5] == (below, above) and w[1] < m.hi and m.lo < w[2] for w in found):
            found.append((m.axis, m.lo, m.hi, below, above, m.seg))
    if not found:
        return segments, []
    out = []
    for s in segments:
        if s in drop:
            continue
        a = _axial(s, tol)
        cuts = [(lo, hi) for axis, lo, hi, c0, c1, _ in found
                if a and a.axis == axis and min(abs(a.c - c0), abs(a.c - c1)) <= tol and a.lo < hi and lo < a.hi]
        if not cuts:
            out.append(s)
            continue
        at = a.lo
        for lo, hi in [*sorted(cuts), (a.hi, a.hi)]:
            if lo - at > tol:
                p, q = ((at, a.c), (lo, a.c)) if a.axis == "h" else ((a.c, at), (a.c, lo))
                out.append(Segment(s.handle, s.layer, p, q))
            at = max(at, hi)
    return out, [Marker("window", s.ref, _rect(axis, lo, hi, c0, c1), inferred=True)
                 for axis, lo, hi, c0, c1, s in found]


def _span(w: PairedWall, at: float | None = None) -> tuple[int, float, float, float]:
    """(axis index along the wall, centreline coordinate, lo, hi); of a wall that leans, the coordinate at `at`."""
    i = 0 if abs(w.end[1] - w.start[1]) <= abs(w.end[0] - w.start[0]) else 1
    c = w.start[1 - i]
    if at is not None and w.end[1 - i] != c:
        c += (at - w.start[i]) * (w.end[1 - i] - c) / (w.end[i] - w.start[i])
    return (i, c, *sorted((w.start[i], w.end[i])))


def _strip(i: int, a: float, b: float, c: float, t: float) -> Polygon:
    (a, b), h = sorted((a, b)), t / 2
    return box(a, c - h, b, c + h) if i == 0 else box(c - h, a, c + h, b)


def _opening_layer(layer: str, settings: Settings) -> bool:
    role = known_roles(settings).get(strip_floor_prefix(layer, settings).upper()) or layer_hint_role(layer, settings)
    return role in ("door", "window", "door or window")


def _capped(lines: Sequence[Segment], i: int, c: float, t: float, lo: float, hi: float, layer: str,
            settings: Settings) -> bool:
    """A line of this layer crosses the wall strip at both jambs."""
    slack = settings.role_face_tolerance_mm

    def across(at: float) -> bool:
        return any(s.layer == layer and abs(s.start[i] - at) <= slack and abs(s.end[i] - at) <= slack
                   and abs(abs(s.start[1 - i] - s.end[1 - i]) - t) <= 2 * slack
                   and abs((s.start[1 - i] + s.end[1 - i]) / 2 - c) <= slack for s in lines)

    return across(lo) and across(hi)


def _spanned(lines: Sequence[Segment], i: int, c: float, t: float, a: float, b: float, settings: Settings) -> bool:
    """Lines inside the wall strip run from one jamb of the gap a..b to the other: drawn glazing (window frames, a
    sliding door). They must stop at the jambs (a grid line running through is none) and be on two faces or more.
    Two lines that only carry on the wall faces may be the edge of a slab or a beam: they are glazing on a door or
    window layer, or closed by a line across the wall at both jambs."""
    lo, hi = sorted((a, b))
    slack = settings.role_face_tolerance_mm
    found = []
    for s in lines:
        (p, q), across = sorted((s.start[i], s.end[i])), (s.start[1 - i], s.end[1 - i])
        if (all(abs(v - c) <= t / 2 + slack for v in across) and lo - t <= p < q <= hi + t
                and q > lo and p < hi):
            found.append((p, q, round(across[0]), s.layer))
    if len({f[2] for f in found}) < 2:
        return False
    within = {f[2] for f in found if abs(f[2] - c) < t / 2 - slack - 0.5}  # 0.5: `across` is rounded
    if len(within) < 2 and not any(_opening_layer(f[3], settings) or _capped(lines, i, c, t, lo, hi, f[3], settings)
                                   for f in found):
        return False
    reach = lo
    for p, q, *_ in sorted(found):
        if p > reach + settings.heal_gap_max_mm:
            break
        reach = max(reach, q)
    return reach >= hi - settings.heal_gap_max_mm


def _closet_fronts(free: list[tuple[PairedWall, tuple[float, float]]], shapes: list[Polygon], settings: Settings,
                   ) -> list[tuple[Polygon, PairedWall]]:
    """The openings beside a wall end that another wall, or a corner, ends level with (the front of a closet), at
    most a doorway apart and with a closed space behind (`closed_behind`): (the strip that closes it, the wall)."""
    least, most = settings.bridged_opening_width_mm[0], settings.complete_virtual_max_mm
    slack, tree, found = settings.role_face_tolerance_mm, STRtree(shapes), []

    def solid(i: int, a: float, b: float, c0: float, c1: float):  # what is built in this box
        (a, b), (c0, c1) = sorted((a, b)), sorted((c0, c1))
        area = box(a, c0, b, c1) if i == 0 else box(c0, a, c1, b)
        return area, unary_union([shapes[k].intersection(area) for k in tree.query(area)])

    grown = unary_union(shapes).buffer(settings.complete_snap_mm / 2, join_style="mitre")  # joins ends that almost meet

    def closed_behind(i: int, back: float, out: int, a: float, b: float, strip: Polygon) -> bool:
        """The space behind the gap a..b is closed once the gap is. As wide as the gap, it must also be too small for
        a room: else it is a corridor. A doorway is narrower than what is behind it."""
        reach, mid = settings.complete_snap_mm / 2, (a + b) / 2
        inside = box(*grown.bounds).difference(unary_union([grown, strip.buffer(reach, join_style="mitre")]))
        at = back - out * (reach + least / 2) / 2  # clear of the grown strip, within the clear depth
        probe = Point((at, mid) if i == 0 else (mid, at))
        pocket = next((g for g in getattr(inside, "geoms", [inside]) if g.distance(probe) <= slack), None)
        if pocket is None or pocket.touches(box(*grown.bounds).exterior):
            return False
        side = 1 if b > a else -1
        cheeks = [solid(i, back - out * slack, back - out * least, f, f + s * settings.wall_thickness_min_mm / 2)
                  for f, s in ((a, -side), (b, side))]
        return (any(built.area < whole.area * 0.99 for whole, built in cheeks)
                or pocket.buffer(reach, join_style="mitre").area < settings.room_seed_area_m2[0] * 1e6)

    for w, p in free:
        if w.start[0] != w.end[0] and w.start[1] != w.end[1]:
            continue
        i, c, _, hi = _span(w)
        end, out, depth = p[i], 1 if p[i] == hi else -1, w.thickness
        for side in (1, -1):
            face = c + side * w.thickness / 2
            _, wall = solid(i, end - out * slack, end - out * depth, face + side * slack, face + side * (most + slack))
            if wall.is_empty:
                continue
            x0, y0, x1, y1 = wall.bounds
            near = ((y0, y1) if i == 0 else (x0, x1))[0 if side > 0 else 1]
            if not least <= abs(near - face) <= most:
                continue
            block, built = solid(i, end - out * slack, end - out * depth, near, near + side * depth / 2)
            _, past = solid(i, end + out * slack, end + out * depth, near, near + side * depth / 2)
            _, behind = solid(i, end, end - out * (depth + least), face + side * slack, near - side * slack)
            strip, _ = solid(i, end, end - out * depth, face, near)
            if (built.area >= block.area * 0.99 and past.area <= slack * depth and behind.area <= slack * depth
                    and closed_behind(i, end - out * depth, out, face, near, strip)
                    and not any(strip.intersection(s).area > slack * depth for s, _ in found)):
                found.append((strip, w))
    return found


def _without_alcoves(solid: list[Polygon], virtual: list[JunctionPiece], settings: Settings) -> list[JunctionPiece]:
    """The virtual edges without those that cut a recess too small for a room off the room it opens into: with no
    door or window drawn in the gap, a shower or a niche is part of its room."""
    union = unary_union([*solid, *(Polygon(v.polygon) for v in virtual)])
    regions = [Polygon(r) for g in getattr(union, "geoms", [union]) if isinstance(g, Polygon) for r in g.interiors]
    least = settings.room_seed_area_m2[0] * 1e6

    def alcove(v: JunctionPiece) -> bool:
        edge = Polygon(v.polygon).exterior
        beside = [r.area for r in regions if r.exterior.intersection(edge).length > settings.wall_thickness_max_mm]
        return len(beside) == 2 and min(beside) < least <= max(beside)

    return [v for v in virtual if not alcove(v)]


def complete(
    walls: list[PairedWall], pieces: list[JunctionPiece], settings: Settings, drawn: Sequence[Segment] = (),
    avoid: Sequence[Polygon] = (),
) -> tuple[list[JunctionPiece], list[JunctionPiece], list[Issue]]:
    """(solid fills, virtual room edges, issues) for the open wall ends. The walls keep their measured lengths.
    Nothing is put where it reaches into `avoid`.
    A wall within diagonal_angle_tol_deg of an axis counts as on it, its place taken where the other wall meets it.
    shortcut: other turned walls are left open, add rotated frames when traced diagonal plans need it."""
    tol, snap = settings.tolerance_mm, settings.complete_snap_mm
    slope = math.tan(math.radians(settings.diagonal_angle_tol_deg))
    lean = lambda w: min(d := (abs(w.end[0] - w.start[0]), abs(w.end[1] - w.start[1]))) / max(d)
    straight = [w for w in walls if lean(w) <= slope]
    shapes = [w.rect() for w in walls] + [Polygon(j.polygon) for j in pieces]
    tree, added = STRtree(shapes), []
    fills, virtual, joined, closed = [], [], [], []
    barred = lambda shape: any(a.intersection(shape).area > tol for a in avoid)
    free = free_ends(walls, pieces, settings)
    for w, p in free:
        if w not in straight:
            continue
        i, _, _, hi = _span(w)
        c, end, out = p[1 - i], p[i], 1 if p[i] == hi else -1
        hits = []  # (gap to the near face, negative inside the target; how far the target falls short sideways, target)
        for t in straight:
            if t is w:
                continue
            j = _span(t)[0]
            _, tc, tlo, thi = _span(t, c if j != i else end)
            if j != i:
                gap, short = (tc - end) * out - t.thickness / 2, max(tlo - c, c - thi, 0.0) - w.thickness / 2
                if gap + t.thickness > tol and short <= snap:
                    hits.append((gap, max(short, 0.0), t))
            elif abs(tc - c) <= (w.thickness + t.thickness) / 4:
                gap = ((tlo if out > 0 else thi) - end) * out
                if gap > tol:
                    hits.append((gap, 0.0, t))
        if not hits:
            continue
        gap, short, t = min(hits, key=lambda h: (max(h[0], 0.0), h[1]))
        j = _span(t)[0]
        straight_on = j == i
        _, tc, tlo, thi = _span(t, end if straight_on else c)
        ids = [w.id, t.id]
        if gap <= snap:
            far = end + out * (gap + (t.thickness if j != i else 0))
            shape = _strip(i, end, far, c, w.thickness)
            if j != i and short > tol:  # an L: the other wall stops short of this one too
                tip = tlo if c < tlo else thi
                shape = unary_union([shape, _strip(j, tip, c + (w.thickness / 2 if c < tip else -w.thickness / 2), tc, t.thickness)])
            near = [shapes[i] for i in tree.query(shape)] + [a for a in added if a.intersects(shape)]
            left = shape.difference(unary_union(near))
            if lean(w) or lean(t):  # a corner float noise beside a turned wall's own makes later unions fail
                left = set_precision(left, tol * 1000)
            for part in getattr(left, "geoms", [left]):
                if (isinstance(part, Polygon) and part.area > tol and not part.interiors
                        and len(_ring(part)) > 2 and not barred(part)):  # float noise has no ring left
                    # "gap": its own id says the fill bridges what was not drawn, unlike a measured corner
                    fills.append(JunctionPiece(f"junction-gap-{len(fills) + 1:03d}", _ring(part), ids))
                    joined.append((w, t))
                    added.append(part)
        elif ((short <= tol or not straight_on)  # a doorway in a corner: the other wall starts past this one
              and (gap <= settings.complete_virtual_max_mm
                   or _spanned(drawn, i, c, w.thickness, end, end + out * gap, settings))):
            shape = _strip(i, end, end + out * gap, c, w.thickness)
            if not straight_on and short > tol:
                tip = tlo if c < tlo else thi
                shape = unary_union([_strip(i, end, end + out * (gap + t.thickness), c, w.thickness),
                                     _strip(j, tip, c + (w.thickness / 2 if c < tip else -w.thickness / 2), tc,
                                            t.thickness)])
            elif lean(t) or lean(w):  # up to the leaning face itself: a level end would leave a sliver open there
                shape = _strip(i, end - out * w.thickness * lean(w), end + out * (gap + t.thickness / 2), c, w.thickness).difference(
                    unary_union([w.rect(), t.rect()]))
                shape = set_precision(shape, tol * 1000)  # as above: noise beside a corner makes its ring cross itself
                shape = max(getattr(shape, "geoms", [shape]), key=lambda g: g.area)
            virtual.append(JunctionPiece(f"virtual-{len(virtual) + 1:03d}", _ring(shape), ids))
            closed.append((w, t))
    kept = _without_alcoves([*shapes, *added], virtual, settings) if virtual else []
    kept = [v for v in kept if not barred(Polygon(v.polygon))]
    closed = [pair for pair, v in zip(closed, virtual, strict=True) if v in kept]
    virtual = kept
    for shape, w in _closet_fronts(free, [*shapes, *added], settings):
        if barred(shape):
            continue
        virtual.append(JunctionPiece(f"virtual-{len(virtual) + 1:03d}", _ring(shape), [w.id]))
        closed.append((w,))
    issues = []
    cap = settings.unmapped_ref_cap
    for code, found, what in (
        ("wall_ends_joined", joined,
         (f"wall end(s) within {snap:g} mm of another wall were joined to it with a solid fill (inferred, not "
          f"drawn): {', '.join(f.id for f in fills)}")),
        ("room_closed_virtually", closed,
         (f"opening(s) of up to {settings.complete_virtual_max_mm:g} mm between a wall end and a wall were closed "
          "for the room outline only (a wider one only where window or door lines span it); nothing solid was "
          "built there")),
    ):
        if found:
            issues.append(Issue(
                code=code, severity="warning", message=f"{len(found)} {what}",
                sources=list(dict.fromkeys(s.ref for pair in found for x in pair for s in x.sources))[:cap]))
    return fills, virtual, issues


def open_passages(edges: Sequence[JunctionPiece], rooms: Sequence[RoomPiece], walls: Sequence[PairedWall],
                  drawn: Sequence[Segment], settings: Settings) -> list[tuple[Marker, list[Segment], bool]]:
    """The virtual edges with a room on each side: (the open passage, the wall faces to add through it, whether they run
    across the wall that ends there, so that their thickness is assumed). At most one line may be drawn along the gap (the
    edge of the floor, a closet front): two are a wall or glass. A line drawn there is the passage's source, else the wall."""
    slack, out = settings.role_face_tolerance_mm, []
    lo, hi = settings.bridged_opening_width_mm
    spaces, by_id = [(r.id, Polygon(r.polygon, r.holes)) for r in rooms], {w.id: w for w in walls}
    for v in edges:
        shape, w = Polygon(v.polygon), by_id[v.wall_ids[0]]
        x0, y0, x1, y1 = shape.bounds
        # the gap runs along the axis on which the edge is not as thick as its wall
        i = 0 if abs((y1 - y0) - w.thickness) <= abs((x1 - x0) - w.thickness) else 1
        (a, b), (c0, c1) = ((x0, x1), (y0, y1)) if i == 0 else ((y0, y1), (x0, x1))
        if shape.symmetric_difference(box(x0, y0, x1, y1)).area > slack * shape.length or not lo <= b - a <= hi:
            continue
        beside = [{n for n, g in spaces if g.intersects(Point(*((a + b) / 2, c)[:: 1 - 2 * i]))}
                  for c in (c0 - 2 * slack, c1 + 2 * slack)]
        along = [s for s in drawn if all(c0 - slack <= p[1 - i] <= c1 + slack for p in (s.start, s.end))
                 and min(b, max(s.start[i], s.end[i])) - max(a, min(s.start[i], s.end[i])) > slack]
        at = [s.start[1 - i] for s in along]
        if not all(beside) or beside[0] == beside[1] or at and max(at) - min(at) > slack:
            continue
        if any(shape.intersection(box(*m.rect)).area > slack * shape.length for m, _, _ in out):  # two walls end at one gap
            continue
        ref = along[0].ref if along else w.sources[0].ref
        faces = [Segment(ref.entity_handle, ref.layer, *((s, c)[:: 1 - 2 * i] for s in (a, b))) for c in (c0, c1)]
        out.append((Marker("opening", ref, (x0, y0, x1, y1), inferred=True, placed=True), faces, bool(along) or _span(w)[0] != i))
    return out
