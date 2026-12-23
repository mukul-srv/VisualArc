"""Paired-line wall detection for orthogonal walls (MVP-0 convention).

Input: wall boundary segments in mm. Output: walls (centreline + thickness from
the distance between two parallel face lines), inferred junction pieces filling
L/T corners, and Issues. Never guesses: a line whose pairing stays ambiguous is left out and reported. Collinear
segments that overlap are the same line drawn twice: they are merged into one (the
union of the same points, nothing measured changes) and reported as a warning.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from itertools import combinations, pairwise

from shapely import set_precision, union_all
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import polygonize, polygonize_full, snap, unary_union
from shapely.strtree import STRtree

from api.engine.canonical.model import Issue, Point2, SourceRef, Suggestion
from api.engine.settings import DEFAULTS, Settings


@dataclass(frozen=True)
class Segment:
    handle: str
    layer: str
    start: Point2
    end: Point2
    step: bool = False  # a short line an edit added where two wall faces in line part: not a wall face
    path: tuple[int, ...] = field(default=(), compare=False)  # the INSERTs inside its block that hold it, the outermost first

    @property
    def ref(self) -> SourceRef:
        return SourceRef(layer=self.layer, entity_handle=self.handle)


@dataclass(frozen=True, eq=False)  # identity hash: polyline pieces share a handle
class _Axial:
    seg: Segment
    axis: str  # "h" = constant y, "v" = constant x
    c: float  # the constant coordinate
    lo: float
    hi: float


@dataclass(frozen=True)
class PairedWall:
    id: str
    start: Point2
    end: Point2
    thickness: float
    sources: tuple[Segment, ...]  # 2 face segments; more after an opening merge or for a cavity wall (outer faces first)
    cavity: bool = False  # drawn as 3-4 parallel lines: thickness = the outer faces, inferred
    single: bool = False  # drawn as one line (singles.py): thickness is the assumed default, not measured

    def rect(self) -> Polygon:
        h = self.thickness / 2
        (x0, y0), (x1, y1) = self.start, self.end
        if y0 == y1:  # horizontal
            return box(x0, y0 - h, x1, y0 + h)
        if x0 == x1:  # vertical
            return box(x0 - h, y0, x0 + h, y1)
        nx, ny = normal(self.start, self.end)  # diagonal: the same footprint turned to its direction
        return Polygon([(x0 - nx * h, y0 - ny * h), (x1 - nx * h, y1 - ny * h),
                        (x1 + nx * h, y1 + ny * h), (x0 + nx * h, y0 + ny * h)])


@dataclass(frozen=True)
class JunctionPiece:
    id: str
    polygon: list[Point2]
    wall_ids: list[str]


def normal(a: Point2, b: Point2) -> Point2:
    """Unit normal of the line a->b (left of its direction); exactly (0, 1) / (-1, 0) on the axes."""
    d = math.dist(a, b)
    return (-(b[1] - a[1]) / d, (b[0] - a[0]) / d)


def rotate(p: Point2, angle: float) -> Point2:
    c, s = math.cos(angle), math.sin(angle)
    return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)


def level_lines(segments: list[Segment], settings: Settings) -> list[Segment]:
    """Wall lines off their axis by no more than the drawing slack, read on it: a hair off, they would be a direction
    apart from the walls in line with them. All the lines such ones run through go onto one coordinate: that of the
    longest straight one, else the middle. Nothing moves by more than the slack, and when lines of one axis drift
    further all of them stay (a wall with one face moved is read wrong), but for what is only round-off."""
    tol, near = settings.tolerance_mm, math.radians(settings.diagonal_angle_tol_deg)
    for i in (0, 1):  # the coordinate which should not change: x of an upright line, y of a level one
        for slack in (settings.diagonal_tol_mm, settings.round_off_mm):
            runs: list[list[tuple[float, float, Segment]]] = []
            top = -math.inf
            for lo, hi, s in sorted(((*sorted((s.start[i], s.end[i])), s) for s in segments), key=lambda r: r[:2]):
                if hi - lo > max(tol, near * abs(s.start[1 - i] - s.end[1 - i])) or slack == settings.round_off_mm < hi - lo:
                    continue
                if lo > top + tol:
                    runs.append([])
                    top = hi
                runs[-1].append((lo, hi, s))
                top = max(top, hi)
            to: dict[float, float] = {}
            for run in runs:
                if any(b - a > tol for a, b, _ in run):
                    c = max(((math.dist(s.start, s.end), a) for a, b, s in run if b - a <= tol),
                            default=(0, (run[0][0] + max(b for _, b, _ in run)) / 2))[1]
                    to |= {p[i]: c for _, _, s in run for p in (s.start, s.end)}
            if all(abs(a - b) <= slack for a, b in to.items()):
                break
        else:
            continue
        ends = [[(to.get(p[0], p[0]), p[1]) if i == 0 else (p[0], to.get(p[1], p[1])) for p in (s.start, s.end)] for s in segments]
        segments = [s if (a, b) == (s.start, s.end) else replace(s, start=a, end=b) for s, (a, b) in zip(segments, ends, strict=True)]
    return segments


def skewed_groups(segments: list[Segment], settings: Settings) -> tuple[list[Segment], list[tuple[float, list[Segment]]]]:
    """Split off the wall lines that are neither horizontal nor vertical (within tolerance_mm) and group them
    by direction: [(angle in radians, [segments])]. Lines a few mm off their axis are a direction too: they keep
    their measured ends, where the axis frame can only report them (as it does a single one, which has no partner). Angles are taken mod 180 deg; a group's angle is that of
    its longest line. Zero-length lines stay with the rest (pair_walls reports them)."""
    tol = settings.tolerance_mm
    ortho, skew = [], []
    for s in segments:
        if math.dist(s.start, s.end) <= tol or _axial(s, tol) is not None or not settings.diagonal_walls:
            ortho.append(s)
        else:
            skew.append(s)

    def theta(s: Segment) -> float:
        t = math.atan2(s.end[1] - s.start[1], s.end[0] - s.start[0]) % math.pi
        return t - math.pi if t > math.pi - math.radians(settings.diagonal_angle_tol_deg) else t

    groups: list[list[Segment]] = []
    for s in sorted(skew, key=theta):
        if groups and theta(s) - theta(groups[-1][-1]) <= math.radians(settings.diagonal_angle_tol_deg):
            groups[-1].append(s)
        else:
            groups.append([s])
    near = math.radians(settings.diagonal_angle_tol_deg)
    # false positive: the rule is about Python < 3.7
    # nosemgrep: python.lang.compatibility.python37.python37-compatibility-math1
    alone = [g[0] for g in groups if len(g) == 1 and abs(math.remainder(theta(g[0]), math.pi / 2)) <= near]
    ortho += alone
    groups = [g for g in groups if g[0] not in alone]
    out = []
    while groups:  # a long line that runs off its group's direction by more than the drawing slack is one of its own
        g = groups.pop(0)
        angle = theta(max(g, key=lambda s: math.dist(s.start, s.end)))
        off = [s for s in g if math.dist(s.start, s.end) * abs(math.sin(theta(s) - angle)) > settings.diagonal_tol_mm]
        out.append((angle, [s for s in g if s not in off]))
        if off:
            groups.insert(0, off)
    return ortho, out


def wall_order(start: Point2, end: Point2) -> tuple[float, float, float, float]:
    """Wall id order: by start (y, x), then end (y, x)."""
    return (start[1], start[0], end[1], end[0])


def _axial(s: Segment, tol: float) -> _Axial | None:
    (x0, y0), (x1, y1) = s.start, s.end
    if abs(y1 - y0) <= tol:
        return _Axial(s, "h", (y0 + y1) / 2, min(x0, x1), max(x0, x1))
    if abs(x1 - x0) <= tol:
        return _Axial(s, "v", (x0 + x1) / 2, min(y0, y1), max(y0, y1))
    return None


def _usable(segments: list[Segment], tol: float) -> tuple[list[_Axial], list[Issue]]:
    axial, issues = [], []
    for s in segments:
        if math.dist(s.start, s.end) <= tol:
            issues.append(
                Issue(
                    code="degenerate_segment",
                    severity="warning",
                    message=f"zero-length wall segment {s.handle} ignored",
                    sources=[s.ref],
                )
            )
        elif (a := _axial(s, tol)) is None:
            issues.append(
                Issue(
                    code="non_orthogonal_segment",
                    severity="warning",
                    message=f"segment {s.handle} is not orthogonal; "
                    "unsupported in MVP-0, ignored",
                    sources=[s.ref],
                )
            )
        else:
            axial.append(a)
    return axial, issues


def _outline_width(ring: Polygon) -> float:
    """The wall thickness of a closed outline from its area and perimeter: exact for a straight, L, T or U shaped
    footprint of one thickness, the short side for a rectangle; a building's own outline gives metres."""
    half = ring.length / 2
    return (half - math.sqrt(max(half * half - 4 * ring.area, 0.0))) / 2


