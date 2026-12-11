"""Infer the drawing scale (perception step 6): independent cues, each a 1:N candidate; pure data in, no I/O.

`ratio` is real size / drawn size, where drawn size = drawing units x `unit_mm`: real mm = units * unit_mm * ratio.
Nothing is changed here: the result is stored as an editable parameter, and a user's value always wins."""

import math
import re
from bisect import bisect_left, bisect_right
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
MAX_SCAN = 200  # neighbours (by position) a line is compared with: bounds the pairing loops on dense drawings
JOIN_SHARE = 0.003  # of the drawing's size: collinear pieces this close are one line (traced strokes)
GAP_PER_THICKNESS = (2.0, 12.0)  # door width / wall thickness: 750-950 mm in a 75-350 mm wall
MIN_ROOMS = 2
ROOM_RAY_OFFSETS = (-0.02, -0.01, 0.0, 0.01, 0.02)  # of the drawing's size; the median ray ignores a doorway
ROOM_AXES_TOL = 0.10  # a room's width and depth must imply the same scale this closely
BARE_FEET = (4, 60)  # "15 x 20" without a unit: whole numbers in this range are feet

_STRENGTH = ("dimensions", "note", "room", "door", "stair", "wall")  # which cue is trusted first
_FEET = re.compile(r"""^\s*(\d+)\s*'\s*(?:-\s*)?(?:(\d+(?:\.\d+)?)\s*"?)?\s*$""")
_ROOM = re.compile(r"""^\W*(\d[\d.,'" \-]*?(?:mm|cm|m|ft)?)\s*[x×]\s*(\d[\d.,'" \-]*?(?:mm|cm|m|ft)?)[\s.)\-]*$""", re.IGNORECASE)
_PRIMES = str.maketrans({"’": "'", "′": "'", "”": '"', "″": '"'})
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
    # set = the header's units are wrong, not a drawing scale: say "units: m", `ratio` = that unit / `unit_mm`
    units: str | None = None
    limits: tuple[str, ...] = ()  # what was left out of the cues because of a size cap, for an issue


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
    best, end = (0, 0), 0
    for i, v in enumerate(values):
        while end < len(values) and values[end] <= v * (1 + tol):
            end += 1
        if end - i > best[1] - best[0]:
            best = (i, end)
    return values[best[0]:best[1]]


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


def _thousands(text: str) -> str:
    """"1,200" is twelve hundred, not 1.2; with a metre or feet unit the comma stays a decimal mark."""
    if re.search(r"\d\s*(m|ft)$|'", text.strip(), re.IGNORECASE):
        return text
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)


def _stated_mm(text: str) -> float | None:
    text = _thousands(text)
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
                if j - run[-1] > MAX_SCAN:
                    break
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
            for other, a, b in lines[i + 1:i + 1 + MAX_SCAN]:  # the nearest line facing this one
                d, shared = other - c, min(hi, b) - max(lo, a)
                if d > reach:
                    break
                if d > 0 and shared >= WALL_OVERLAP_PER_THICKNESS * d:
                    pairs.append((d, shared))
                    break
    if not pairs:
        return []
    pairs.sort()
    best, end, total = (0.0, 0, 0), 0, 0.0
    for i, (d, shared) in enumerate(pairs):  # the thickness window holding the most wall length
        while end < len(pairs) and pairs[end][0] <= d * (1 + AGREE_TOL):
            total += pairs[end][1]
            end += 1
        if total > best[0]:
            best = (total, i, end)
        total -= shared
    mode = [d for d, _ in pairs[best[1]:best[2]]]
    count = len(mode)
    if count < MIN_WALL_PAIRS:
        return []
    return [_sized("wall", median(mode) * unit_mm, WALL_MM, count, f"{count} wall face pairs")]


