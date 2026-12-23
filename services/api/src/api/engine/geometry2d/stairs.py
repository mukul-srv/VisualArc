"""Stairs and ramps: flight outlines plus an arrow line each, read from their layers.

An outline is a closed rectangle at any angle; one that is not axis-aligned is worked on in its own
frame, turned back about the origin. Its arrow is the one LINE lying inside it and along it, drawn from the bottom of the flight towards the top. No arrow, several arrows or an arrow that
fits no outline never gives a guessed direction: the flight is recorded without one and reported.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass

from api.engine.canonical.model import Issue, Point2, SourceRef
from api.engine.geom import axis_of, inside
from api.engine.geometry2d.openings import marker_quad, marker_rect
from api.engine.geometry2d.walls import rotate
from api.engine.settings import DEFAULTS, Settings

Rect = tuple[float, float, float, float]


def turned(points: Iterable[Point2], turn: float) -> list[Point2]:
    """The points turned by `turn` degrees about the origin (0: exactly as given)."""
    return [rotate(p, math.radians(turn)) for p in points] if turn else list(points)


def turn_of(dx: float, dy: float) -> tuple[str, float]:
    """(direction, turn): the axis direction nearest to a vector, and the degrees from there to it."""
    angle = math.degrees(math.atan2(dy, dx))
    quarters = round(angle / 90)
    return ("+x", "+y", "-x", "-y")[quarters % 4], angle - 90 * quarters


def _corners(rect: Rect, turn: float) -> list[Point2]:
    x0, y0, x1, y1 = rect
    return turned([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], turn)


@dataclass(frozen=True)
class Outline:
    kind: str  # "stair" | "ramp"
    ref: SourceRef
    rect: Rect  # in the flight's own frame
    turn: float = 0.0  # degrees from that frame to the plan


def outline_of(kind: str, ref: SourceRef, pts: list[Point2], settings: Settings = DEFAULTS) -> Outline | None:
    """The outline of a rectangle at any angle, None for any other shape."""
    if rect := marker_rect(pts, settings.tolerance_mm):
        return Outline(kind, ref, rect)
    if not marker_quad(pts, settings.diagonal_tol_mm):
        return None
    a, b = max(zip(pts, pts[1:] + pts[:1], strict=True), key=lambda e: math.dist(*e))
    _, turn = turn_of(b[0] - a[0], b[1] - a[1])
    xs, ys = zip(*turned(pts, -turn), strict=True)
    return Outline(kind, ref, (min(xs), min(ys), max(xs), max(ys)), turn)


@dataclass(frozen=True)
class Arrow:
    kind: str
    ref: SourceRef
    start: Point2
    end: Point2


@dataclass(frozen=True)
class Flight:
    id: str
    kind: str
    ref: SourceRef
    rect: Rect
    direction: str | None
    arrow: SourceRef | None
    turn: float = 0.0

    @property
    def polygon(self) -> list[Point2]:
        return _corners(self.rect, self.turn)

    @property
    def length(self) -> float | None:
        """Drawn extent along the direction (mm)."""
        if self.direction is None:
            return None
        x0, y0, x1, y1 = self.rect
        return x1 - x0 if self.direction[1] == "x" else y1 - y0


def _direction(start: Point2, end: Point2, tol: float) -> str | None:
    dx, dy = end[0] - start[0], end[1] - start[1]
    i = axis_of(start, end, tol)
    return None if i is None else ("+" if (dx, dy)[i] > 0 else "-") + "xy"[i]


def find_flights(
    outlines: list[Outline], arrows: list[Arrow], settings: Settings = DEFAULTS
) -> tuple[list[Flight], list[Issue]]:

    def tol(o: Outline) -> float:  # turning back leaves round-off
        return settings.diagonal_tol_mm if o.turn else settings.tolerance_mm

    def place(o: Outline) -> tuple[float, float]:
        xs, ys = zip(*_corners(o.rect, o.turn), strict=True)
        return min(ys), min(xs)

    flights, issues, used = [], [], set()
    counts: dict[str, int] = {}

    def within(o: Outline) -> list[Arrow]:
        return [
            a for a in arrows
            if a.kind == o.kind and all(inside(o.rect, p, tol(o)) for p in turned((a.start, a.end), -o.turn))
        ]

    claims: dict[int, int] = {}  # arrow -> how many outlines contain it
    for o in outlines:
        for a in within(o):
            claims[id(a)] = claims.get(id(a), 0) + 1
    for o in sorted(outlines, key=lambda o: (o.kind, *place(o))):
        mine = within(o)
        used.update(id(a) for a in mine)
        counts[o.kind] = n = counts.get(o.kind, 0) + 1
        fid, direction, arrow = f"{o.kind}-{n:03d}", None, None
        if len(mine) == 1 and claims[id(mine[0])] > 1:
            issues.append(Issue(
                code="stair_direction_ambiguous", severity="warning",
                message=f"{fid}: its arrow line {mine[0].ref.entity_handle} also lies inside "
                "another outline of the same kind (overlapping outlines); direction left unset",
                sources=[o.ref, mine[0].ref],
            ))
        elif len(mine) == 1 and (
                direction := _direction(*turned((mine[0].start, mine[0].end), -o.turn), tol(o))) is not None:
            arrow = mine[0].ref
        elif len(mine) == 1:
            issues.append(Issue(
                code="stair_direction_unusable", severity="warning",
                message=f"{fid}: the arrow line {mine[0].ref.entity_handle} does not run "
                "along a side of the outline; direction left unset",
                sources=[o.ref, mine[0].ref],
            ))
        elif mine:
            issues.append(Issue(
                code="stair_direction_ambiguous", severity="warning",
                message=f"{fid}: {len(mine)} arrow lines inside the outline; direction left unset",
                sources=[o.ref, *(a.ref for a in mine)],
            ))
        else:
            issues.append(Issue(
                code="stair_direction_missing", severity="warning",
                message=f"{fid} (outline {o.ref.entity_handle}) has no arrow line inside it, "
                "so its direction is unknown and no steps or slope are built; draw a line from "
                "the bottom of the flight towards the top",
                sources=[o.ref],
            ))
        flights.append(Flight(fid, o.kind, o.ref, o.rect, direction, arrow, o.turn))
    lost = [a for a in arrows if id(a) not in used]
    if lost:
        cap = settings.unmapped_ref_cap
        issues.append(Issue(
            code="stair_arrow_orphan", severity="warning",
            message=f"{len(lost)} line(s) on a stair/ramp layer lie inside no outline of their "
            "kind and are not used",
            sources=[a.ref for a in lost[:cap]],
        ))
    return flights, issues