def _loose_boxes(lines: list[Segment], settings: Settings) -> list[tuple[set[str], Polygon]]:
    """Rectangles drawn as four separate lines that share their corners, one wall thickness wide."""
    tol = settings.diagonal_tol_mm
    at = lambda p: (round(p[0] / tol), round(p[1] / tol))
    copies: dict[frozenset, list[Segment]] = {}  # a line redrawn in one place is searched once: the copies multiply
    for s in lines:
        copies.setdefault(frozenset((at(s.start), at(s.end))), []).append(s)
    ends: dict[tuple, list[tuple[frozenset, Point2]]] = {}
    firsts = {key: min(own, key=lambda s: sorted((s.start, s.end))) for key, own in copies.items()}
    for key, s in firsts.items():
        ends.setdefault(at(s.start), []).append((key, s.end))
        ends.setdefault(at(s.end), []).append((key, s.start))
    out: dict[frozenset, tuple[set[str], Polygon]] = {}
    for a, line in firsts.items():
        length = math.dist(line.start, line.end)
        for (c, p), (d, q) in ((x, y) for x in ends[at(line.start)] for y in ends[at(line.end)]):
            width = math.dist(line.start, p)
            if (a in (c, d) or not settings.wall_thickness_min_mm - tol <= width <= min(length, settings.wall_thickness_max_mm) + tol
                    or abs(math.dist(p, q) - length) > tol or abs(math.dist(line.start, q) - math.hypot(length, width)) > tol
                    or abs(math.dist(line.end, p) - math.hypot(length, width)) > tol):
                continue
            b = frozenset((at(p), at(q)))
            if b in copies and b not in (a, c, d) and (sides := frozenset((a, b, c, d))) not in out:
                out[sides] = {s.handle for side in sides for s in copies[side]}, Polygon([line.start, line.end, q, p])
    return list(out.values())


VOID = "void:"  # starts the id of an outline that draws the space between walls, not a wall


def _is_void(ring: Polygon, others: list[Segment], tree: STRtree, settings: Settings) -> bool:
    """A closet or a shaft drawn by its inner faces: beyond every side of the outline the next parallel line is a
    wall's thickness away. A wall touches the walls it meets, or has an open side."""
    tol, reach = settings.diagonal_tol_mm, settings.wall_thickness_max_mm + settings.diagonal_tol_mm
    for (x0, y0), (x1, y1) in pairwise(orient(ring.simplify(tol), 1.0).exterior.coords):
        length = math.dist((x0, y0), (x1, y1))
        ux, uy = (x1 - x0) / length, (y1 - y0) / length
        gaps = []
        for share in (0.25, 0.5, 0.75):  # a doorway may lie before one of them
            at = Point(x0 + share * (x1 - x0), y0 + share * (y1 - y0))
            ray = LineString([at, (at.x + uy * reach, at.y - ux * reach)])
            gaps += [min((at.distance(ray.intersection(LineString([s.start, s.end])))
                          for s in (others[int(k)] for k in tree.query(ray, predicate="intersects"))
                          if abs((s.end[0] - s.start[0]) * uy - (s.end[1] - s.start[1]) * ux) <= tol), default=None)]
        found = [g for g in gaps if g is not None]
        if not found or min(found) < settings.wall_thickness_min_mm - tol:
            return False
    return True


def drawn_outlines(segments: list[Segment], settings: Settings = DEFAULTS) -> frozenset[tuple[str, str]]:
    """(line handle, outline id) of the lines that draw one wall footprint: a closed polyline, or four lines, one
    wall thickness wide all along. An outline drawn twice, or in lengths that overlap, is one. The id of one that
    draws the space between walls starts with VOID."""
    tol = settings.diagonal_tol_mm
    by_handle: dict[str, list[Segment]] = {}
    for s in segments:
        if math.dist(s.start, s.end) > settings.tolerance_mm:
            by_handle.setdefault(s.handle, []).append(s)
    found = _loose_boxes([own[0] for own in by_handle.values() if len(own) == 1], settings)
    for handle, own in by_handle.items():
        rings = list(polygonize(unary_union([LineString([s.start, s.end]) for s in own]))) if len(own) > 3 else []
        if len(rings) == 1 and abs(rings[0].length - sum(math.dist(s.start, s.end) for s in own)) <= tol and (
                settings.wall_thickness_min_mm - tol <= _outline_width(rings[0]) <= settings.wall_thickness_max_mm + tol):
            found.append(({handle}, rings[0]))
    out: dict[str, str] = {}
    tree = STRtree([ring for _, ring in found])
    first = list(range(len(found)))  # outline -> the one it is part of

    def root(i: int) -> int:
        while first[i] != i:
            i = first[i]
        return i

    for i, (_, ring) in enumerate(found):
        for j in (int(j) for j in tree.query(ring, predicate="intersects") if j < i):
            other = found[j][1]
            joint = ring.union(other)
            # one straight run: the two together are still a rectangle of the same width
            if ring.intersection(other).area > tol and abs(joint.minimum_rotated_rectangle.area - joint.area) <= tol * joint.length and max(
                    abs(_outline_width(g) - _outline_width(joint)) for g in (ring, other)) <= tol:
                first[max(root(i), root(j))] = min(root(i), root(j))
    for i, (_, ring) in enumerate(found):
        # a closet drawn as an outline inside the outline of the walls round it is a hole in them, and shares their faces
        inner = [j for j in (int(j) for j in tree.query(ring, predicate="contains_properly")) if root(j) != root(i)]
        left = ring.difference(unary_union([found[j][1] for j in inner])) if inner else ring
        width = 2 * left.area / left.length
        for j in inner if width >= settings.wall_thickness_min_mm - tol else ():
            # narrower, it may be the core drawn inside one thick wall
            if _outline_width(found[j][1]) + 2 * width > settings.wall_thickness_max_mm + tol:
                first[max(root(i), root(j))] = min(root(i), root(j))
    names: dict[int, str] = {}
    for i, (handles, _) in enumerate(found):
        names[root(i)] = min([*handles, *([names[root(i)]] if root(i) in names else [])])
    for i, name in list(names.items()):
        own = [found[k] for k in range(len(found)) if root(k) == i]
        mine, ring = {h for handles, _ in own for h in handles}, unary_union([g for _, g in own])
        others = [s for h, lines in by_handle.items() if h not in mine for s in lines]
        if isinstance(ring, Polygon) and _is_void(ring, others, STRtree([LineString([s.start, s.end]) for s in others]), settings):
            names[i] = VOID + name
    for i, (handles, _) in enumerate(found):
        for h in handles:
            out[h] = min(out.get(h, names[root(i)]), names[root(i)])
    return frozenset(out.items())


