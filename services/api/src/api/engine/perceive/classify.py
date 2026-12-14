"""Separate: which segments cannot be wall faces (too short, traced lettering, stair treads, sheet frame)."""

import math
from itertools import pairwise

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


def _hatched(segments: list[Segment], settings: Settings) -> tuple[list[Segment], list[Segment], list[tuple]]:
    """(hatch lines, face lines, strips) of cut-wall hatching: equally spaced parallel lines that all end on the
    same two parallel lines a wall thickness apart. Slanted: a face the drawing leaves out (a wall drawn open on one
    side) is inferred on that line over the hatched run; a face already drawn there is not repeated. Square to the
    wall (ladder): closely spaced, and only between two drawn faces. A strip is (axis, a, b, lo, hi): axis 0 runs
    along y between x = a and x = b, axis 1 along x."""
    tol, (thk_min, thk_max) = settings.diagonal_tol_mm, (settings.wall_thickness_min_mm, settings.wall_thickness_max_mm)
    slanted = [s for s in segments if abs(s.end[0] - s.start[0]) > tol and abs(s.end[1] - s.start[1]) > tol]
    by_angle: dict[tuple, list[Segment]] = {}
    for s in slanted:
        turn = math.atan2(s.end[1] - s.start[1], s.end[0] - s.start[0]) % math.pi
        by_angle.setdefault(round(math.degrees(turn) * 2), []).append(s)
    lines = list(_axis_lines(segments, tol))
    hatch, faces, strips = [], [], []
    rungs = [(axis, [s for s in segments if abs(s.end[1 - axis] - s.start[1 - axis]) <= tol]) for axis in (0, 1)]
    for axes, group, ladder in [*(((0, 1), g, False) for g in by_angle.values()), *(((a,), g, True) for a, g in rungs)]:
        for axis in axes:  # a vertical strip has its line ends on two x values, a horizontal one on two y values
            ends: dict[tuple, list[Segment]] = {}
            for s in group:
                lo, hi = sorted((s.start[axis], s.end[axis]))
                if thk_min <= hi - lo <= thk_max:
                    ends.setdefault((round(lo / tol), round(hi / tol)), []).append(s)
            for (a, b), run in ends.items():
                along = lambda s, axis=axis: min(s.start[1 - axis], s.end[1 - axis])
                rows: dict[int, list[Segment]] = {}  # a line drawn twice is one row of the hatching
                for s in sorted(run, key=along):
                    rows.setdefault(round(along(s) / tol), []).append(s)
                firsts = [r[0] for r in rows.values()]
                gaps = [along(y) - along(x) for x, y in pairwise(firsts)]
                if len(rows) < settings.hatch_min_lines:
                    continue
                step = sorted(gaps)[len(gaps) // 2]
                if ladder and step > settings.hatch_ladder_max_step_mm:
                    continue
                chunks = [next(iter(rows.values()))]
                for r, gap in zip(list(rows.values())[1:], gaps):
                    if abs(gap - step) <= settings.block_rel_tolerance * step + tol:
                        chunks[-1] += r
                    else:
                        chunks.append(list(r))
                for chunk in chunks:
                    if len({round(along(x) / tol) for x in chunk}) < settings.hatch_min_lines:
                        continue
                    lo = min(min(s.start[1 - axis], s.end[1 - axis]) for s in chunk)
                    hi = max(max(s.start[1 - axis], s.end[1 - axis]) for s in chunk)
                    kind = "v" if axis == 0 else "h"
                    drawn = [sum(max(min(h, hi) - max(l, lo), 0) for k, c, l, h, _ in lines
                                 if k == kind and abs(c - x * tol) <= tol) >= 0.9 * (hi - lo) for x in (a, b)]
                    short = math.dist(chunk[0].start, chunk[0].end) <= settings.text_stroke_max_mm
                    if (ladder and not all(drawn)) or (short and not any(drawn)):  # zigzag lettering is evenly spaced too
                        continue
                    hatch += chunk
                    for at, other in ((a * tol, b * tol), (b * tol, a * tol)):
                        # the end of the hatched run is as far as its slanted lines reach; the wall's other face,
                        # when drawn, says where the wall really ends (within one hatch step)
                        near = [e for k, c, l, h, _ in lines if k == kind and abs(c - other) <= tol
                                for e in (l, h) if lo - step - tol <= e < lo - tol or hi + tol < e <= hi + step + tol]
                        lo, hi = min([lo, *(e for e in near if e < lo)]), max([hi, *(e for e in near if e > hi)])
                        covered = sum(min(h, hi) - max(l, lo) for k, c, l, h, _ in lines
                                      if k == kind and abs(c - at) <= tol and min(h, hi) > max(l, lo))
                        if not ladder and covered < 0.9 * (hi - lo):
                            p, q = ((at, lo), (at, hi)) if axis == 0 else ((lo, at), (hi, at))
                            faces.append(Segment(chunk[0].handle, chunk[0].layer, p, q))
                    strips.append((axis, a * tol, b * tol, lo, hi))
    faces = list({(f.start, f.end): f for f in faces}.values())  # cross-hatching names each face twice
    return list(dict.fromkeys(hatch)), faces, list(dict.fromkeys(strips))


def hatched_lines(
    segments: list[Segment], wall_like: list[Segment], settings: Settings
) -> tuple[list[Segment], list[Segment], int] | None:
    """(lines of the hatched walls, lines outside them, strips) of `wall_like`: what stays when the drawing's wall
    hatching is taken as its mark for walls. A line belongs to a strip when it lies in its band and at most a doorway
    beyond its run (faces, glazing and jambs). None when the drawing has too few hatched strips to mean that."""
    strips = _hatched(segments, settings)[2]
    if len(strips) < settings.hatch_min_strips:
        return None
    slack, reach = settings.role_face_tolerance_mm, settings.complete_virtual_max_mm

    def inside(s: Segment) -> bool:
        return any(all(a - slack <= p[axis] <= b + slack for p in (s.start, s.end))
                   and min(s.start[1 - axis], s.end[1 - axis]) <= hi + reach
                   and max(s.start[1 - axis], s.end[1 - axis]) >= lo - reach
                   for axis, a, b, lo, hi in strips)

    kept, left = [], []
    for s in wall_like:
        (kept if inside(s) else left).append(s)
    return kept, left, len(strips)


def separate(segments: list[Segment], settings: Settings) -> tuple[list[Segment], dict[str, list[Segment]]]:
    """(wall-like segments, noise by reason). Every segment is in exactly one of them, bar the face lines
    inferred from wall hatching (added to the wall-like ones)."""
    noise: dict[str, list[Segment]] = {}
    gone: set[int] = set()

    def drop(reason: str, found: list[Segment]) -> None:
        if found := [s for s in found if id(s) not in gone]:
            noise[reason] = found
            gone.update(map(id, found))

    drop("sheet frame", _frame(segments, settings))
    drop("dashed (overhead or hidden)", _dashes(segments, settings))
    # before the text filter: the strokes hatching a thin wall are as short as lettering, but evenly ruled
    hatch, faces, _ = _hatched([s for s in segments if id(s) not in gone], settings)
    drop("wall hatching (a face line it ends on, left out of the drawing, was inferred)" if faces else "wall hatching",
         hatch)
    short = [s for s in segments if math.dist(s.start, s.end) < settings.text_stroke_max_mm]
    clusters = _clusters([_box(s) for s in short], settings.text_cluster_gap_mm)
    drop("text-like strokes", [short[i] for g in clusters if len(g) >= settings.text_cluster_min for i in g])
    drop("shorter than the thinnest wall",
         [s for s in segments if math.dist(s.start, s.end) < settings.wall_thickness_min_mm])
    drop("stair treads", _treads([s for s in segments if id(s) not in gone], settings))
    return [*(s for s in segments if id(s) not in gone), *faces], noise
