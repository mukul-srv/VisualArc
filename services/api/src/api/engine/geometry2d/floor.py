"""Floor boundary validity: a small defect is repaired, an outline that means nothing is left out. Both are reported."""

import shapely
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union
from shapely.validation import explain_validity

from api.engine.canonical.model import Issue, Point2, SourceRef
from api.engine.geometry2d.walls import normal
from api.engine.settings import DEFAULTS, Settings


def closed_outer_perimeter(walls, junctions, settings: Settings = DEFAULTS) -> Polygon | None:
    """The area inside the closed OUTER wall loop of the building, or None when the outer walls do not close.
    The outer walls are those with a face on the outer boundary of all walls (as in wall roles). They
    close when, with the corner fills, they enclose an area themselves: an open outer wall leaves a C that
    encloses nothing, however many closed rooms the partitions make inside."""
    rects = {w.id: w.rect() for w in walls}
    pieces = [Polygon(j.polygon) for j in junctions]
    # the building is the connected wall mass with the largest extent (walls that only touch at a corner
    # still connect); a smaller closed box of walls (a detached room inside or beside it) is not its
    # perimeter, so it cannot stand in for an open outer wall
    grow = settings.role_face_tolerance_mm
    grown = unary_union([g.buffer(grow) for g in [*rects.values(), *pieces]])
    parts = [g for g in getattr(grown, "geoms", [grown]) if isinstance(g, Polygon)]
    building = max(parts, key=lambda g: g.convex_hull.area)
    mine = {w.id: r for w, r in zip(walls, rects.values(), strict=True) if r.intersects(building)}
    mine_pieces = [g for g in pieces if g.intersects(building)]
    # grown so chord walls and mitre pieces of a curved wall (which only almost touch) form one mass
    union = unary_union([g.buffer(grow) for g in [*mine.values(), *mine_pieces]])
    rings = unary_union([LineString(g.exterior.coords) for g in getattr(union, "geoms", [union])]).buffer(2 * grow)  # union is already grown by `grow`
    outer = []
    for w in walls:
        if w.id not in mine:
            continue
        h = w.thickness / 2
        (x0, y0), (x1, y1) = w.start, w.end
        dx, dy = (h * c for c in (normal(w.start, w.end) if w.start != w.end else (0, 1)))  # across the wall, whatever its angle
        # a wall is outer along the stretch of its faces that lies on the outer ring: a host wall of a bay or
        # annex is outer only beside it, so only that stretch joins the outer loop
        faces = [LineString([(x0 + s * dx, y0 + s * dy), (x1 + s * dx, y1 + s * dy)]) for s in (-1, 1)]
        if any(rings.covers(f) for f in faces):
            outer.append(mine[w.id])
        else:
            for f in faces:
                stretch = f.intersection(rings)
                if stretch.length > settings.facade_min_piece_mm:  # square-ended strip across the wall: no rounded cut
                    outer.append(mine[w.id].intersection(stretch.buffer(w.thickness, cap_style="flat", join_style="mitre")))
    outer += [g for g in mine_pieces if g.intersects(rings)]
    mass = unary_union([g.buffer(grow) for g in outer])
    holes = [Polygon(r) for g in getattr(mass, "geoms", [mass]) if isinstance(g, Polygon) for r in g.interiors]
    holes = [h.buffer(grow, join_style="mitre") for h in holes if h.area > settings.tolerance_mm]  # undo the growth of the mass
    return unary_union(holes) if holes else None


def usable_ring(
    pts: list[Point2], ref: SourceRef, settings: Settings = DEFAULTS
) -> tuple[list[Point2] | None, Issue | None]:
    """The ring to build a floor from, and the warning when it is not the one drawn. A ring that crosses itself is
    replaced by its largest valid part only when that is the same area as drawn; else None. Winding is irrelevant."""
    poly = Polygon(pts)
    if poly.is_valid and poly.area > settings.tolerance_mm:
        return pts, None
    reason = explain_validity(poly) if not poly.is_valid else f"area {poly.area:.3f} mm2 is not positive"
    parts = [g for g in shapely.get_parts(shapely.get_parts(shapely.make_valid(poly))) if isinstance(g, Polygon)]
    best = max(parts, key=lambda g: g.area, default=None)
    if best is not None and best.area > settings.tolerance_mm and max(
            abs(poly.area - best.area), sum(g.area for g in parts) - best.area) <= settings.floor_repair_rel_tol * best.area:
        return [(x, y) for x, y in best.exterior.coords[:-1]], Issue(
            code="floor_boundary_repaired", severity="warning",
            message=f"floor polyline {ref.entity_handle} is not a valid polygon ({reason}); it was repaired, which "
            f"changes its area by {abs(poly.area - best.area) / 1e6:.3g} m2",
            sources=[ref])
    return None, Issue(
        code="invalid_floor_boundary", severity="warning",
        message=f"floor polyline {ref.entity_handle} is not a valid polygon ({reason}), so it was not used; without "
        "another outline the floor follows the walls",
        sources=[ref])