def _merge_overlaps(axial: list[_Axial], tol: float, across_layers: bool = False, outline: dict | None = None) -> tuple[list[_Axial], list[Issue]]:
    """Merge collinear segments (same axis, line and layer; any layer when `across_layers`, for auto-mapped
    layers, which carry no wall role) that overlap into one covering their union.
    Segments that only touch end to end (split faces) stay as they are. Overlapping lines on different
    layers are not merged here: the layer carries the wall role (see _shared_once)."""
    axial_pos = {a: n for n, a in enumerate(axial)}
    out, issues = [], []
    # lines within tol of each other are one line (float noise): number them, then order by layer and start
    line_id: dict[_Axial, int] = {}
    n, prev = -1, None
    for a in sorted(axial, key=lambda a: (a.axis, a.c)):
        if prev is None or a.axis != prev.axis or a.c - prev.c > tol:
            n, prev = n + 1, a
        line_id[a] = n
    outline = outline or {}
    layer = lambda a: ("" if across_layers else a.seg.layer, outline.get(a.seg.handle, ""))
    by_line = sorted(axial, key=lambda a: (line_id[a], layer(a), a.lo))
    i = 0
    while i < len(by_line):
        first = by_line[i]
        group, hi = [first], first.hi
        i += 1
        while (
            i < len(by_line)
            and by_line[i].axis == first.axis
            and layer(by_line[i]) == layer(first)
            and abs(by_line[i].c - first.c) <= tol
            and by_line[i].lo < hi - tol
        ):
            group.append(by_line[i])
            hi = max(hi, by_line[i].hi)
            i += 1
        if len(group) == 1:
            out.append(first)
            continue
        rep = min(group, key=lambda a: axial_pos[a])  # the first drawn keeps its handle
        lo = min(a.lo for a in group)
        start, end = ((lo, first.c), (hi, first.c)) if first.axis == "h" else ((first.c, lo), (first.c, hi))
        merged = Segment(rep.seg.handle, rep.seg.layer, start, end)
        m = _Axial(merged, first.axis, first.c, lo, hi)
        axial_pos[m] = axial_pos[rep]
        out.append(m)
        handles = ", ".join(sorted(a.seg.handle for a in group))
        issues.append(
            Issue(
                code="overlapping_wall_lines",
                severity="warning",
                message=f"segments {handles} overlap on the same line; merged into one line "
                f"({lo:.1f} to {hi:.1f} mm, same extent, nothing moved)",
                sources=[a.seg.ref for a in group],
            )
        )
    out.sort(key=lambda a: axial_pos[a])
    return out, issues


def _shared_once(axial: list[_Axial], tol: float, outline: dict) -> tuple[list[_Axial], list[Issue]]:
    """A stretch drawn on two layers is one line: the longer line keeps it (then the first layer by name) and the
    other keeps only what runs past it. Two finished footprints that share an edge both keep it."""
    twins: dict[int, list[int]] = {}
    for i, j in _overlap_pairs(axial, tol):
        a, b = axial[i], axial[j]
        if (abs(a.c - b.c) <= tol and min(a.hi, b.hi) - max(a.lo, b.lo) > tol
                and outline.get(a.seg.handle) == outline.get(b.seg.handle)):
            twins.setdefault(i, []).append(j)
            twins.setdefault(j, []).append(i)
    rank = {i: (axial[i].lo - axial[i].hi, axial[i].seg.layer, axial[i].lo) for i in twins}
    left: dict[int, list[tuple[float, float]]] = {}
    issues = []
    for i in sorted(twins, key=rank.__getitem__):
        a, spans = axial[i], [(axial[i].lo, axial[i].hi)]
        for j in twins[i]:
            for lo, hi in left.get(j, []):  # what the longer line kept
                spans = [(p, q) for s, e in spans for p, q in ((s, min(e, lo)), (max(s, hi), e)) if q - p > tol]
        left[i] = spans
        if spans != [(a.lo, a.hi)]:
            others = [axial[j].seg for j in twins[i] if j in left and j != i]
            issues.append(Issue(
                code="overlapping_wall_lines", severity="warning",
                message=f"segment {a.seg.handle} ({a.seg.layer}) lies on "
                + ", ".join(f"{s.handle} ({s.layer})" for s in others)
                + f" for {a.hi - a.lo - sum(q - p for p, q in spans):.1f} mm on another layer; the shared stretch "
                "was read once",
                sources=[a.seg.ref, *(s.ref for s in others)]))
    out = []
    for i, a in enumerate(axial):
        if left.get(i, [(a.lo, a.hi)]) == [(a.lo, a.hi)]:
            out.append(a)
            continue
        for p, q in left[i]:
            start, end = ((p, a.c), (q, a.c)) if a.axis == "h" else ((a.c, p), (a.c, q))
            out.append(_Axial(replace(a.seg, start=start, end=end), a.axis, a.c, p, q))
    return out, issues


def heal_gaps(segments: list[Segment], markers=(), settings: Settings = DEFAULTS) -> tuple[list[Segment], list[Issue]]:
    """Close small gaps between collinear wall lines of one layer (drafting slips, not openings): the two
    lines are joined into one over the gap. Only gaps up to settings.heal_gap_max_mm, never one an opening
    marker touches; wider gaps are left for the normal gap/opening rules. Every heal is reported with its
    size and both lines (the joined line keeps the first line's handle)."""
    if not settings.heal_wall_gaps:
        return segments, []
    tol, issues, outline = settings.tolerance_mm, [], dict(settings.drawn_outlines)
    axial = {id(s): _axial(s, tol) for s in segments}
    order = sorted((s for s in segments if axial[id(s)] and math.dist(s.start, s.end) > tol),
                   key=lambda s: (axial[id(s)].axis, round(axial[id(s)].c / max(tol, 1e-3)), s.layer, axial[id(s)].lo))
    out: dict[int, Segment | None] = {}
    cur: Segment | None = None
    origin: Segment | None = None  # the drawn line a chain of joins started from
    for s in order:
        a = axial[id(s)]
        if cur is not None:
            c = axial[id(cur)]
            gap = a.lo - c.hi
            same = (c.axis, c.seg.layer) == (a.axis, s.layer) and abs(c.c - a.c) <= tol and (
                outline.get(cur.handle) == outline.get(s.handle))
            near = tol < gap <= settings.heal_gap_max_mm and gap < settings.wall_thickness_min_mm
            if same and near and not _marker_in_gap(markers, a.axis, c.c, c.hi, a.lo, tol):
                lo, hi = c.lo, max(c.hi, a.hi)
                start, end = ((lo, c.c), (hi, c.c)) if a.axis == "h" else ((c.c, lo), (c.c, hi))
                joined = Segment(cur.handle, cur.layer, start, end)
                axial[id(joined)] = _Axial(joined, a.axis, c.c, lo, hi)
                out[id(s)] = None
                out[id(origin)] = joined
                issues.append(Issue(
                    code="wall_gap_healed", severity="warning",
                    message=f"gap of {gap:.1f} mm between wall lines {cur.handle} and {s.handle} on {s.layer} "
                    f"closed (limit {settings.heal_gap_max_mm:g} mm); the lines were joined, nothing else moved",
                    sources=[cur.ref, s.ref],
                    suggestions=[Suggestion(kind="gap_close", value=f"{gap:g}", label=f"close the {gap:.1f} mm gap in the drawing")],
                ))
                cur = joined
                continue
        cur = origin = s
    if not issues:
        return segments, []
    res: list[Segment] = []
    for s in segments:
        r = out.get(id(s), s)
        if r is not None:
            res.append(r)
    return res, issues


def _marker_in_gap(markers, axis: str, c: float, lo: float, hi: float, tol: float) -> bool:
    for m in markers:
        x0, y0, x1, y1 = m.rect
        along, across = ((x0, x1), (y0, y1)) if axis == "h" else ((y0, y1), (x0, x1))
        if along[0] < hi + tol and along[1] > lo - tol and across[0] - tol <= c <= across[1] + tol:
            return True
    return False


def _is_end_cap(a: _Axial, w: "PairedWall", tol: float) -> bool:
    """`a` is a line across the end of wall `w`: perpendicular to it, at its start or end, spanning exactly
    its thickness."""
    (x0, y0), (x1, y1) = w.start, w.end
    h = w.thickness / 2
    if y0 == y1:  # horizontal wall: a cap is a vertical line at an end
        c, ends = y0, sorted((x0, x1))
        return a.axis == "v" and any(abs(a.c - e) <= tol for e in ends) and abs(a.lo - (c - h)) <= tol and abs(a.hi - (c + h)) <= tol
    c, ends = x0, sorted((y0, y1))
    return a.axis == "h" and any(abs(a.c - e) <= tol for e in ends) and abs(a.lo - (c - h)) <= tol and abs(a.hi - (c + h)) <= tol


def _shared(a: _Axial, b: _Axial) -> float:
    return min(a.hi, b.hi) - max(a.lo, b.lo)


