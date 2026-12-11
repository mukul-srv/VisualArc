"""Understand the sheet (perception step 7): page frame, other furniture, and the plans on it. Pure data in.

Every segment ends up in exactly one of `frame`, `furniture` or a plan; nothing is dropped. Thresholds are shares
of the drawing's size, so they hold before any scale is known. The floor order is only a suggestion."""

import math
import re
from dataclasses import dataclass

from api.engine.adapters.dxf.split import _clusters, _union
from api.engine.geom import inside
from api.engine.geometry2d.walls import Segment

# --- thresholds (to move into settings.py at wiring) ------------------------------------------
AXIS_SLOPE = 0.02
FRAME_BAND = 0.03  # a frame line (single or double) lies within this share of the extent's edge
FRAME_COVER = 0.7  # ... and its pieces cover this share of that side
FRAME_LINE = 0.005  # pieces this close across (traced lines wobble) are one line
FRAME_CLEAR = 0.01  # nothing inside comes this close to it; walls meeting an outer wall do
PLAN_GAP = 0.03  # strokes closer than this share of the content size belong together
PLAN_MIN_SIDE = 0.15  # a plan is at least this share of the content size both ways
PLAN_MIN_LINE = 0.10  # ... and has a line this long for its size (a block of lettering does not)
TITLE_REACH = 0.10  # a floor title is at most this share of the content size from its plan
MAX_TITLES = 100  # floor titles read from one sheet

_FLOOR = re.compile(r"\b(basement|cellar|ground|first|second|third|fourth|attic)\s+(?:floor|story|storey)\b", re.IGNORECASE)
_RANK = {"basement": 0, "cellar": 0, "ground": 1, "first": 2, "second": 3, "third": 4, "fourth": 5, "attic": 6}


@dataclass(frozen=True)
class Plan:
    bbox: tuple[float, float, float, float]  # drawing units: minx, miny, maxx, maxy
    segments: tuple[Segment, ...]
    title: str | None  # a floor title found by it


@dataclass(frozen=True)
class Sheet:
    plans: tuple[Plan, ...]  # suggested floor order, lowest first
    frame: tuple[Segment, ...]
    furniture: tuple[Segment, ...]  # caption, title block, lettering: for `content_not_reconstructed`
    limits: tuple[str, ...] = ()  # what was left out because of a size cap, for an issue


def _box(s: Segment):
    (x0, y0), (x1, y1) = s.start, s.end
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def _covered(spans) -> float:
    total, end = 0.0, -math.inf
    for lo, hi in sorted(spans):
        total += max(0.0, hi - max(lo, end))
        end = max(end, hi)
    return total


def _frame(segments: list[Segment]) -> set[int]:
    """ids of the segments forming a border on all four sides of the drawing, or an empty set.
    shortcut: a border further than FRAME_BAND inside the extent (a large header outside it) is not found."""
    boxes = [_box(s) for s in segments]
    outer = _union(boxes)
    found: set[int] = set()
    sides = []  # (axis of the constant coordinate, edge, innermost frame line, clearance)
    for axis, edge in ((1, 1), (1, 3), (0, 0), (0, 2)):  # bottom, top, left, right
        along = 1 - axis
        size, length = outer[axis + 2] - outer[axis], outer[along + 2] - outer[along]
        side = [(s, b) for s, b in zip(segments, boxes)
                if b[axis + 2] - b[axis] <= AXIS_SLOPE * (b[along + 2] - b[along])
                and abs(b[axis] - outer[edge]) <= FRAME_BAND * size]
        lines: list[list] = []  # pieces grouped by their constant coordinate: lettering near the border is not a line
        for item in sorted(side, key=lambda x: x[1][axis]):
            if lines and item[1][axis] - lines[-1][-1][1][axis] <= FRAME_LINE * size:
                lines[-1].append(item)
            else:
                lines.append([item])
        side = [x for g in lines if _covered((b[along], b[along + 2]) for _, b in g) >= FRAME_COVER * length for x in g]
        if length <= 0 or not side:
            return set()
        found.update(id(s) for s, _ in side)
        inner = max(b[axis + 2] for _, b in side) if edge < 2 else min(b[axis] for _, b in side)
        sides.append((axis, edge, inner, FRAME_CLEAR * size))
    # only what is inside the border counts: a running head or page number outside it says nothing
    inner = {edge: at for _, edge, at, _ in sides}
    rest = [b for s, b in zip(segments, boxes) if id(s) not in found
            and inner[0] < (b[0] + b[2]) / 2 < inner[2] and inner[1] < (b[1] + b[3]) / 2 < inner[3]]
    if not rest:
        return set()
    for axis, edge, at, clear in sides:
        if any((b[axis] - at if edge < 2 else at - b[axis + 2]) < clear for b in rest):
            return set()
    return found


