"""Wall suggestions from a picture (R5 S3): binarise, find straight line pieces (LSD), merge collinear pieces, pair
parallel lines a wall's thickness apart into wall candidates, read room-name lettering with OCR.

Nothing here is a fact about the building: the caller shows the walls as suggestions and only what the user
confirms becomes an edit. Pixel (px, py) has its origin top-left, y down; plan mm is (px * m, (height - py) * m),
m = mm per pixel, as in `api.underlays`. A wall is two parallel lines or a filled bar, or one long line whose both
ends join other long lines (its thickness is then an assumed default; every wall says `kind`: double or single). Wall ends snap to
the crossing wall's centreline and collinear pieces split by a cross wall are joined.
"""

import math
import unicodedata
from dataclasses import dataclass, field

import cv2
import numpy as np

from api.engine.settings import DEFAULTS, Settings

MAX_PIECES = 6000  # longest line pieces kept (by length, not detector order); a photo of a textured wall gives far more than any plan


@dataclass
class _Line:
    o: np.ndarray  # a point on the line
    u: np.ndarray  # unit direction, angle in [0, pi)
    spans: list[tuple[float, float]] = field(default_factory=list)  # drawn intervals along u from o
    longest: float = 0.0  # longest single piece merged in: lettering is only short pieces
    parts: list[tuple[float, float]] = field(default_factory=list)  # the pieces themselves, like `spans` but not united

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
    return _Line(o, u, [(a, b)], b - a, [(a, b)])


