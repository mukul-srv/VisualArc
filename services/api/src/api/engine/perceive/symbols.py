"""Door and window symbols read by their shape, on any layer or in a block, and put on the wall they are drawn on.

Runs after the walls are read once. A symbol in a wall gap says what the gap is; one drawn over a wall that runs
through says where an opening is in it. Everything read here is `inferred`, and `read_symbols` says what it did.
A layer or block name is not needed; it only decides between a sliding door and a sliding window."""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace

import ezdxf
from ezdxf.path import make_path
from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree

from api.engine.canonical.model import Issue, Point2, SourceRef
from api.engine.conventions import layer_hint_role
from api.engine.geometry2d.openings import FoundOpening, Marker, Resolution
from api.engine.geometry2d.walls import JunctionPiece, PairedWall, Segment
from api.engine.perceive.primitives import _flatten, edges
from api.engine.settings import Settings


@dataclass(frozen=True)
class Swing:
    """An arc of up to about a quarter turn: a door swing if it has a leaf or a gap."""
    ref: SourceRef
    centre: Point2
    ends: tuple[Point2, Point2]
    radius: float


@dataclass
class Host:
    """Walls on one line with one thickness: `solid` stretches, and the gaps between them."""
    start: Point2
    along: Point2
    half: float
    solid: list[tuple[float, float]] = field(default_factory=list)
    drawn: list[tuple[float, float, FoundOpening]] = field(default_factory=list)  # openings a drawn marker made: they stay
    bridged: list[tuple[float, float, FoundOpening | None]] = field(default_factory=list)  # gaps with no marker
    cut: list[tuple[float, float]] = field(default_factory=list)  # what crossing walls or corners leave of a gap
    corners: list[tuple[float, float]] = field(default_factory=list)  # from an end of the wall to the wall that crosses it
    faces: list[float] = field(default_factory=list)  # where its drawn face lines end: past the wall at an outer corner
    pieces: list[tuple[float, float, "Host"]] = field(default_factory=list)  # each wall on the line, as it was read

    def local(self, p: Point2) -> Point2:
        dx, dy = p[0] - self.start[0], p[1] - self.start[1]
        (ux, uy) = self.along
        return dx * ux + dy * uy, dy * ux - dx * uy

    def world(self, s: float, v: float) -> Point2:
        (ux, uy), (x, y) = self.along, self.start
        return x + s * ux - v * uy, y + s * uy + v * ux


@dataclass(frozen=True)
class Found:
    kind: str
    lo: float
    hi: float
    refs: tuple[SourceRef, ...]
    why: str
    run: tuple[float, float] | None = None  # how far the wall is run on for it, when that is more than the opening


def collect(entities, mm, settings: Settings) -> tuple[list[Segment], list[Swing]]:
    """Every straight line and every door-swing-like arc drawn, block contents included. The pieces of a block carry
    its INSERT's handle."""
    lines, swings = [], []
    for e in entities:
        if e.dxf.layer.upper() in settings.ignore_layers:
            continue
        try:
            for v in _flatten(e, settings.max_block_depth) if e.dxftype() == "INSERT" else (e,):
                layer = e.dxf.layer if v.dxf.layer == "0" else v.dxf.layer
                ref = SourceRef(layer=layer, entity_handle=e.dxf.handle)
                if got := edges(v, mm, settings):
                    lines += [Segment(ref.entity_handle, layer, s.start, s.end) for s in got[0]]
                swings += _swings(v, ref, mm, settings)
        except (ValueError, TypeError, AttributeError, ZeroDivisionError, ezdxf.DXFError):  # a zero-scale block
            continue
    return sorted(set(lines), key=lambda s: (s.start, s.end, s.handle)), sorted(
        set(swings), key=lambda a: (a.centre, a.ends, a.ref.entity_handle))


