"""The light roof over a veranda or terrace whose name says that it is covered.

A plan draws no such roof, so its height, slope and any posts are assumed (and said so); its outline is the drawn area
with a small eave. It leans on the building's longest side, stays under the eaves and leaves room to walk."""

import math
from itertools import pairwise

from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import linemerge, split, unary_union

from api.engine.canonical.model import (
    Balcony,
    Canopy,
    Column,
    Issue,
    Measured,
    Param,
    Point2,
    Roof,
)
from api.engine.geometry2d.outdoor import _parts
from api.engine.settings import DEFAULTS, Settings


def _down(fall_deg: float, p: Point2) -> float:
    return p[0] * math.cos(math.radians(fall_deg)) + p[1] * math.sin(math.radians(fall_deg))


def canopy_top(c: Canopy, p: Point2) -> float:
    """Height of the canopy's upper side over `p`, above the finished floor."""
    high = min(_down(c.fall_deg, q) for q in c.polygon)
    return c.top.value - (_down(c.fall_deg, p) - high) * math.tan(math.radians(c.pitch.value))


def _fall(area: Polygon, body, s: Settings) -> float:
    """Plan direction away from the side on which the area lies longest against the building, degrees."""
    along: dict[float, float] = {}
    beside = body.buffer(s.outdoor_line_gap_mm)
    for a, b in pairwise(orient(area).exterior.coords):
        length = LineString([a, b]).intersection(beside).length
        away = round(math.degrees(math.atan2(b[0] - a[0], a[1] - b[1])), 1) % 360  # left of the edge: into the area
        along[away] = along.get(away, 0.0) + length
    return max(sorted(along), key=along.get)


def _posts(area: Polygon, body, s: Settings) -> list[Polygon]:
    """Posts inside the free edges: at their corners, and between them where the span is long."""
    side = s.canopy_post_mm
    out: list[Polygon] = []
    for ring in _parts(area.buffer(-side, join_style="mitre")):
        for a, b in pairwise(ring.exterior.coords):
            n = max(1, math.ceil(math.dist(a, b) / s.canopy_span_mm))
            turn = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
            for k in range(n + 1):
                x, y = a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n
                if body.distance(Point(x, y)) > s.canopy_wall_mm and all(p.distance(Point(x, y)) > side for p in out):
                    out.append(affinity.rotate(box(x - side / 2, y - side / 2, x + side / 2, y + side / 2), turn, origin=(x, y)))
    return out


def _own_side(sheet, area: Polygon, whole: Polygon, s: Settings):
    """`sheet` over `area`, up to the lines on which `area` meets the rest of `whole` and no further out than its eaves."""
    sheet = max(_parts(sheet.intersection(whole.buffer(s.canopy_eave_mm, join_style="mitre"))), key=lambda p: p.intersection(area).area)
    met = area.exterior.intersection(whole.difference(area).boundary)
    met = linemerge([g for g in getattr(met, "geoms", [met]) if isinstance(g, LineString) and not g.is_empty])
    for g in getattr(met, "geoms", [met]):
        pts = list(g.coords)
        ends = [(b[0] + (b[0] - a[0]) * k, b[1] + (b[1] - a[1]) * k) for a, b in ((pts[1], pts[0]), (pts[-2], pts[-1]))
                for k in [2 * s.canopy_eave_mm / math.dist(a, b)]]
        sheet = max(split(sheet, LineString([ends[0], *pts, ends[1]])).geoms, key=lambda p: p.intersection(area).area)
    return sheet