def _joined(segments: list[Segment]) -> dict[str, list[tuple[float, float, float]]]:
    """`_lines` with collinear pieces that touch (or nearly) made into one line."""
    tol = JOIN_SHARE * _span(segments)
    out: dict[str, list] = {}
    for axis, lines in _lines(segments).items():
        rows: list[list] = []  # pieces sharing a constant coordinate
        for line in sorted(lines):
            if rows and line[0] - rows[-1][-1][0] <= tol:
                rows[-1].append(line)
            else:
                rows.append([line])
        out[axis] = []
        for row in rows:
            c = median(x[0] for x in row)
            lo, hi = math.inf, -math.inf
            for _, a, b in sorted(row, key=lambda x: x[1]):
                if a > hi + tol:
                    if hi > lo:
                        out[axis].append((c, lo, hi))
                    lo, hi = a, b
                else:
                    hi = max(hi, b)
            out[axis].append((c, lo, hi))
    return out


def _gap_cue(segments: list[Segment], unit_mm: float) -> list[Candidate]:
    """A doorway without a swing: both faces of a wall stop and start again at the same two places, a jamb
    closes the wall at each, and nothing is drawn across the opening inside the wall (that would be a window)."""
    size = _span(segments)
    reach, tol = WALL_THICKNESS_MAX_SHARE * size, 2 * JOIN_SHARE * size
    widths: list[float] = []
    joined = _joined(segments)
    for axis, lines in joined.items():
        lines.sort()
        ends = sorted(joined["v" if axis == "h" else "h"])

        def between(of, low: float, high: float):  # the lines whose position is in [low, high], capped
            first = bisect_left(of, (low,))
            return of[first:min(bisect_right(of, (high, math.inf)), first + MAX_SCAN)]

        def jamb(at: float, c: float, other: float, ends=ends, between=between) -> bool:
            return any(lo <= c + tol and hi >= other - tol for _, lo, hi in between(ends, at - tol, at + tol))

        gaps = [(c, hi, after) for (c, _, hi), (d, after, _) in pairwise(lines) if c == d]
        for i, (c, a, b) in enumerate(gaps):
            for other, a2, b2 in gaps[i + 1:i + 1 + MAX_SCAN]:
                d = other - c
                if d > reach:
                    break
                if (d > 0 and abs(a - a2) <= tol and abs(b - b2) <= tol
                        and GAP_PER_THICKNESS[0] <= (b - a) / d <= GAP_PER_THICKNESS[1]
                        and jamb(a, c, other) and jamb(b, c, other)
                        and not any(min(hi, b) - max(lo, a) > (b - a) / 2
                                    for _, lo, hi in between(lines, c - tol, other + tol))):
                    widths.append((b - a + b2 - a2) / 2)
                    break
    run = _largest_run(widths, DOOR_MM[2] / DOOR_MM[1] - 1)
    if len(run) < MIN_DOORS:
        return []
    return [_sized("door", median(run) * unit_mm, DOOR_MM, len(run), f"{len(run)} doorway gaps")]


def _room_size(text: str) -> tuple[float, float] | None:
    """The two sides (mm) a room label states, e.g. 15 x 20, 14'2" x 18'-6", 3.6 x 4.2 m."""
    if not (m := _ROOM.match(text.translate(_PRIMES))):
        return None
    a, b = m[1].strip(), m[2].strip()
    unit = re.search(r"(mm|cm|m|ft)$", b, re.IGNORECASE)  # "3.6 x 4.2 m": one suffix for both
    if unit and not re.search(r"[a-z'\"]$", a, re.IGNORECASE):
        a += unit[1]
    sides = []
    for side in (_thousands(a), _thousands(b)):
        bare = re.fullmatch(r"\d+", side)
        if bare and BARE_FEET[0] <= int(side) <= BARE_FEET[1]:
            sides.append(int(side) * UNIT_MM["ft"])
        elif re.fullmatch(r"\d{1,2}[.,]\d+", side):
            sides.append(float(side.replace(",", ".")) * UNIT_MM["m"])
        else:
            sides.append(_stated_mm(side))
    return (sides[0], sides[1]) if all(sides) else None


