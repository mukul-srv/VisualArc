"""Terrace roof access: the stair that reaches the deck and the doorway it opens.

1. A drawn stair on the roof's floor is used when its flight lies inside the deck (clear of the kerb),
   its head meets the deck level (within one riser) and the deck has landing room beyond the head. The
   deck gets a stairwell opening over the flight and the railing is open at the head.
2. Else, on a ground floor, a straight stair is inferred outside the walls: it climbs towards one outline
   edge and meets the deck through a doorway in the kerb and railing. The first position (the wall with the
   fewest doors and windows first, then the longest, edge centre first) whose zone is clear of walls, openings, other stairs, columns, balconies and
   other roofs is taken.
3. Else, above the ground floor, a straight stair is inferred inside the floor (`infer_inside`): the first clear
   position that meets the deck as a drawn stair would. Lower floors of a terraced building get the same
   stair for their own storey, at the same position when their outlines match (the search is deterministic).
4. Else the deck is built without a stair and an issue says why. Nothing is silent.
Positions and sizes come from `Settings`.
"""

import math
from dataclasses import dataclass

import shapely
from shapely.geometry import LineString, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from api.engine.canonical.model import (
    Issue,
    Measured,
    Opening,
    Point2,
    Roof,
    Stair,
    Suggestion,
    Wall,
)
from api.engine.geometry2d.stairs import turn_of, turned
from api.engine.settings import DEFAULTS, Settings


@dataclass(frozen=True)
class TerracePlan:
    access: Stair | None
    kind: str | None  # "drawn" | "inferred"
    opening: list[Point2] | None
    gap: list[Point2] | None
    issues: list[Issue]


def deck_top(roof: Roof, settings: Settings = DEFAULTS) -> float | None:
    """Top of the deck slab (absolute mm); None without a base elevation."""
    if roof.base_elevation is None:
        return None
    return roof.base_elevation.value + (roof.thickness.value if roof.thickness else settings.roof_thickness_mm)


def _axis_dir(d: Point2) -> str:
    return ("+" if d[0] > 0 else "-") + "x" if abs(d[0]) > abs(d[1]) else ("+" if d[1] > 0 else "-") + "y"


def _door(centre: Point2, along: Point2, width: float, back: float, front: float) -> list[Point2]:
    """Rectangle `width` wide (along the unit vector `along`) from `back` behind to `front` ahead of `centre`
    (across = along turned 90 degrees, `front` is on its positive side)."""
    ax, ay = along
    nx, ny = -ay, ax
    pts = []
    for a, b in ((-width / 2, -back), (width / 2, -back), (width / 2, front), (-width / 2, front)):
        pts.append((centre[0] + a * ax + b * nx, centre[1] + a * ay + b * ny))
    return pts


def _inner(deck: Polygon, s: Settings) -> Polygon:
    return deck.buffer(-(s.roof_parapet_thickness_mm + s.terrace_post_mm), join_style="mitre", mitre_limit=s.roof_mitre_limit)


