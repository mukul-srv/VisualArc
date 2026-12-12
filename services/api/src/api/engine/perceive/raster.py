"""Wall suggestions from a picture (R5 S3): binarise, find straight line pieces (LSD), merge collinear pieces, pair
parallel lines a wall's thickness apart into wall candidates, read room-name lettering with OCR.

Nothing here is a fact about the building: the caller shows the walls as suggestions and only what the user
confirms becomes an edit. Pixel (px, py) has its origin top-left, y down; plan mm is (px * m, (height - py) * m),
m = mm per pixel, as in `api.underlays`. Walls must be drawn as two parallel lines or a filled bar; a wall drawn as
one thin line is not found (shortcut: no single-line walls, add them by hand).
"""

import math
import unicodedata
from dataclasses import dataclass, field

import cv2
import numpy as np

from api.engine.settings import DEFAULTS, Settings

MAX_LINES = 3000  # line pieces kept; a photo of a textured wall gives far more than any plan


@dataclass
class _Line:
    o: np.ndarray  # a point on the line
    u: np.ndarray  # unit direction, angle in [0, pi)
    spans: list[tuple[float, float]] = field(default_factory=list)  # drawn intervals along u from o
    longest: float = 0.0  # longest single piece merged in: lettering is only short pieces

    @property
    def n(self) -> np.ndarray:
        return np.array([-self.u[1], self.u[0]])

    @property
    def extent(self) -> tuple[float, float]:
        return self.spans[0][0], self.spans[-1][1]

    @property
    def length(self) -> float:
        return self.spans[-1][1] - self.spans[0][0]

    @property
    def drawn(self) -> float:
        return sum(b - a for a, b in self.spans)


def _from_piece(x1: float, y1: float, x2: float, y2: float) -> _Line:
    d = np.array([x2 - x1, y2 - y1], float)
    u = d / np.linalg.norm(d)
    if u[1] < 0 or (u[1] == 0 and u[0] < 0):
        u = -u
    o = np.array([x1, y1], float)
    a, b = sorted((0.0, float(d @ u)))
    return _Line(o, u, [(a, b)], b - a)