def _reading_order(plans: list[Plan]) -> list[Plan]:
    """Lower on the sheet first; plans side by side go left to right."""
    rows: list[list[Plan]] = []
    for p in sorted(plans, key=lambda p: p.bbox[1]):
        if rows and (p.bbox[1] + p.bbox[3]) / 2 <= max(q.bbox[3] for q in rows[-1]):
            rows[-1].append(p)
        else:
            rows.append([p])
    return [p for row in rows for p in sorted(row, key=lambda p: p.bbox[0])]


def _titles(boxes, texts, reach: float) -> dict[int, str]:
    """plan index -> the nearest floor title within reach."""
    best: dict[int, tuple[float, str]] = {}
    for t in [t for t in texts if _FLOOR.search(t.text)][:MAX_TITLES] if boxes else ():
        d, i = min((math.hypot(max(x0 - t.x, 0, t.x - x1), max(y0 - t.y, 0, t.y - y1)), i)
                   for i, (x0, y0, x1, y1) in enumerate(boxes))
        if d <= reach and (i not in best or d < best[i][0]):
            best[i] = (d, t.text.strip())
    return {i: text for i, (_, text) in best.items()}


def read_sheet(segments: list[Segment], texts=()) -> Sheet:
    """`segments` and `texts` (`.text`, `.x`, `.y`) in drawing units."""
    if not segments:
        return Sheet((), (), ())
    framed = _frame(segments)
    content = [s for s in segments if id(s) not in framed]
    boxes = [_box(s) for s in content]
    x0, y0, x1, y1 = _union(boxes)
    size = max(x1 - x0, y1 - y0)
    clusters = []  # (bbox, segment indices)
    for g in _clusters(boxes, PLAN_GAP * size):
        clusters.append((_union([boxes[i] for i in g]), g))
    plans_at, others = [], []
    for bx, g in clusters:
        w, h = bx[2] - bx[0], bx[3] - bx[1]
        longest = max(math.dist(content[i].start, content[i].end) for i in g)
        big = min(w, h) >= PLAN_MIN_SIDE * size and longest >= PLAN_MIN_LINE * max(w, h)
        (plans_at if big else others).append((bx, list(g)))
    furniture = []
    for bx, g in others:  # a free-standing stair or fixture inside a plan belongs to it
        centre = ((bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2)
        home = next((m for b, m in plans_at if inside(b, centre, 0.0)), None)
        if home is None:
            furniture += [content[i] for i in sorted(g)]
        else:
            home += g
    groups = [(b, tuple(content[i] for i in sorted(g))) for b, g in plans_at]
    titles = _titles([b for b, _ in groups], texts, TITLE_REACH * size)
    plans = _reading_order([Plan(b, segs, titles.get(i)) for i, (b, segs) in enumerate(groups)])
    if plans and all(p.title for p in plans):  # titles say it better than the position
        plans.sort(key=lambda p: _RANK[_FLOOR.search(p.title)[1].lower()])
    n = sum(1 for t in texts if _FLOOR.search(t.text))
    limits = (f"only {MAX_TITLES} of {n} floor titles were read",) if n > MAX_TITLES else ()
    return Sheet(tuple(plans), tuple(s for s in segments if id(s) in framed), tuple(furniture), limits)