def _swings(v, ref: SourceRef, mm, settings: Settings) -> list[Swing]:
    kind = v.dxftype()
    if kind in ("LWPOLYLINE", "POLYLINE") and v.has_arc:
        return [s for part in v.virtual_entities() for s in _swings(part, ref, mm, settings)]
    if kind not in ("ARC", "ELLIPSE", "LWPOLYLINE", "POLYLINE"):
        return []
    pts = [mm(p) for p in (make_path(v).flattening(0.01 * v.dxf.radius) if kind == "ARC" else make_path(v).flattening(1.0)
                           if kind == "ELLIPSE" else make_path(v).control_vertices())]
    if len(pts) < (3 if kind == "ARC" else settings.symbol_arc_min_points):  # an arc too flat to have a turn has two
        return []
    if (circle := _circle(pts[0], pts[len(pts) // 2], pts[-1])) is None:
        return []
    centre, r = circle
    slack = settings.block_rel_tolerance
    lo, hi = settings.door_leaf_mm[0], settings.symbol_width_mm[1]  # over `door_leaf_mm`: a garage door, see `read_symbols`
    turn = _turn(centre, pts[0], pts[-1])
    if (not lo <= r <= hi or any(abs(math.dist(p, centre) - r) > slack / 2 * r for p in pts)
            or not settings.symbol_arc_min_deg <= turn <= settings.block_swing_span_deg[1]):
        return []
    return [Swing(ref, centre, tuple(sorted((pts[0], pts[-1]))), r)]


def _circle(a: Point2, b: Point2, c: Point2) -> tuple[Point2, float] | None:
    (bx, by), (cx, cy) = (b[0] - a[0], b[1] - a[1]), (c[0] - a[0], c[1] - a[1])
    d = 2 * (bx * cy - by * cx)
    if abs(d) < 1e-9:
        return None
    x = (cy * (bx * bx + by * by) - by * (cx * cx + cy * cy)) / d
    y = (bx * (cx * cx + cy * cy) - cx * (bx * bx + by * by)) / d
    return (a[0] + x, a[1] + y), math.hypot(x, y)


def _turn(c: Point2, a: Point2, b: Point2) -> float:
    d = math.degrees(math.atan2(a[1] - c[1], a[0] - c[0]) - math.atan2(b[1] - c[1], b[0] - c[0])) % 360
    return min(d, 360 - d)


def hosts(walls: Sequence[PairedWall], openings: Sequence[FoundOpening], junctions: Sequence[JunctionPiece],
          settings: Settings) -> list[Host]:
    slack = settings.role_face_tolerance_mm
    made: dict[str, list[FoundOpening]] = {}
    for o in openings:
        made.setdefault(o.wall_id, []).append(o)
    out: list[Host] = []
    for w in sorted(walls, key=lambda w: (w.start, w.end)):
        length = math.dist(w.start, w.end)
        along = ((w.end[0] - w.start[0]) / length, (w.end[1] - w.start[1]) / length)
        h = next((h for h in out if abs(h.half - w.thickness / 2) <= slack
                  and abs(h.along[0] * along[1] - h.along[1] * along[0]) * length <= slack
                  and abs(h.local(w.start)[1]) <= slack and abs(h.local(w.end)[1]) <= slack), None)
        if h is None:
            out.append(h := Host(w.start, along, w.thickness / 2))
        at, end = sorted((h.local(w.start)[0], h.local(w.end)[0]))
        h.faces += [h.local(p)[0] for x in w.sources for p in (x.start, x.end)]
        h.pieces.append((at, end, Host(w.start, along, w.thickness / 2)))
        for lo, hi, o in sorted(((*_ends(h, o), o) for o in made.get(w.id, ())), key=lambda x: x[:2]):
            if o.marker.inferred:
                h.bridged.append((lo, hi, o))
            else:
                h.drawn.append((lo, hi, o))
            h.solid.append((at, lo))
            at = hi
        h.solid.append((at, end))
    solids = [Polygon(j.polygon) for j in junctions]
    own = [range(0)] * len(out)  # which of the solids are the host's own walls
    for n, h in enumerate(out):
        own[n] = range(len(solids), len(solids) + len(h.pieces))
        solids += [Polygon([p.world(s, v) for s, v in ((0, -p.half), (b - a, -p.half), (b - a, p.half), (0, p.half))])
                   for a, b, p in h.pieces]
    tree = STRtree(solids)
    for n, h in enumerate(out):
        h.solid = _merged(h.solid, slack)
        for lo, hi in _merged([(a, b) for a, b, _ in h.pieces], slack):
            for sign, end in ((-1, lo), (1, hi)):
                if (found := _beyond(h, sign, end, solids, tree, settings)) is None:
                    continue
                a, b, met = found
                if met in own[n]:
                    if sign < 0:  # each gap once
                        continue
                    back = _beyond(h, -1, b, solids, tree, settings)
                    top = back[1] if back else b
                    if a - end <= slack and b - top <= slack and not _joined(h, a, b, solids, tree, own[n], slack):
                        h.bridged.append((a, b, None))
                    elif top - a >= settings.symbol_width_mm[0]:
                        h.cut.append((a, top))
                elif not any(abs(a - x) + abs(b - y) <= slack for x, y in h.corners):
                    h.corners.append((a, b))
    return out


def _joined(h: Host, lo: float, hi: float, solids: list[Polygon], tree: STRtree, own: range, slack: float) -> bool:
    """Another wall lies against a side of the gap or reaches into it, so the gap is no plain break of one wall."""
    lo, hi, v = lo + 2 * slack, hi - 2 * slack, h.half + slack / 2  # over the side, so that a wall against it is met
    strip = Polygon([h.world(*p) for p in ((lo, -v), (hi, -v), (hi, v), (lo, v))])
    return any(solids[i].intersection(strip).length > slack for i in tree.query(strip, predicate="intersects") if i not in own)


def _beyond(h: Host, sign: int, end: float, solids: list[Polygon], tree: STRtree, settings: Settings
            ) -> tuple[float, float, int] | None:
    """The free space from an end of a wall to the next wall that takes up its whole thickness, and which that is."""
    slack, (least, most) = settings.role_face_tolerance_mm, settings.symbol_width_mm
    v = h.half - slack
    far = end + sign * (most + settings.wall_thickness_max_mm)
    strip = Polygon([h.world(end, -v), h.world(far, -v), h.world(far, v), h.world(end, v)])
    met = []
    for i in tree.query(strip, predicate="intersects"):
        part = solids[i].intersection(strip)
        if part.area > slack:
            pts = [h.local(p) for p in part.convex_hull.exterior.coords]
            out = [sign * (p[0] - end) for p in pts]
            met.append((min(out), max(out), max(p[1] for p in pts) - min(p[1] for p in pts) >= 2 * v - slack, int(i)))
    at = max(d for x in (*h.faces, end) if (d := sign * (x - end)) <= settings.wall_thickness_max_mm)
    for a, b, whole, i in sorted(met):
        if a > at + slack:
            if not whole and any(w and a <= c <= a + settings.heal_gap_max_mm for c, _, w, _ in met):
                continue  # it runs into the end of the next wall, off by a drawing slip
            return (*sorted((end + sign * at, end + sign * a)), i) if whole and least <= a - at <= most else None
        at = max(at, b)
    return None


def _facing(a: Swing, every: Sequence[Host], index: "_Lines", settings: Settings) -> tuple[Host, float] | None:
    """A door with no wall in its line: two walls run across it and face each other over exactly the thickness of one of
    them, and the leaf closes from one to the other. (the wall that is missing there, its length); None if none or two."""
    slack, found = settings.role_face_tolerance_mm, []
    near = [(h, lo, hi) for h in every for lo, hi in _merged([(x, y) for x, y, _ in h.pieces], slack)
            if LineString([h.world(lo, 0), h.world(hi, 0)]).distance(Point(a.centre))
            <= a.radius + h.half + 2 * settings.symbol_reach_mm]
    for h, lo, hi in near:
        for k, lo2, hi2 in near:
            p, q = sorted((h.local(k.world(lo2, 0)), h.local(k.world(hi2, 0))))
            wide, across = min(hi, q[0]) - max(lo, p[0]), p[1] - k.half - h.half
            if (abs(p[1] - q[1]) > slack or across < settings.symbol_width_mm[0]
                    or min(abs(wide - 2 * x.half) for x in (h, k)) > slack):
                continue
            v = Host(h.world((max(lo, p[0]) + min(hi, q[0])) / 2, h.half), (-h.along[1], h.along[0]), wide / 2)
            if any(_fills(x, y, 0.0, across, settings) and _leaf_fits(v, a, x, y, index, settings)
                   for x, y, _ in _paired(_swing_spans(v, [a], settings), v, settings)):
                found.append((v, across))
    return found[0] if len(found) == 1 else None


def _ends(h: Host, o: FoundOpening) -> tuple[float, float]:
    ends = o.ends or (((o.lo, o.c), (o.hi, o.c)) if o.axis == "h" else ((o.c, o.lo), (o.c, o.hi)))
    return tuple(sorted(h.local(p)[0] for p in ends))


def _merged(spans: Iterable[tuple[float, float]], slack: float) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for lo, hi in sorted(spans):
        if out and lo <= out[-1][1] + slack:
            out[-1] = (out[-1][0], max(out[-1][1], hi))
        elif hi > lo:
            out.append((lo, hi))
    return out


class _Lines:
    """The drawn lines, found by place."""

    def __init__(self, lines: Sequence[Segment]):
        self.lines = lines
        self.tree = STRtree([LineString([s.start, s.end]) for s in lines])

    def near(self, h: Host, lo: float, hi: float, reach: float) -> list[tuple[Segment, Point2, Point2]]:
        """The lines touching the host's strip lo..hi, with their ends in its frame (lower end along the wall first)."""
        v = h.half + reach
        area = Polygon([h.world(lo, -v), h.world(hi, -v), h.world(hi, v), h.world(lo, v)])
        return [(s, *sorted((h.local(s.start), h.local(s.end))))
                for s in (self.lines[i] for i in sorted(self.tree.query(area, predicate="intersects")))]

    def spokes(self, a: Swing, slack: float) -> list[Point2]:
        """Where the lines from the arc's centre out to the arc end, one per direction: a door has its one leaf, a
        winding stair or a fan its steps, a shower tray two sides."""
        out: list[Point2] = []
        for i in self.tree.query(Point(a.centre).buffer(slack)):
            s = self.lines[i]
            for p, q in ((s.start, s.end), (s.end, s.start)):
                if (math.dist(p, a.centre) <= slack and abs(math.dist(p, q) - a.radius) <= slack
                        and all(_turn(a.centre, q, w) > 10 for w in out)):
                    out.append(q)
        return out


def _parallel(p: Point2, q: Point2, slack: float) -> bool:
    return abs(p[1] - q[1]) <= slack < q[0] - p[0]


def _swing_spans(h: Host, swings: Sequence[Swing], settings: Settings, far: bool = False) -> list[tuple[Swing, float, float]]:
    """(swing, hinge, closed end) along the host for each swing whose leaf closes along it. `far`: also one hung a
    little further off the wall, whose arc is drawn only as far as the wall and so ends short of closed."""
    out = []
    for a in swings:
        reach = h.half + settings.symbol_reach_mm + (settings.block_rel_tolerance * a.radius if far else 0.0)
        c = h.local(a.centre)
        if abs(c[1]) > reach:
            continue
        for e in map(h.local, a.ends):
            if (abs(e[1]) <= reach and abs(e[1] - c[1]) <= a.radius * settings.block_rel_tolerance
                    or far and abs(e[1]) <= h.half + settings.role_face_tolerance_mm):
                out.append((a, c[0], c[0] + math.copysign(a.radius, e[0] - c[0])))
    return out


def _paired(spans: list[tuple[Swing, float, float]], h: Host, settings: Settings) -> list[tuple[float, float, tuple[Swing, ...]]]:
    """Leaves with their hinges apart whose closed ends meet are one double door."""
    out, used = [], set()
    for i, (a, ha, ea) in enumerate(spans):
        for j, (b, hb, eb) in enumerate(spans):
            if (a is not b and not {i, j} & used and ha < ea and eb < hb and abs(ea - eb) <= settings.block_rel_tolerance * a.radius
                    and ha < hb and _side(h, a) == _side(h, b)):
                used |= {i, j}
                out.append((ha, hb, (a, b)))
    return out + [(*sorted((ha, ea)), (a,)) for i, (a, ha, ea) in enumerate(spans) if i not in used]


def _side(h: Host, a: Swing) -> bool:
    return sum(h.local(e)[1] - h.local(a.centre)[1] for e in a.ends) > 0


def _glass(h: Host, near, settings: Settings) -> list[tuple[float, float, tuple[SourceRef, ...]]]:
    """Window symbols drawn in the wall itself: lines along it between its faces, closed at both ends by lines across it."""
    slack = settings.role_face_tolerance_mm
    lo_w, hi_w = settings.symbol_width_mm
    across = [(p, q) for _, p, q in near if abs(p[0] - q[0]) <= slack and abs(p[1] - q[1]) > slack
              and max(abs(p[1]), abs(q[1])) <= h.half + settings.opening_frame_width_mm]
    out: list[tuple[float, float, tuple[SourceRef, ...]]] = []
    for s, p, q in near:
        if (not _parallel(p, q, slack) or not lo_w <= q[0] - p[0] <= hi_w or abs(p[1]) >= h.half - slack
                or not all(any(abs(a[0] - e[0]) <= slack and min(a[1], b[1]) - slack <= e[1] <= max(a[1], b[1]) + slack
                               for a, b in across) for e in (p, q))):
            continue
        out.append((p[0], q[0], (s.ref,)))
    return out


def _covers(spans: Iterable[tuple[float, float]], lo: float, hi: float, slack: float) -> bool:
    at = lo
    for a, b in sorted(spans):
        if a > at + slack:
            return False
        at = max(at, b)
    return at >= hi - slack


def _gap_glass(h: Host, lo: float, hi: float, near, settings: Settings) -> list[SourceRef]:
    """The lines that run from jamb to jamb of a gap between the wall faces, at least one of them inside."""
    slack, end = settings.role_face_tolerance_mm, settings.opening_frame_width_mm
    lines = [(p, q, s.ref) for s, p, q in near if _parallel(p, q, slack) and abs(p[1]) <= h.half + slack
             and lo - end <= p[0] and q[0] <= hi + end and q[0] - p[0] >= (hi - lo) / 4]
    inside = [x for x in lines if abs(x[0][1]) < h.half - slack]
    return [r for *_, r in inside] if _covers(((p[0], q[0]) for p, q, _ in inside), lo, hi, end) else []


def _panels(h: Host, lo: float, hi: float, near, settings: Settings) -> list[SourceRef]:
    """Thin closed rectangles along a gap, in it or against the wall beside it, shorter than the gap or off the wall:
    the panels of a sliding door."""
    slack, (thin, thick), width = settings.role_face_tolerance_mm, settings.symbol_panel_mm, hi - lo
    flat = [(p, q, s.ref) for s, p, q in near if _parallel(p, q, slack) and settings.symbol_panel_share[0] * width <= q[0] - p[0]
            <= settings.symbol_panel_share[1] * width and min(q[0], hi) - max(p[0], lo) >= settings.symbol_panel_share[2] * width]
    ends = [(p, q) for _, p, q in near if abs(p[0] - q[0]) <= slack]
    out = []
    for i, (p, q, ref) in enumerate(flat):
        for p2, q2, _ in flat[i + 1:]:
            low, high = sorted((p[1], p2[1]))
            if (abs(p[0] - p2[0]) > slack or abs(q[0] - q2[0]) > slack or not thin <= high - low <= thick
                    or not all(any(abs(a[0] - at) <= slack and abs(a[1] - low) <= slack and abs(b[1] - high) <= slack
                                   for a, b in ends) for at in (p[0], q[0]))):
                continue
            if high <= h.half + slack and low >= -h.half - slack and q[0] - p[0] > settings.symbol_panel_share[3] * width:
                continue  # as long as the gap and in it: the frame of a window
            out.append(ref)
    return out


def _leaf(h: Host, lo: float, hi: float, near, settings: Settings) -> list[SourceRef]:
    """A line as long as the gap that starts at one of its ends and leaves the wall: an open leaf with no swing drawn."""
    reach, rel = settings.symbol_reach_mm, settings.block_rel_tolerance
    out = []
    for s, a, b in near:
        for p, q in ((a, b), (b, a)):
            if (abs(math.dist(p, q) - (hi - lo)) <= rel * (hi - lo) and min(abs(p[0] - lo), abs(p[0] - hi)) <= reach / 2
                    and h.half - reach <= abs(p[1]) <= h.half + reach / 2 and abs(q[1]) >= h.half + (hi - lo) / 3
                    and lo - reach <= q[0] <= hi + reach):
                out.append((s, a, b))
    return [s.ref for s, *_ in out] if len(out) >= 2 else []  # a leaf has two sides; one line is any line


def _leaf_fits(h: Host, a: Swing, lo: float, hi: float, index: _Lines, settings: Settings) -> bool:
    """The arc has one leaf and it stands open; a leaf drawn closed must lie on the wall's own face, or it is an open
    leaf resting against another wall."""
    leaves = [h.local(q) for q in index.spokes(a, settings.block_rel_tolerance / 2 * a.radius)]
    if len(leaves) > 1:  # a line in the wall itself is the threshold, not a second leaf
        leaves = [q for q in leaves if abs(q[1]) >= h.half - settings.role_face_tolerance_mm]
    if len(leaves) != 1:
        return False
    s, v = leaves[0]
    c = h.local(a.centre)
    along = abs(v - c[1]) <= abs(s - c[0]) * math.tan(math.radians(settings.opening_marker_turn_deg)) and lo - 1 <= s <= hi + 1
    return not along or abs(c[1]) <= h.half + settings.role_face_tolerance_mm


def _marker(h: Host, f: Found, how: str, settings: Settings) -> tuple[Marker, list[Segment]]:
    """(the marker, the wall lines to add for it). In a gap it must fill the gap; on a wall that runs through it is
    `placed`, so the wall's lines stay as drawn; between a wall's end and a crossing wall the wall is run on to that."""
    lo, hi, slack = f.lo, f.hi, settings.role_face_tolerance_mm
    if how == "wall" and (piece := next((p for p in h.pieces if p[0] - slack <= lo and hi <= p[1] + slack), None)):
        a, b, own = piece  # its own faces: walls on one line may differ by a drawing slip
        ends = sorted(own.local(h.world(s, 0))[0] for s in (max(lo, a), min(hi, b)))
        h, lo, hi = own, *ends
    pts = [h.world(s, v) for s, v in ((lo, -h.half), (hi, -h.half), (hi, h.half), (lo, h.half))]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    turned = min(map(abs, h.along)) > 0
    ref = f.refs[0]
    return (Marker(f.kind, ref, (min(xs), min(ys), max(xs), max(ys)), inferred=True, quad=tuple(pts) if turned else None,
                   placed=how != "gap"),
            [Segment(ref.entity_handle, ref.layer, *(h.world(s, v) for s in f.run or (lo, hi))) for v in (-h.half, h.half)]
            if how in ("corner", "facing") else [])


def _named_window(refs: Sequence[SourceRef], settings: Settings) -> bool:
    return any(r.layer.upper() in settings.window_layers or layer_hint_role(r.layer, settings) == "window" for r in refs)


def _slider(h: Host, lo: float, hi: float, near, settings: Settings) -> list[SourceRef]:
    """Two sashes side by side at different depths: neither depth has a line where the other sash is."""
    slack, least = settings.role_face_tolerance_mm, settings.symbol_panel_share[2]
    runs = [(p[1], p[0], q[0], s.ref) for s, p, q in near if _parallel(p, q, slack) and abs(p[1]) < h.half - slack
            and lo - slack <= p[0] and q[0] <= hi + slack and q[0] - p[0] >= least * (hi - lo)]

    def alone(a, b) -> bool:
        mid = (b[1] + b[2]) / 2
        return not any(abs(v - a[0]) <= slack and x <= mid <= y for v, x, y, _ in runs)

    return next(([a[3], b[3]] for a in runs for b in runs if abs(a[0] - b[0]) > slack and a[1] + a[2] < b[1] + b[2]
                 and alone(a, b) and alone(b, a)), [])


def _in_corner(h: Host, lo: float, hi: float, lines: _Lines, spans, walls: set[str], settings: Settings) -> Found | None:
    """As `_in_gap`, asking more: the space beside a wall's end is a room far more often than an opening."""
    for a, b, arcs in spans:
        if _fills(a, b, lo, hi, settings) and all(_leaf_fits(h, x, a, b, lines, settings) for x in arcs):
            return Found("door", lo, hi, tuple(x.ref for x in arcs), "swing arc")
    near = lines.near(h, lo, hi, settings.role_face_tolerance_mm)
    if not _edges(h, lo, hi, near, set(), settings):
        return None
    if glass := _gap_glass(h, lo, hi, near, settings):
        return Found("window", lo, hi, tuple(glass), "lines from jamb to jamb")
    return _framed(h, lo, hi, near, walls, settings) or _passage(h, lo, hi, near, walls, settings)


def _framed(h: Host, lo: float, hi: float, near, walls: set[str], settings: Settings) -> Found | None:
    """The wall's two edges drawn on by lines of a window layer: the outline of a window, not an open passage."""
    refs = _edges(h, lo, hi, near, walls, settings)
    return Found("window", lo, hi, refs, "outline on a window layer") if refs and _named_window(refs, settings) else None


def _passage(h: Host, lo: float, hi: float, near, walls: set[str], settings: Settings) -> Found | None:
    """A gap with nothing in it but the wall's two edges, drawn on by lines that are no wall lines."""
    refs = _edges(h, lo, hi, near, walls, settings)
    return Found("opening", lo, hi, refs, "only the wall's two edges drawn on, as at an open passage") if refs else None


def _edges(h: Host, lo: float, hi: float, near, walls: set[str], settings: Settings) -> tuple[SourceRef, ...]:
    """The lines that draw both faces on from jamb to jamb, dashed or not; `walls`: the wall lines, which do not count."""
    slack, end = settings.role_face_tolerance_mm, settings.opening_frame_width_mm
    runs = [sorted((p[0], q[0], s.handle, s.ref) for s, p, q in near if _parallel(p, q, slack) and abs(p[1] - v) <= slack
                   and lo - end <= p[0] and q[0] <= hi + end and s.handle not in walls) for v in (-h.half, h.half)]
    if not all(runs):
        return ()
    whole = all(f[0][0] - lo <= end and hi - max(q for _, q, *_ in f) <= end
                and sum(b - a for a, b in _merged([x[:2] for x in f], 0.0)) >= (hi - lo) / 2 for f in runs)
    return tuple(f[0][3] for f in runs) if whole else ()


def _dashed(h: Host, lo: float, hi: float, near, settings: Settings) -> bool:
    """Both faces are drawn on in dashes (`symbol_dashes`): a wall that is only above."""
    slack, (least, share) = settings.role_face_tolerance_mm, settings.symbol_dashes
    faces = [_merged([(p[0], q[0]) for _, p, q in near if _parallel(p, q, slack) and abs(p[1] - v) <= slack
                      and lo - slack <= p[0] and q[0] <= hi + slack], slack) for v in (-h.half, h.half)]
    return all(len(f) >= least and sum(b - a for a, b in f) <= (hi - lo) * share for f in faces)


def _fills(a: float, b: float, lo: float, hi: float, settings: Settings) -> bool:
    reach = settings.symbol_reach_mm
    return a >= lo - reach and b <= hi + reach and b - a >= (hi - lo) * (1 - 2 * settings.block_rel_tolerance)


def _in_gap(h: Host, lo: float, hi: float, lines: _Lines, spans, far, walls: set[str], settings: Settings) -> Found | None:
    """What the symbol in a gap says it is. A swing says most; glass says more than bare jambs. `far`: the swings with
    those a little further off the wall, which count only if they run from jamb to jamb."""
    width, reach = hi - lo, settings.symbol_reach_mm
    for a, b, arcs in spans:
        if _fills(a, b, lo, hi, settings):
            return Found("door", lo, hi, tuple(x.ref for x in arcs), "swing arc")
    near = lines.near(h, lo - reach, hi + reach, reach)
    if _dashed(h, lo, hi, near, settings) and (found := _passage(h, lo, hi, near, walls, settings)):
        return found  # whatever line runs down its middle is the wall's axis, not glass
    longest = settings.symbol_panel_share[1] * width  # a panel slid open ends well past the gap
    if panels := _panels(h, lo, hi, lines.near(h, lo - longest, hi + longest, reach), settings):
        return Found("window" if _named_window(panels, settings) else "door", lo, hi, tuple(panels), "sliding panel")
    glass = _gap_glass(h, lo, hi, near, settings)
    if (sashes := _slider(h, lo, hi, near, settings)) and not _named_window(sashes, settings) and (
            not glass or width >= settings.symbol_slider_door_mm):  # open in the middle, or too wide for a sliding window
        return Found("door", lo, hi, tuple(sashes), "sliding sashes")
    if glass:
        return Found("window", lo, hi, tuple(glass), "lines from jamb to jamb")
    if leaf := _leaf(h, lo, hi, near, settings):
        return Found("door", lo, hi, tuple(leaf), "door leaf")
    if arcs := next((x for a, b, x in far if abs(a - lo) <= reach and abs(b - hi) <= reach), None):
        return Found("door", lo, hi, tuple(x.ref for x in arcs), "swing arc")
    return _framed(h, lo, hi, near, walls, settings) or _passage(h, lo, hi, near, walls, settings)


def _beside(h: Host, lines: _Lines, spans, settings: Settings) -> list[Found]:
    """A door swing that fills what a drawn marker leaves free of its gap: a door with a window beside it."""
    out, reach = [], settings.symbol_reach_mm
    for lo, hi, o in h.drawn:
        own = [e[0] for s, *pq in lines.near(h, lo, hi, 0.0) if s.handle == o.marker.ref.entity_handle for e in pq]
        for l, r in ((lo, min(own)), (max(own), hi)) if own else ():
            out += [Found("door", l, r, tuple(x.ref for x in arcs), "swing arc") for a, b, arcs in spans
                    if r - l >= settings.door_leaf_mm[0] and _fills(a, b, l, r, settings) and b - a >= r - l - reach]
    return out


def _jambs(h: Host, lo: float, hi: float, lines: _Lines, walls: set[str], settings: Settings) -> tuple[float, float]:
    """The free part of a gap: a wall line across the whole thickness near an end of it is where the opening starts."""
    slack, most = settings.role_face_tolerance_mm, settings.wall_thickness_max_mm
    at = [(p[0] + q[0]) / 2 for s, p, q in lines.near(h, lo, hi, 0.0) if s.handle in walls and abs(p[0] - q[0]) <= slack
          and min(p[1], q[1]) <= slack - h.half and max(p[1], q[1]) >= h.half - slack]
    a = max([lo, *(x for x in at if lo < x <= lo + most)])
    b = min([hi, *(x for x in at if hi - most <= x < hi)])
    return (a, b) if b - a >= settings.symbol_width_mm[0] else (lo, hi)


def _inside(lo: float, hi: float, spans: Sequence[tuple[float, float]], slack: float) -> bool:
    return any(a - slack <= lo and hi <= b + slack for a, b in spans)


def read_symbols(
    read: Resolution, lines: Sequence[Segment], swings: Sequence[Swing], settings: Settings,
) -> tuple[list[tuple[Marker, list[Segment]]], list[Issue]]:
    """(an inferred marker for each symbol, with the wall lines it needs added; what was read from what)."""
    index, slack = _Lines(lines), settings.role_face_tolerance_mm
    every = hosts(read.walls, read.openings, read.junctions, settings)
    placed: list[tuple[Host, Found, str]] = []  # (host, symbol, where: a key of _WHERE)
    ways: dict[Swing, list[tuple[float, int, Found]]] = {}  # a swing on walls that run through: every wall it could be on
    used: set[Swing] = set()
    walls = {s.handle for s in read.segments}
    # a leaf wider than a door's is a garage door, and only where it closes a wall gap from jamb to jamb
    large = [a for a in swings if a.radius > settings.door_leaf_mm[1]]
    swings = [a for a in swings if a.radius <= settings.door_leaf_mm[1]]
    for n, h in enumerate(every):
        spans = _paired(_swing_spans(h, swings, settings), h, settings)
        far = _paired(_swing_spans(h, swings, settings, far=True), h, settings) if h.bridged else []
        gates = _swing_spans(h, large, settings)
        for lo, hi, o in h.bridged:
            wide = [(*sorted((s, e)), (a,)) for a, s, e in gates
                    if max(abs(min(s, e) - lo), abs(max(s, e) - hi)) <= settings.symbol_reach_mm]
            if found := _in_gap(h, lo, hi, index, spans + wide, far, walls, settings):
                placed.append((h, found, "gap"))
                used |= {a for a in swings if a.ref in found.refs}
        for found in _beside(h, index, spans, settings):
            placed.append((h, found, "beside"))
            used |= {a for a in swings if a.ref in found.refs}
        for lo, hi in h.cut:
            if found := _in_gap(h, *_jambs(h, lo, hi, index, walls, settings), index, spans, [], walls, settings):
                placed.append((h, replace(found, run=(lo, hi)), "corner"))
                used |= {a for a in swings if a.ref in found.refs}
        for lo, hi in h.corners:
            if found := _in_corner(h, lo, hi, index, spans, walls, settings):
                placed.append((h, found, "corner"))
                used |= {a for a in swings if a.ref in found.refs}
        for lo, hi, arcs in spans:
            if not _inside(lo, hi, h.solid, slack):
                if any(min(hi, b) - max(lo, a) > (hi - lo) / 2 for a, b, *_ in [*h.drawn, *h.bridged]):
                    used |= {*arcs}  # it belongs to an opening already read
                continue
            if not all(_leaf_fits(h, a, lo, hi, index, settings) for a in arcs):
                continue
            off = max(abs(h.local(a.centre)[1]) for a in arcs) - h.half
            for a in arcs:
                ways.setdefault(a, []).append((round(max(off, 0.0), 3) - len(arcs) * 1e6, n, Found("door", lo, hi, tuple(x.ref for x in arcs), "swing arc")))
    unsure = []
    for a, on in sorted(ways.items(), key=lambda x: (x[0].centre, x[0].ends)):
        if a in used:
            continue
        on.sort(key=lambda w: (w[0], w[1], w[2].lo))
        _, n, found = on[0]
        if len(on) > 1 and on[1][0] == on[0][0]:
            unsure.append(a.ref)
        placed.append((every[n], found, "wall"))
        used |= {b for b in swings if b.ref in found.refs}
    for a in swings:
        if a not in used and (got := _facing(a, every, index, settings)):
            placed.append((got[0], Found("door", 0.0, got[1], (a.ref,), "swing arc"), "facing"))
            used.add(a)
    for h in every:
        for lo, hi, refs in _glass(h, index.near(h, h.solid[0][0], h.solid[-1][1], 0.0), settings):
            if _inside(lo, hi, h.solid, slack):
                placed.append((h, Found("window", lo, hi, refs, "lines between the wall faces"), "wall"))
    kept: list[tuple[Host, Found, str]] = []
    unlike: list[SourceRef] = []
    for h, f, how in sorted(placed, key=lambda x: (list(_WHERE).index(x[2]), x[1].kind != "door", x[1].lo - x[1].hi)):
        at = h.world((f.lo + f.hi) / 2, 0)
        rival = next((g for k, g, _ in kept if (k is h and min(f.hi, g.hi) - max(f.lo, g.lo) > slack)
                   or (how != "gap" and math.dist(at, k.world((g.lo + g.hi) / 2, 0)) <= (g.hi - g.lo) / 4)), None)
        if rival is None:
            kept.append((h, f, how))
        elif rival.kind != f.kind:
            unlike.append(f.refs[0])
    return [_marker(*k, settings) for k in kept], _notes(kept, unsure, unlike, [a for a in swings if a not in used], index, settings)


_WHERE = {"gap": "in a wall gap", "beside": "in what a marker leaves free of its wall gap", "corner": "between the end of a wall and the wall across it, up to which it was run on",
          "facing": "between two walls that face each other over one wall's thickness; the wall between them was added",
          "wall": "on a wall that runs through"}


def _notes(kept, unsure: list[SourceRef], unlike: list[SourceRef], loose: list[Swing], index: _Lines, settings: Settings) -> list[Issue]:
    cap, out = settings.unmapped_ref_cap, []
    for how, where in _WHERE.items():
        for kind, why in sorted({(f.kind, f.why) for _, f, g in kept if g == how}):
            refs = [f.refs[0] for _, f, g in kept if (g, f.kind, f.why) == (how, kind, why)]
            out.append(Issue(code="opening_from_symbol", severity="warning", sources=refs[:cap],
                             message=f"{len(refs)} {kind}(s) read from the symbol drawn {where} ({why}); inferred, check them"))
    if unsure:
        out.append(Issue(code="opening_symbol_unplaced", severity="warning", sources=unsure[:cap],
                         message=f"{len(unsure)} door swing(s) fit two walls equally well; put on the first, check them"))
    if unlike:
        out.append(Issue(code="opening_symbol_unplaced", severity="warning", sources=unlike[:cap],
                         message=f"{len(unlike)} door or window symbol(s) lie where one of the other kind is drawn too; "
                         "that one was built, check them"))
    left = [a.ref for a in loose if len(index.spokes(a, settings.block_rel_tolerance / 2 * a.radius)) == 1]
    if left:
        out.append(Issue(code="opening_symbol_unplaced", severity="warning", sources=left[:cap],
                         message=f"{len(left)} door swing(s) with a leaf lie on no wall that was read; no opening made from them"))
    return out
