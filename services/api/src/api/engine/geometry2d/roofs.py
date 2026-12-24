"""Roof planning: which outlines get a roof and of which kind, with fallbacks that are reported.

Outlines are the closed polygons on the roof-plan layer when there are any, else the exterior of
the union of walls, junctions and floor boundaries (one per detached part). Gable needs an outline
that is a rectangle (any rotation) with a clear long axis, otherwise it is built as a hip roof
(straight skeleton, any simple polygon: L, T, U, slanted edges, polylines for arcs). Shed rises to
one side of any outline. A terrace is a flat deck (see `terrace.py`). A pitch that is missing or not above 0, or an outline that is not a valid
polygon, falls back to a flat roof with a parapet and an issue, never silently.
"""

import math
from dataclasses import dataclass, replace

from shapely.geometry import Polygon
from shapely.geometry.polygon import orient

from api.engine.canonical.model import FLAT_ROOFS, Issue, Point2, SourceRef
from api.engine.geometry2d.skeleton import SkeletonError, straight_skeleton
from api.engine.settings import DEFAULTS, Settings


@dataclass(frozen=True)
class Outline:
    polygon: list[Point2]
    source: str  # "roof_layer" | "walls"
    refs: list[SourceRef]
    holes: tuple = ()  # enclosed rings of the wall union (rooms, courtyards); roofs ignore them
    overhang: float | None = None  # how far the roof reaches beyond `polygon`; None = the Settings default
    edge: tuple = ()  # a drawn outline that was shrunk to the wall line: the drawn roof edge (flat roofs keep it)


@dataclass(frozen=True)
class Frame:
    """Minimum rotated rectangle of an outline: centre, unit long axis `u` (canonical sign), half
    long side `hl` and half short side `hw`; the short axis is `v` = `u` turned 90 degrees."""

    cx: float
    cy: float
    ux: float
    uy: float
    hl: float
    hw: float
    fill: float  # outline area / rectangle area

    @property
    def v(self) -> Point2:
        return (-self.uy, self.ux)

    def at(self, a: float, b: float) -> Point2:
        return (self.cx + a * self.ux - b * self.uy, self.cy + a * self.uy + b * self.ux)


@dataclass(frozen=True)
class RoofPlan:
    id: str
    kind: str  # built
    requested: str
    outline: Outline
    eave: float  # overhang beyond the outline at the eaves
    verge: float  # overhang at sloped edges
    ridge_axis: str | None = None
    ridge_deg: float | None = None  # gable
    rise_deg: float | None = None  # shed
    ridge_height: float | None = None  # underside rise above the wall tops at the highest point
    pitch: float | None = None  # a shed's own pitch when it differs from the project's (see plan_roofs)


def oriented_frame(points: list[Point2]) -> Frame:
    poly = Polygon(points)
    c = list(poly.minimum_rotated_rectangle.exterior.coords)[:4]
    e1, e2 = (c[1][0] - c[0][0], c[1][1] - c[0][1]), (c[2][0] - c[1][0], c[2][1] - c[1][1])
    long_, short = (e1, e2) if math.hypot(*e1) >= math.hypot(*e2) else (e2, e1)
    hl, hw = math.hypot(*long_) / 2, math.hypot(*short) / 2
    ux, uy = long_[0] / (2 * hl), long_[1] / (2 * hl)
    ux, uy = (0.0 if abs(ux) < 1e-9 else ux), (0.0 if abs(uy) < 1e-9 else uy)
    if ux < 0 or (ux == 0 and uy < 0):
        ux, uy = -ux, -uy
    return Frame(sum(p[0] for p in c) / 4, sum(p[1] for p in c) / 4, ux, uy, hl, hw, poly.area / (4 * hl * hw))


def rise_direction(f: Frame) -> Point2:
    """Unit vector a shed rises towards: across the long axis, to the +y side (+x when level)."""
    vx, vy = f.v
    return (vx, vy) if vy > 1e-9 or (abs(vy) <= 1e-9 and vx > 0) else (-vx, -vy)