def _drawn(roof: Roof, stairs: list[Stair], deck: Polygon, top: float, z_floor: float, s: Settings,
           inner: Polygon | None = None):
    """The first drawn stair that serves the deck; the reasons the others do not. `inner`: the deck inside
    its parapet and posts, when the caller has it already (a loop of candidates builds it once)."""
    rise, post = top - z_floor, s.terrace_post_mm
    inner = _inner(deck, s) if inner is None else inner
    issues = []
    for st in stairs:
        if st.riser_count is None or st.direction is None or st.total_rise is None:
            continue
        if st.riser_height is None:  # steps without a riser height: cannot be matched to the deck
            issues.append(Issue(
                code="terrace_stair_level", severity="warning", sources=st.sources,
                message=f"{st.id}: it has no riser height, so its top cannot be matched to the deck; "
                "it is not used for the terrace"))
            continue
        poly = Polygon(st.polygon)
        if not poly.within(deck.buffer(s.tolerance_mm)):
            continue  # a flight outside the building's outline does not climb to this deck
        xs, ys = zip(*turned(st.polygon, -st.turn), strict=True)  # the flight's own frame
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        horizontal = st.direction[1] == "x"
        sign = 1 if st.direction[0] == "+" else -1
        head = (x1 if sign > 0 else x0, (y0 + y1) / 2) if horizontal else ((x0 + x1) / 2, y1 if sign > 0 else y0)
        width = (y1 - y0) if horizontal else (x1 - x0)
        d = (sign, 0.0) if horizontal else (0.0, float(sign))
        head, d = turned((head, d), st.turn)
        # landing: the deck beyond the head, as wide as the flight
        landing = Polygon(_door((head[0] + d[0] * s.terrace_landing_mm / 2, head[1] + d[1] * s.terrace_landing_mm / 2),
                                (-d[1], d[0]), width, s.terrace_landing_mm / 2, s.terrace_landing_mm / 2))
        if abs(st.total_rise.value - rise) > st.riser_height.value:
            issues.append(Issue(
                code="terrace_stair_level", severity="warning", sources=st.sources,
                message=f"{st.id}: the stair climbs {st.total_rise.value:.0f} mm but the deck is {rise:.0f} mm above "
                "the floor (more than one riser apart); it is not used for the terrace"))
            continue
        if not poly.within(inner) or not inner.contains(landing.buffer(-s.tolerance_mm)):
            issues.append(Issue(
                code="terrace_stair_no_landing", severity="warning", sources=st.sources,
                message=f"{st.id}: no deck beyond its head (a landing {s.terrace_landing_mm:g} mm deep inside the "
                "kerb); it is not used for the terrace"))
            continue
        gap = _door(head, (-d[1], d[0]), width, post + s.tolerance_mm, post + s.tolerance_mm)
        return st, [tuple(p) for p in st.polygon], gap, issues
    return None, None, None, issues


