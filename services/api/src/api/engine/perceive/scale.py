"""Infer the drawing scale (perception step 6): independent cues, each a 1:N candidate; pure data in, no I/O.

`ratio` is real size / drawn size, where drawn size = drawing units x `unit_mm`: real mm = units * unit_mm * ratio.
Nothing is changed here: the result is stored as an editable parameter, and a user's value always wins."""

import math
import re
from dataclasses import dataclass
from itertools import pairwise
from statistics import geometric_mean, median

from api.engine.adapters.dxf.interpret import UNIT_MM, _parse
from api.engine.adapters.pdf.scale import _notes
from api.engine.canonical.model import Provenance
from api.engine.geometry2d.walls import Segment

# --- thresholds (to move into settings.py at wiring) ------------------------------------------
AGREE_TOL = 0.10  # owner decision: 2+ independent cues within 10 % are applied
PAPER_MAX_MM = 2000.0  # a drawing no longer than this is a sheet (A0 is 1189); above it, it is drawn full size
AXIS_SLOPE = 0.02  # off-axis run/rise still read as horizontal or vertical (traced lines wobble)
DOOR_MM = (750.0, 850.0, 950.0)  # (low, typical, high) leaf width
TREAD_MM = (250.0, 275.0, 300.0)
WALL_MM = (100.0, 200.0, 350.0)  # interior partition to exterior wall: the weakest cue
SWING_DEG = (75.0, 105.0)
MIN_DOORS = 2
MIN_TREADS = 5
TREAD_REL_TOL = 0.12  # spacing and line ends within this share of the spacing
TREAD_WIDTH_PER_RUN = (2.5, 8.0)  # stair width / tread run; outside it the lines are hatching or something else
MIN_WALL_PAIRS = 4
WALL_OVERLAP_PER_THICKNESS = 3.0  # a face pair is at least this many times longer than it is thick
WALL_THICKNESS_MAX_SHARE = 0.05  # of the drawing's longest side
WALL_LINE_MIN_SHARE = 0.03  # a shorter line is lettering or a symbol, not a wall face
MIN_DIMENSIONS = 3
DIM_AGREE_TOL = 0.05
DIM_NEAR_SHARE = 0.15  # a dimension text is at most this share of the line's length away from it
MAX_DIM_TEXTS, MAX_LINES = 500, 4000  # bounds the matching and pairing work

_STRENGTH = ("dimensions", "note", "door", "stair", "wall")  # which cue is trusted first
_FEET = re.compile(r"""^\s*(\d+)\s*'\s*(?:-\s*)?(?:(\d+(?:\.\d+)?)\s*")?\s*$""")
_FRACTIONS = {"¼": "1/4", "½": "1/2", "¾": "3/4", "⅛": "1/8"}


@dataclass(frozen=True)
class Candidate:
    ratio: float
    source: str  # one of _STRENGTH
    low: float  # spread of the ratio
    high: float
    count: int  # how many notes, doors, treads ... it rests on
    detail: str


@dataclass(frozen=True)
class ScaleResult:
    ratio: float | None  # None = no cue at all: ask without a prefill
    applied: bool  # False = `ratio` is only the best guess to prefill
    provenance: Provenance | None
    candidates: tuple[Candidate, ...]


def _lines(segments: list[Segment]) -> dict[str, list[tuple[float, float, float]]]:
    """Per axis, (constant coordinate, lo, hi) of the near-horizontal / near-vertical segments, longest first."""
    out: dict[str, list] = {"h": [], "v": []}
    for s in sorted(segments, key=lambda s: -math.dist(s.start, s.end))[:MAX_LINES]:
        (x0, y0), (x1, y1) = s.start, s.end
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        if dx and dy <= AXIS_SLOPE * dx:
            out["h"].append(((y0 + y1) / 2, min(x0, x1), max(x0, x1)))
        elif dy and dx <= AXIS_SLOPE * dy:
            out["v"].append(((x0 + x1) / 2, min(y0, y1), max(y0, y1)))
    return out


def _span(segments: list[Segment]) -> float:
    if not segments:
        return 0.0
    return max(max(c) - min(c) for c in zip(*(p for s in segments for p in (s.start, s.end))))


