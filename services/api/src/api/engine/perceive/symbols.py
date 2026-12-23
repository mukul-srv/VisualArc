"""Door and window symbols read by their shape, on any layer or in a block, and put on the wall they are drawn on.

Runs after the walls are read once. A symbol in a wall gap says what the gap is; one drawn over a wall that runs
through says where an opening is in it. Everything read here is `inferred`, and `read_symbols` says what it did.
A layer or block name is not needed; it only decides between a sliding door and a sliding window."""

import math
import re
from bisect import bisect_left
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from itertools import islice, pairwise

import ezdxf
from ezdxf.path import make_path
from shapely.geometry import LineString, Point, Polygon, box
from shapely.strtree import STRtree

from api.engine.canonical.model import Issue, Point2, SourceRef
from api.engine.conventions import layer_hint_role
from api.engine.geometry2d.openings import FoundOpening, Marker, Resolution
from api.engine.geometry2d.walls import JunctionPiece, PairedWall, Segment
from api.engine.perceive.primitives import _nested, edges
from api.engine.settings import Settings


@dataclass(frozen=True)
class Swing:
    """An arc of up to about a quarter turn: a door swing if it has a leaf or a gap. Of a leaf that opens wider, the
    first quarter from where it is shut."""
    ref: SourceRef
    centre: Point2
    ends: tuple[Point2, Point2]
    radius: float
    role: str | None = None  # "door" or "window" where its block or layer is named so
    oval: bool = False  # drawn in a block of unequal scale: its two ends are not as far from the centre
    leaf: Point2 | None = None  # of a leaf that opens wider: where it stands

    def reach(self, end: Point2) -> float:
        return math.dist(self.centre, end) if self.oval else self.radius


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
    arcs: tuple[Swing, ...] = ()
    over: tuple[SourceRef, ...] = ()  # a symbol of the other kind drawn in the same place
    run: tuple[float, float] | None = None  # how far the wall is run on for it, when that is more than the opening


def collect(entities, mm, settings: Settings) -> tuple[list[Segment], list[Swing], dict[str, str]]:
    """Every straight line and every door-swing-like arc drawn, block contents included. The pieces of a block carry
    its INSERT's handle; the last value says which of those handles are of a block named as a door or a window."""
    lines, swings, names = [], [], {}
    for e in entities:
        if e.dxf.layer.upper() in settings.ignore_layers:
            continue
        if e.dxftype() == "INSERT" and (kind := _named("", e.dxf.name, settings)):
            names[e.dxf.handle] = kind
        try:
            for v, path in _nested(e, settings.max_block_depth) if e.dxftype() == "INSERT" else ((e, ()),):
                layer = e.dxf.layer if v.dxf.layer == "0" else v.dxf.layer
                ref = SourceRef(layer=layer, entity_handle=e.dxf.handle)
                if got := edges(v, mm, settings):
                    lines += [Segment(ref.entity_handle, layer, s.start, s.end, path=path) for s in got[0]]
                role = _named(layer, e.dxf.name if e.dxftype() == "INSERT" else "", settings)
                swings += [replace(a, role=role) for a in _swings(v, ref, mm, settings)]
        except (ValueError, TypeError, AttributeError, ZeroDivisionError, ezdxf.DXFError):  # a zero-scale block
            continue
    lines = sorted(set(lines), key=lambda s: (s.start, s.end, s.handle))
    if any(a.leaf for a in swings):  # an arc that wide is a door only with its one leaf at an end of it: else a table
        index, slack = _Lines(lines), settings.block_rel_tolerance / 2
        swings = [a for a in swings if a.leaf is None
                  or [math.dist(q, a.leaf) <= 2 * slack * a.radius for q in index.spokes(a, slack * a.radius)] == [True]]
    return lines, sorted(set(swings), key=lambda a: (a.centre, a.ends, a.ref.entity_handle)), names


def door_pieces(markers: Sequence[Marker], swings: Sequence[Swing], settings: Settings) -> list[Marker]:
    """The drawn outlines that are the leaf of a door swing or the posts of its frame, not openings: a leaf is as long as
    the arc and starts at its hinge; the posts are two alike, one behind the hinge, the other where the leaf shuts or
    behind the hinge of the leaf it meets."""
    slack, reach, (_, thick) = settings.role_face_tolerance_mm, settings.symbol_reach_mm, settings.symbol_panel_mm
    small = []
    for m in markers:
        pts = m.quad or [(m.rect[i], m.rect[j]) for i, j in ((0, 1), (2, 1), (2, 3), (0, 3))]
        if min(math.dist(*pts[:2]), math.dist(*pts[1:3])) <= thick + slack:
            small.append((m, pts))
    if not small or not swings:
        return []
    tree = STRtree([box(*m.rect) for m, _ in small])
    shuts = [(a, e) for a in swings for e in a.ends]
    meets = STRtree([Point(e) for _, e in shuts])
    out: set[int] = set()
    for a, e in shuts:
        r = a.reach(e)
        h = Host(a.centre, ((e[0] - a.centre[0]) / r, (e[1] - a.centre[1]) / r), 0.0)

        def at(s: float, h=h) -> dict[int, tuple[float, ...]]:  # the outlines over this place, square to the wall
            got = {}
            for i in tree.query(Point(h.world(s, 0)).buffer(reach)):
                q = [h.local(p) for p in small[i][1]]
                (s0, s1), (v0, v1) = ((min(x), max(x)) for x in zip(*q, strict=True))
                if s0 - slack <= s <= s1 + slack and v0 - reach <= 0 <= v1 + reach and all(
                        min(abs(p[0] - s0), abs(p[0] - s1)) <= slack for p in q):
                    got[int(i)] = s0, s1, v0, v1
            return got

        first = at(0.0)
        out |= {i for i, (s0, s1, v0, v1) in first.items() if s1 - s0 > thick + slack >= v1 - v0
                and abs(s1 - s0 - r) <= settings.block_rel_tolerance * r}
        posts = {i: x for i, x in first.items() if x[1] - x[0] <= thick + slack and x[1] <= slack and x[3] - x[2] <= settings.wall_thickness_max_mm + reach}
        if not posts:
            continue
        ends = [r] + [s for k in meets.query(Point(e).buffer(settings.block_rel_tolerance * r)) for s, v in [h.local(shuts[k][0].centre)]
                      if s > r and abs(v) <= slack]
        for j, y in (x for s in ends for x in at(s).items()):
            out |= {k for i, x in posts.items() if y[0] >= settings.door_leaf_mm[0]
                    and max(abs(x[1] - x[0] - y[1] + y[0]), abs(x[2] - y[2]), abs(x[3] - y[3])) <= slack for k in (i, j)}
    return [small[i][0] for i in sorted(out)]