def _clash(a: _Axial, partners: list[_Axial], tol: float) -> set[_Axial]:
    """Partners at different offsets that compete for the same stretch of `a`."""
    return {
        b
        for p, q in combinations(partners, 2)
        if abs(p.c - q.c) > tol and min(a.hi, p.hi, q.hi) - max(a.lo, p.lo, q.lo) > tol
        for b in (p, q)
    }


def _describe(a: _Axial, b: _Axial, tol: float) -> str:
    return f"{b.seg.handle} (offset {b.c - a.c:g} mm, {_shared(a, b):g} mm shared)"


def _dominant(
    a: _Axial, clash: set[_Axial], ratio: float, tol: float, thickness: tuple[float, float]
) -> tuple[list[_Axial], list[_Axial]] | None:
    """(kept partners, rejected partners) when one offset's partners share far more of `a` than
    every other offset's (each at most `ratio` of it); None when no rule picks one."""
    groups: dict[float, list[_Axial]] = {}
    for b in sorted(clash, key=lambda b: (b.c, b.lo)):
        key = next((k for k in groups if abs(k - b.c) <= tol), b.c)
        groups.setdefault(key, []).append(b)
    total = {k: sum(_shared(a, b) for b in g) for k, g in groups.items()}
    best = max(total, key=total.get)
    others = [k for k in groups if k != best]
    if any(total[k] > ratio * total[best] for k in others):
        # no offset dominates `a`: but if its competing partners are themselves a wall (a distance within
        # the wall thickness range, so they pair with each other) over a far longer stretch, `a` is a
        # stray line beside that wall and pairs with none (reported). Partners too far apart to be a
        # wall prove nothing about `a`: that stays blocking.
        if all(
            thickness[0] - tol <= abs(p.c - q.c) <= thickness[1] + tol
            and _shared(p, q) * ratio >= max(_shared(a, p), _shared(a, q))
            for p, q in combinations(clash, 2)
            if abs(p.c - q.c) > tol
        ):
            return [], sorted(clash, key=lambda b: (b.c, b.lo))
        return None
    return groups[best], [b for k in others for b in groups[k]]


def _overlap_pairs(axial: list[_Axial], tol: float) -> list[tuple[int, int]]:
    """Index pairs (i < j) of parallel lines whose spans may overlap by more than tol, found by a sweep over
    the start of each line per axis (not every pair), sorted as the plain double loop would visit them."""
    by_axis: dict[str, list[int]] = {}
    for i, a in enumerate(axial):
        by_axis.setdefault(a.axis, []).append(i)
    close = []
    for members in by_axis.values():
        members.sort(key=lambda i: axial[i].lo)
        for n, i in enumerate(members):
            for j in members[n + 1 :]:
                if axial[j].lo >= axial[i].hi - tol:  # starts after this line ends: nothing further overlaps it
                    break
                close.append((min(i, j), max(i, j)))
    return sorted(close)


def _thickness_modes(cands: dict[_Axial, list[_Axial]], settings: Settings, tol: float) -> list[tuple[float, float]]:
    """The drawing's dominant wall thicknesses as (min, max) ranges, from the pairs neither of whose lines has
    competing partners: each holds at least two walls (pairs on different line positions, so one wall split into
    pieces is one) and `thickness_mode_min_share` of their shared length."""
    clear = {a for a, partners in cands.items() if partners and not _clash(a, partners, tol)}
    step = settings.thickness_mode_tol_mm
    pairs = sorted((abs(a.c - b.c), _shared(a, b), (a.axis, round(a.c / step), round(b.c / step)))
                   for a in clear for b in cands[a] if b in clear and a.c < b.c)
    groups: list[list[tuple]] = []
    for p in pairs:
        if groups and p[0] - groups[-1][0][0] <= settings.thickness_mode_tol_mm:
            groups[-1].append(p)
        else:
            groups.append([p])
    need = settings.thickness_mode_min_share * sum(length for _, length, _ in pairs)
    return [(g[0][0], g[-1][0]) for g in groups
            if len({at for *_, at in g}) > 1 and sum(length for _, length, _ in g) >= need]


def _merge_fragments(raw: list, settings: Settings, tol: float, keep_open=()) -> tuple[list, list]:
    """(walls with collinear fragments joined, the face lines of each join). Two walls on one line with the same
    thickness and a gap of at most `trace_merge_gap_mm` (below the narrowest opening) are one wall. Only walls whose
    face lines were all inferred (`merge_wall_fragments_handles`), and never across a marker."""
    limit = settings.trace_merge_gap_mm  # walls drawn as closed outlines end where they are drawn
    inferred = settings.merge_wall_fragments_handles - {h for h, _ in settings.drawn_outlines}
    if not inferred:
        return raw, []

    def marked(a: float, b: float, c: float, i: int) -> bool:  # a marker lies in the gap a..b of the wall at c
        return any(m[i] < b - tol and m[i + 2] > a + tol and m[1 - i] - tol <= c <= m[3 - i] + tol for m in keep_open)
    axis = lambda r: "h" if r[0][1] == r[1][1] else "v" if r[0][0] == r[1][0] else None
    out, joined, done = [], [], set()
    for k in ("h", "v"):
        i = 0 if k == "h" else 1  # index of the coordinate along the wall
        mine = sorted((r for r in raw if axis(r) == k), key=lambda r: (round(r[0][1 - i] / tol), min(r[0][i], r[1][i])))
        cur = None
        for r in mine:
            if cur and abs(cur[0][1 - i] - r[0][1 - i]) <= tol and abs(cur[2] - r[2]) <= tol \
                    and tol < min(r[0][i], r[1][i]) - max(cur[0][i], cur[1][i]) <= limit \
                    and all(s.handle in inferred for s in (*cur[3], *r[3])) \
                    and not marked(max(cur[0][i], cur[1][i]), min(r[0][i], r[1][i]), cur[0][1 - i], i):
                lo, hi = min(cur[0][i], cur[1][i]), max(r[0][i], r[1][i])
                c = cur[0][1 - i]
                a, b = ((lo, c), (hi, c)) if k == "h" else ((c, lo), (c, hi))
                joined.append((cur[3][0], r[3][0]))
                cur = (a, b, cur[2], (*cur[3], *r[3]))
                continue
            if cur:
                out.append(cur)
            cur = r
        if cur:
            out.append(cur)
        done.update(id(r) for r in mine)
    return [*out, *(r for r in raw if id(r) not in done)], joined


