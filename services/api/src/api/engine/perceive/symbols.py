"""Door and window symbols read by their shape, on any layer or in a block, and put on the wall they are drawn on.

Runs after the walls are read once. A symbol in a wall gap says what the gap is; one drawn over a wall that runs
through says where the wall is to be cut. Everything read here is `inferred`, and `read_symbols` says what it did.
A layer or block name is not needed; it only decides between a sliding door and a sliding window."""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

import ezdxf
from ezdxf.path import make_path
from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree

from api.engine.canonical.model import Issue, Point2, SourceRef
from api.engine.conventions import layer_hint_role
from api.engine.geometry2d.openings import FoundOpening, Marker
from api.engine.geometry2d.walls import PairedWall, Segment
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
    drawn: list[tuple[float, float]] = field(default_factory=list)  # openings a drawn marker made: they stay
    bridged: list[tuple[float, float, FoundOpening | None]] = field(default_factory=list)  # gaps with no marker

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
    if kind != "ARC" and len(pts) < settings.symbol_arc_min_points:
        return []
    if (circle := _circle(pts[0], pts[len(pts) // 2], pts[-1])) is None:
        return []
    centre, r = circle
    slack = settings.block_rel_tolerance
    lo, hi = settings.door_leaf_mm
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


def hosts(walls: Sequence[PairedWall], openings: Sequence[FoundOpening], settings: Settings) -> list[Host]:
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
        for lo, hi, o in sorted(((*_ends(h, o), o) for o in made.get(w.id, ())), key=lambda x: x[:2]):
            if o.marker.inferred:
                h.bridged.append((lo, hi, o))
            else:
                h.drawn.append((lo, hi))
            h.solid.append((at, lo))
            at = hi
        h.solid.append((at, end))
    for h in out:
        h.solid = _merged(h.solid, slack)
        for (_, lo), (hi, _) in zip(h.solid, h.solid[1:], strict=False):
            if not any(a < hi - slack and b > lo + slack for a, b, *_ in [*h.drawn, *h.bridged]):
                h.bridged.append((lo, hi, None))
    return out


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


def _swing_spans(h: Host, swings: Sequence[Swing], settings: Settings) -> list[tuple[Swing, float, float]]:
    """(swing, hinge, closed end) along the host for each swing whose leaf closes along it."""
    out = []
    reach = h.half + settings.symbol_reach_mm
    for a in swings:
        c = h.local(a.centre)
        if abs(c[1]) > reach:
            continue
        for e in map(h.local, a.ends):
            if abs(e[1]) <= reach and abs(e[1] - c[1]) <= a.radius * settings.block_rel_tolerance:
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
    leaves = index.spokes(a, settings.block_rel_tolerance / 2 * a.radius)
    if len(leaves) != 1:
        return False
    s, v = h.local(leaves[0])
    c = h.local(a.centre)
    along = abs(v - c[1]) <= abs(s - c[0]) * math.tan(math.radians(settings.opening_marker_turn_deg)) and lo - 1 <= s <= hi + 1
    return not along or abs(c[1]) <= h.half + settings.role_face_tolerance_mm


def _marker(h: Host, f: Found, gap: bool, settings: Settings) -> Marker:
    """In a gap it must fill the gap; on a wall that runs through it is `placed`, so the wall's lines stay as drawn."""
    lo, hi, slack = f.lo, f.hi, settings.role_face_tolerance_mm
    if not gap:
        a, b = next((a, b) for a, b in h.solid if a - slack <= lo and hi <= b + slack)
        lo, hi = max(lo, a), min(hi, b)
        if hi - lo >= b - a - slack:  # the whole wall: its ends stay, or no wall would be left at all
            lo, hi = lo + settings.opening_frame_width_mm, hi - settings.opening_frame_width_mm
    pts = [h.world(s, v) for s, v in ((lo, -h.half), (hi, -h.half), (hi, h.half), (lo, h.half))]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    turned = min(map(abs, h.along)) > 0
    return Marker(f.kind, f.refs[0], (min(xs), min(ys), max(xs), max(ys)), inferred=True, quad=tuple(pts) if turned else None,
                  placed=not gap)


def _named_window(refs: Sequence[SourceRef], settings: Settings) -> bool:
    return any(r.layer.upper() in settings.window_layers or layer_hint_role(r.layer, settings) == "window" for r in refs)


def _in_gap(h: Host, lo: float, hi: float, lines: _Lines, spans, settings: Settings) -> Found | None:
    """What the symbol in a gap says it is. A swing says most; glass says more than bare jambs."""
    width, reach = hi - lo, settings.symbol_reach_mm
    rel = settings.block_rel_tolerance
    for a, b, arcs in spans:
        if a >= lo - reach and b <= hi + reach and b - a >= width * (1 - 2 * rel):
            return Found("door", lo, hi, tuple(x.ref for x in arcs), "swing arc")
    near = lines.near(h, lo - reach, hi + reach, reach)
    if panels := _panels(h, lo, hi, near, settings):
        return Found("window" if _named_window(panels, settings) else "door", lo, hi, tuple(panels), "sliding panel")
    if glass := _gap_glass(h, lo, hi, near, settings):
        return Found("window", lo, hi, tuple(glass), "lines from jamb to jamb")
    if leaf := _leaf(h, lo, hi, near, settings):
        return Found("door", lo, hi, tuple(leaf), "door leaf")
    return None


def _inside(lo: float, hi: float, spans: Sequence[tuple[float, float]], slack: float) -> bool:
    return any(a - slack <= lo and hi <= b + slack for a, b in spans)


def read_symbols(
    walls: Sequence[PairedWall], openings: Sequence[FoundOpening], lines: Sequence[Segment], swings: Sequence[Swing],
    settings: Settings,
) -> tuple[list[Marker], list[Issue]]:
    """(an inferred marker for each symbol on a wall gap or on a wall that runs through, what was read from what)."""
    index, slack = _Lines(lines), settings.role_face_tolerance_mm
    every = hosts(walls, openings, settings)
    placed: list[tuple[Host, Found, bool]] = []  # (host, symbol, it fills a gap)
    ways: dict[Swing, list[tuple[float, int, Found]]] = {}  # a swing on walls that run through: every wall it could be on
    used: set[Swing] = set()
    for n, h in enumerate(every):
        spans = _paired(_swing_spans(h, swings, settings), h, settings)
        for lo, hi, o in h.bridged:
            if found := _in_gap(h, lo, hi, index, spans, settings):
                placed.append((h, found, True))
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
        placed.append((every[n], found, False))
        used |= {b for b in swings if b.ref in found.refs}
    for h in every:
        for lo, hi, refs in _glass(h, index.near(h, h.solid[0][0], h.solid[-1][1], 0.0), settings):
            if _inside(lo, hi, h.solid, slack):
                placed.append((h, Found("window", lo, hi, refs, "lines between the wall faces"), False))
    kept: list[tuple[Host, Found, bool]] = []
    for h, f, gap in sorted(placed, key=lambda x: (not x[2], x[1].kind != "door", x[1].lo - x[1].hi)):
        if not any(k is h and min(f.hi, g.hi) - max(f.lo, g.lo) > slack for k, g, _ in kept):
            kept.append((h, f, gap))
    return [_marker(h, f, gap, settings) for h, f, gap in kept], _notes(kept, unsure, [a for a in swings if a not in used], index, settings)


def _notes(kept, unsure: list[SourceRef], loose: list[Swing], index: _Lines, settings: Settings) -> list[Issue]:
    cap, out = settings.unmapped_ref_cap, []
    for gap, how in ((True, "in a wall gap"), (False, "on a wall that runs through")):
        for kind, why in sorted({(f.kind, f.why) for _, f, g in kept if g == gap}):
            refs = [f.refs[0] for _, f, g in kept if (g, f.kind, f.why) == (gap, kind, why)]
            out.append(Issue(code="opening_from_symbol", severity="warning", sources=refs[:cap],
                             message=f"{len(refs)} {kind}(s) read from the symbol drawn {how} ({why}); inferred, check them"))
    if unsure:
        out.append(Issue(code="opening_symbol_unplaced", severity="warning", sources=unsure[:cap],
                         message=f"{len(unsure)} door swing(s) fit two walls equally well; put on the first, check them"))
    left = [a.ref for a in loose if len(index.spokes(a, settings.block_rel_tolerance / 2 * a.radius)) == 1]
    if left:
        out.append(Issue(code="opening_symbol_unplaced", severity="warning", sources=left[:cap],
                         message=f"{len(left)} door swing(s) with a leaf lie on no wall that was read; no opening made from them"))
    return out
