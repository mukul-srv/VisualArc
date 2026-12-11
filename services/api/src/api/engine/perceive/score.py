"""Plausibility of one interpretation of a drawing, 0..1: the mean of a few things true of real buildings. Used
only to choose between hypotheses (a bounded few); no threshold on it accepts or rejects anything.
shortcut: room areas are not checked against labels until text is read (S5)."""

import math

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from api.engine.geometry2d.floor import closed_outer_perimeter
from api.engine.geometry2d.openings import FoundOpening
from api.engine.geometry2d.rooms import RoomPiece, free_ends
from api.engine.geometry2d.walls import JunctionPiece, PairedWall
from api.engine.settings import Settings


def wall_length(walls: list[PairedWall]) -> float:
    return sum(math.dist(w.start, w.end) for w in walls)


def score(
    walls: list[PairedWall], pieces: list[JunctionPiece], openings: list[FoundOpening],
    rooms: list[RoomPiece], longest: float, settings: Settings,
) -> float:
    """`pieces` includes the virtual room edges; `longest` is the greatest wall length of any hypothesis."""
    if not walls:
        return 0.0
    total = wall_length(walls)
    hull = unary_union([w.rect() for w in walls]).convex_hull.area
    # the two commonest thicknesses (outer and inner) should cover most of the wall length
    near = [sum(math.dist(x.start, x.end) for x in walls
                if abs(x.thickness - w.thickness) <= settings.thickness_mode_tol_mm) for w in walls]
    first = walls[near.index(max(near))].thickness
    second = max((n for n, w in zip(near, walls, strict=True)
                  if abs(w.thickness - first) > 2 * settings.thickness_mode_tol_mm), default=0.0)
    parts = [
        total / longest,  # explains more of the drawing
        1 - len(free_ends(walls, pieces, settings)) / (2 * len(walls)),  # connected
        min((max(near) + second) / total, 1.0),  # consistent thickness
        min(sum(r.area for r in rooms) / hull, 1.0),  # closed rooms
        1.0 if closed_outer_perimeter(walls, pieces, settings) is not None else 0.0,  # closed envelope
    ]
    if openings:  # doors and windows belong to a room
        outlines = [Polygon(r.polygon) for r in rooms]
        hit = 0
        for o in openings:
            x0, y0, x1, y1 = o.marker.rect
            centre = Point((x0 + x1) / 2, (y0 + y1) / 2)
            hit += any(g.distance(centre) <= settings.wall_thickness_max_mm for g in outlines)
        parts.append(hit / len(openings))
    return sum(parts) / len(parts)