def rect_like(f: Frame, settings: Settings = DEFAULTS) -> bool:
    return f.fill >= settings.roof_rect_fill


def skeleton_ring(points: list[Point2], eave: float, settings: Settings = DEFAULTS) -> list[Point2]:
    """The outline offset by `eave`, ready for the skeleton. More vertices than
    `roof_skeleton_max_vertices` are simplified by `roof_simplify_mm` first; still too many, or an
    overhang that closes a notch, raises SkeletonError (code `roof_overhang_closed` / `roof_skeleton_failed`)."""
    ring = eave_ring(points, eave, settings)
    if ring is None:
        raise SkeletonError("the overhang closes a notch of the outline", "roof_overhang_closed")
    if len(ring) > settings.roof_skeleton_max_vertices:
        ring = list(Polygon(ring).simplify(settings.roof_simplify_mm).exterior.coords)[:-1]
        if len(ring) > settings.roof_skeleton_max_vertices:
            raise SkeletonError(f"{len(ring)} vertices after simplifying (the limit is {settings.roof_skeleton_max_vertices})")
    return ring


def straight_eaves(points: list[Point2], step: float, tol: float) -> list[Point2]:
    """The outline without the steps up to `step` that a change of wall thickness leaves in it: an eave runs
    straight past those. The smaller of the two corrections is taken (fill the step, or cut it off)."""
    ring = list(orient(Polygon(points), 1.0).exterior.coords)[:-1]
    while len(ring) > 4:
        n, best = len(ring), None
        for i, b in enumerate(ring):
            a, c, d = ring[i - 1], ring[(i + 1) % n], ring[(i + 2) % n]
            sx, sy = c[0] - b[0], c[1] - b[1]
            ux, uy, vx, vy = b[0] - a[0], b[1] - a[1], d[0] - c[0], d[1] - c[1]
            size, before, after = math.hypot(sx, sy), math.hypot(ux, uy), math.hypot(vx, vy)
            if not tol < size <= step or min(before, after) <= tol:
                continue
            if abs(ux * sx + uy * sy) > tol * before or abs(vx * sx + vy * sy) > tol * after or ux * vx + uy * vy <= 0:
                continue  # not a square step between two edges that run the same way
            poly, out = Polygon(ring), ux * sy - uy * sx < 0  # the edge after the step lies further out
            first, second = Polygon([a, b, c, (a[0] + sx, a[1] + sy)]), Polygon([c, d, (d[0] - sx, d[1] - sy), b])
            fill, cut = (first, second) if out else (second, first)
            g = poly.union(fill) if fill.area <= cut.area else poly.difference(cut)
            g = g.simplify(tol)
            if isinstance(g, Polygon) and not g.interiors and len(g.exterior.coords) - 1 < n and (best is None or size < best[0]):
                best = size, list(orient(g, 1.0).exterior.coords)[:-1]
        if best is None:
            break
        ring = best[1]
    return ring


def _simplified_size(points: list[Point2], settings: Settings) -> int | None:
    """Vertex count of the outline as a shed roof is built on it (simplified when over the skeleton cap);
    None when it is still over the cap."""
    if len(points) <= settings.roof_skeleton_max_vertices:
        return len(points)
    n = len(Polygon(points).simplify(settings.roof_simplify_mm).exterior.coords) - 1
    return n if n <= settings.roof_skeleton_max_vertices else None


def eave_ring(points: list[Point2], eave: float, settings: Settings = DEFAULTS) -> list[Point2] | None:
    """The outline offset outwards by `eave` with mitred corners; None when that is not one simple
    polygon without holes (a notch narrower than twice the overhang closes up)."""
    if eave <= 0:
        return list(points)
    g = Polygon(points).buffer(eave, join_style="mitre", mitre_limit=settings.roof_mitre_limit)
    if not isinstance(g, Polygon) or g.interiors:
        return None
    back = g.buffer(-eave, join_style="mitre", mitre_limit=settings.roof_mitre_limit)
    if abs(back.area - Polygon(points).area) > settings.roof_offset_area_tol * Polygon(points).area:  # a notch or slot closed up
        return None
    return list(g.exterior.coords)[:-1]