def _canopy(area: Polygon, body, roofs: list[tuple[object, float, float]], top: float, sloped: bool, covering: str | None,
            s: Settings, whole: Polygon) -> Canopy | None:
    """`whole`: `area` with the covered areas that it meets. `roofs`: (outline, eaves, tangent of the pitch) of the pitched roofs that hang over this floor's walls."""
    sheet = max(_parts(area.buffer(s.canopy_eave_mm, join_style="mitre").difference(body)
                       .buffer(-s.canopy_eave_mm / 2, join_style="mitre").buffer(s.canopy_eave_mm / 2, join_style="mitre")
                       .difference(body)), key=lambda p: p.intersection(area).area, default=None)
    if sheet is None:
        return None
    if whole is not area:
        sheet = _own_side(sheet, area, whole, s)
    sheet = Polygon(sheet.exterior).simplify(s.tolerance_mm)
    pts = [tuple(p) for p in sheet.exterior.coords[:-1]]
    thick = s.canopy_sheet_mm if sloped else s.canopy_slab_mm
    fall = _fall(area, body, s)
    down = [_down(fall, p) for p in pts]
    high, run = min(down), max(down) - min(down)
    # (distance down the slope, height that the eaves leave) where the building's roof hangs over the canopy
    under = [(_down(fall, p) - high, top - Point(p).distance(outline) * tan - s.canopy_gap_mm)
             for outline, eaves, tan in roofs for part in _parts(sheet.intersection(outline.buffer(eaves, join_style="mitre")))
             for p in part.exterior.coords]
    steepest = round(s.canopy_pitch_deg) if sloped else 0
    # a slope that leaves room for a beam over the posts comes first, then any that leaves head room
    for pitch, beam in [(d, s.canopy_beam_min_mm) for d in range(steepest, s.canopy_pitch_beam_deg - 1, -1)] \
            + [(d, 0.0) for d in range(steepest, -1, -1)]:
        tan = math.tan(math.radians(pitch))
        at = min([top, *(z + d * tan for d, z in under)])
        if at - thick - run * tan >= s.canopy_clear_mm + beam:
            return Canopy(polygon=pts, top=Measured(value=round(at, 3), source="inferred"), fall_deg=fall,
                          thickness=Measured(value=thick, source="defaulted"), covering=covering if pitch else None,
                          pitch=Param(value=float(pitch), unit="deg", source="defaulted"))
    return None


def plan_canopies(balconies: list[Balcony], columns: list[Column], roofs: list[Roof], solids: list[Polygon],
                  top: float | None, sloped: bool, covering: str | None,
                  s: Settings = DEFAULTS) -> tuple[list[Balcony], list[Column], list[Issue]]:
    """The covered areas with their canopy, and the columns under one cut to its height. `top`: the ceiling above the
    finished floor; `solids`: walls and floors of the building."""
    if top is None or not any(b.covered for b in balconies):
        return balconies, columns, []
    body = unary_union([Polygon(p.exterior) for p in _parts(unary_union(solids).buffer(s.tolerance_mm, join_style="mitre"))])
    over = [(Polygon(r.polygon), r.overhang.value, math.tan(math.radians(r.pitch.value))) for r in roofs
            if r.pitch and r.overhang]
    out, made, missed = [], [], []
    covers = {b.id: Polygon(b.polygon) for b in balconies if b.covered and not any(  # open, or the eaves cover it
        o.buffer(e, join_style="mitre").covers(Polygon(b.polygon).buffer(-s.tolerance_mm)) for o, e, _ in over)}
    for b in balconies:
        if b.id not in covers:
            out.append(b)
            continue
        area = covers[b.id]
        whole = max(_parts(unary_union(list(covers.values()))), key=lambda p: p.intersection(area).area)
        whole = whole if whole.area > area.area + s.tolerance_mm**2 else area
        c = _canopy(area, body, over, top, sloped, covering, s, whole)
        if c is None:
            missed.append(b)
            out.append(b)
            continue
        reach = area.buffer(s.outdoor_line_gap_mm)
        held = {n: foot for n, x in enumerate(columns) if reach.covers(
            foot := Polygon(x.polygon) if x.polygon else Point(x.centre).buffer(x.radius.value))}
        for n, foot in held.items():
            z = max(canopy_top(c, p) for p in foot.exterior.coords) - c.thickness.value
            if columns[n].height is None or z < columns[n].height.value:
                columns = [*columns[:n], columns[n].model_copy(update={"height": Measured(value=round(z, 3), source="inferred")}),
                           *columns[n + 1:]]
        if not held and max(body.distance(Point(p)) for p in b.polygon) > s.canopy_cantilever_mm:
            c = c.model_copy(update={"posts": [[tuple(q) for q in p.exterior.coords[:-1]] for p in _posts(whole, body, s)
                                               if max(covers, key=lambda k: covers[k].intersection(p).area) == b.id]})
        out.append(b.model_copy(update={"canopy": c}))
        made.append((b, bool(c.posts)))
    issues = []
    if made:
        posts = [b.name for b, assumed in made if assumed]
        issues.append(Issue(
            code="canopy_assumed", severity="warning", sources=[b.sources[0] for b, _ in made],
            message="a light roof is built over " + ", ".join(dict.fromkeys(b.name for b, _ in made)) + "; its height and slope are assumed"
            + (f", and so are the posts of {', '.join(dict.fromkeys(posts))}" if posts else "")))
    if missed:
        issues.append(Issue(
            code="canopy_skipped", severity="warning", sources=[b.sources[0] for b in missed],
            message="no roof is built over " + ", ".join(dict.fromkeys(b.name for b in missed))
            + f": it would leave less than {s.canopy_clear_mm:g} mm to walk under"))
    return out, columns, issues
