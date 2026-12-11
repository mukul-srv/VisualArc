"""Separate: which segments cannot be wall faces (too short, traced lettering, stair treads, sheet frame)."""

import math

from api.engine.adapters.dxf.split import _clusters
from api.engine.geometry2d.walls import Segment
from api.engine.settings import Settings


def _box(s: Segment):
    (x0, y0), (x1, y1) = s.start, s.end
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def _axis_lines(segments: list[Segment], tol: float):
    """(axis, constant coordinate, lo, hi, segment) of the horizontal and vertical segments."""
    for s in segments:
        x0, y0, x1, y1 = _box(s)
        if y1 - y0 <= tol:
            yield "h", y0, x0, x1, s
        elif x1 - x0 <= tol:
            yield "v", x0, y0, y1, s


def _treads(segments: list[Segment], settings: Settings) -> list[Segment]:
    tol, (lo_gap, hi_gap) = settings.diagonal_tol_mm, settings.tread_spacing_mm
    groups: dict[tuple, list] = {}
    for axis, c, lo, hi, s in _axis_lines(segments, tol):
        groups.setdefault((axis, round(lo / tol), round(hi / tol)), []).append((c, s))
    out = []
    for g in groups.values():
        g.sort(key=lambda x: x[0])
        run = g[:1]
        for item in [*g[1:], (math.inf, None)]:
            gap = item[0] - run[-1][0]
            if lo_gap <= gap <= hi_gap and (
                    len(run) < 2 or abs(gap - (run[1][0] - run[0][0])) <= settings.block_rel_tolerance * gap):
                run.append(item)
            else:
                if len(run) >= settings.block_min_treads:
                    out += [s for _, s in run]
                run = [item]
    return out


def _frame(segments: list[Segment], settings: Settings) -> list[Segment]:
    """Lines on all four sides of everything drawn with no parallel line within a wall thickness inside them:
    a sheet frame, not an outer wall (which has its inner face there).
    shortcut: a double-line frame is not found; S3 (sheet understanding) handles sheets."""
    if len(segments) < settings.frame_min_segments:  # nothing but the rectangle itself: nothing to frame
        return []
    tol = settings.tolerance_mm
    boxes = [_box(s) for s in segments]
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    lines = list(_axis_lines(segments, tol))
    found = []
    for axis, at, span in (("h", y0, x1 - x0), ("h", y1, x1 - x0), ("v", x0, y1 - y0), ("v", x1, y1 - y0)):
        side = [s for a, c, lo, hi, s in lines
                if a == axis and abs(c - at) <= tol and hi - lo >= settings.frame_side_cover * span]
        if not side or any(a == axis and tol < abs(c - at) <= settings.wall_thickness_max_mm and hi - lo >= span / 2
                           for a, c, lo, hi, _ in lines):
            return []
        found += side
    return found


def _dashes(segments: list[Segment], settings: Settings) -> list[Segment]:
    tol, rel = settings.diagonal_tol_mm, settings.dash_rel_tolerance
    lines: dict[tuple, list] = {}
    for axis, c, lo, hi, s in _axis_lines(segments, tol):
        lines.setdefault((axis, round(c / tol)), []).append((lo, hi, s))
    out = []
    for g in lines.values():
        g.sort(key=lambda x: x[0])
        run = g[:1]
        for item in [*g[1:], (math.inf, math.inf, None)]:
            gap, length = item[0] - run[-1][1], item[1] - item[0]
            first = run[0][1] - run[0][0]
            if (tol < gap <= settings.dash_gap_max_mm and first <= settings.dash_max_mm
                    and abs(length - first) <= rel * first
                    and (len(run) < 2 or abs(gap - (run[1][0] - run[0][1])) <= rel * gap)):
                run.append(item)
            else:
                if len(run) >= settings.dash_min_pieces:
                    out += [s for *_, s in run]
                run = [item]
    return out


def separate(segments: list[Segment], settings: Settings) -> tuple[list[Segment], dict[str, list[Segment]]]:
    """(wall-like segments, noise by reason). Every segment is in exactly one of them."""
    noise: dict[str, list[Segment]] = {}
    gone: set[int] = set()

    def drop(reason: str, found: list[Segment]) -> None:
        if found := [s for s in found if id(s) not in gone]:
            noise[reason] = found
            gone.update(map(id, found))

    drop("sheet frame", _frame(segments, settings))
    drop("dashed (overhead or hidden)", _dashes(segments, settings))
    short = [s for s in segments if math.dist(s.start, s.end) < settings.text_stroke_max_mm]
    clusters = _clusters([_box(s) for s in short], settings.text_cluster_gap_mm)
    drop("text-like strokes", [short[i] for g in clusters if len(g) >= settings.text_cluster_min for i in g])
    drop("shorter than the thinnest wall",
         [s for s in segments if math.dist(s.start, s.end) < settings.wall_thickness_min_mm])
    drop("stair treads", _treads([s for s in segments if id(s) not in gone], settings))
    return [s for s in segments if id(s) not in gone], noise
