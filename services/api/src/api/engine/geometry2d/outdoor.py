"""Outdoor areas: a veranda, terrace or porch that the drawing names and outlines, but does not wall in.

Only an area that lines of the drawing close is built. A name with no outline round it stays a question for the user."""

import math
import re
from dataclasses import dataclass
from itertools import pairwise

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polygonize, unary_union

from api.engine.canonical.model import Point2, SourceRef
from api.engine.geometry2d.rooms import Label
from api.engine.settings import DEFAULTS, Settings

Lines = list[tuple[Point2, Point2]]


@dataclass(frozen=True)
class DrawnLayer:
    lines: Lines
    refs: list[SourceRef]  # what draws each of the lines
    outlines: list[tuple[SourceRef, list[Point2]]]  # closed polylines


@dataclass(frozen=True)
class OutdoorPiece:
    name: str
    polygon: list[Point2]
    covered: bool
    label: SourceRef
    refs: list[SourceRef]  # the outline, when one closed line draws it


def _says(words: tuple[str, ...], text: str) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text, re.IGNORECASE) for w in words)


def _faces(layer: DrawnLayer, solid, near, s: Settings) -> list[tuple[Polygon, list[SourceRef]]]:
    """The areas outside the building that this layer's lines close, alone or with the building's edge."""
    out = [(p, [ref]) for ref, pts in layer.outlines if (o := Polygon(pts)).is_valid and o.intersects(near)
           for p in _parts(o.difference(solid))]
    # a line may stop just short of the wall, or run on over it
    reach = s.outdoor_line_gap_mm
    beside = solid.buffer(s.outdoor_board_mm)
    posts = unary_union([q.buffer(s.tolerance_mm) for _, q in _posts(layer, solid, s)])
    lines = [LineString(x) for x in _without_boards([x for x in layer.lines if math.dist(*x) > s.tolerance_mm], beside, s)]
    lines = [x for x in lines if x.intersects(near) and not posts.covers(x)]
    if 0 < len(lines) <= s.outdoor_max_lines:
        long = [_stretched(x, reach) for x in lines]
        out += [(p, []) for p in polygonize(unary_union([*long, solid.boundary])) if not solid.covers(p.representative_point())]
    return out


def _without_boards(lines: Lines, beside, s: Settings) -> Lines:
    """The lines without the boards or tiles of a deck: a row of equal lines side by side. The first and the last stay,
    since they can be its edge, but not `beside` the building, which is the edge there."""
    rows: dict[tuple, dict[float, tuple[Point2, Point2]]] = {}
    for a, b in lines:
        a, b = sorted((a, b))
        ux, uy = (b[0] - a[0]) / math.dist(a, b), (b[1] - a[1]) / math.dist(a, b)
        along = [round((x * ux + y * uy) / s.outdoor_line_gap_mm) for x, y in (a, b)]
        rows.setdefault((round(ux, 2), round(uy, 2), *along), {})[round(a[1] * ux - a[0] * uy, 1)] = (a, b)
    out = []
    for row in rows.values():
        at = sorted(row)
        first = 0
        for n in range(1, len(at) + 1):
            if n == len(at) or at[n] - at[n - 1] > s.outdoor_board_mm:
                run = at[first:n]
                out += ([row[x] for x in run] if len(run) < s.outdoor_boards_min
                        else [row[x] for x in (run[0], run[-1]) if not beside.covers(LineString(row[x]))])
                first = n
    return out


def _posts(layer: DrawnLayer, solid, s: Settings) -> list[tuple[SourceRef, Polygon]]:
    """Small squares that stand free of the building."""
    alone = [(ref, x) for ref, (a, b) in zip(layer.refs, layer.lines, strict=True)
             if a != b and (x := LineString([a, b])).length <= s.outdoor_post_max_mm and not x.intersects(solid)]
    squares = [q for q in polygonize(unary_union([x for _, x in alone]))
               if len(q.exterior.coords) == 5 and q.area >= 0.95 * q.minimum_rotated_rectangle.area
               and all(s.outdoor_post_min_mm <= math.dist(a, b) <= s.outdoor_post_max_mm for a, b in pairwise(q.exterior.coords))]
    return [(min(alone, key=lambda x: x[1].distance(q.centroid))[0], q) for q in squares]


def _stretched(x: LineString, by: float) -> LineString:
    (x0, y0), (x1, y1) = x.coords
    ux, uy = (x1 - x0) / x.length * by, (y1 - y0) / x.length * by
    return LineString([(x0 - ux, y0 - uy), (x1 + ux, y1 + uy)])


def _parts(g) -> list[Polygon]:
    return [p for p in getattr(g, "geoms", [g]) if isinstance(p, Polygon) and not p.is_empty]