def _room_cue(segments: list[Segment], texts, unit_mm: float) -> list[Candidate]:
    labelled = [(v, t) for t in texts if (v := _room_size(t.text))][:MAX_DIM_TEXTS]
    if not labelled:
        return []
    size = _span(segments)
    walls = {k: [x for x in v if x[2] - x[1] >= WALL_LINE_MIN_SHARE * size] for k, v in _joined(segments).items()}

    def clear(lines, across: float, along: float) -> float | None:
        """Distance between the lines on either side of a point, as the median over a few rays."""
        found = []
        for offset in ROOM_RAY_OFFSETS:
            hit = [c for c, lo, hi in lines if lo <= along + offset * size <= hi]
            below, above = [c for c in hit if c < across], [c for c in hit if c > across]
            if below and above:
                found.append(min(above) - max(below))
        return median(found) if found else None

    implied = []
    for (a, b), t in labelled:
        w, h = clear(walls["v"], t.x, t.y), clear(walls["h"], t.y, t.x)
        if not w or not h:
            continue
        pairs = [(a / (w * unit_mm), b / (h * unit_mm)), (b / (w * unit_mm), a / (h * unit_mm))]  # either way round
        x, y = min(pairs, key=lambda p: max(p) / min(p))
        if max(x, y) / min(x, y) <= 1 + ROOM_AXES_TOL:
            implied.append(geometric_mean((x, y)))
    run = _largest_run(implied, AGREE_TOL)
    if len(run) < MIN_ROOMS:
        return []
    return [Candidate(median(run), "room", run[0], run[-1], len(run), f"{len(run)} room sizes agree")]


def _near(a: float, b: float) -> bool:
    return max(a, b) <= min(a, b) * (1 + AGREE_TOL)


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
        *_dimension_cue(segments, texts, unit_mm), *_note_cues(texts, paper), *_room_cue(segments, texts, unit_mm),
        *(_door_cue(arcs, unit_mm) or _gap_cue(segments, unit_mm)),  # one door cue: swings, else gaps
        *stair, *_wall_cue(segments, unit_mm, treads),
    ]
    def rank(c: Candidate) -> float:  # a gap may be an archway or a wide opening: it is trusted after the stair
        return _STRENGTH.index("stair") + 0.5 if c.detail.endswith("doorway gaps") else _STRENGTH.index(c.source)

    found = tuple(sorted(found, key=lambda c: (rank(c), -c.count)))
    limits = []
    if len(segments) > MAX_LINES:
        limits.append(f"only the {MAX_LINES} longest of {len(segments)} lines were measured for the scale")
    for name, read in (("dimension", _stated_mm), ("room size", _room_size)):
        if (n := sum(1 for t in texts if read(t.text))) > MAX_DIM_TEXTS:
            limits.append(f"only {MAX_DIM_TEXTS} of {n} {name} texts were read for the scale")

    def result(ratio, applied, provenance, units=None) -> ScaleResult:
        return ScaleResult(ratio, applied, provenance, found, units, tuple(limits))

    if user_ratio is not None:
        return result(user_ratio, True, "user_provided")
    agreed = _consensus(list(found))
    value = None
    if agreed:
        measured = next((c.ratio for c in agreed if c.source in ("dimensions", "note", "room")), None)
        value = measured or geometric_mean(c.ratio for c in agreed)
        # a stated scale note means a real sheet (1:25 is not "inches"); on a full-size drawing, any cue that
        # fits the header's units keeps them
        if "note" not in {c.source for c in agreed} and (paper or not any(_near(c.ratio, 1.0) for c in found)):
            for name, mm in UNIT_MM.items():
                if mm != unit_mm and _near(value * unit_mm, mm):
                    return result(mm / unit_mm, True, "inferred", name)
    if not paper:  # full size: known measurements are never rescaled by a guess
        return result(1.0, True, "source_extracted") if segments else result(None, False, None)
    if value:
        return result(value, True, "inferred")
    if found:
        return result(found[0].ratio, False, "inferred")
    return result(None, False, None)