def _union(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _same_line(a: _Line, b: _Line, s: Settings) -> bool:
    if abs(float(a.u @ b.u)) < math.cos(math.radians(s.raster_angle_tol_deg)):
        return False
    q = [b.o + b.u * t for t in (b.extent[0], b.extent[1])]
    if max(abs(float((p - a.o) @ a.n)) for p in q) > s.raster_merge_perp_px:
        return False
    t = [float((p - a.o) @ a.u) for p in q]
    gap = max(a.extent[0], min(t)) - min(a.extent[1], max(t))
    return gap <= s.raster_merge_gap_px


def merge_collinear(lines: list[_Line], s: Settings = DEFAULTS) -> list[_Line]:
    """Pieces on one line (within a few pixels across, gaps up to a few pixels along) become one line."""
    lines = sorted(lines, key=lambda l: -l.length)
    out: list[_Line] = []
    for l in lines:
        for k in out:
            if _same_line(k, l, s):
                k.spans = _union(k.spans + [(float((l.o + l.u * a - k.o) @ k.u), float((l.o + l.u * b - k.o) @ k.u))
                                            for a, b in l.spans])
                k.spans = [(min(a, b), max(a, b)) for a, b in k.spans]
                k.longest = max(k.longest, l.longest)
                break
        else:
            out.append(l)
    return out


def _along(a: _Line, b: _Line) -> list[float]:
    """The ends of `b` as positions along `a`."""
    return [float((b.o + b.u * t - a.o) @ a.u) for t in b.extent]


def _pair(lines: list[_Line], m: float, s: Settings) -> list[dict]:
    reach = s.raster_wall_max_mm / m
    cands = []
    for i, a in enumerate(lines):
        for j in range(i + 1, len(lines)):
            b = lines[j]
            if abs(float(a.u @ b.u)) < math.cos(math.radians(s.raster_angle_tol_deg)):
                continue
            off = float(np.mean([float((b.o + b.u * t - a.o) @ a.n) for t in b.extent]))
            d = abs(off)
            if not (s.raster_wall_min_mm <= d * m <= s.raster_wall_max_mm):
                continue
            ta = a.extent
            tb = _along(a, b)
            lo, hi = max(ta[0], min(tb)), min(ta[1], max(tb))
            if hi - lo < s.raster_min_overlap * min(a.length, b.length):
                continue
            # where the longer line runs on past the other (an adjoining wall's face), the centreline reaches the middle of that wall
            s0 = lo - d / 2 if min(ta[0], min(tb)) < lo - d / 2 else lo
            s1 = hi + d / 2 if max(ta[1], max(tb)) > hi + d / 2 else hi
            cands.append((hi - lo, i, j, off, s0, s1, lo, hi))
    used: dict[int, list[tuple[float, float]]] = {}  # a long wall line may face several collinear walls, not one twice
    walls = []
    for _, i, j, off, s0, s1, lo, hi in sorted(cands, key=lambda c: -c[0]):
        a = lines[i]
        mid = off / 2
        near = [k for k, l in enumerate(lines)  # hatch: many parallel lines close by, over this stretch
                if abs(float(a.u @ l.u)) >= math.cos(math.radians(s.raster_angle_tol_deg))
                and abs(float((l.o - a.o) @ a.n) - mid) <= reach + abs(off) / 2
                and min(hi, max(_along(a, l))) - max(lo, min(_along(a, l))) > 0]
        if len(near) >= s.raster_hatch_lines:
            continue
        clash = lambda k: any(min(hi, y) - max(lo, x) > 0.5 * (hi - lo) for x, y in used.get(k, []))
        if clash(i) or clash(j):
            continue
        for k in (i, j):
            used.setdefault(k, []).append((lo, hi))
        p0, p1 = a.o + a.n * mid + a.u * s0, a.o + a.n * mid + a.u * s1
        walls.append({"p": (p0, p1), "t": abs(off) * m})
    return walls


def _labels(img: np.ndarray, m: float, h: int, s: Settings) -> list[dict]:
    from api.engine.perceive.text import _engine  # heavy, loaded on first use

    found, _ = _engine()(cv2.cvtColor(img, cv2.COLOR_GRAY2RGB), use_cls=False)
    out = []
    for quad, text, score in found or []:
        text = unicodedata.normalize("NFKC", text).strip(" -–—_~.|")
        letters = sum(c.isalpha() and c < "ɐ" for c in text)  # Latin lettering only, as in perceive/text.py
        if float(score) < s.raster_ocr_min_score or letters < 2 or letters < sum(c.isdigit() for c in text):
            continue
        cx, cy = np.mean(np.array(quad, float), axis=0)
        out.append({"text": text[:60], "at": [round(float(cx) * m, 1), round((h - float(cy)) * m, 1)]})
    return out


def detect(png: bytes, mm_per_px: float, ocr: bool = True, s: Settings = DEFAULTS) -> dict:
    """{"walls": [{start, end, thickness}], "labels": [{text, at}]} in plan mm, for a picture at `mm_per_px`."""
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError("the picture could not be decoded")
    h = img.shape[0]
    ink = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]
    min_len = max(s.raster_min_len_px, s.raster_min_len_mm / mm_per_px)
    found = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(ink)[0]
    pieces = [_from_piece(*map(float, l)) for l in np.asarray(found if found is not None else []).reshape(-1, 4)[:MAX_LINES]
              if math.hypot(l[2] - l[0], l[3] - l[1]) >= s.raster_min_len_px / 2]
    lines = [l for l in merge_collinear(pieces, s) if l.longest >= min_len and l.drawn >= s.raster_min_cover * l.length]
    to_plan = lambda p: [round(float(p[0]) * mm_per_px, 1), round((h - float(p[1])) * mm_per_px, 1)]
    walls = [{"start": to_plan(w["p"][0]), "end": to_plan(w["p"][1]), "thickness": round(w["t"], 1)}
             for w in _pair(lines, mm_per_px, s)]
    return {"walls": walls, "labels": _labels(img, mm_per_px, h, s) if ocr else []}