def _named(layer: str, block: str, settings: Settings) -> str | None:
    """"door" or "window" if the block's name, or else the layer's, says one of the two and not both."""
    up = layer.upper()
    for kinds in ({k for w, k in settings.block_name_hints if w in block.upper()},
                  {k for k, on in (("door", settings.door_layers), ("window", settings.window_layers)) if up in on}
                  or {k for w, k in settings.layer_name_hints if w in up}):
        if len(kinds & {"door", "window"}) == 1:
            return next(iter(kinds & {"door", "window"}))
    return None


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
    if kind == "ELLIPSE" and v.dxf.ratio < 1 - settings.block_rel_tolerance / 2:
        return _oval(mm(v.dxf.center), pts, ref, settings)
    if (circle := _circle(pts[0], pts[len(pts) // 2], pts[-1])) is None:
        return []
    centre, r = circle
    slack = settings.block_rel_tolerance
    lo, hi = settings.symbol_second_leaf_mm, settings.symbol_width_mm[1]  # over `door_leaf_mm`: a garage door, see `read_symbols`
    turn = sum(_turn(centre, p, q) for p, q in pairwise(pts))
    if not lo <= round(r, 3) <= hi or any(abs(math.dist(p, centre) - r) > slack / 2 * r for p in pts) or not settings.symbol_arc_min_deg <= turn <= settings.symbol_wide_swing_deg:
        return []
    if turn <= settings.block_swing_span_deg[1]:
        return [Swing(ref, centre, tuple(sorted((pts[0], pts[-1]))), r)]
    out, (x, y) = [], centre
    for shut, leaf in ((pts[0], pts[-1]), (pts[-1], pts[0])):
        dx, dy = shut[0] - x, shut[1] - y
        quarter = min(((x - dy, y + dx), (x + dy, y - dx)), key=lambda p: math.dist(p, pts[len(pts) // 2]))
        out.append(Swing(ref, centre, tuple(sorted((shut, quarter))), r, leaf=leaf))
    return out


def _oval(centre: Point2, pts: list[Point2], ref: SourceRef, settings: Settings) -> list[Swing]:
    """The swing of a door whose block is scaled more one way than the other: a quarter of an ellipse, tip to tip."""
    a, b = ((p[0] - centre[0], p[1] - centre[1]) for p in (pts[0], pts[-1]))
    m, n = math.hypot(*a), math.hypot(*b)
    if (min(m, n) < max(settings.door_leaf_mm[0], settings.symbol_oval_ratio * max(m, n)) or max(m, n) > settings.door_leaf_mm[1]
            or abs(_turn(centre, pts[0], pts[-1]) - 90) > settings.opening_marker_turn_deg):
        return []
    on = [math.hypot((dx * a[0] + dy * a[1]) / m**2, (dx * b[0] + dy * b[1]) / n**2)
          for dx, dy in ((p[0] - centre[0], p[1] - centre[1]) for p in pts)]
    if any(abs(x - 1) > settings.block_rel_tolerance / 2 for x in on) or sum(_turn(centre, p, q) for p, q in pairwise(pts)) > 180:
        return []
    return [Swing(ref, centre, tuple(sorted((pts[0], pts[-1]))), max(m, n), oval=True)]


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
    whole = 2 * v * (1 - settings.block_rel_tolerance)  # a wall that leans slides off the end of the one it faces
    far = end + sign * (most + settings.wall_thickness_max_mm)
    strip = Polygon([h.world(end, -v), h.world(far, -v), h.world(far, v), h.world(end, v)])
    met = []
    for i in tree.query(strip, predicate="intersects"):
        part = solids[i].intersection(strip)
        if part.area > slack:
            pts = [h.local(p) for p in part.convex_hull.exterior.coords]
            out = [sign * (p[0] - end) for p in pts]
            met.append((min(out), max(out), max(p[1] for p in pts) - min(p[1] for p in pts) >= whole, int(i)))
    at = max(d for x in (*h.faces, end) if (d := sign * (x - end)) <= settings.wall_thickness_max_mm)
    for a, b, covers, i in sorted(met):
        if a > at + slack:
            if not covers and any(w and a <= c <= a + settings.heal_gap_max_mm for c, _, w, _ in met):
                continue  # it runs into the end of the next wall, off by a drawing slip
            return (*sorted((end + sign * at, end + sign * a)), i) if covers and least <= a - at <= most else None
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
        long = {a.reach(e) for e in a.ends}
        for i in self.tree.query(Point(a.centre).buffer(slack)):
            s = self.lines[i]
            for p, q in ((s.start, s.end), (s.end, s.start)):
                if (math.dist(p, a.centre) <= slack and any(abs(math.dist(p, q) - r) <= slack for r in long)
                        and all(_turn(a.centre, q, w) > 10 for w in out)):
                    out.append(q)
        return out


class _Spots:
    """Lines in a wall's frame, found by where they start."""

    def __init__(self, slack: float):
        self.slack, self.cells = slack, {}

    def add(self, p: Point2, q: Point2) -> None:
        self.cells.setdefault((math.floor(p[0] / self.slack), math.floor(p[1] / self.slack)), []).append((p, q))

    def at(self, spot: Point2) -> Iterable[tuple[Point2, Point2]]:
        i, j = (math.floor(x / self.slack) for x in spot)
        return ((p, q) for m in (-1, 0, 1) for n in (-1, 0, 1) for p, q in self.cells.get((i + m, j + n), ())
                if abs(p[0] - spot[0]) <= self.slack and abs(p[1] - spot[1]) <= self.slack)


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
        for e, r in ((h.local(e), a.reach(e)) for e in a.ends):
            if (abs(e[1]) <= reach and abs(e[1] - c[1]) <= a.radius * settings.block_rel_tolerance
                    or far and abs(e[1]) <= h.half + settings.role_face_tolerance_mm):
                out.append((a, c[0], c[0] + math.copysign(r, e[0] - c[0])))
    return out


def _paired(spans: list[tuple[Swing, float, float]], h: Host, settings: Settings) -> list[tuple[float, float, tuple[Swing, ...]]]:
    """Leaves with their hinges apart whose closed ends meet are one double door. A leaf too small for a door of its
    own counts only so, and the other one may still be a door without it."""
    least = settings.door_leaf_mm[0]
    out, used, alone = [], set(), {i for i, (a, *_) in enumerate(spans) if a.radius >= least}
    for i, (a, ha, ea) in enumerate(spans):
        for j, (b, hb, eb) in enumerate(spans):
            if (a is not b and not {i, j} & used and ha < ea and eb < hb and abs(ea - eb) <= settings.block_rel_tolerance * a.radius
                    and ha < hb and alone & {i, j} and _side(h, a) == _side(h, b)):
                used |= {i, j}
                if min(a.radius, b.radius) >= least:
                    alone -= {i, j}
                out.append((ha, hb, (a, b)))
    return out + [(*sorted((ha, ea)), (a,)) for i, (a, ha, ea) in enumerate(spans) if i in alone]


def _side(h: Host, a: Swing) -> bool:
    return sum(h.local(e)[1] - h.local(a.centre)[1] for e in a.ends) > 0


def _glass(h: Host, near, settings: Settings) -> list[tuple[float, float, tuple[SourceRef, ...]]]:
    """Window symbols drawn in the wall itself: lines along it between its faces, closed at both ends by lines that
    cross it from face to face. A column, a text box or a dimension in the wall has no such ends. Ends that run on well
    past the faces must do so alike."""
    slack = settings.role_face_tolerance_mm
    least, most = settings.symbol_width_mm
    marks: list[tuple[float, list[tuple[float, float]]]] = []  # the lines across, by place along the wall
    for at, a, b in sorted((p[0], *sorted((p[1], q[1]))) for _, p, q in near if abs(p[0] - q[0]) <= slack < abs(p[1] - q[1])
                           and max(abs(p[1]), abs(q[1])) <= h.half + settings.opening_frame_width_mm):
        if not marks or at - marks[-1][0] > slack:
            marks.append((at, []))
        marks[-1][1].append((a, b))
    full = [at for at, spans in marks if _covers(spans, -h.half, h.half, slack)]
    tall = {p[0]: (a, b) for _, p, q in near if abs(p[0] - q[0]) <= slack
            for a, b in [sorted((p[1], q[1]))] if a <= slack - h.half and b >= h.half - slack
            and h.half + settings.opening_frame_width_mm < max(-a, b) <= h.half + settings.symbol_reach_mm + slack
            and not any(abs(p[0] - x) <= slack for x in full[bisect_left(full, p[0] - slack):][:2])}
    full = sorted([*full, *tall])
    ways = lambda at: [v for x, v in tall.items() if abs(at - x) <= slack]
    is_end = lambda at: any(abs(at - x) <= slack for x in full[bisect_left(full, at - slack):][:2])
    panes = sorted((p[0], q[0], s.ref.entity_handle, s.ref) for s, p, q in near if _parallel(p, q, slack) and abs(p[1]) < h.half - slack)
    while True:
        runs: list[tuple[float, float, list]] = []  # panes that touch, parted where a line across ends them all
        for x in panes:
            if runs and x[0] <= runs[-1][1] + slack and not (x[0] >= runs[-1][1] - slack and is_end(runs[-1][1])):
                runs[-1][2].append(x)
                runs[-1] = (runs[-1][0], max(runs[-1][1], x[1]), runs[-1][2])
            else:
                runs.append((x[0], x[1], [x]))
        # a line that runs on past the ends (the wall's centre line) is no glass, and must not hide the glass on it
        past = {x for lo, hi, xs in runs for x in xs if (x[0] - lo <= slack and not is_end(lo)) or (hi - x[1] <= slack and not is_end(hi))}
        if not past:
            break
        panes = [x for x in panes if x not in past]
    out = []
    for lo, hi, xs in runs:
        ends = [lo, *(x for x in full if lo + slack < x < hi - slack), hi]
        if tall and (ways(lo) or ways(hi)) and not any(abs(a - c) <= slack and abs(b - d) <= slack
                                                       for a, b in ways(lo) for c, d in ways(hi)):
            continue
        if (least <= hi - lo <= most and max(b - a for a, b in pairwise(ends)) >= least  # joints closer than that are brickwork
                and not any(abs(lo - a) <= slack and abs(hi - b) <= slack for a, b in h.solid)):  # the cavity of a pier
            out.append((lo, hi, tuple(x[3] for x in xs)))
    return out


def _covers(spans: Iterable[tuple[float, float]], lo: float, hi: float, slack: float) -> bool:
    at = lo
    for a, b in sorted(spans):
        if a > at + slack:
            return False
        at = max(at, b)
    return at >= hi - slack


def _gap_glass(h: Host, lo: float, hi: float, near, settings: Settings) -> list[SourceRef]:
    """The lines that run from jamb to jamb of a gap between the wall faces, at least one of them inside. Across a gap
    wider than a plain opening one line alone is a threshold, unless its layer is a window's."""
    slack, end = settings.role_face_tolerance_mm, settings.opening_frame_width_mm
    lines = [(p, q, s.ref) for s, p, q in near if _parallel(p, q, slack) and abs(p[1]) <= h.half + slack
             and lo - end <= p[0] and q[0] <= hi + end and q[0] - p[0] >= (hi - lo) / 4]
    inside = [x for x in lines if abs(x[0][1]) < h.half - slack]
    refs = [r for *_, r in inside]
    at = [p[1] for p, *_ in lines]
    if hi - lo > settings.bridged_opening_width_mm[1] and max(at, default=0) - min(at, default=0) <= slack and not _named_window(refs, settings):
        return []
    return refs if _covers(((p[0], q[0]) for p, q, _ in inside), lo, hi, end) else []


def _panels(h: Host, lo: float, hi: float, near, settings: Settings) -> list[tuple[float, float, bool, SourceRef]]:
    """Thin closed rectangles along a gap, in it or against the wall beside it, shorter than the gap or off the wall:
    the panels of a sliding door, as (start, end, whether it is in the gap, source)."""
    slack, (thin, thick), width = settings.role_face_tolerance_mm, settings.symbol_panel_mm, hi - lo
    flat = [(p, q, s.ref) for s, p, q in near if _parallel(p, q, slack) and settings.symbol_panel_share[0] * width <= q[0] - p[0]
            <= settings.symbol_panel_share[1] * width and min(q[0], hi) - max(p[0], lo) >= settings.symbol_panel_share[2] * width]
    sides, ends = _Spots(slack), _Spots(slack)  # by the lower end: along the wall, and across it, whichever way it is turned
    for p, q, _ in flat:
        sides.add(p, q)
    for low, high in (sorted((p, q), key=lambda x: x[1]) for _, p, q in near if abs(p[0] - q[0]) <= slack):
        ends.add(low, high)

    def panel(p: Point2, q: Point2) -> bool | None:  # whether the panel over this line is in the gap; None: no panel
        for _, top in ends.at(p):
            for p2, q2 in sides.at((p[0], top[1])):
                within = p2[1] <= h.half + slack and p[1] >= -h.half - slack
                if (thin <= p2[1] - p[1] <= thick and abs(q[0] - q2[0]) <= slack
                        and not (within and q[0] - p[0] > settings.symbol_panel_share[3] * width)  # a window's frame
                        and any(abs(b[1] - p2[1]) <= slack for _, b in ends.at((q[0], p[1])))):
                    return within
        return None

    return [(p[0], q[0], within, ref) for p, q, ref in flat if (within := panel(p, q)) is not None]


def _leaf(h: Host, lo: float, hi: float, near, settings: Settings) -> list[tuple[SourceRef, bool, bool]]:
    """A line as long as the gap that starts at one of its ends and leaves the wall: an open leaf with no swing drawn.
    Each with whether it starts at `lo`, and whether it stands to the left of the wall's direction."""
    reach, rel = settings.symbol_reach_mm, settings.block_rel_tolerance
    out = []
    for s, a, b in near:
        for p, q in ((a, b), (b, a)):
            if (abs(math.dist(p, q) - (hi - lo)) <= rel * (hi - lo) and min(abs(p[0] - lo), abs(p[0] - hi)) <= reach / 2
                    and h.half - reach <= abs(p[1]) <= h.half + reach / 2 and abs(q[1]) >= h.half + (hi - lo) / 3
                    and lo - reach <= q[0] <= hi + reach):
                out.append((s.ref, abs(p[0] - lo) < abs(p[0] - hi), q[1] > 0))
    return out if len(out) >= 2 else []  # a leaf has two sides; one line is any line


def _rects(h: Host, near, slack: float) -> Iterable[tuple[float, float, float, float]]:
    """The rectangles drawn square to the wall, as (start, end, lower side, upper side)."""
    flat, up = _Spots(slack), _Spots(slack)
    rows = {(p, q) for _, p, q in near if _parallel(p, q, slack)}
    for p, q in rows:
        flat.add(p, q)
    for low, high in {tuple(sorted((p, q), key=lambda x: x[1])) for _, p, q in near if abs(p[0] - q[0]) <= slack}:
        up.add(low, high)
    for p, q in rows:
        for _, top in up.at(p):
            if (any(abs(b[0] - q[0]) <= slack for _, b in flat.at((p[0], top[1])))
                    and any(abs(b[1] - top[1]) <= slack for _, b in up.at((q[0], p[1])))):
                yield p[0], q[0], p[1], top[1]


def _outlined(h: Host, lo: float, hi: float, index: _Lines, settings: Settings) -> bool:
    """The wall's part from lo to hi is drawn as a rectangle from face to face: the opening of the door over it."""
    slack = settings.role_face_tolerance_mm
    return any(max(abs(x - y) for x, y in zip(r, (lo, hi, -h.half, h.half), strict=True)) <= slack
               for r in _rects(h, index.near(h, lo - slack, hi + slack, slack), slack))


def _with_frame(h: Host, lo: float, hi: float, index: _Lines, settings: Settings, room: Sequence[tuple[float, float]] | None = None
                ) -> tuple[float, float]:
    """The opening with the door's frame: two thin rectangles, alike, one at each end of the leaf. They run from face to
    face, as a jamb line does: a thinner frame does not show where the wall ends, and the leaf's own width stays. `room`: where
    it may lie, else in solid wall."""
    slack, (thin, thick) = settings.role_face_tolerance_mm, settings.symbol_panel_mm
    near = index.near(h, lo - thick, hi + thick, settings.symbol_reach_mm)
    posts = [r for r in _rects(h, near, slack) if thin <= r[1] - r[0] <= thick + slack
             and h.half - slack <= min(-r[2], r[3]) and max(-r[2], r[3]) <= h.half + settings.symbol_reach_mm]
    ends = [(a[0], b[1]) for a in posts if a[0] - slack <= lo <= a[1] + slack for b in posts if b[0] - slack <= hi <= b[1] + slack
            and max(abs(a[1] - a[0] - b[1] + b[0]), abs(a[2] - b[2]), abs(a[3] - b[3])) <= slack]
    a, b = max(ends, key=lambda e: (e[1] - e[0], e), default=(lo, hi))
    return (a, b) if _inside(a, b, h.solid if room is None else room, slack) else (lo, hi)


def _leaf_fits(h: Host, a: Swing, lo: float, hi: float, index: _Lines, settings: Settings, outlined: bool = False) -> bool:
    """The arc has one leaf and it stands open; a leaf drawn closed must lie on the wall's own face, or it is an open
    leaf resting against another wall. `outlined`: a line on the face is a side of the opening's own outline, no leaf."""
    leaves = [h.local(q) for q in index.spokes(a, settings.block_rel_tolerance / 2 * a.radius)]
    if len(leaves) > 1:  # a line in the wall itself is the threshold, one across it the jamb: no second leaf
        slack, across = settings.role_face_tolerance_mm, -h.local(a.centre)[1]
        leaves = [q for q in leaves if abs(q[1]) >= h.half + (slack if outlined else -slack)
                  and not (abs(across) > h.half - slack and abs(q[1] - math.copysign(h.half, across)) <= slack)]
    if len(leaves) != 1:
        return False
    return not _lies_along(h, a, leaves[0], lo, hi, settings) or abs(h.local(a.centre)[1]) <= h.half + settings.role_face_tolerance_mm


def _lies_along(h: Host, a: Swing, leaf: Point2, lo: float, hi: float, settings: Settings) -> bool:
    (s, v), c = leaf, h.local(a.centre)
    return abs(v - c[1]) <= abs(s - c[0]) * math.tan(math.radians(settings.opening_marker_turn_deg)) and lo - 1 <= s <= hi + 1


def _shuts_elsewhere(h: Host, arcs: Iterable[Swing], lo: float, hi: float, index: _Lines, settings: Settings) -> bool:
    """The one leaf is drawn along this wall: an open leaf, so its door is in the wall it stands away from."""
    return any(len(q := index.spokes(a, settings.block_rel_tolerance / 2 * a.radius)) == 1
               and _lies_along(h, a, h.local(q[0]), lo, hi, settings) for a in arcs)


def _of_window(arcs: Iterable[Swing], glass: Sequence[SourceRef], settings: Settings) -> bool:
    """The swings are the sashes of a window: there is glass, their name or the glass's says so, and none is named a
    door. The name alone does not do: doors are drawn on window layers too."""
    roles = {a.role for a in arcs}
    return bool(glass) and "door" not in roles and ("window" in roles or _named_window(glass, settings))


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


def _named_door(refs: Sequence[SourceRef], settings: Settings) -> bool:
    return any(r.layer.upper() in settings.door_layers or layer_hint_role(r.layer, settings) == "door" for r in refs)


def _door_wide(width: float, settings: Settings) -> bool:
    """Too wide for a sliding window; a width drawn at the limit counts, however the plan is turned."""
    return width >= settings.symbol_slider_door_mm - settings.role_face_tolerance_mm


def _slider(h: Host, lo: float, hi: float, near, settings: Settings) -> list[SourceRef]:
    """Two sashes side by side at different depths: neither depth has a line where the other sash is."""
    slack, least = settings.role_face_tolerance_mm, settings.symbol_panel_share[2]
    runs = [(p[1], p[0], q[0], s.ref) for s, p, q in near if _parallel(p, q, slack) and abs(p[1]) < h.half - slack
            and lo - slack <= p[0] and q[0] <= hi + slack and q[0] - p[0] >= least * (hi - lo)]

    runs = [*{tuple(round(x / slack) for x in a[:3]): a for a in reversed(runs)}.values()][::-1]  # a copy says nothing new
    rows = {a[0]: [b for b in runs if abs(a[0] - b[0]) <= slack] for a in runs}

    def alone(a, b) -> bool:
        mid = (b[1] + b[2]) / 2
        return not any(x <= mid <= y for _, x, y, _ in rows[a[0]])

    return next(([a[3], b[3]] for a in runs for b in runs if abs(a[0] - b[0]) > slack and a[1] + a[2] < b[1] + b[2]
                 and alone(a, b) and alone(b, a)), [])


def _sliding_sets(h: Host, lo: float, hi: float, lines: _Lines, settings: Settings) -> list[tuple[float, float]]:
    """Where in a gap whole sliding doors or windows lie side by side, each inserted as a block of its own, also when one
    block holds them all."""
    slack, own = settings.role_face_tolerance_mm, {}
    for x in lines.near(h, lo - slack, hi + slack, 0.0):
        if _parallel(x[1], x[2], slack) and abs(x[1][1]) < h.half - slack:
            own.setdefault(x[0].handle, []).append(x)

    def sets(on, depth: int = 1) -> list[tuple[float, float]]:
        inner: dict[tuple[int, ...], list] = {}
        for x in on:
            inner.setdefault(x[0].path[:depth], []).append(x)
        found = [s for part in inner.values() for s in sets(part, depth + 1)] if any(len(x[0].path) >= depth for x in on) else []
        a, b = min(p[0] for _, p, _ in on), max(q[0] for *_, q in on)
        return found if len(found) > 1 else [(a, b)] if b - a >= settings.symbol_width_mm[0] and _slider(h, a, b, on, settings) else found

    out = sorted(s for on in own.values() for s in sets(on))
    return out if all(a[1] <= b[0] + slack for a, b in pairwise(out)) else []


def _sashes(h: Host, near, settings: Settings) -> list[tuple[float, float, tuple[SourceRef, ...]]]:
    """Sliders with no jambs drawn: two thin closed rectangles inside the wall, alike, side by side at different depths."""
    slack, (thin, thick) = settings.role_face_tolerance_mm, settings.symbol_panel_mm
    panels = sorted({r for r in _rects(h, near, slack) if thin <= r[3] - r[2] <= thick and r[1] - r[0] > thick
                     and max(-r[2], r[3]) <= h.half + slack})
    # the second mate already rules a panel out
    mates = {a: list(islice((b for b in panels if min(a[1], b[1]) - max(a[0], b[0]) >= -slack and b != a), 2)) for a in panels}
    refs = {(round(p[0]), round(p[1])): s.ref for s, p, _ in near}
    return [(a[0], b[1], tuple(refs[round(x[0]), round(x[2])] for x in (a, b))) for a, on in mates.items() for b in on
            if on == [b] and mates[b] == [a] and a[0] < b[0] and min(a[3], b[3]) - max(a[2], b[2]) <= slack
            and abs(a[1] - a[0] - b[1] + b[0]) <= settings.block_rel_tolerance * (b[1] - b[0])
            and a[1] - b[0] <= settings.symbol_panel_share[2] * (b[1] - a[0])
            and settings.symbol_width_mm[0] <= b[1] - a[0] <= settings.symbol_width_mm[1]]


def _shutters(h: Host, near, settings: Settings) -> list[tuple[float, float, tuple[SourceRef, ...]]]:
    """One wide leaf in the wall, as a garage door is drawn: two lines as far apart as a panel is thick, with the same
    ends, too wide for a window with no frame, and no other line in the wall there."""
    slack, (thin, thick) = settings.role_face_tolerance_mm, settings.symbol_panel_mm
    inner = [(p, q, s.ref) for s, p, q in near if min(max(abs(p[1]), abs(q[1])), h.half) < h.half - slack or p[1] * q[1] < 0]
    rows = sorted((x for x in inner if _parallel(*x[:2], slack) and _door_wide(x[1][0] - x[0][0], settings) and x[1][0] - x[0][0] <= settings.symbol_width_mm[1]),
                  key=lambda x: (x[0], x[1]))
    out = []
    for i, (p, q, ref) in enumerate(rows):
        for p2, q2, ref2 in rows[i + 1:]:
            if p2[0] > p[0] + slack:
                break
            if abs(q2[0] - q[0]) <= slack and thin <= abs(p2[1] - p[1]) <= thick and all(
                    (a, b) in ((p, q), (p2, q2)) or b[0] <= p[0] + slack or a[0] >= q[0] - slack for a, b, _ in inner):
                out.append((p[0], q[0], (ref, ref2)))
    return out


def _outlines(h: Host, near, names: dict[str, str], settings: Settings) -> list[Found]:
    """Closed outlines from face to face on a wall that runs through, on a layer or in a block that says what they are."""
    slack, (least, most) = settings.role_face_tolerance_mm, settings.symbol_width_mm
    named: dict[str, list] = {}
    for x in near:
        ref = (x[0].ref,)
        layer = x[0].layer.upper()
        if layer not in settings.wall_layers | settings.door_layers | settings.window_layers and re.search(settings.glass_wall_pattern, layer):
            named.setdefault("glass", []).append(x)
        elif kind := names.get(x[0].handle) or ("window" if _named_window(ref, settings) else "door" if _named_door(ref, settings) else None):
            named.setdefault(kind, []).append(x)
    out = []
    for kind, own in sorted(named.items()):
        refs = {(round(p[0]), round(p[1])): s.ref for s, p, _ in own}
        as_built = lambda wide, kind=kind: kind if kind != "glass" else "door" if _door_wide(wide, settings) else "window"
        out += [Found(as_built(r[1] - r[0]), r[0], r[1], (refs[round(r[0]), round(r[2])],), "outline on a layer or in a block with a name")
                for r in sorted(set(_rects(h, own, slack)))
                if max(abs(r[2] + h.half), abs(r[3] - h.half)) <= slack and least <= r[1] - r[0] <= most]
    return out


def _bays(h: Host, near, settings: Settings) -> list[tuple[float, float, tuple[SourceRef, ...]]]:
    """Windows that stand out from the wall: an outline on a window layer that leaves one face of the wall and comes back
    to it."""
    slack, reach = settings.role_face_tolerance_mm, settings.symbol_reach_mm
    feet: dict[tuple[str, bool], list[tuple[float, SourceRef]]] = {}
    for s, a, b in near:
        for p, q in ((a, b), (b, a)):
            if h.half - slack <= abs(p[1]) <= h.half + reach / 2 and abs(q[1]) > h.half + reach and p[1] * q[1] > 0 and _named_window([s.ref], settings):
                feet.setdefault((s.handle, p[1] > 0), []).append((p[0], s.ref))
    least, most = settings.symbol_width_mm
    return [(x[0][0], x[-1][0], (x[0][1],)) for x in map(sorted, feet.values()) if len(x) == 2 and least <= x[-1][0] - x[0][0] <= most]


def _parts(h: Host, lo: float, hi: float, spans, panes, lines: _Lines, walls: set[str], settings: Settings) -> list[tuple[float, float]]:
    """The parts of a gap that more than one symbol shares: each door by its leaves and frame, each window by the lines
    that close it, and what they leave free if there is a symbol in it. None if one symbol has the gap to itself, or if
    together they leave much of it empty."""
    slack, reach, least, thick = settings.role_face_tolerance_mm, settings.symbol_reach_mm, settings.symbol_width_mm[0], settings.symbol_panel_mm[1]
    clash = lambda a, b, on: any(min(b, y) - max(a, x) > slack for x, y, *_ in on)
    glass = [(max(a, lo), min(b, hi), refs) for a, b, refs in panes if lo - slack <= a and b <= hi + slack]
    doors: list[tuple[float, float]] = []
    for a, b, arcs in sorted(spans, key=lambda x: (-len(x[2]), x[0] - x[1], x[0])):
        if (a < lo - reach or b > hi + reach or any(min(b, y) - max(a, x) > slack and _of_window(arcs, refs, settings) for x, y, refs in glass)
                or not all(_leaf_fits(h, x, a, b, lines, settings) for x in arcs)):
            continue
        a, b = _with_frame(h, a, b, lines, settings, [(lo, hi)])
        for x, y in doors:  # two frames may share a post
            a, b = (y, b) if x < a < y <= a + thick else (a, x) if a < x < b <= x + thick else (a, b)
        if not clash(a, b, doors):
            doors.append((max(a, lo), min(b, hi)))
    sets = _sliding_sets(h, lo, hi, lines, settings)
    doors += [(max(a, lo), min(b, hi)) for a, b in sets if len(sets) > 1 and not clash(a, b, doors)]
    glass = [x[:2] for x in glass if not clash(*x[:2], doors)]
    if not doors and len(glass) < 2:
        return []
    edges_ = [lo, hi, *(v for x in glass for v in x)]
    snap = lambda v: next((e for e in edges_ if abs(e - v) <= thick), v)  # a leaf is a little narrower than its opening
    out = sorted([*((snap(a), snap(b)) for a, b in doors), *glass])
    for a, b in list(pairwise([lo, *(v for x in out for v in x), hi]))[::2]:
        if b - a >= least and (got := _in_gap(h, a, b, lines, (), [], walls, settings)) and got.kind != "opening":
            out.append((a, b))
    return sorted(out) if len(out) > 1 and _fills(0.0, sum(b - a for a, b in out), 0.0, hi - lo, settings) else []


def _in_corner(h: Host, lo: float, hi: float, lines: _Lines, arcs: tuple[Swing, ...], walls: set[str], settings: Settings) -> Found | None:
    """As `_in_gap`, asking more: the space beside a wall's end is a room far more often than an opening."""
    slack, reach = settings.role_face_tolerance_mm, settings.symbol_reach_mm
    near = lines.near(h, lo - slack, hi + slack, slack)
    fills = lambda on: next((x for x in on if abs(x[0] - lo) <= reach / 2 and abs(x[1] - hi) <= reach / 2), None)
    closed = fills(_glass(h, near, settings))
    if arcs:
        if closed and _of_window(arcs, closed[2], settings):
            return Found("window", lo, hi, closed[2], "lines from jamb to jamb", arcs)
        return Found("door", lo, hi, tuple(x.ref for x in arcs), "swing arc", arcs)
    leaves = fills(_sashes(h, near, settings)) or next((x for x in _shutters(h, near, settings) if fills([x]) and _named_door(x[2], settings)), None)
    if closed or leaves or fills(_bays(h, lines.near(h, lo - slack, hi + slack, reach), settings)):  # a symbol that ends at both jambs
        return _in_gap(h, lo, hi, lines, (), [], walls, settings)
    if not _edges(h, lo, hi, near, set(), settings):
        return None
    if glass := _gap_glass(h, lo, hi, near, settings):
        return Found("window", lo, hi, tuple(glass), "lines from jamb to jamb")
    return _framed(h, lo, hi, near, walls, settings) or _passage(h, lo, hi, near, walls, settings)


def _framed(h: Host, lo: float, hi: float, near, walls: set[str], settings: Settings) -> Found | None:
    """The wall's two edges drawn on by lines of a window layer: the outline of a window, not an open passage. On a door
    layer only a closed outline is a door."""
    refs = _edges(h, lo, hi, near, walls, settings)
    if refs and _named_window(refs, settings):
        return Found("window", lo, hi, refs, "outline on a window layer")
    own = next((f for f in _outlines(h, near, {}, settings) if f.kind == "door" and abs(f.lo - lo) + abs(f.hi - hi) <= settings.symbol_reach_mm), None)
    return Found("door", lo, hi, own.refs, "outline on a door layer") if own else None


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


def _in_gap(h: Host, lo: float, hi: float, lines: _Lines, arcs: tuple[Swing, ...], far, walls: set[str], settings: Settings) -> Found | None:
    """What the symbol in a gap says it is. A swing with its leaf says most, unless it is named a window; glass says
    more than an arc alone, than a panel beside the wall (a radiator, a sill) and than bare jambs. `far`: the swings with
    those a little further off the wall, which count only if they run from jamb to jamb."""
    width, reach = hi - lo, settings.symbol_reach_mm
    near = lines.near(h, lo - reach, hi + reach, reach)
    if not arcs and _dashed(h, lo, hi, near, settings) and (found := _passage(h, lo, hi, near, walls, settings)):
        return found  # whatever line runs down its middle is the wall's axis, not glass
    glass = _gap_glass(h, lo, hi, near, settings)
    if arcs:
        refs = tuple(x.ref for x in arcs)
        if not glass and all(x.role == "window" for x in arcs):  # in a thin wall the glass is drawn on its faces
            edges = _edges(h, lo, hi, near, walls, settings)
            glass = edges if _named_window(edges, settings) else glass  # else the edge of the floor
        if _of_window(arcs, glass, settings) or (glass and all(x.role is None for x in arcs)
                                                 and not all(_leaf_fits(h, x, lo, hi, lines, settings) for x in arcs)):
            return Found("window", lo, hi, (*glass, *refs), "lines from jamb to jamb", arcs)
        return Found("door", lo, hi, refs, "swing arc", arcs, tuple(glass) if len(glass) > 1 else ())  # one line is a threshold
    longest = settings.symbol_panel_share[1] * width  # a panel slid open ends well past the gap
    panels = _panels(h, lo, hi, lines.near(h, lo - longest, hi + longest, reach), settings)
    if glass:
        panels = [x for x in panels if x[2]]
        if _covers((x[:2] for x in panels), lo, hi, settings.opening_frame_width_mm):  # frames side by side
            panels = []
    if panels:
        refs = tuple(x[3] for x in panels)
        return Found("window" if _named_window(refs, settings) else "door", lo, hi, refs, "sliding panel")
    if (sashes := _slider(h, lo, hi, near, settings)) and not _named_window(sashes, settings) and (
            not glass or _door_wide(width, settings) or _named_door(sashes, settings)):  # open in the middle, or too wide for a sliding window
        return Found("door", lo, hi, tuple(sashes), "sliding sashes")
    if glass:
        # with no name two such lines are as often a wide window
        if _named_door(glass, settings) and any(abs(a - lo) <= reach / 2 and abs(b - hi) <= reach / 2 for a, b, _ in _shutters(h, near, settings)):
            return Found("door", lo, hi, tuple(glass), "one leaf from jamb to jamb")
        return Found("window", lo, hi, tuple(glass), "lines from jamb to jamb")
    if leaf := _leaf(h, lo, hi, near, settings):
        return Found("door", lo, hi, tuple(ref for ref, *_ in leaf), "door leaf")
    if arcs := next((x for a, b, x in far if abs(a - lo) <= reach and abs(b - hi) <= reach), None):
        return Found("door", lo, hi, tuple(x.ref for x in arcs), "swing arc", arcs)
    if bay := next((x for x in _bays(h, near, settings) if abs(x[0] - lo) <= reach and abs(x[1] - hi) <= reach), None):
        return Found("window", lo, hi, bay[2], "outline that stands out from the wall")
    return _framed(h, lo, hi, near, walls, settings) or _passage(h, lo, hi, near, walls, settings)


def _gaps(h: Host, lines: _Lines, walls: set[str], settings: Settings) -> list[tuple[str, float, float]]:
    """Every place in the wall's line an opening can be, as (what it is, start, end). "beside": what a drawn marker
    leaves free of its gap, where a door has a window beside it; "cut": what crossing walls leave of one."""
    out = [("gap", a, b) for a, b, _ in h.bridged]
    for lo, hi, o in h.drawn:
        own = [e[0] for s, *pq in lines.near(h, lo, hi, 0.0) if s.handle == o.marker.ref.entity_handle for e in pq]
        out += [("beside", a, b) for a, b in (((lo, min(own)), (max(own), hi)) if own else ()) if b - a >= settings.door_leaf_mm[0]]
    return out + [("cut", a, b) for a, b in h.cut] + [("corner", a, b) for a, b in h.corners]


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


def _shared_out(every: Sequence[Host], gaps, spans, gates, index: _Lines, walls: set[str], settings: Settings
                ) -> dict[tuple[int, str, float, float], tuple[Swing, ...]]:
    """The swing of each gap, by (host, what the gap is, start, end). One swing shuts one gap: the one it stands open
    from, then the one it fits best."""
    fits, reach = [], settings.symbol_reach_mm
    for n, h in enumerate(every):
        for how, lo, hi in gaps[n]:
            l, r = _jambs(h, lo, hi, index, walls, settings) if how == "cut" else (lo, hi)
            on = [x for x in spans[n] if _fills(*x[:2], l, r, settings)
                  and (how != "beside" or x[1] - x[0] >= r - l - reach)
                  and (how != "corner" or all(_leaf_fits(h, a, *x[:2], index, settings, _outlined(h, lo, hi, index, settings)) for a in x[2]))]
            on += [x for x in gates[n] if how == "gap" and max(abs(x[0] - l), abs(x[1] - r)) <= reach]
            fits += [(_shuts_elsewhere(h, arcs, a, b, index, settings), round(abs(a - l) + abs(b - r), 3), n, lo, hi, how, arcs)
                     for a, b, arcs in on]
    out, busy = {}, set()
    for *_, n, lo, hi, how, arcs in sorted(fits, key=lambda f: f[:6]):
        own = {(a.centre, a.ends) for a in arcs}  # by place: a copy drawn on top is the same swing
        if (n, how, lo, hi) not in out and not own & busy:
            out[n, how, lo, hi] = arcs
            busy |= own
    return out


def swings_left(swings: Sequence[Swing], read: Resolution, settings: Settings) -> list[Swing]:
    """The door swings that close over none of these openings."""
    half = {w.id: w.thickness / 2 for w in read.walls}
    places = [LineString(o.span).buffer(half[o.wall_id] + settings.symbol_reach_mm) for o in read.openings]
    return [a for a in swings if settings.door_leaf_mm[0] <= a.radius <= settings.door_leaf_mm[1]
            and not any(g.intersects(Point(a.centre)) and any(g.intersects(Point(e)) for e in a.ends) for g in places)]


def read_symbols(
    read: Resolution, lines: Sequence[Segment], swings: Sequence[Swing], settings: Settings, names: dict[str, str] | None = None,
) -> tuple[list[tuple[Marker, list[Segment]]], list[Issue]]:
    """(an inferred marker for each symbol, with the wall lines it needs added; what was read from what)."""
    index, slack, names = _Lines(lines), settings.role_face_tolerance_mm, names or {}
    every = hosts(read.walls, read.openings, read.junctions, settings)
    placed: list[tuple[Host, Found, str]] = []  # (host, symbol, where: a key of _WHERE)
    ways: dict[Swing, list[tuple[tuple[float, bool], int, Found]]] = {}  # a swing on walls that run through: every wall it could be on
    used: set[Swing] = set()
    walls = {s.handle for s in read.segments}
    # a leaf wider than a door's is a garage door, and only where it closes a wall gap from jamb to jamb
    large = [a for a in swings if a.radius > settings.door_leaf_mm[1]]
    swings = [a for a in swings if a.radius <= settings.door_leaf_mm[1]]
    spans = [_paired(_swing_spans(h, swings, settings), h, settings) for h in every]
    gates = [[(*sorted((s, e)), (a,)) for a, s, e in _swing_spans(h, large, settings)] if h.bridged else [] for h in every]
    about = [index.near(h, h.solid[0][0] - slack, h.solid[-1][1] + slack, slack) for h in every]
    panes = [_glass(h, near, settings) for h, near in zip(every, about, strict=True)]
    gaps = [[part for how, lo, hi in _gaps(h, index, walls, settings) for part in
             (how in ("gap", "beside") and [("part", *x) for x in _parts(h, lo, hi, spans[n], panes[n], index, walls, settings)] or [(how, lo, hi)])]
            for n, h in enumerate(every)]
    shut = _shared_out(every, gaps, spans, gates, index, walls, settings)
    taken = {a for arcs in shut.values() for a in arcs}
    for n, h in enumerate(every):
        far = [x for x in _paired(_swing_spans(h, swings, settings, far=True), h, settings) if not taken & {*x[2]}] if h.bridged else []
        for how, lo, hi in gaps[n]:
            arcs, run = shut.get((n, how, lo, hi), ()), None
            if how == "beside":
                found = Found("door", lo, hi, tuple(x.ref for x in arcs), "swing arc", arcs) if arcs else None
            elif how == "corner":
                found = _in_corner(h, lo, hi, index, arcs, walls, settings)
            elif how == "cut":
                run = lo, hi
                found = _in_gap(h, *_jambs(h, lo, hi, index, walls, settings), index, arcs, [], walls, settings)
            else:
                found = _in_gap(h, lo, hi, index, arcs, far if how == "gap" else [], walls, settings)
            if found:
                if not found.arcs:  # the name of its block says more than its lines do
                    found = replace(found, kind=names.get(found.refs[0].entity_handle, found.kind))
                placed.append((h, replace(found, run=run), "corner" if how == "cut" else how))
                used |= {*found.arcs}
        for lo, hi, arcs in spans[n]:
            most = (hi - lo) / 2
            if not _inside(lo, hi, h.solid, slack):
                if any(min(hi, b) - max(lo, a) > most for a, b, _ in h.drawn) or (
                        any(min(hi, b) - max(lo, a) > most for a, b, _ in h.bridged)
                        and not _shuts_elsewhere(h, arcs, lo, hi, index, settings)):
                    used |= {*arcs}  # it belongs to an opening already read
                continue
            if any(min(hi, b) - max(lo, a) > most and _of_window(arcs, refs, settings) for a, b, refs in panes[n]):
                used |= {*arcs}  # the sashes of that window
                continue
            # a shower tray has a side on the wall too, but no outline in the wall, unless it stands at a window
            if not all(_leaf_fits(h, a, lo, hi, index, settings) for a in arcs) and (
                    any(min(hi, b) - max(lo, a) > slack for a, b, _ in panes[n]) or not _outlined(h, lo, hi, index, settings)
                    or not all(_leaf_fits(h, a, lo, hi, index, settings, outlined=True) for a in arcs)):
                continue
            off = max(abs(h.local(a.centre)[1]) for a in arcs) - h.half
            found = Found("door", *_with_frame(h, lo, hi, index, settings), tuple(x.ref for x in arcs), "swing arc", arcs)
            along = _shuts_elsewhere(h, arcs, lo, hi, index, settings)  # in a corner the door is in the other wall
            if all(a.role == "window" for a in arcs) and any(f.kind == "window" and abs(f.lo - lo) + abs(f.hi - hi) <= settings.symbol_reach_mm
                                                             for f in _outlines(h, about[n], {}, settings)):
                found = replace(found, kind="window")  # in a thin wall the glass is drawn on its faces
            for a in arcs:
                ways.setdefault(a, []).append(((round(max(off, 0.0), 3) - len(arcs) * 1e6, along), n, found))
    unsure = []
    for a, on in sorted(ways.items(), key=lambda x: (x[0].centre, x[0].ends)):
        if a in used:
            continue
        on.sort(key=lambda w: (w[0], w[1], w[2].lo))
        _, n, found = on[0]
        if len(on) > 1 and on[1][0] == on[0][0]:
            unsure.append(a.ref)
        placed.append((every[n], found, "wall"))
        used |= {*found.arcs}
    for a in swings:
        if a not in used and (got := _facing(a, every, index, settings)):
            placed.append((got[0], Found("door", 0.0, got[1], (a.ref,), "swing arc", (a,)), "facing"))
            used.add(a)
    for n, h in enumerate(every):
        for lo, hi, refs in panes[n]:
            if not _inside(lo, hi, h.solid, slack):
                continue
            # as in a gap: too wide for a sliding window
            sashes = _slider(h, lo, hi, index.near(h, lo, hi, 0.0), settings) if _door_wide(hi - lo, settings) else []
            if sashes and not _named_window([*sashes, *refs], settings):
                placed.append((h, Found("door", *_with_frame(h, lo, hi, index, settings), tuple(sashes), "sliding sashes"), "wall"))
            else:
                placed.append((h, Found("window", lo, hi, refs, "lines between the wall faces"), "wall"))
        free = lambda a, b, n=n, h=h: _inside(a, b, h.solid, slack) and not any(min(b, y) - max(a, x) > slack for x, y, _ in panes[n])
        is_door = lambda refs: names.get(refs[0].entity_handle) == "door" or _named_door(refs, settings)
        for lo, hi, refs in _sashes(h, about[n], settings):
            if free(lo, hi):
                wide = _door_wide(hi - lo, settings) or is_door(refs)
                placed.append((h, Found("door" if wide and not _named_window(refs, settings) else "window", lo, hi, refs, "sliding sashes"), "wall"))
        # with no name such lines are as often the cavity of the wall
        placed += [(h, Found("door", lo, hi, refs, "one leaf in the wall"), "wall") for lo, hi, refs in _shutters(h, about[n], settings)
                   if free(lo, hi) and is_door(refs)]
        placed += [(h, f, "wall") for f in _outlines(h, about[n], names, settings) if free(f.lo, f.hi)]
        placed += [(h, Found("window", lo, hi, refs, "outline that stands out from the wall"), "wall")
                   for lo, hi, refs in _bays(h, index.near(h, h.solid[0][0], h.solid[-1][1], settings.symbol_reach_mm), settings) if free(lo, hi)]
    kept: list[tuple[Host, Found, str]] = []
    unlike: list[SourceRef] = []
    alike: list[SourceRef] = []
    for h, f, how in sorted(placed, key=lambda x: (list(_WHERE).index(x[2]), x[1].kind != "door", x[1].lo - x[1].hi)):
        at = h.world((f.lo + f.hi) / 2, 0)
        on, rival = next(((k, g) for k, g, _ in kept if (k is h and min(f.hi, g.hi) - max(f.lo, g.lo) > slack)
                   or (how != "gap" and math.dist(at, k.world((g.lo + g.hi) / 2, 0)) <= (g.hi - g.lo) / 4)), (h, None))
        if rival is None:
            for a, b in [(g.lo, g.hi) for k, g, _ in kept if k is h] + ([x[:2] for x in h.drawn] if how not in ("gap", "beside", "part") else []):
                # within the drawing slip of the one before it: it starts where that one ends
                f = replace(f, lo=max(f.lo, b)) if a < f.lo else replace(f, hi=min(f.hi, a))
            kept.append((h, f, how))
            unlike += f.over[:1]
        elif rival.kind != f.kind:
            unlike.append(f.refs[0])
        elif on is h and max(rival.lo - f.lo, f.hi - rival.hi) > settings.symbol_reach_mm:
            alike.append(f.refs[0])
    return [_marker(*k, settings) for k in kept], _notes(kept, unsure, unlike, alike, [a for a in swings if a not in used and a.radius >= settings.door_leaf_mm[0]],
                                                      index, settings)


_WHERE = {"gap": "in a wall gap", "part": "in a wall gap that it shares with another", "beside": "in what a marker leaves free of its wall gap", "corner": "between the end of a wall and the wall across it, up to which it was run on",
          "facing": "between two walls that face each other over one wall's thickness; the wall between them was added",
          "wall": "on a wall that runs through"}


@dataclass(frozen=True)
class Hung:
    """How a door hangs in its opening: at which end, and to which side of start -> end (y up) it opens."""
    hinge: str
    side: str
    second: float | None  # of a double door: the share of the width its other, smaller leaf takes
    ref: SourceRef


def hang(doors: Sequence[tuple[Point2, Point2, float]], lines: Sequence[Segment], swings: Sequence[Swing], walls: set[str],
         settings: Settings) -> list[Hung | str | None]:
    """How each door (the ends of its opening, half its wall's thickness) opens, from the swing arcs that fill the
    opening or else from an open leaf. None: nothing drawn that says it; "several": what is drawn says more than one
    way. `walls`: the handles of the wall lines, which are no leaf."""
    index, reach, face = _Lines(lines), settings.symbol_reach_mm, settings.role_face_tolerance_mm
    frames, claims = [], []
    for i, (start, end, half) in enumerate(doors):
        width = math.dist(start, end)
        h = Host(start, ((end[0] - start[0]) / width, (end[1] - start[1]) / width), half)
        frames.append((h, width))
        spans = [s for s in _swing_spans(h, swings, settings, far=True) if all(-reach <= x <= width + reach for x in s[1:])]
        fits = [p for p in _paired(spans, h, settings) if _fills(*p[:2], 0, width, settings)]
        if not fits:  # drawn as a door and hung exactly on a jamb: also beside a fixed part
            fits = [(*sorted(s[1:]), s[:1]) for s in spans if s[0].role == "door" and min(abs(s[1]), abs(s[1] - width)) <= face
                    and abs(abs(h.local(s[0].centre)[1]) - half) <= face]
        double = {a for *_, arcs in fits if len(arcs) == 2 for a in arcs}
        for lo, hi, arcs in fits:
            off = max(abs(h.local(a.centre)[1]) - half for a in arcs)
            rests = _shuts_elsewhere(h, arcs, min(lo, 0), max(hi, width), index, settings)
            if len(arcs) == 1 and arcs[0] in double or rests and off > face:
                continue
            claims.append((rests, abs(lo) + abs(hi - width) + max(off, 0), i, arcs))
    claims.sort(key=lambda c: c[:3])
    owner: dict[Swing, int | None] = {}  # one arc is one leaf: it goes to the door it fits best
    for rests, _, i, arcs in claims:
        for a in arcs:
            first = next(c for c in claims if a in c[3])
            (ux, uy), (vx, vy) = frames[first[2]][0].along, frames[i][0].along
            if first[0] == rests and abs(ux * vy - uy * vx) > settings.block_rel_tolerance:
                owner[a] = None  # an arc in a corner fits a door in either wall, and no leaf tells which
            owner.setdefault(a, first[2])
    out: list[Hung | str | None] = []
    for i, (h, width) in enumerate(frames):
        mine = [c for c in claims if c[2] == i and all(owner[a] == i for a in c[3])]
        ways: dict[tuple, Hung] = {}
        for *_, arcs in (c for c in mine if c[0] == mine[0][0]):  # a leaf at rest along the wall only if none stands open
            side = "left" if _side(h, arcs[0]) else "right"
            if len(arcs) == 2:
                (a, b) = arcs
                wide, less = (a, b) if a.radius >= b.radius - face else (b, a)
                share = round(min(0.5, less.radius / (a.radius + b.radius)), 3)
                ways.setdefault((side, "both"), Hung("start" if wide is a else "end", side, share, wide.ref))
            else:
                hinge = "start" if h.local(arcs[0].centre)[0] < width / 2 else "end"
                ways.setdefault((side, hinge), Hung(hinge, side, None, arcs[0].ref))
        if not mine:
            near = [n for n in index.near(h, -face, width + face, reach) if n[0].handle not in walls]
            for ref, low, left in _leaf(h, 0, width, near, settings):
                hinge, side = "start" if low else "end", "left" if left else "right"
                ways.setdefault((side, hinge), Hung(hinge, side, None, ref))
        out.append(next(iter(ways.values())) if len(ways) == 1 else "several" if ways else None)
    return out


def _notes(kept, unsure: list[SourceRef], unlike: list[SourceRef], alike: list[SourceRef], loose: list[Swing], index: _Lines,
           settings: Settings) -> list[Issue]:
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
    if alike:
        out.append(Issue(code="opening_symbol_unplaced", severity="warning", sources=alike[:cap],
                         message=f"{len(alike)} door or window symbol(s) run into another of the same kind; "
                         "only that one was built, check them"))
    left = [a.ref for a in loose if len(index.spokes(a, settings.block_rel_tolerance / 2 * a.radius)) == 1]
    if left:
        out.append(Issue(code="opening_symbol_unplaced", severity="warning", sources=left[:cap],
                         message=f"{len(left)} door swing(s) with a leaf lie on no wall that was read; no opening made from them"))
    return out