def _inside(p: Polygon, solid) -> list[Polygon]:
    """The parts of the building that stand inside the outline of `p`."""
    return [h for h in _parts(solid) if Polygon(p.exterior).covers(h)]


def _round_the_house(p: Polygon, solid, s: Settings) -> list[Polygon]:
    """`p`, cut where it runs round the building: from the building's corners, so that each side is a piece of its own."""
    house = _inside(p, solid)
    if not house:
        return [p]
    cuts = []
    for h in house:
        corners = list(h.minimum_rotated_rectangle.exterior.coords)[:-1]
        for n, c in enumerate(corners):
            (ux, uy), (vx, vy) = (((c[0] - o[0]) / math.dist(c, o), (c[1] - o[1]) / math.dist(c, o))
                                  for o in (corners[n - 1], corners[(n + 1) % 4]))
            x, y = min(h.exterior.coords, key=lambda q: math.dist(q, c))
            dx, dy = ux + vx, uy + vy
            end = c[0] + dx * p.length, c[1] + dy * p.length
            hit = p.exterior.intersection(LineString([c, end]))
            if not hit.is_empty:  # at the outline's own corner, where that is what the cut comes to
                corner = min(p.exterior.coords, key=lambda q: hit.distance(Point(q)))
                end = corner if hit.distance(Point(corner)) <= s.outdoor_line_gap_mm else end
            cuts.append(LineString([(x - dx, y - dy), (x, y), c, end]))
    return [q for q in polygonize(unary_union([p.boundary, *cuts]))
            if p.covers(q.representative_point()) and q.area > s.outdoor_line_gap_mm**2]


def find_outdoor(labels: list[Label], layers: dict[str, DrawnLayer], solids: list[Polygon], taken: list[Polygon],
                 s: Settings = DEFAULTS) -> tuple[list[OutdoorPiece], list[tuple[SourceRef, list[Point2]]]]:
    """`solids`: walls and rooms of the building; `taken`: areas that are built already (balconies, columns).

    Also gives the posts: small squares that stand free, on such an area or drawn as walls."""
    solid = unary_union(solids)
    if solid.is_empty:
        return [], []
    solid = unary_union([Polygon(p.exterior) for p in _parts(solid.buffer(s.tolerance_mm, join_style="mitre"))])
    built = unary_union(taken)
    found: list[OutdoorPiece] = []
    posts = [(ref, q) for name, x in layers.items() if name.upper() in s.wall_layers for ref, q in _posts(x, solid, s)
             if q.distance(solid) <= s.outdoor_reach_mm]
    names = [x for x in labels if len(x.text) <= s.outdoor_label_chars and _says((*s.outdoor_words, *s.outdoor_work_words), x.text)
             and not any(solid.covers(Point(q)) or built.covers(Point(q)) for q in (x.point, x.mid or x.point))]
    for x in names:
        at = Point(x.mid or x.point)
        if any(Polygon(f.polygon).covers(at) for f in found) or solid.distance(at) > s.outdoor_reach_mm:
            continue
        near = box(*at.buffer(s.outdoor_reach_mm).bounds)
        fits = []
        for layer in layers.values():
            for p, refs in _faces(layer, solid, near, s):
                p = Polygon(p.exterior).simplify(s.tolerance_mm)
                p = p.difference(unary_union([built, *_inside(p, solid)]))
                if (isinstance(p, Polygon) and p.covers(at) and s.outdoor_min_mm2 <= p.area <= s.outdoor_max_mm2
                        and not p.buffer(-s.outdoor_min_width_mm / 2).is_empty
                        and p.buffer(s.outdoor_line_gap_mm).intersection(solid.boundary).length >= s.outdoor_min_width_mm):
                    others = sum(p.covers(Point(y.mid or y.point)) for y in names) - 1
                    fits.append((others, not refs, p.area, p, refs, layer))
        if fits:
            _, _, _, p, refs, layer = min(fits, key=lambda f: f[:3])
            posts += [(ref, q) for ref, q in _posts(layer, solid, s) if p.buffer(s.outdoor_line_gap_mm).covers(q)]
            found += [OutdoorPiece(" ".join(x.text.split()), [tuple(c) for c in q.exterior.coords[:-1]],
                                   _says(s.outdoor_covered_words, x.text), x.ref, refs) for q in _round_the_house(p, solid, s)]
    alone = [(ref, q) for n, (ref, q) in enumerate(posts) if not any(q.intersects(y) for _, y in posts[:n]) and not built.intersects(q)]
    return found, [(ref, [tuple(c) for c in q.exterior.coords[:-1]]) for ref, q in alone]