def _cavity_stacks(axial: list[_Axial], settings: Settings, tol: float) -> tuple[list[_Axial], list[tuple], list[tuple]]:
    """Walls drawn as 3-4 parallel lines (a brick cavity, a lined wall): lines with the same run (both ends within
    tol), each within the wall thickness range of the next, 3 or 4 in all, outer faces within that range, one gap
    thinner than a wall could be, or at the thinnest wall and clearly thinner than the others (a cavity, a lining), and no other line between the outer ones. Returns (the other lines, cavity walls, plain walls from two leaves with a too-thin gap), each (start, end, thickness, sources).
    Anything else is left for the pairing, which blocks it as ambiguous."""
    lo_t, hi_t = settings.wall_thickness_min_mm - tol, settings.wall_thickness_max_mm + tol
    used: set[_Axial] = set()
    out: list[tuple] = []
    plain: list[tuple] = []
    for axis in ("h", "v"):
        lines = sorted((a for a in axial if a.axis == axis), key=lambda a: (a.lo, a.hi, a.c))
        runs: list[list[_Axial]] = []
        for a in lines:
            for r in runs:
                if abs(r[0].lo - a.lo) <= tol and abs(r[0].hi - a.hi) <= tol:
                    r.append(a)
                    break
            else:
                runs.append([a])
        for run in runs:
            run.sort(key=lambda a: a.c)
            chains = [[run[0]]]
            for a in run[1:]:
                chains[-1].append(a) if a.c - chains[-1][-1].c <= hi_t else chains.append([a])
            for ch in chains:
                if not 3 <= len(ch) <= 4 or not lo_t <= ch[-1].c - ch[0].c <= hi_t:
                    continue
                gaps = [b.c - a.c for a, b in pairwise(ch)]
                # no gap thinner than a lining (a drawing in the wrong units, one line drawn twice), and one gap too thin for a wall:
                # evenly spaced lines are two walls sharing a line, which stays ambiguous
                thin = settings.wall_thickness_min_mm
                if min(gaps) < settings.cavity_gap_min_mm or not any(
                    g < thin - tol or (g <= thin + tol and all(h > g + tol for m, h in enumerate(gaps) if m != k))
                    for k, g in enumerate(gaps)
                ):
                    continue
                # two leaves each as thick as a wall with a gap narrower than any wall between them: two walls close
                # together (a cavity that thin is not told from them by lines alone), never one cavity wall
                two = len(ch) == 4 and min(gaps[0], gaps[2]) >= thin - tol and gaps[1] < thin - tol
                if any(b not in ch and ch[0].c + tol < b.c < ch[-1].c - tol and min(b.hi, ch[0].hi) - max(b.lo, ch[0].lo) > tol
                       for b in axial if b.axis == axis):
                    continue
                lo, hi = max(a.lo for a in ch), min(a.hi for a in ch)
                subs = [ch[:2], ch[2:]] if two else [ch]
                if len(ch) == 3 and _second_face(axial, ch, axis, lo, hi, settings, tol):
                    # the line past the thin gap has its own other face: two walls, its pair left to the pairing
                    two, ch = True, ch[:2] if gaps[0] >= gaps[1] else ch[1:]
                    subs = [ch]
                for sub in subs:
                    mid = (sub[0].c + sub[-1].c) / 2
                    start, end = ((lo, mid), (hi, mid)) if axis == "h" else ((mid, lo), (mid, hi))
                    (plain if two else out).append((start, end, sub[-1].c - sub[0].c, (sub[0].seg, sub[-1].seg, *(a.seg for a in sub[1:-1]))))
                used.update(ch)
    return [a for a in axial if a not in used], out, plain


def _second_face(axial: list[_Axial], ch: list[_Axial], axis: str, lo: float, hi: float,
                 settings: Settings, tol: float) -> bool:
    """Of 3 stacked lines, the one past the thin gap has a second face of its own outside the stack (drawn shorter,
    longer or in pieces, so not over the same run) over half the run or more: a second wall, not a cavity."""
    gaps = [b.c - a.c for a, b in pairwise(ch)]
    near, out = (ch[0], -1) if gaps[0] < gaps[1] else (ch[-1], 1)
    cover: dict[float, list[tuple[float, float]]] = {}
    for b in axial:
        d = (b.c - near.c) * out
        if b.axis == axis and b not in ch and settings.wall_thickness_min_mm - tol <= d <= max(gaps) + tol:
            cover.setdefault(b.c, []).append((max(b.lo, lo), min(b.hi, hi)))
    return any(sum(max(y - x, 0.0) for x, y in spans) >= (hi - lo) / 2 for spans in cover.values())