def drawn_outline(
    ring: list[Point2], ref: SourceRef, wall_shapes: list[Polygon], settings: Settings = DEFAULTS
) -> Outline:
    """A drawn roof-plan outline is the roof edge. When it encloses the walls, the clearance to the walls
    is the overhang and the outline becomes the roof edge shrunk by it (the wall line), so the roof
    sheet passes through the wall tops like every other roof. Otherwise it is used as the edge itself."""
    from shapely.ops import unary_union

    roof, walls, tol = Polygon(ring), unary_union(wall_shapes), settings.tolerance_mm
    if roof.is_valid and walls.within(roof.buffer(tol)):
        d = walls.distance(roof.exterior)
        if d > tol:
            inner = roof.buffer(-d, join_style="mitre", mitre_limit=settings.roof_mitre_limit)
            if isinstance(inner, Polygon) and not inner.interiors and inner.area > tol:
                return Outline(list(inner.exterior.coords)[:-1], "roof_layer", [ref], overhang=d, edge=tuple(ring))
    return Outline(ring, "roof_layer", [ref], overhang=0.0)


def wall_outlines(shapes: list[Polygon], settings: Settings = DEFAULTS) -> list[Outline]:
    """Exterior ring of each connected part of the union of `shapes` (holes = rooms are roofed)."""
    from shapely import union_all

    # grid snap: abutting pieces differ by float noise, which left seams that split the outline differently per platform
    u = union_all(shapes, grid_size=settings.tolerance_mm)
    out = []
    for g in getattr(u, "geoms", [u]):
        if isinstance(g, Polygon) and g.area > settings.tolerance_mm:
            ring = list(g.simplify(0).exterior.coords)[:-1]
            holes = tuple(list(i.coords)[:-1] for i in g.interiors)
            out.append(Outline(ring, "walls", [], holes))
    return out