def _union(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _onto(k: _Line, l: _Line, spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Intervals along line `l` as intervals along line `k`."""
    ends = [(float((l.o + l.u * a - k.o) @ k.u), float((l.o + l.u * b - k.o) @ k.u)) for a, b in spans]
    return [(min(a, b), max(a, b)) for a, b in ends]


def merge_collinear(lines: list[_Line], s: Settings = DEFAULTS) -> list[_Line]:
    """Pieces on one line (within a few pixels across, gaps up to a few pixels along) become one line.
    A piece too short to be a wall line may be lettering, so it joins only across a much smaller gap."""
    lines = sorted(lines, key=lambda l: -l.length)
    out: list[_Line] = []
    cap = len(lines)  # arrays mirror `out` so each piece is tested against every kept line in one numpy step
    O, U, E = np.zeros((cap, 2)), np.zeros((cap, 2)), np.zeros((cap, 2))
    cos = math.cos(math.radians(s.raster_angle_tol_deg))
    for l in lines:
        m = len(out)
        hit = []
        max_gap = s.raster_merge_short_gap_px if l.length < s.raster_min_len_px else s.raster_merge_gap_px
        if m:
            q = np.array([l.o + l.u * t for t in l.extent])  # the piece's two ends
            d = q[None, :, :] - O[:m, None, :]  # (kept line, end, xy)
            along = d[..., 0] * U[:m, None, 0] + d[..., 1] * U[:m, None, 1]
            across = np.abs(-d[..., 0] * U[:m, None, 1] + d[..., 1] * U[:m, None, 0])
            gap = np.maximum(E[:m, 0], along.min(axis=1)) - np.minimum(E[:m, 1], along.max(axis=1))
            ok = (np.abs(U[:m] @ l.u) >= cos) & (across.max(axis=1) <= s.raster_merge_perp_px) & (gap <= max_gap)
            hit = np.flatnonzero(ok)
        if len(hit):
            ki = int(hit[0])
            k = out[ki]
            k.spans = _union(k.spans + _onto(k, l, l.spans))
            k.parts += _onto(k, l, l.parts)
            k.longest = max(k.longest, l.longest)
            E[ki] = k.extent
        else:
            O[m], U[m], E[m] = l.o, l.u, l.extent
            out.append(l)
    return out


def _along(a: _Line, b: _Line) -> list[float]:
    """The ends of `b` as positions along `a`."""
    return [float((b.o + b.u * t - a.o) @ a.u) for t in b.extent]


class _Arr:
    """The lines as numpy columns, so one line is tested against all others in one step."""

    def __init__(self, lines: list[_Line]):
        self.o = np.array([l.o for l in lines]).reshape(-1, 2)
        self.u = np.array([l.u for l in lines]).reshape(-1, 2)
        self.n = np.stack([-self.u[:, 1], self.u[:, 0]], axis=1)
        self.e = np.array([l.extent for l in lines]).reshape(-1, 2)
        self.len = self.e[:, 1] - self.e[:, 0]

    def along(self, a: int) -> tuple[np.ndarray, np.ndarray]:
        """Every line's two ends as positions along line `a`: (low, high) per line."""
        base = (self.o - self.o[a]) @ self.u[a]
        slope = self.u @ self.u[a]
        t = base[:, None] + slope[:, None] * self.e
        return t.min(axis=1), t.max(axis=1)

    def parallel(self, a: int, cos: float) -> np.ndarray:
        return np.abs(self.u @ self.u[a]) >= cos

    def across(self, a: int) -> np.ndarray:
        """Signed distance of each line's origin from line `a`."""
        return (self.o - self.o[a]) @ self.n[a]


def _pair(lines: list[_Line], m: float, s: Settings) -> tuple[list[dict], set[int]]:
    reach = s.raster_wall_max_mm / m
    cos = math.cos(math.radians(s.raster_angle_tol_deg))
    A = _Arr(lines)
    cands = []
    for i in range(len(lines)):
        lo_b, hi_b = A.along(i)
        off = A.across(i) + (A.u @ A.n[i]) * A.e.mean(axis=1)  # mean offset of b's two ends from a
        d = np.abs(off)
        lo, hi = np.maximum(A.e[i, 0], lo_b), np.minimum(A.e[i, 1], hi_b)
        ok = A.parallel(i, cos) & (d * m >= s.raster_wall_min_mm) & (d * m <= s.raster_wall_max_mm) \
            & (hi - lo >= s.raster_min_overlap * np.minimum(A.len[i], A.len))
        ok[:i + 1] = False
        for j in np.flatnonzero(ok):
            ta, tb = A.e[i], (lo_b[j], hi_b[j])
            dj = float(d[j])
            # where the longer line runs on past the other (an adjoining wall's face), the centreline reaches the middle of that wall
            s0 = lo[j] - dj / 2 if min(ta[0], tb[0]) < lo[j] - dj / 2 else lo[j]
            s1 = hi[j] + dj / 2 if max(ta[1], tb[1]) > hi[j] + dj / 2 else hi[j]
            cands.append((float(hi[j] - lo[j]), i, int(j), float(off[j]), float(s0), float(s1), float(lo[j]), float(hi[j])))
    used: dict[int, list[tuple[float, float]]] = {}  # a long wall line may face several collinear walls, not one twice
    walls = []
    for _, i, j, off, s0, s1, lo, hi in sorted(cands, key=lambda c: -c[0]):
        a = lines[i]
        mid = off / 2
        lo_l, hi_l = A.along(i)
        near = np.flatnonzero(A.parallel(i, cos) & (np.abs(A.across(i) - mid) <= reach + abs(off) / 2)  # hatch: many parallel lines close by, over this stretch
                              & (np.minimum(hi, hi_l) - np.maximum(lo, lo_l) > 0))
        if len(near) >= s.raster_hatch_lines:
            continue
        if any(min(hi, y) - max(lo, x) > 0.5 * (hi - lo) for k in (i, j) for x, y in used.get(k, [])):
            continue
        for k in (i, j):
            used.setdefault(k, []).append((lo, hi))
        p0, p1 = a.o + a.n * mid + a.u * s0, a.o + a.n * mid + a.u * s1
        walls.append({"p": (p0, p1), "t": abs(off) * m, "kind": "double"})
    return walls, set(used)


def _on_wall(ends: list[np.ndarray], w: dict, m: float, s: Settings) -> bool:
    """The segment `ends` runs along wall `w` (within its half thickness) over at least half of its length."""
    u, d = _dir(w), ends[1] - ends[0]
    if abs(float(u @ d)) < math.cos(math.radians(s.raster_angle_tol_deg)) * float(np.linalg.norm(d)):
        return False
    n = np.array([-u[1], u[0]])
    if any(abs(float((q - w["p"][0]) @ n)) > w["t"] / m / 2 + s.raster_merge_perp_px for q in ends):
        return False
    t = sorted(float((q - w["p"][0]) @ u) for q in ends)
    return min(t[1], float((w["p"][1] - w["p"][0]) @ u)) - max(t[0], 0.0) >= 0.5 * (t[1] - t[0])


def _singles(lines: list[_Line], paired: set[int], doubles: list[dict], m: float, s: Settings) -> list[dict]:
    """Long unpaired lines whose both ends join other long lines: walls drawn as one line. Dimension lines end in
    ticks (short, so not in `lines`), lettering is short, hatch has many parallel neighbours: none of them join."""
    join = s.raster_single_join_mm / m
    cos = math.cos(math.radians(s.raster_angle_tol_deg))
    A = _Arr(lines)
    out = []
    for i, a in enumerate(lines):
        if i in paired or a.length * m < s.raster_single_min_mm:
            continue
        ends = [a.o + a.u * t for t in a.extent]
        cross = ~A.parallel(i, cos)  # not its own twin edge or a parallel neighbour
        if not all(_near_any(e, A, cross, join) for e in ends):
            continue
        lo_l, hi_l = A.along(i)
        hatch = A.parallel(i, cos) & (np.abs(A.across(i)) <= s.raster_wall_max_mm / m) \
            & (np.minimum(a.extent[1], hi_l) - np.maximum(a.extent[0], lo_l) > 0)
        hatch[i] = False
        if int(hatch.sum()) >= s.raster_hatch_lines:
            continue
        if any(_on_wall(ends, w, m, s) for w in doubles):  # a double-line wall wins over a line on its face or centreline
            continue
        out.append({"p": (ends[0], ends[1]), "t": s.raster_single_thickness_mm, "kind": "single"})
    return out


def _near_any(p: np.ndarray, A: _Arr, mask: np.ndarray, within: float) -> bool:
    """Some masked line lies within `within` of point `p` (distance to the segment, not the infinite line)."""
    t = np.clip(((p - A.o) * A.u).sum(axis=1), A.e[:, 0], A.e[:, 1])
    dist = np.linalg.norm(p - (A.o + A.u * t[:, None]), axis=1)
    return bool(np.any(mask & (dist <= within)))


def _dir(w: dict) -> np.ndarray:
    d = w["p"][1] - w["p"][0]
    return d / np.linalg.norm(d)


def _face_runs(lines: list[_Line], A: _Arr, a: dict, u: np.ndarray, t: float, lo: float, hi: float, min_len: float,
               s: Settings) -> bool:
    """At every point of lo..hi along wall `a` (t px thick, direction `u`) some face line is drawn: lettering breaks one
    face, an opening breaks both at the same place, so holes in different faces at different places still join. Only
    pieces of at least `min_len` px count: lettering drawn on a face across an opening is not the face."""
    n = np.array([-u[1], u[0]])
    on = np.flatnonzero((np.abs(A.u @ u) >= math.cos(math.radians(s.raster_angle_tol_deg)))
                        & (np.abs(np.abs((A.o - a["p"][0]) @ n) - t / 2) <= s.raster_merge_perp_px))
    spans = []
    for k in on:
        l, base, sign = lines[k], float((lines[k].o - a["p"][0]) @ u), float(lines[k].u @ u)
        spans += [tuple(sorted((base + sign * x, base + sign * y))) for x, y in l.parts if y - x >= min_len]
    reach = lo
    for x, y in sorted(spans):  # drawn spans in order, holes up to the merge gap count as drawn
        if x > reach + s.raster_merge_gap_px:
            break
        reach = max(reach, y)
    return reach >= hi


def _join_split(walls: list[dict], m: float, s: Settings, lines: list[_Line] | None = None) -> list[dict]:
    """One wall met by a cross wall shows as two collinear pieces with the cross wall's thickness between them: join
    them when another wall's end sits in that gap. Room lettering that touches one face of a double wall breaks that
    face but not the other (an opening breaks both): with `lines`, join when a face line runs across the gap."""
    cos = math.cos(math.radians(s.raster_angle_tol_deg))
    A = _Arr(lines) if lines else None
    min_len = max(s.raster_min_len_px, s.raster_min_len_mm / m)
    walls = list(walls)
    again = True
    while again:  # a merged wall may now meet an earlier one, so repeat whole passes (few) instead of restarting per merge
        again = False
        i = 0
        while i < len(walls):
            j = i + 1
            while j < len(walls):
                a, b = walls[i], walls[j]
                j += 1
                if a["kind"] != b["kind"]:
                    continue
                (ax, ay), (bx, by) = (a["p"][0][0], a["p"][0][1]), (b["p"][0][0], b["p"][0][1])
                da, db = (a["p"][1][0] - ax, a["p"][1][1] - ay), (b["p"][1][0] - bx, b["p"][1][1] - by)
                la, lb = math.hypot(*da), math.hypot(*db)
                if abs(da[0] * db[0] + da[1] * db[1]) < cos * la * lb:  # plain floats: this pair test runs n^2 times
                    continue
                t = max(a["t"], b["t"]) / m
                if any(abs((q[0] - ax) * -da[1] / la + (q[1] - ay) * da[0] / la) > t / 2 for q in b["p"]) or abs(a["t"] - b["t"]) > 0.3 * max(a["t"], b["t"]):
                    continue
                u = _dir(a)
                ia = sorted(float((q - a["p"][0]) @ u) for q in a["p"])
                ib = sorted(float((q - a["p"][0]) @ u) for q in b["p"])
                gap = max(ia[0], ib[0]) - min(ia[1], ib[1])
                if gap > s.raster_wall_max_mm / m:
                    continue
                lo, hi = min(ia[1], ib[1]), max(ia[0], ib[0])
                mid = a["p"][0] + u * (lo + hi) / 2
                if gap > 0 and not any(k not in (i, j - 1) and any(np.linalg.norm(q - mid) <= max(gap, t) for q in c["p"])
                                       for k, c in enumerate(walls)) \
                        and not (A is not None and a["kind"] == "double" and _face_runs(lines, A, a, u, t, lo, hi, min_len, s)):
                    continue
                s0, s1 = min(ia[0], ib[0]), max(ia[1], ib[1])
                walls[i] = {**a, "p": (a["p"][0] + u * s0, a["p"][0] + u * s1), "t": max(a["t"], b["t"])}
                del walls[j - 1]
                j -= 1
                again = True
            i += 1
    return walls


def _snap(walls: list[dict], m: float, s: Settings) -> list[dict]:
    """Move each wall end to where its centreline meets another wall's centreline, if that is within a wall thickness
    or so (ends stop a little short of corners in a drawing). Uses the original lines, so the order does not matter."""
    sin_min = math.sin(math.radians(s.raster_angle_tol_deg))
    out = []
    for i, w in enumerate(walls):
        ends = []
        for e in (0, 1):
            best, best_d = w["p"][e], math.inf
            for j, v in enumerate(walls):
                if i == j:
                    continue
                u, r = _dir(w), _dir(v)
                den = u[0] * r[1] - u[1] * r[0]
                if abs(den) < sin_min:
                    continue
                q = v["p"][0] - w["p"][e]
                tw = (q[0] * r[1] - q[1] * r[0]) / den  # along w from its end
                tv = (q[0] * u[1] - q[1] * u[0]) / den  # along v from its start
                tol = s.raster_snap_factor * max(w["t"], v["t"]) / m
                lv = float(np.linalg.norm(v["p"][1] - v["p"][0]))
                if abs(tw) <= tol and -tol <= tv <= lv + tol and abs(tw) < best_d:
                    best, best_d = w["p"][e] + u * tw, abs(tw)
            ends.append(best)
        out.append({**w, "p": (ends[0], ends[1])})
    return out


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
        raise ValueError("The picture could not be read. Upload it again as a PNG or JPEG.")
    h = img.shape[0]
    ink = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]
    min_len = max(s.raster_min_len_px, s.raster_min_len_mm / mm_per_px)
    found = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(ink)[0]
    raw = np.asarray(found if found is not None else []).reshape(-1, 4)
    size = np.hypot(raw[:, 2] - raw[:, 0], raw[:, 3] - raw[:, 1])
    keep = np.flatnonzero(size >= s.raster_min_len_px / 2)
    keep = keep[np.argsort(-size[keep], kind="stable")[:MAX_PIECES]]  # the detector's order says nothing about length
    pieces = [_from_piece(*map(float, raw[i])) for i in keep]
    lines = [l for l in merge_collinear(pieces, s) if l.longest >= min_len and l.drawn >= s.raster_min_cover * l.length]
    truncated = len(lines) > s.raster_max_lines  # noisy picture: only the longest lines are looked at, and the caller is told
    lines = sorted(lines, key=lambda l: -l.length)[:s.raster_max_lines]
    to_plan = lambda p: [round(float(p[0]) * mm_per_px, 1), round((h - float(p[1])) * mm_per_px, 1)]
    paired, used = _pair(lines, mm_per_px, s)
    found_walls = _snap(_join_split(paired + _singles(lines, used, paired, mm_per_px, s), mm_per_px, s, lines), mm_per_px, s)
    walls = [{"start": to_plan(w["p"][0]), "end": to_plan(w["p"][1]), "thickness": round(w["t"], 1),
              "kind": w["kind"]} for w in found_walls]
    return {"walls": walls, "labels": _labels(img, mm_per_px, h, s) if ocr else [], "truncated": truncated,
            "single_thickness": s.raster_single_thickness_mm}