def pair_walls(
    segments: list[Segment], settings: Settings = DEFAULTS,
    keep_open: Sequence[tuple[float, float, float, float]] = (),  # marker rects: no fragment join across them
) -> tuple[list[PairedWall], list[Issue]]:
    tol = settings.tolerance_mm
    thk_min, thk_max = settings.wall_thickness_min_mm, settings.wall_thickness_max_mm
    here = {s.handle: s for s in segments}
    segments, groups = skewed_groups(segments, settings)
    axial, issues = _usable(segments, tol)
    outline = {h: o for h, o in settings.drawn_outlines if not o.startswith(VOID)}
    void = {h: o for h, o in settings.drawn_outlines if o.startswith(VOID)}
    if settings.diagonal_walls and (hollow := {o: here[h] for h, o in sorted(void.items()) if h in here}):
        issues.append(Issue(
            code="outline_read_as_void", severity="warning",
            message=f"{len(hollow)} closed outline(s) one wall thickness wide have a wall face beyond every side: read "
            "as the space between walls (a closet, a shaft), not as a solid wall (inferred)",
            sources=[s.ref for s in hollow.values()][:settings.unmapped_ref_cap]))
    axial, merged = _merge_overlaps(axial, tol, settings.merge_across_layers, outline)
    issues += merged
    axial, shared_lines = _shared_once(axial, tol, outline)
    issues += shared_lines
    closed = [a for a in axial if a.seg.handle in outline]  # the lines of finished footprints
    axial, stacks, leaves = _cavity_stacks([a for a in axial if a.seg.handle not in outline], settings, tol)
    axial = [*axial, *closed]

    sides: dict[tuple[str, str], list[_Axial]] = {}  # the parallel lines of each outline
    for a in closed:
        sides.setdefault((outline[a.seg.handle], a.axis), []).append(a)

    def across(a: _Axial, b: _Axial) -> bool:  # the outline's inside lies between them, not the space it bends round
        at = (max(a.lo, b.lo) + min(a.hi, b.hi)) / 2
        cs = sorted(o.c for o in sides[outline[a.seg.handle], a.axis] if o.lo < at < o.hi)
        k = cs.index(min(a.c, b.c))
        return len(cs) % 2 == 1 or (k % 2 == 0 and cs[k + 1] == max(a.c, b.c))  # odd: a side was taken as a jamb

    cands: dict[_Axial, list[_Axial]] = {a: [] for a in axial}
    close = _overlap_pairs(axial, tol)
    for i, j in close:
        a, b = axial[i], axial[j]
        shared = min(a.hi, b.hi) - max(a.lo, b.lo)
        if shared <= tol or outline.get(a.seg.handle) != outline.get(b.seg.handle):  # disjoint, touching or two outlines
            continue
        if a.seg.handle in void and void[a.seg.handle] == void.get(b.seg.handle):  # the space between them is empty
            continue
        if not thk_min - tol <= abs(a.c - b.c) <= thk_max + tol or (a.seg.handle in outline and not across(a, b)):
            continue
        cands[a].append(b)
        cands[b].append(a)

    for a in closed:  # an L or a U: the near side is across the wall, a farther one is across the space it bounds
        if clash := _clash(a, cands[a], tol):
            near = min(abs(b.c - a.c) for b in clash)
            for b in [b for b in clash if abs(b.c - a.c) > near + tol]:
                cands[a].remove(b)
                cands[b].remove(a)

    # a square block between two gaps lost a side to each of them as its jamb: the two sides left still give its size
    corners = []
    for name in dict.fromkeys(outline.get(a.seg.handle) for a in closed):
        own = [a for a in closed if outline.get(a.seg.handle) == name]
        if len(own) == 2 and own[0].axis != own[1].axis and abs(own[0].hi - own[0].lo - own[1].hi + own[1].lo) <= tol:
            h, v = sorted(own, key=lambda a: a.axis)
            mid = (v.lo + v.hi) / 2
            corners.append(((h.lo, mid), (h.hi, mid), v.hi - v.lo, (h.seg, v.seg)))
            axial = [a for a in axial if a not in own]

    # One long face pairing with several split faces at the same offset is fine, and so are
    # partners at different offsets along different stretches (the wall changes thickness).
    # Partners at different offsets that compete for the same stretch (or sit on both sides of
    # it) mean we cannot tell which lines form the wall, unless one distance clearly dominates (see
    # _dominant) or exactly one is a thickness the drawing's clear walls use (_thickness_modes): then that
    # pairing is kept, the others are rejected, and a warning lists both. No rule picking one leaves the
    # line out (partial build, reported), never a guess.
    ambiguous = set()
    unpaired: list[_Axial] = []

    def reject(a: _Axial, keep: list[_Axial], rejected: list[_Axial], how: str, why: str) -> None:
        for b in rejected:
            cands[a].remove(b)
            cands[b].remove(a)
        issues.append(
            Issue(
                code="ambiguous_pairing_resolved",
                severity="warning",
                message=f"segment {a.seg.handle} had partners at different distances over the same "
                f"stretch; {how}; rejected {', '.join(_describe(a, b, tol) for b in rejected)} {why}",
                sources=[a.seg.ref, *(b.seg.ref for b in keep), *(b.seg.ref for b in rejected)],
            )
        )

    for a in axial:
        clash = _clash(a, cands[a], tol)
        if clash and (pick := _dominant(a, clash, settings.partner_dominance_ratio, tol, (thk_min, thk_max))):
            keep, rejected = pick
            how = (
                f"paired with {', '.join(_describe(a, b, tol) for b in keep)}"
                if keep
                else "left unpaired (its partners already form walls with each other over a far longer stretch)"
            )
            reject(a, keep, rejected, how, f"(each shares at most {settings.partner_dominance_ratio:.0%} of the "
                   "other stretch: a corner or stub, not a second wall)")
    modes = _thickness_modes(cands, settings, tol)
    for a in axial:
        clash = _clash(a, cands[a], tol)
        def fit(slack: float, a=a, clash=clash) -> list[_Axial]:
            return [b for b in cands[a] if b in clash and any(lo - slack <= abs(b.c - a.c) <= hi + slack for lo, hi in modes)]

        # a thickness measured on its own may differ from the clear pairs' by drawing rounding: used only when none is exact
        fits = fit(tol) or fit(settings.diagonal_tol_mm)
        # one line position only: the same usual thickness on both sides of `a` is still unclear
        if fits and max(b.c for b in fits) - min(b.c for b in fits) <= tol:
            reject(a, fits, [b for b in cands[a] if b in clash and b not in fits],
                   f"paired with {', '.join(_describe(a, b, tol) for b in fits)}",
                   "(only the kept distance is a wall thickness the rest of the drawing uses)")
    for a in axial:
        clash = _clash(a, cands[a], tol)
        if clash:
            ambiguous.add(a)
            issues.append(
                Issue(
                    code="ambiguous_pairing",
                    severity="warning",
                    message=f"segment {a.seg.handle} has parallel partners at different "
                    f"offsets {sorted({round(b.c - a.c, 3) for b in clash})} mm over the same stretch; "
                    "left out, no wall was made from it",
                    sources=[a.seg.ref] + [b.seg.ref for b in cands[a] if b in clash],
                )
            )
        elif not cands[a]:
            unpaired.append(a)

    idx = {a: i for i, a in enumerate(axial)}
    raw = []
    for a in axial:
        for b in cands[a]:
            if idx[b] < idx[a] or a in ambiguous or b in ambiguous:
                continue
            lo, hi = max(a.lo, b.lo), min(a.hi, b.hi)
            mid = (a.c + b.c) / 2
            start, end = (
                ((lo, mid), (hi, mid)) if a.axis == "h" else ((mid, lo), (mid, hi))
            )
            lower, upper = sorted((a, b), key=lambda s: s.c)
            raw.append((start, end, abs(a.c - b.c), (lower.seg, upper.seg)))

    raw, box_issues = _one_wall_per_box(raw, max(tol, settings.coordinate_noise_mm))
    issues += box_issues
    raw, fragments = _merge_fragments(raw, settings, tol, keep_open)
    if fragments:
        cap = settings.unmapped_ref_cap
        issues.append(Issue(
            code="wall_fragments_merged", severity="warning",
            message=f"{len(fragments)} gap(s) of up to {settings.trace_merge_gap_mm:g} mm between collinear "
            "pieces of one wall were closed (inferred: narrower than any opening, so a fragment, not a door)",
            sources=[s.ref for r in fragments[:cap] for s in r]))
    cavity = [(*r, True) for r in stacks]
    raw = sorted([*raw, *leaves, *corners, *cavity], key=lambda r: wall_order(r[0], r[1]))
    raw, overlaps = _overlapping_outlines(raw, outline, settings)
    issues += overlaps + _flush_outlines(raw, outline, settings, tol)
    if stubs := [r for r in raw if math.dist(r[0], r[1]) < settings.wall_min_size_mm]:
        raw = [r for r in raw if math.dist(r[0], r[1]) >= settings.wall_min_size_mm]
        issues.append(Issue(
            code="wall_without_length", severity="warning",
            message=f"{len(stubs)} pair(s) of wall lines face each other over less than "
            f"{settings.wall_min_size_mm:g} mm; no wall was built there",
            sources=[s.ref for r in stubs[:settings.unmapped_ref_cap] for s in r[3]]))
    walls = [PairedWall(f"wall-{n:03d}", *r) for n, r in enumerate(raw, 1)]
    if stacks:
        cap = settings.unmapped_ref_cap
        issues.append(Issue(
            code="cavity_wall_read", severity="warning",
            message=f"{len(stacks)} wall(s) drawn as 3-4 parallel lines over the same run, read as one wall each "
            "(thickness = the outer faces, inferred); check against the drawing",
            sources=[s.ref for r in stacks[:cap] for s in r[3]]))
    if groups:  # each direction group is paired in its own frame (its lines horizontal), then turned back
        local = replace(settings, tolerance_mm=settings.diagonal_tol_mm, diagonal_walls=False)
        found = []
        for angle, segs in groups:
            turn = lambda sg, a: replace(sg, start=rotate(sg.start, a), end=rotate(sg.end, a))
            ws, iss = pair_walls([turn(sg, -angle) for sg in segs], local)
            issues += iss
            found += [PairedWall("", rotate(w.start, angle), rotate(w.end, angle), w.thickness,
                                 tuple(turn(sg, angle) for sg in w.sources), w.cavity) for w in ws]
        walls += found
        walls = [replace(w, id=f"wall-{n:03d}") for n, w in enumerate(walls, 1)]
    unpaired = [a for a in unpaired if not a.seg.step]  # an edit's step line pairs with nothing by design
    caps = [a for a in unpaired if any(_is_end_cap(a, w, tol) for w in walls)]
    for a in unpaired:
        if a not in caps:
            issues.append(
                Issue(
                    code="unpaired_segment",
                    severity="warning",
                    message=f"segment {a.seg.handle} has no parallel partner "
                    f"within {thk_min}-{thk_max} mm",
                    sources=[a.seg.ref],
                )
            )
    if caps:
        cap = settings.unmapped_ref_cap
        issues.append(
            Issue(
                code="wall_end_caps_consumed",
                severity="warning",
                message=f"{len(caps)} loose line(s) close the end of a wall across its full thickness and "
                "were taken as that wall's end cap, not as unpaired wall lines: "
                + ", ".join(a.seg.handle for a in caps[:cap]) + ("; ..." if len(caps) > cap else ""),
                sources=[a.seg.ref for a in caps[:cap]],
            )
        )
    return walls, issues


def _with_layers(wall: tuple, twin: tuple) -> tuple:
    """The wall, with the lines of one drawn in its place on other layers: their roles count too."""
    own = {s.layer for s in wall[3]}
    return (*wall[:3], (*wall[3], *(s for s in twin[3] if s.layer not in own)), *wall[4:])


def _overlapping_outlines(raw: list, outline: dict, settings: Settings) -> tuple[list, list[Issue]]:
    """A finished outline over another wall that runs the same way is the same material drawn twice. One that lies
    whole inside the other is built once, as the larger; where neither holds the other both stay. Both are reported."""
    slack, level = settings.role_face_tolerance_mm, lambda r: r[0][1] == r[1][1]
    raw = list(raw)
    rects = [PairedWall("-", *r).rect() for r in raw]
    tree, drop, once, both = STRtree(rects), set(), [], []
    for i in sorted(range(len(raw)), key=lambda i: (rects[i].area, -i)):  # small ones first
        for j in sorted((int(k) for k in tree.query(rects[i])), key=lambda j: (-rects[j].area, j)):
            if (j == i or j in drop or (rects[j].area, -j) < (rects[i].area, -i) or level(raw[i]) != level(raw[j])
                    or outline.get(raw[i][3][0].handle) == outline.get(raw[j][3][0].handle)):
                continue
            x0, y0, x1, y1 = rects[i].intersection(rects[j]).bounds or (0, 0, 0, 0)
            if min(x1 - x0, y1 - y0) <= slack:
                continue
            if rects[j].buffer(slack, join_style="mitre").covers(rects[i]):
                raw[j] = _with_layers(raw[j], raw[i])
                drop.add(i)
                once.append((i, j))
                break
            both.append((i, j))
    both = [p for p in both if not drop & {*p}]
    issues = [Issue(
        code="overlapping_walls", severity="warning", message=f"{len(found)} closed wall outline(s) lie over another wall; {how}",
        sources=list(dict.fromkeys(s.ref for p in found for k in p for s in raw[k][3]))[:settings.unmapped_ref_cap])
        for found, how in ((once, "the larger one was built and the one inside it was not (inferred)"),
                           (both, "neither lies inside the other, so both were built: check which one is right")) if found]
    return [r for i, r in enumerate(raw) if i not in drop], issues