def _largest_run(values: list[float], tol: float) -> list[float]:
    """The biggest group of values within `tol` (relative) of its smallest."""
    values = sorted(values)
    return max(([x for x in values[i:] if x <= v * (1 + tol)] for i, v in enumerate(values)), key=len, default=[])


def _sized(source: str, drawn_mm: float, prior: tuple[float, float, float], count: int, detail: str) -> Candidate:
    low, typical, high = (p / drawn_mm for p in prior)
    return Candidate(typical, source, low, high, count, detail)


def _note_cues(texts, paper: bool) -> list[Candidate]:
    if not paper:  # on a full-size drawing "1:100" is the plot scale, not the geometry's
        return []
    plain = []
    for t in texts:
        s = t.text
        for glyph, frac in _FRACTIONS.items():
            s = s.replace(glyph, frac)
        plain.append({"text": s})
    found: dict[float, list[str]] = {}
    for c in _notes(plain):
        found.setdefault(c.ratio, []).append(c.text)
    return [Candidate(r, "note", r, r, len(s), s[0]) for r, s in found.items()]


def _stated_mm(text: str) -> float | None:
    if m := _FEET.match(text):
        return int(m[1]) * UNIT_MM["ft"] + float(m[2] or 0) * UNIT_MM["in"]
    if (parsed := _parse(text)) is None:
        return None
    value, unit = parsed
    if unit is None and not (value >= 100 and value == int(value)):
        return None  # a bare small number is a room or level number, not millimetres
    return value * UNIT_MM[unit or "mm"] or None


def _dimension_cue(segments: list[Segment], texts, unit_mm: float) -> list[Candidate]:
    stated = [(v, t) for t in texts if (v := _stated_mm(t.text))][:MAX_DIM_TEXTS]
    if len(stated) < MIN_DIMENSIONS:
        return []
    lines = _lines(segments)
    implied = []
    for value, t in stated:
        near = []  # (distance, length) of lines the text sits beside, within their middle half
        for axis, across, along in (("h", t.y, t.x), ("v", t.x, t.y)):
            near += [(abs(across - c), hi - lo) for c, lo, hi in lines[axis]
                     if abs(across - c) <= DIM_NEAR_SHARE * (hi - lo) and abs(along - (lo + hi) / 2) <= (hi - lo) / 4]
        if near:
            implied.append(value / (min(near)[1] * unit_mm))
    run = _largest_run(implied, DIM_AGREE_TOL)
    if len(run) < MIN_DIMENSIONS:
        return []
    return [Candidate(median(run), "dimensions", run[0], run[-1], len(run), f"{len(run)} dimensions agree")]


def _door_cue(arcs, unit_mm: float) -> list[Candidate]:
    lo, hi = (math.radians(d) for d in SWING_DEG)
    run = _largest_run([a.radius for a in arcs if a.radius > 0 and lo <= a.sweep <= hi], DOOR_MM[2] / DOOR_MM[1] - 1)
    if len(run) < MIN_DOORS:
        return []
    return [_sized("door", median(run) * unit_mm, DOOR_MM, len(run), f"{len(run)} door swings")]


def _stair_cue(segments: list[Segment], unit_mm: float) -> tuple[list[Candidate], set[tuple]]:
    """The cue, and the tread lines (they are not wall faces)."""
    treads_seen: set[tuple] = set()
    flights: list[tuple[int, float]] = []  # (treads, spacing)
    for lines in _lines(segments).values():
        lines = sorted(lines)
        used: set[int] = set()
        for i, first in enumerate(lines):
            if i in used:
                continue
            run, gap = [i], None
            for j in range(i + 1, len(lines)):
                c, a, b = lines[j]
                last, la, lb = lines[run[-1]]
                step = c - last
                if gap is not None and step > gap * (1 + TREAD_REL_TOL):
                    break
                width = lb - la
                if (step <= 0 or not TREAD_WIDTH_PER_RUN[0] <= width / step <= TREAD_WIDTH_PER_RUN[1]
                        or max(abs(a - la), abs(b - lb)) > TREAD_REL_TOL * step
                        or (gap is not None and abs(step - gap) > TREAD_REL_TOL * gap)):
                    continue
                run.append(j)
                gap = gap or step
            if len(run) >= MIN_TREADS:
                used.update(run)
                treads_seen.update(lines[n] for n in run)
                flights.append((len(run), median(lines[b][0] - lines[a][0] for a, b in pairwise(run))))
    if not flights:
        return [], treads_seen
    treads, spacing = max(flights)
    return [_sized("stair", spacing * unit_mm, TREAD_MM, treads, f"{treads} stair treads")], treads_seen


