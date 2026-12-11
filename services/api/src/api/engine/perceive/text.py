"""Read text (perception plan, step 3). TEXT/MTEXT entities come first; OCR reads only lettering traced as
lines: clusters of small separate strokes are drawn with Pillow and read with RapidOCR. All lengths are drawing
units, so the thresholds are shares of the drawing's long side (a sheet may have no scale yet).
Also the parsers for what the text says: scale notes, dimensions and floor titles."""

import math
import re
import statistics
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageDraw

from api.engine.adapters.dxf.split import _clusters
from api.engine.canonical.model import Issue

Point = tuple[float, float]


@dataclass(frozen=True)
class TextItem:
    text: str
    x: float  # OCR: centre of the text; entities: whatever point the caller gave
    y: float
    height: float


@dataclass(frozen=True)
class TextSettings:
    """PROVISIONAL: round values, tried on one traced sheet and synthetic lettering only."""

    glyph_max_ratio: float = 0.02  # a connected set of strokes no larger than this may be a letter
    cluster_gap_ratio: float = 0.007  # letters this close belong to one label
    min_segments: int = 6
    min_side_ratio: float = 0.003  # flatter clusters are dash rows, not lettering
    min_score: float = 0.5  # OCR confidence below this is not text
    # bounds
    max_glyphs: int = 50_000
    max_clusters: int = 200
    max_cluster_px: int = 1_000_000
    glyph_px: int = 32  # letter height in the picture given to OCR


DEFAULTS = TextSettings()


def _box(points: list[Point]) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def text_clusters(segments: list[tuple[Point, Point]], settings: TextSettings = DEFAULTS) -> list[list[list]]:
    """Text-like clusters, most strokes first; each is a list of glyphs, each glyph a list of segments.
    A glyph is a set of segments joined end to end that stays small, so a short edge of a long wall outline
    is not lettering."""
    if not segments:
        return []
    x0, y0, x1, y1 = _box([p for s in segments for p in s])
    side = max(x1 - x0, y1 - y0)
    if side <= 0:
        return []
    snap = side * 1e-5
    parent: dict = {}

    def find(n):
        while parent.setdefault(n, n) != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    keys = [[(round(p[0] / snap), round(p[1] / snap)) for p in s] for s in segments]
    for a, b in keys:
        parent[find(a)] = find(b)
    joined: dict = {}
    for s, (a, _) in zip(segments, keys, strict=True):
        joined.setdefault(find(a), []).append(s)
    glyphs, boxes = [], []
    for g in joined.values():
        b = _box([p for s in g for p in s])
        if max(b[2] - b[0], b[3] - b[1]) <= side * settings.glyph_max_ratio:
            glyphs.append(g)
            boxes.append(b)
    # shortcut: past the cap the rest is not looked at, tile the sheet if a real file reaches it
    glyphs, boxes = glyphs[: settings.max_glyphs], boxes[: settings.max_glyphs]
    out = []
    for group in _clusters(boxes, side * settings.cluster_gap_ratio):
        cluster = [glyphs[i] for i in group]
        b = _box([p for g in cluster for s in g for p in s])
        if (sum(map(len, cluster)) >= settings.min_segments
                and min(b[2] - b[0], b[3] - b[1]) >= side * settings.min_side_ratio):
            out.append(cluster)
    return sorted(out, key=lambda c: -sum(map(len, c)))


@lru_cache(maxsize=1)
def _engine():
    # heavy and optional at runtime: loaded on first traced text
    from rapidocr_onnxruntime import RapidOCR

    # shrink-only detector input: the default enlarges every small picture, about 6 times slower here
    return RapidOCR(det_limit_type="max", det_limit_side_len=960)