def _flush_outlines(raw: list, outline: dict, settings: Settings, tol: float) -> list[Issue]:
    """Walls drawn as an outline that lie flat against another wall: a lining, or a cupboard on the wall layer."""
    level = lambda r: r[0][1] == r[1][1]
    rects = [PairedWall("-", *r).rect() for r in raw]
    tree, found = STRtree(rects), {}
    for i, r in enumerate(raw):
        if r[3][0].handle not in outline:
            continue
        for j in sorted(int(k) for k in tree.query(rects[i].buffer(tol))):
            o, k = raw[j], 0 if level(r) else 1
            if (j == i or level(o) != level(r) or abs(abs(o[0][1 - k] - r[0][1 - k]) - (o[2] + r[2]) / 2) > settings.role_face_tolerance_mm
                    or min(o[1][k], r[1][k]) - max(o[0][k], r[0][k]) <= settings.wall_thickness_min_mm):
                continue
            small = min((r, o), key=lambda w: (w[3][0].handle not in outline, math.dist(w[0], w[1]), w[0]))
            found[small[3][0].handle] = small[3][0]
    return [Issue(
        code="outline_beside_wall", severity="warning",
        message=f"{len(found)} closed outline(s) lie flat against another wall and were built as walls; check that they are "
        "a second leaf or a lining, not a cupboard drawn on the wall layer",
        sources=[s.ref for s in found.values()][:settings.unmapped_ref_cap])] if found else []


def _one_wall_per_box(raw: list, tol: float) -> tuple[list, list[Issue]]:
    """Two pairings of the same material: a pair of lines further apart than they are long (the end caps of
    something, a wall drawn as a closed box, the jamb lines of a short stub) next to real walls (pairs at least
    as long as they are thick). A wall is longer than it is thick, so a cross pair whose material the real
    walls already cover is dropped and reported (its lines are their end caps). One that covers material
    nothing else does stays a wall (a pier drawn only by its two short sides) with a warning. Identical
    footprints are kept once."""
    raw = list(raw)
    rects = [PairedWall("-", *r).rect() for r in raw]
    cross = [math.dist(r[0], r[1]) < r[2] - tol for r in raw]
    drop, issues = set(), []

    def same(i: int, j: int) -> bool:
        return rects[i].buffer(tol).covers(rects[j]) and rects[j].buffer(tol).covers(rects[i])

    def corner(i: int, left: Polygon) -> bool:
        """What is left of pair i is no more than the corner another wall ends in."""
        x0, y0, x1, y1 = left.bounds
        return max(x1 - x0, y1 - y0) <= math.dist(raw[i][0], raw[i][1]) + tol

    def note(code: str, i: int, others: list[int], why: str) -> Issue:
        r = raw[i]
        return Issue(
            code=code,
            severity="warning",
            message=f"lines {r[3][0].handle} and {r[3][1].handle} are {r[2]:g} mm apart but only "
            f"{math.dist(r[0], r[1]):g} mm long: {why}",
            sources=[s.ref for k in (i, *others) for s in raw[k][3]],
        )

    tree = STRtree(rects)

    def near(i: int) -> list[int]:  # footprints that touch rect i, in order: only these can equal or cover it
        return sorted(int(j) for j in tree.query(rects[i], predicate="intersects"))

    for i in range(len(raw)):  # equal footprints of real walls (a square box): the first stays
        before = [j for j in near(i) if j < i]
        twin = next((j for j in before if not cross[j] and j not in drop and same(i, j)), None)
        if not cross[i] and twin is not None:
            raw[twin] = _with_layers(raw[twin], raw[i])
            drop.add(i)
            twin = next(j for j in before if not cross[j] and j not in drop and same(i, j))
            issues.append(note("short_cross_pair_ignored", i, [twin], "the same footprint as another pair, kept once"))
    real = [i for i in range(len(raw)) if not cross[i] and i not in drop]
    real_set = set(real)
    covered = unary_union([rects[i] for i in real]).buffer(tol) if real else Polygon()
    for i in range(len(raw)):
        if not cross[i]:
            continue
        close = near(i)
        under = [j for j in close if j in real_set and rects[j].intersection(rects[i]).area > tol]
        twin = next((j for j in close if j < i and cross[j] and j not in drop and same(i, j)), None)
        stub = next((j for j in close if cross[j] and j not in drop and rects[i].buffer(tol).covers(rects[j]) and not same(i, j)
                     and corner(i, rects[i].difference(rects[j]))), None)
        left = rects[i].difference(covered)  # what no wall covers: nothing, or at most one corner square of
        # the walls' own thickness (the cross pair's length), which junction detection fills
        gap = left.is_empty or corner(i, left)
        if gap and rects[i].area - left.area > tol:
            drop.add(i)
            issues.append(note("short_cross_pair_ignored", i, under, "its material is covered by walls "
                               "that are longer than thick: read as their end caps, not a second wall; not built"))
        elif twin is not None:
            drop.add(i)
            issues.append(note("short_cross_pair_ignored", i, [twin], "the same footprint as another pair, kept once"))
        elif stub is not None:
            drop.add(i)
            issues.append(note("short_cross_pair_ignored", i, [stub], "it is a short wall and the corner that wall ends in; not a second wall"))
        else:
            issues.append(note("short_cross_pair_unexplained", i, under, "no wall covers this material, so "
                               "it is built as a wall (a pier drawn by its two short sides?); check it"))
    return [r for i, r in enumerate(raw) if i not in drop], issues


def _min_side(p: Polygon) -> float:
    """Shorter side of the bounding box; for a piece with a slanted edge, of its minimum rotated rectangle
    when that is smaller (a corner wedge between a diagonal and another wall)."""
    x0, y0, x1, y1 = p.bounds
    side = min(x1 - x0, y1 - y0)
    if all(a[0] == b[0] or a[1] == b[1] for a, b in zip(p.exterior.coords, p.exterior.coords[1:])):
        return side
    r = list(p.minimum_rotated_rectangle.exterior.coords)
    return min(side, math.dist(r[0], r[1]), math.dist(r[1], r[2]))


def _ring(p: Polygon) -> list[Point2]:
    """CCW exterior ring, collinear points dropped, starting at the min vertex."""
    pts = list(orient(p.simplify(0), 1.0).exterior.coords)[:-1]
    # float noise from turned walls leaves a vertex twice (the ring's last point on its first): a zero-length edge
    # makes zero-area triangles, whose normals are NaN
    pts = [q for i, q in enumerate(pts) if math.dist(q, pts[i - 1]) > DEFAULTS.tolerance_mm]
    k = pts.index(min(pts))
    return pts[k:] + pts[:k]


def _mitres(walls: list[PairedWall], settings: Settings) -> list[Polygon]:
    """Mitre fills for bends between walls (at least one off the axes: a chord of a curved wall, a diagonal): two
    walls whose face lines share both end points meet in a bend, and the wedge between their square-cut ends
    on the outer side is filled (convex hull of the shared points and the two ends' corners, minus the walls).
    Needs no closed outline, so a free-standing curved wall is joined as well as a room's."""
    tol = settings.diagonal_tol_mm
    thk_min, thk_max = settings.wall_thickness_min_mm, settings.wall_thickness_max_mm
    skew = lambda w: w.start[0] != w.end[0] and w.start[1] != w.end[1]
    rects = [w.rect() for w in walls]
    tree, out = STRtree(rects), []
    for i, a in enumerate(walls):
        for j in sorted(int(x) for x in tree.query(rects[i].buffer(tol))):
            b = walls[j]
            if j <= i or not (skew(a) or skew(b)):
                continue
            shared: list[Point2] = []
            for s in a.sources:
                for p in (s.start, s.end):
                    if any(math.dist(p, q) <= tol for t in b.sources for q in (t.start, t.end)) and all(
                            math.dist(p, r) > tol for r in shared):
                        shared.append(p)
            if len(shared) != 2 or not thk_min - tol <= math.dist(*shared) <= thk_max + tol:
                continue
            mid = ((shared[0][0] + shared[1][0]) / 2, (shared[0][1] + shared[1][1]) / 2)
            corners = list(shared)
            for w in (a, b):
                end = min((w.start, w.end), key=lambda p: math.dist(p, mid))
                nx, ny = normal(w.start, w.end)
                h = w.thickness / 2
                corners += [(end[0] - nx * h, end[1] - ny * h), (end[0] + nx * h, end[1] + ny * h)]
            hull = MultiPoint(corners).convex_hull
            if isinstance(hull, Polygon):
                wedge = hull.difference(unary_union([rects[i], rects[j]]))
                if wedge.area > settings.tolerance_mm:
                    out.append(wedge)
    return out