def _wall_cue(segments: list[Segment], unit_mm: float, treads: set[tuple]) -> list[Candidate]:
    size = _span(segments)
    reach, shortest = WALL_THICKNESS_MAX_SHARE * size, WALL_LINE_MIN_SHARE * size
    pairs: list[tuple[float, float]] = []  # (thickness, shared length)
    for lines in _lines(segments).values():
        lines = sorted(x for x in set(lines) - treads if x[2] - x[1] >= shortest)
        for i, (c, lo, hi) in enumerate(lines):
            for other, a, b in lines[i + 1:]:  # the nearest line facing this one
                d, shared = other - c, min(hi, b) - max(lo, a)
                if d > reach:
                    break
                if d > 0 and shared >= WALL_OVERLAP_PER_THICKNESS * d:
                    pairs.append((d, shared))
                    break
    if not pairs:
        return []
    mode = max((run for run in (_largest_run([d for d, _ in pairs if d >= t], AGREE_TOL) for t, _ in pairs)),
               key=lambda run: sum(s for d, s in pairs if run[0] <= d <= run[-1]))
    count = sum(1 for d, _ in pairs if mode[0] <= d <= mode[-1])
    if count < MIN_WALL_PAIRS:
        return []
    return [_sized("wall", median(mode) * unit_mm, WALL_MM, count, f"{count} wall face pairs")]


def _consensus(candidates: list[Candidate]) -> list[Candidate] | None:
    """The one largest group (2+) of different cues within AGREE_TOL; None when there is none or two tie."""
    groups = []
    for base in candidates:
        group: dict[str, Candidate] = {}
        for c in candidates:  # strongest first, so each source gives its best member
            if base.ratio <= c.ratio <= base.ratio * (1 + AGREE_TOL):
                group.setdefault(c.source, c)
        if len(group) >= 2:
            groups.append(list(group.values()))
    if not groups:
        return None
    best = max(groups, key=len)
    rival = any(len(g) == len(best) and not set(g) & set(best) for g in groups)
    return None if rival else best


def estimate_scale(
    segments: list[Segment], arcs=(), texts=(), *, unit_mm: float = 1.0, user_ratio: float | None = None
) -> ScaleResult:
    """`segments`, `arcs` (`.radius`, `.sweep` in radians) and `texts` (`.text`, `.x`, `.y`) in drawing units."""
    if user_ratio is not None and not (math.isfinite(user_ratio) and user_ratio > 0):
        raise ValueError("the scale ratio must be a positive number")
    paper = 0 < _span(segments) * unit_mm <= PAPER_MAX_MM
    stair, treads = _stair_cue(segments, unit_mm)
    found = [
        *_dimension_cue(segments, texts, unit_mm), *_note_cues(texts, paper), *_door_cue(arcs, unit_mm),
        *stair, *_wall_cue(segments, unit_mm, treads),
    ]
    found = tuple(sorted(found, key=lambda c: (_STRENGTH.index(c.source), -c.count)))
    if user_ratio is not None:
        return ScaleResult(user_ratio, True, "user_provided", found)
    if not paper:  # full size: known measurements are never rescaled by a guess
        return ScaleResult(1.0, True, "source_extracted", found) if segments else ScaleResult(None, False, None, found)
    if agreed := _consensus(list(found)):
        measured = next((c.ratio for c in agreed if c.source in ("dimensions", "note")), None)
        return ScaleResult(measured or geometric_mean(c.ratio for c in agreed), True, "inferred", found)
    if found:
        return ScaleResult(found[0].ratio, False, "inferred", found)
    return ScaleResult(None, False, None, found)
