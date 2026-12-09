"""Openings in a floor's ceiling and slab over stairs ((id, polygon) pairs): the stair footprint plus a clearance, cut
out so the stair can be climbed through. Pure 2D (mm)."""

from shapely.geometry import Polygon
from shapely.ops import unary_union

from api.engine.settings import Settings


def stairwell_holes(ring, stairs, settings: Settings) -> tuple[list[list[tuple[float, float]]], list[str]]:
    """(holes, clipped stair ids) for the slab or ceiling outlined by `ring`. A hole keeps
    `stairwell_edge_mm` of slab to the ring; a stair that sticks out of the ring is clipped (named)."""
    outline = Polygon(ring)
    inner = outline.buffer(-settings.stairwell_edge_mm, join_style="mitre")
    cut, clipped = [], []
    for sid, ring_s in stairs:
        foot = Polygon(ring_s)
        if not foot.intersects(outline):
            continue
        if not outline.buffer(settings.stairwell_edge_mm).contains(foot):
            clipped.append(sid)
        cut.append(foot.buffer(settings.stairwell_clearance_mm, join_style="mitre"))
    opening = unary_union(cut).intersection(inner) if cut else Polygon()
    parts = list(opening.geoms) if hasattr(opening, "geoms") else [opening]
    holes = [list(p.exterior.coords)[:-1] for p in parts if isinstance(p, Polygon) and p.area > 1.0]
    return holes, clipped