def _polygons(g) -> list[Polygon]:
    return [p for p in getattr(g, "geoms", [g]) if isinstance(p, Polygon) and not p.is_empty]


def _without_holes(p: Polygon) -> list[Polygon]:
    """The polygon cut through its holes: a junction piece is one ring, and a void in a corner is not filled."""
    if not p.interiors:
        return [p]
    x0, y0, x1, y1 = p.bounds
    x = p.interiors[0].centroid.x
    return [q for side in (box(x0, y0, x, y1), box(x, y0, x1, y1)) for part in _polygons(p.intersection(side))
            for q in _without_holes(part)]


def find_junctions(
    segments: list[Segment], walls: list[PairedWall], settings: Settings = DEFAULTS
) -> tuple[list[JunctionPiece], list[Issue]]:
    """Fill regions enclosed by wall lines that no wall rectangle covers.

    Faces of the noded wall-line arrangement that overlap a wall rectangle are wall
    material; material minus wall rectangles = corner/T gaps.
    """
    if not walls:
        return [], []
    tol, thk_max = settings.tolerance_mm, settings.wall_thickness_max_mm
    lines = [s for s in segments if math.dist(s.start, s.end) > tol]  # degenerate ones are reported by pair_walls
    rects = {w.id: w.rect() for w in walls}
    covered = unary_union(list(rects.values()))
    diagonal = any(w.start[0] != w.end[0] and w.start[1] != w.end[1] for w in walls)
    net = [LineString([s.start, s.end]) for s in lines]
    if diagonal:  # turned lines meet to float noise only: put the nodes on a thousandth-of-a-mm grid
        net = [set_precision(g, tol * 1000) for g in net]
        # both rounded, a line that ends on a turned one can miss it by a step of the grid: it is a node of that line
        ends = [Point(c) for g in net for c in g.coords]
        by = STRtree(ends)
        net = [snap(g, MultiPoint([ends[i] for i in by.query(g, predicate="dwithin", distance=2 * tol * 1000)]), 2 * tol * 1000)
               for g in net]
    faces, _, loose, _ = polygonize_full(union_all(net, grid_size=tol * 1000 if diagonal else None))  # also nodes a T on a turned face
    # on the thousandth-mm grid a face next to turned walls overlaps them by strips of that width: not material
    touch = tol * 1000 * sum(math.dist(w.start, w.end) for w in walls) if diagonal else tol
    # A room can hold a piece of a wall too: a sliver as long as the wall where that was read straight between slightly
    # leaning lines, or a wall whose ends are drawn open. What is too wide for a wall is kept apart, or it would join
    # the corner pieces it touches into one region and none of them would be filled.
    small, big, wide = [], [], []
    sliver = settings.wall_thickness_min_mm / 4
    for f in faces.geoms:
        over = f.intersection(covered)
        if over.area <= touch or diagonal and over.buffer(-sliver).is_empty:  # a space that walls which lean only graze
            continue
        solid = over.area > f.area / 2  # the outline of the walls themselves: all it encloses is wall
        for g in _polygons(f.difference(covered)):
            if _min_side(g) <= thk_max + tol:
                small.append(g)
                continue
            # corners strung together by the slivers beside walls that lean
            for part in _polygons(g.buffer(-sliver, join_style="mitre").buffer(sliver, join_style="mitre").intersection(g)):
                if _min_side(part) <= thk_max + tol and not part.interiors:
                    small.append(part)
                # a line that ends loose in it may be the broken outline of a closet: no outline of walls alone then
                elif solid and _min_side(part) <= 2 * thk_max and not loose.dwithin(part, tol * 1000):
                    big += _without_holes(part)
                elif not over.buffer(-sliver).is_empty:
                    wide.append(part)
    leftover = unary_union(small)
    if big:
        leftover = leftover.difference(unary_union(big))
    # an L joint whose face lines stop at the centre point leaves its outer square open: no enclosed region,
    # so the lines alone never fill it. The square is inferred from the two thicknesses (a junction piece).
    horiz = lambda w: w.start[1] == w.end[1] and w.start[0] != w.end[0]
    vert = lambda w: w.start[0] == w.end[0] and w.start[1] != w.end[1]
    ends = [(w, e) for w in walls if horiz(w) or vert(w) for e in (w.start, w.end)]
    end_pts = [Point(e) for _, e in ends]
    end_tree = STRtree(end_pts)  # a horizontal and a vertical wall end at the same point
    squares = [
        box(p[0] - v.thickness / 2, p[1] - h.thickness / 2, p[0] + v.thickness / 2, p[1] + h.thickness / 2)
        for a, (h, p) in enumerate(ends) if horiz(h)
        for b in sorted(int(k) for k in end_tree.query(end_pts[a].buffer(tol)))
        for v, q in [ends[b]]
        if b != a and vert(v) and math.dist(p, q) <= tol
    ]
    inferred = unary_union(squares).difference(covered).difference(leftover) if squares else None
    if squares:
        leftover = unary_union([leftover, inferred])
    if diagonal:
        # a diagonal wall's footprint matches its face lines only to float noise: the hairline slivers along
        # it would join separate corner pieces, so thin strips (a thousandth of a mm) are opened away
        eps = tol * 1000
        leftover = leftover.buffer(-eps, join_style="mitre").buffer(eps, join_style="mitre")
    if mitres := _mitres(walls, settings):  # exact, so added after the hairline cleanup that would round their tips off
        exact = unary_union([m.difference(covered) for m in mitres])
        # the closed-outline fill of the same joint (if any) matches the exact one to float noise: replace it
        leftover = unary_union([leftover.difference(exact.buffer(settings.diagonal_tol_mm, join_style="mitre")), exact])

    parts = [
        g
        for g in getattr(leftover, "geoms", [leftover])
        if isinstance(g, Polygon) and g.area > tol and _min_side(g) >= settings.wall_min_size_mm
    ]
    parts += [*big, *wide]
    fills = {id(g) for g in big}
    parts.sort(key=lambda g: (g.bounds[1], g.bounds[0]))

    wall_ids = list(rects)
    rect_tree = STRtree(list(rects.values()))
    junctions, issues = [], []
    for p in parts:
        x0, y0, x1, y1 = p.bounds
        touching = [wall_ids[i] for i in sorted(int(k) for k in rect_tree.query(p, predicate="dwithin", distance=tol))]
        if id(p) in fills or _min_side(p) <= thk_max + tol and touching and not p.interiors:
            junctions.append(
                JunctionPiece(f"junction-{len(junctions) + 1:03d}", _ring(p), touching)
            )
            if inferred is not None and p.intersection(inferred).area > tol:
                issues.append(
                    Issue(
                        code="corner_square_inferred",
                        severity="warning",
                        message=f"{junctions[-1].id}: the face lines stop at the corner's centre, so the "
                        f"outer square {x0:.1f},{y0:.1f}..{x1:.1f},{y1:.1f} is not drawn; filled from "
                        "the two wall thicknesses (inferred, not in the DXF)",
                        sources=[s.ref for w in walls if w.id in touching for s in w.sources],
                    )
                )
        else:
            issues.append(
                Issue(
                    code="unexplained_region",
                    severity="warning",
                    message=f"region {x0:.1f},{y0:.1f}..{x1:.1f},{y1:.1f} enclosed by wall "
                    "lines but not a wall or junction; left empty",
                    sources=[
                        s.ref for w in walls if w.id in touching for s in w.sources
                    ],
                )
            )
    return junctions, issues