def _read_cluster(engine, cluster: list[list], settings: TextSettings) -> list[tuple]:
    """Words of one cluster as ((x0, y0, x1, y1), text, letter height) in drawing units."""
    import numpy as np

    boxes = [_box([p for s in g for p in s]) for g in cluster]
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    letter = statistics.median(max(b[2] - b[0], b[3] - b[1]) for b in boxes)
    if letter <= 0:
        return []
    pad = settings.glyph_px  # white margin: the text detector misses lettering that touches the edge
    k = settings.glyph_px / letter
    area = (x1 - x0) * (y1 - y0)
    if (x1 - x0 + 2 * letter) * (y1 - y0 + 2 * letter) * k * k > settings.max_cluster_px:
        k = math.sqrt(settings.max_cluster_px / (area + 2 * letter * (x1 - x0 + y1 - y0) + 4 * letter**2))
        pad = max(int(letter * k), 1)
    image = Image.new("L", (int((x1 - x0) * k) + 2 * pad, int((y1 - y0) * k) + 2 * pad), 255)
    draw = ImageDraw.Draw(image)
    for glyph in cluster:
        for a, b in glyph:
            draw.line([((p[0] - x0) * k + pad, (y1 - p[1]) * k + pad) for p in (a, b)], fill=0,
                      width=max(settings.glyph_px // 12, 1))
    found, _ = engine(np.asarray(image.convert("RGB")), use_cls=False)  # no upside-down detection: faster, truer
    out = []
    for quad, text, score in found or []:
        text = unicodedata.normalize("NFKC", text).strip(" -–—_~.|")  # the model emits full-width letters
        # shortcut: Latin lettering only; the model reads stray strokes as Chinese characters
        if float(score) < settings.min_score or sum(c.isalnum() and c < "\u0250" for c in text) < 2:
            continue
        left, top, right, bottom = _box(quad)
        word = (x0 + (left - pad) / k, y1 - (bottom - pad) / k, x0 + (right - pad) / k, y1 - (top - pad) / k)
        # the detector's box is padded, so the height comes from the letters inside it
        inside = [b[3] - b[1] for b in boxes
                  if word[0] <= (b[0] + b[2]) / 2 <= word[2] and word[1] <= (b[1] + b[3]) / 2 <= word[3]]
        out.append((word, text, max(inside, default=word[3] - word[1])))
    return out


def _lines(words: list[tuple]) -> list[TextItem]:
    """Words the detector or the clustering split are joined: same line, less than two letter heights apart."""
    out: list[tuple] = []
    for box, text, height in sorted(words):
        for i, (o, before, other) in enumerate(out):
            h = min(height, other)  # word spaces in drawing lettering are wide: up to two letter heights
            if abs((box[1] + box[3]) - (o[1] + o[3])) < min(box[3] - box[1], o[3] - o[1]) and box[0] - o[2] < 2 * h:
                joined = (o[0], min(o[1], box[1]), max(o[2], box[2]), max(o[3], box[3]))
                out[i] = (joined, f"{before} {text}", max(height, other))
                break
        else:
            out.append((box, text, height))
    return [TextItem(text, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, height) for b, text, height in out]


def _issue(code: str, message: str) -> Issue:
    return Issue(code=code, severity="warning", message=message)


def read_text(segments: list[tuple[Point, Point]], entity_texts: list[TextItem] = (),
              settings: TextSettings = DEFAULTS) -> tuple[list[TextItem], list[Issue]]:
    """All text of a drawing: `entity_texts` (TEXT/MTEXT, kept as given) plus OCR of the traced clusters that
    no entity text already sits in. OCR problems are issues, never an exception."""
    items, issues = list(entity_texts), []
    clusters = []
    for c in text_clusters(segments, settings):
        x0, y0, x1, y1 = _box([p for g in c for s in g for p in s])
        if not any(x0 - t.height <= t.x <= x1 + t.height and y0 - t.height <= t.y <= y1 + t.height
                   for t in entity_texts):
            clusters.append(c)
    if not clusters:
        return items, issues
    if len(clusters) > settings.max_clusters:
        issues.append(_issue("text_clusters_capped",
                             f"{len(clusters)} groups of traced strokes look like text; only the "
                             f"{settings.max_clusters} largest were read"))
        clusters = clusters[: settings.max_clusters]
    try:
        engine = _engine()
    except Exception as e:  # noqa: BLE001 - a missing wheel, system library or model must not stop the read
        issues.append(_issue("ocr_unavailable", f"text drawn as lines was not read: OCR could not start ({e})"))
        return items, issues
    words, failed, unread = [], [], 0
    for c in clusters:
        try:
            found = _read_cluster(engine, c, settings)
        except Exception as e:  # noqa: BLE001 - one bad cluster must not lose the others
            failed.append(e)
            continue
        words += found
        unread += not found
    if unread:
        issues.append(_issue("traced_text_unread", f"{unread} groups of small strokes could not be read as text"))
    if failed:
        issues.append(_issue("ocr_failed", f"{len(failed)} groups of traced text could not be read ({failed[0]})"))
    return items + _lines(words), issues


def _plain(text: str) -> str:
    for old, new in (("’", "'"), ("‘", "'"), ("′", "'"), ("”", '"'), ("“", '"'), ("″", '"'), ("''", '"'),
                     ("×", "x"), ("¼", " 1/4"), ("½", " 1/2"), ("¾", " 3/4"), ("⅛", " 1/8"), ("⅜", " 3/8")):
        text = text.replace(old, new)
    return text.strip(" -–—_~.").lower()


_RATIO = re.compile(r"(?<![\d:.,])1\s*:\s*(\d{2,4})(?![\d:]|[.,]\d)")
_PAPER = re.compile(r"""(\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)\s*(?:"|in(?:ch)?\b\.?)\s*=\s*"""
                    r"""(\d+)\s*(?:'|ft\b\.?|foot\b|feet\b)(?:\s*-?\s*(\d+)\s*")?""")


def _number(text: str) -> float:
    """"1 1/2", "1/4" or "3" as a number; 0 for a division by zero (OCR noise)."""
    total = 0.0
    for part in text.split():
        top, _, bottom = part.partition("/")
        if bottom and not float(bottom):
            return 0.0
        total += float(top) / float(bottom or 1)
    return total


def parse_scale_note(text: str) -> float | None:
    """N of a drawing scale 1:N, from "1:N" or `1/4" = 1'`; None when the text states no scale."""
    text = _plain(text)
    if m := _PAPER.search(text):
        paper, real = _number(m.group(1)), int(m.group(2)) * 12 + int(m.group(3) or 0)
        return real / paper if paper and real else None
    m = _RATIO.search(text)
    return float(m.group(1)) if m else None


_MEASURE = (r"""(\d+(?:[.,]\d+)?)\s*(?:('|ft)\s*(?:-?\s*(\d+(?:\.\d+)?(?:\s+\d+/\d+)?)\s*")?"""
            r"""|("|mm|cm|m|in))?""")
_DIMENSION = re.compile(rf"{_MEASURE}(?:\s*x\s*{_MEASURE})?")


def parse_dimension(text: str) -> tuple[tuple[float, ...], str | None] | None:
    """(values, unit) of "15 x 20", `12'-6"` or "3.5 m": one or two lengths. Feet and inches become decimal
    feet; the unit is None when the text states none (never guessed). A single bare number is not a dimension."""
    m = _DIMENSION.fullmatch(_plain(text))
    if m is None:
        return None
    values, units = [], set()
    for number, feet, inches, suffix in (m.group(1, 2, 3, 4), m.group(5, 6, 7, 8)):
        if number is None:
            continue
        values.append(float(number.replace(",", ".")) + (_number(inches) / 12 if inches else 0))
        if feet or suffix:
            units.add("ft" if feet else "in" if suffix == '"' else suffix)
    if len(units) > 1 or (len(values) == 1 and not units):
        return None
    return tuple(values), next(iter(units), None)


_FLOOR = re.compile(r"\b(sub[- ]?basement|basement|cellar|lower ground|ground|first|second|third|fourth|fifth|"
                    r"attic|roof|mezzanine|\d{1,2}(?:st|nd|rd|th))[\s-]*(floor|storey|story|level)\b"
                    r"|\b(basement|cellar|attic|roof)[\s-]*plan\b")


def parse_floor_title(text: str) -> str | None:
    """The floor a title names, in lower case ("first floor", "basement"), else None. Which storey that is
    differs between countries, so no number is derived here."""
    m = _FLOOR.search(_plain(text))
    if m is None:
        return None
    return m.group(3) or f"{m.group(1)} floor"
