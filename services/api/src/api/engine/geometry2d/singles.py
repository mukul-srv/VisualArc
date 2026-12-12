"""Walls drawn as a single line, read only when the double-line walls leave rooms open. A line is wall-plausible when
it is long, axis-aligned, lies on no double-line wall, is no hatch, and both its ends meet a double-line wall or another
such line (dimension lines end in ticks, lettering is short) and the group it belongs to meets a double-line wall.
Their thickness is not drawn: it is the assumed default (`raster_single_thickness_mm`), marked `defaulted`.
With no double-line wall at all, the largest group of meeting lines is the building.
Limits are shared with the picture path (`raster_single_*`, `raster_hatch_lines`)."""

from shapely.geometry import LineString, Point

from api.engine.geometry2d.walls import PairedWall, Segment
from api.engine.settings import Settings


def _axis(s: Segment, tol: float) -> str | None:
    (x0, y0), (x1, y1) = s.start, s.end
    return "h" if abs(y1 - y0) <= tol < abs(x1 - x0) else "v" if abs(x1 - x0) <= tol < abs(y1 - y0) else None


def single_line_walls(segments: list[Segment], walls: list[PairedWall], settings: Settings) -> list[PairedWall]:
    """Single-line walls (ids continue after `walls`) from the lines that no double-line wall accounts for."""
    tol, join = settings.tolerance_mm, settings.raster_single_join_mm
    rects = [w.rect().buffer(tol) for w in walls]
    lines = []  # (segment, axis, shapely line)
    for s in segments:
        if (ax := _axis(s, tol)) and LineString([s.start, s.end]).length >= settings.raster_single_min_mm:
            ln = LineString([s.start, s.end])
            if not any(ln.intersection(r).length >= 0.5 * ln.length for r in rects):  # a double-line wall wins
                lines.append((s, ax, ln))
    keep = []
    for i, (s, ax, ln) in enumerate(lines):
        i0, i1 = (0, 1) if ax == "h" else (1, 0)
        lo, hi = sorted((s.start[i0], s.end[i0]))
        c = (s.start[i1] + s.end[i1]) / 2
        hatch = sum(1 for j, (t, bx, _) in enumerate(lines) if j != i and bx == ax
                    and abs((t.start[i1] + t.end[i1]) / 2 - c) <= settings.raster_wall_max_mm
                    and min(hi, max(t.start[i0], t.end[i0])) - max(lo, min(t.start[i0], t.end[i0])) > 0)
        if hatch >= settings.raster_hatch_lines:
            continue
        keep.append((s, ax, ln, [Point(s.start), Point(s.end)]))
    group = list(range(len(keep)))  # union-find: lines that meet end to line

    def root(i: int) -> int:
        while group[i] != i:
            i = group[i]
        return i

    near_wall = []
    ok = []
    for i, (s, ax, ln, ends) in enumerate(keep):
        met = [False, False]
        to_wall = False
        for k, p in enumerate(ends):
            if any(p.distance(r) <= join for r in rects):
                met[k] = to_wall = True
            for j, (_, bx, other, _) in enumerate(keep):
                if bx != ax and p.distance(other) <= join:
                    met[k] = True
                    group[root(i)] = root(j)
        ok.append(all(met))
        near_wall.append(to_wall)
    anchored = {root(i) for i in range(len(keep)) if near_wall[i]}
    if not walls and keep:  # a plan in single lines only: the building is the largest group of lines that meet
        size: dict[int, float] = {}
        for i, (_, _, ln, _) in enumerate(keep):
            if ok[i]:
                size[root(i)] = size.get(root(i), 0.0) + ln.length
        anchored = {max(size, key=size.get)} if size else set()
    out = []
    taken = {w.id for w in walls}
    n = len(walls)
    for i, (s, ax, ln, _) in enumerate(keep):
        if not ok[i] or root(i) not in anchored:
            continue
        n += 1
        while (wid := f"wall-{n:03d}") in taken:
            n += 1
        (x0, y0), (x1, y1) = s.start, s.end
        # the line's own axis coordinate is its average: the wall is centred on it
        start, end = (((x0, (y0 + y1) / 2), (x1, (y0 + y1) / 2)) if ax == "h"
                      else (((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1)))
        if start > end:
            start, end = end, start
        out.append(PairedWall(wid, start, end, settings.raster_single_thickness_mm, (s,), single=True))
    return out