def plan_roofs(
    outlines: list[Outline],
    requested: str,
    pitch: float | None,
    settings: Settings = DEFAULTS,
    assumed: bool = False,
    pitch_given: bool = True,
) -> tuple[list[RoofPlan], list[Issue]]:
    """`assumed`: the type is the preset's, not the user's, so a gable that has to be built as a hip
    (not a rectangle with a clear long axis) is recorded with the info-level `roof_shape_fallback`.
    `pitch_given`: the pitch is the user's. A shed otherwise uses `roof_shed_pitch_deg`, lowered so its high
    side stays under `roof_shed_max_rise_mm` (`roof_shed_pitch_lowered`); a user's pitch is kept but
    a rise over the maximum is still reported (`roof_shed_rise_high`)."""
    tol, issues, plans = settings.tolerance_mm, [], []
    ordered = sorted(outlines, key=lambda o: (min(y for _, y in o.polygon), min(x for x, _ in o.polygon)))
    for a, b in ((a, b) for i, a in enumerate(ordered) for b in ordered[i + 1 :]):
        if Polygon(a.polygon).intersection(Polygon(b.polygon)).area > tol:
            issues.append(Issue(
                code="roof_outlines_overlap", severity="warning",
                message="two roof outlines overlap; both built as drawn",
                sources=[*a.refs, *b.refs],
            ))
    tan = math.tan(math.radians(pitch)) if pitch is not None and 0 < pitch < 90 else None
    for n, o in enumerate(ordered, 1):
        rid, kind, why, extra = f"roof-{n:03d}", requested, None, {}
        eave, verge = ((settings.roof_overhang_mm, settings.roof_verge_mm) if o.overhang is None
                       else (o.overhang, o.overhang))
        if requested not in FLAT_ROOFS:
            poly = Polygon(o.polygon)
            if o.source == "walls" and poly.is_valid and poly.area > tol:
                o = replace(o, polygon=straight_eaves(o.polygon, min(settings.roof_step_mm, eave), tol))
                poly = Polygon(o.polygon)
            f = oriented_frame(o.polygon) if poly.is_valid and poly.area > tol else None
            if requested not in ("gable", "hip", "shed"):
                why = ("roof_type_unsupported", f"roof type {requested} is not available yet")
            elif pitch is None:
                why = ("roof_pitch_unknown", "no roof pitch (choose a building type or set the parameter)")
            elif tan is None:
                why = ("roof_pitch_invalid", f"roof pitch {pitch:g} deg is not above 0 and below 90")
            elif f is None:
                why = ("roof_outline_invalid", "the outline is not a valid polygon with area")
            elif requested == "shed" and not 3 <= (_simplified_size(o.polygon, settings) or 0):
                why = ("roof_skeleton_failed", (f"the outline has more than {settings.roof_skeleton_max_vertices} vertices "
                                                f"even after simplifying by {settings.roof_simplify_mm:g} mm, or collapses to a line"))
            elif requested == "shed":
                kind = "shed"
                dx, dy = rise_direction(f)
                depth = max(dx * x + dy * y for x, y in o.polygon) - min(dx * x + dy * y for x, y in o.polygon)
                st = tan
                if not pitch_given:
                    st = min(math.tan(math.radians(settings.roof_shed_pitch_deg)), settings.roof_shed_max_rise_mm / depth)
                    extra["pitch"] = math.degrees(math.atan(st))
                    if st < math.tan(math.radians(settings.roof_shed_pitch_deg)):
                        issues.append(Issue(
                            code="roof_shed_pitch_lowered", severity="warning", sources=o.refs,
                            message=f"{rid}: shed pitch lowered to {extra['pitch']:.1f} deg so the high side rises "
                            f"{settings.roof_shed_max_rise_mm:g} mm over {depth:.0f} mm"))
                elif depth * st > settings.roof_shed_max_rise_mm:
                    issues.append(Issue(
                        code="roof_shed_rise_high", severity="warning", sources=o.refs,
                        message=f"{rid}: the shed's high side rises {depth * st:.0f} mm (over {settings.roof_shed_max_rise_mm:g} mm); "
                        "your pitch is kept"))
                extra = {**extra, "rise_deg": math.degrees(math.atan2(dy, dx)), "ridge_height": depth * st}
            else:
                clear = rect_like(f, settings) and f.hl >= f.hw * settings.roof_gable_aspect
                if requested == "gable" and clear:
                    kind = "gable"
                    extra = {"ridge_axis": "x" if f.uy == 0 else "y" if f.ux == 0 else None,
                             "ridge_deg": math.degrees(math.atan2(f.uy, f.ux)), "ridge_height": f.hw * tan}
                else:
                    kind = "hip"
                    try:
                        peak = max(t for _, _, t in straight_skeleton(skeleton_ring(o.polygon, eave, settings), tol, settings.roof_skeleton_max_events, settings.roof_skeleton_max_queue).nodes)
                        extra = {"ridge_height": (peak - eave) * tan}
                    except SkeletonError as e:
                        why = (e.code, f"no hip roof could be built over the outline ({e})")
                    if why is None and requested == "gable":
                        code = "roof_shape_fallback" if assumed else (
                            "roof_ridge_ambiguous" if rect_like(f, settings) else "roof_shape_unsupported")
                        issues.append(Issue(
                            code=code, severity="warning", sources=o.refs,
                            message=f"{rid}: the outline is not a rectangle with a clear long axis, "
                            "which a gable roof needs; built as a hip roof instead"))
            if why:
                issues.append(Issue(
                    code=why[0], severity="warning", sources=o.refs,
                    message=f"{rid}: {why[1]}; built as a flat roof instead"))
                kind, extra = "flat", {}
        if kind in FLAT_ROOFS and o.edge:  # a flat roof is the drawn slab itself
            o = replace(o, polygon=list(o.edge), overhang=0.0, edge=())
        plans.append(RoofPlan(rid, kind, requested, o, eave if kind not in FLAT_ROOFS else 0.0,
                              verge if kind not in FLAT_ROOFS else 0.0, **extra))
    return plans, issues