def _inferred(roof: Roof, deck: Polygon, top: float, z_floor: float, obstacles: list[Polygon],
              openings: list[Opening], walls: list[Wall], rise_p: Measured, run_p: Measured, s: Settings):
    n = max(s.terrace_stair_min_risers, round((top - z_floor) / rise_p.value))
    if n > s.max_risers:
        return None, None
    length, width = (n - 1) * run_p.value, s.terrace_stair_width_mm
    ring = list(orient(deck, 1.0).exterior.coords)[:-1]
    edges = []
    for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy)
        if ln >= width + 2 * s.terrace_stair_margin_mm:
            edges.append((ln, a, (dx / ln, dy / ln), min(abs(dx), abs(dy)) > s.tolerance_mm))
    spans = [LineString([o.span.start, o.span.end]) for o in openings]

    def pierced(e) -> int:  # doors and windows in this wall: a quiet wall first
        line = LineString([e[1], (e[1][0] + e[2][0] * e[0], e[1][1] + e[2][1] * e[0])])
        return sum(1 for sp in spans if sp.distance(line) <= s.terrace_stair_clearance_mm)

    edges.sort(key=lambda e: (e[3], pierced(e), -e[0], min(e[1][1], e[1][1] + e[2][1] * e[0]), min(e[1][0], e[1][0] + e[2][0] * e[0])))
    hard = unary_union(obstacles) if obstacles else Polygon()
    soft = unary_union([LineString([o.span.start, o.span.end]).buffer(s.terrace_opening_clearance_mm) for o in openings]) \
        if openings else Polygon()
    for ln, a, u, skewed in edges:
        nrm = (u[1], -u[0])  # outward for a CCW ring
        span = ln - 2 * s.terrace_stair_margin_mm - width
        steps = int(span // s.terrace_stair_step_mm)
        for off in sorted((span / 2, *(k * s.terrace_stair_step_mm for k in range(steps + 1)),
                           *(span - k * s.terrace_stair_step_mm for k in range(steps + 1))), key=lambda o: abs(o - span / 2)):
            t0 = s.terrace_stair_margin_mm + off
            p0 = (a[0] + u[0] * t0, a[1] + u[1] * t0)
            p1 = (p0[0] + u[0] * width, p0[1] + u[1] * width)
            rect = [p0, p1, (p1[0] + nrm[0] * length, p1[1] + nrm[1] * length), (p0[0] + nrm[0] * length, p0[1] + nrm[1] * length)]
            zone = Polygon(rect).buffer(s.terrace_stair_clearance_mm, join_style="mitre").difference(deck)
            if zone.intersection(hard).area > s.tolerance_mm or Polygon(rect).intersection(soft).area > s.tolerance_mm:
                continue
            centre = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
            host = min(walls, key=lambda w: LineString([w.centreline.start, w.centreline.end]).distance(Polygon(rect)), default=None)
            rect = [tuple(round(c, 3) for c in p) for p in rect]
            direction, turn = turn_of(-nrm[0], -nrm[1]) if skewed else (_axis_dir((-nrm[0], -nrm[1])), 0.0)
            st = Stair(
                id=f"stair-{roof.id}", polygon=rect, direction=direction, turn=turn,
                total_rise=Measured(value=top - z_floor, source="inferred"), rise_param=rise_p, run_param=run_p,
                riser_count=n, riser_height=Measured(value=(top - z_floor) / n, source="inferred"),
                tread_depth=Measured(value=run_p.value, source="inferred"),
                sources=host.sources[:1] if host else roof.sources[:1], roof_id=roof.id)
            # `front` is the inward side (along turned 90 degrees), `back` the outward side with the coping
            gap = _door(centre, u, width, s.roof_coping_overhang_mm + s.tolerance_mm, 2 * s.roof_parapet_thickness_mm)
            return st, gap
    return None, None


def infer_inside(
    floors: list[Polygon], hard: list[Polygon], openings: list[Opening], total: float, rise_p: Measured,
    run_p: Measured, sid: str, sources, s: Settings, accept=lambda st: True,
) -> Stair | None:
    """A straight stair inside the floor outlines `floors`: the first position (nearest an outline edge, then
    lowest y, x; four directions) whose footprint plus clearance lies on free floor, away from `hard` solids and
    the door and window zones, and that `accept` takes. None when no position is clear."""
    n = max(s.terrace_stair_min_risers, round(total / rise_p.value))
    if n > s.max_risers:
        return None
    length, width = (n - 1) * run_p.value, s.terrace_stair_width_mm
    floor_union = unary_union(floors)
    free = floor_union.difference(unary_union(hard).buffer(s.terrace_stair_clearance_mm) if hard else Polygon())
    # inside, a window needs only the stair clearance; a door or open passage keeps a landing in front of it
    soft = unary_union([LineString([o.span.start, o.span.end]).buffer(
        s.terrace_stair_clearance_mm if o.kind == "window" else s.terrace_landing_mm) for o in openings]) if openings else Polygon()
    if free.is_empty:
        return None
    edge = floor_union.boundary
    shapely.prepare(free)  # one test per candidate position, thousands of them
    shapely.prepare(soft)
    x0, y0, x1, y1 = free.bounds
    # a huge floor gets a coarser step, so the positions tried stay under terrace_max_cells per direction
    step = max(s.terrace_stair_step_mm, math.sqrt(max(x1 - x0, 0) * max(y1 - y0, 0) / s.terrace_max_cells))
    found = []
    for dirn, (w, h) in (("+x", (length, width)), ("-x", (length, width)), ("+y", (width, length)), ("-y", (width, length))):
        for i in range(int((x1 - x0 - w) // step) + 1):
            for j in range(int((y1 - y0 - h) // step) + 1):
                ax, ay = x0 + i * step, y0 + j * step
                rect = Polygon([(ax, ay), (ax + w, ay), (ax + w, ay + h), (ax, ay + h)])
                if free.contains(rect) and rect.intersection(soft).area <= s.tolerance_mm:
                    found.append((round(rect.distance(edge), 3), ay, ax, dirn, rect))
    for _, _, _, dirn, rect in sorted(found, key=lambda c: c[:4]):
        pts = [tuple(round(c, 3) for c in p) for p in rect.exterior.coords][:-1]
        st = Stair(
            id=sid, polygon=pts, direction=dirn, total_rise=Measured(value=total, source="inferred"),
            rise_param=rise_p, run_param=run_p, riser_count=n,
            riser_height=Measured(value=total / n, source="inferred"),
            tread_depth=Measured(value=run_p.value, source="inferred"), sources=sources)
        if accept(st):
            return st
    return None


def plan_terrace(
    roof: Roof, stairs: list[Stair], obstacles: list[Polygon], openings: list[Opening], walls: list[Wall],
    z_floor: float, ground: bool, rise_p: Measured | None = None, run_p: Measured | None = None,
    settings: Settings = DEFAULTS, inside: tuple[list[Polygon], list[Polygon]] | None = None,
    floor_name: str = "",
) -> TerracePlan:
    """`obstacles`: everything on the floor an inferred stair must stay clear of (walls, junctions, floor
    boundaries, columns, balconies, ramps, stairs, other roofs). `z_floor`: finished floor of the roof's floor.
    `inside`: (floor outlines, solids a stair must keep clear of) for an inside stair above the ground floor."""
    top = deck_top(roof, settings)
    if top is None:
        return TerracePlan(None, None, None, None, [])
    deck = Polygon(roof.polygon, roof.holes)
    st, opening, gap, issues = _drawn(roof, stairs, deck, top, z_floor, settings)
    if st is not None:
        return TerracePlan(st, "drawn", opening, gap, issues)
    rise_p = rise_p or Measured(value=settings.terrace_stair_rise_mm, source="defaulted")
    run_p = run_p or Measured(value=settings.terrace_stair_run_mm, source="defaulted")
    if ground:
        st, gap = _inferred(roof, deck, top, z_floor, obstacles, openings, walls, rise_p, run_p, settings)
        if st is not None:
            issues.append(Issue(
                code="terrace_stair_inferred", severity="warning", sources=st.sources,
                message=f"{roof.id}: no stair in the drawing reaches the terrace, so a straight stair of "
                f"{st.riser_count} risers was added outside the walls with a doorway through the kerb; "
                "confirm or draw your own",
                suggestions=[Suggestion(kind="confirm_inferred", value="stair", label="keep the inferred roof stair")]))
            return TerracePlan(st, "inferred", None, gap, issues)
    if not ground and inside is not None:
        inner = _inner(deck, settings)

        def reaches(c):
            return _drawn(roof, [c], deck, top, z_floor, settings, inner)[0] is not None
        st = infer_inside(*inside, openings, top - z_floor, rise_p, run_p, f"stair-{roof.id}",
                          roof.sources[:1] or (walls[0].sources[:1] if walls else []), settings, reaches)
        if st is not None:
            _, opening, gap, _ = _drawn(roof, [st], deck, top, z_floor, settings)
            issues.append(Issue(
                code="terrace_stair_inferred", severity="warning", sources=st.sources,
                message=f"{roof.id} on {floor_name}: no stair in the drawing reaches the terrace, so a straight stair of "
                f"{st.riser_count} risers was added inside the top floor with an opening in the deck; "
                "confirm or draw your own",
                suggestions=[Suggestion(kind="confirm_inferred", value="stair", label="keep the inferred roof stair")]))
            return TerracePlan(st, "inferred", opening, gap, issues)
    why = ("no position outside the walls is clear of walls, openings and other elements" if ground
           else "no position inside the floor is clear for a stair that meets the deck" if inside is not None
           else "an outside stair would start in the air (this is not the ground floor)")
    issues.append(Issue(
        code="terrace_no_stair", severity="warning", sources=roof.sources,
        message=f"{roof.id}: the terrace has no stair: none is drawn that reaches it and {why}; "
        "the deck is built without one, draw a stair on the stair layer"))
    return TerracePlan(None, None, None, None, issues)
