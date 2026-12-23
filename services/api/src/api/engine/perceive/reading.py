"""Read a drawing the layer and units rules cannot: one with nothing on a convention layer at a sheet size, or whose
mapped plan has an implausible size. Order: the sheet (frame, furniture, plans), text (OCR only for traced strokes),
the scale. Any other drawing, and one with no scale cue at all, gives an empty `Reading`: the reader behaves exactly
as before. A plan taken from a paper layout needs proof of its scale, else it is asked. A user's scale always wins.
`guess_units` works out the unit of a drawing whose header gives none, or a wrong one: a wrong one is corrected before
the size and the floor split are judged."""

import difflib
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from functools import lru_cache
from statistics import median

import ezdxf
from ezdxf import bbox as ezbbox

from api.engine.adapters.dxf.interpret import UNIT_MM
from api.engine.adapters.dxf.split import (
    Candidate,
    Split,
    _leftover_issues,
    detect_floors,
    strip_floor_prefix,
)
from api.engine.canonical.model import Issue, Param, SourceRef, Suggestion
from api.engine.conventions import known_roles, layer_hint_role
from api.engine.geom import inside
from api.engine.perceive.primitives import _flatten, edges
from api.engine.perceive.scale import Candidate as Cue
from api.engine.perceive.scale import _largest_run, _stated_mm, estimate_scale
from api.engine.perceive.sheet import read_sheet
from api.engine.perceive.text import TextItem, read_text
from api.engine.settings import DEFAULTS, SCALE, Settings


@dataclass(frozen=True)
class SheetPlan:
    handles: frozenset[str]
    bbox: tuple[float, float, float, float]  # drawing units
    title: str | None


@dataclass(frozen=True)
class Reading:
    factor: float = 1.0  # multiplies the units' mm: real mm = drawing units * k * factor
    source: str | None = None  # "inferred" | "user_provided"; None = the units stand as they are
    units: str | None = None  # set = the factor is a units correction, not a drawing scale
    blocked: Issue | None = None  # the scale must be asked: nothing is built
    issues: tuple[Issue, ...] = ()
    plans: tuple[SheetPlan, ...] = ()  # of a sheet, lowest floor first; empty = floors come from the layers
    leftover: tuple[Issue, ...] = ()  # sheet content outside every plan
    labels: tuple = field(default=())  # (room word, (x, y) drawing units, SourceRef) read from traced strokes

    def params(self) -> dict[str, Param]:
        if self.source is None:
            return {}
        out = {"scale_ratio": Param(value=self.factor, unit="none", source=self.source)}
        if self.units:
            out["units_read"] = Param(value=self.units, unit="none", source=self.source)
        return out


@dataclass(frozen=True)
class _Arc:
    radius: float
    sweep: float


def _warn(code: str, message: str) -> Issue:
    return Issue(code=code, severity="warning", message=message)


def _arcs(entities, shortest: float) -> list[_Arc]:
    """Arcs large enough to be a door swing: a furniture fillet is a quarter turn too."""
    out = []
    for e in entities:
        kind = e.dxftype()
        try:
            found = [e] if kind == "ARC" else [
                a for a in e.virtual_entities() if a.dxftype() == "ARC"
            ] if kind in ("INSERT", "LWPOLYLINE") else []
        except (ValueError, TypeError, AttributeError, ZeroDivisionError, ezdxf.DXFError):  # ZeroDivisionError: a block inserted with a zero scale
            continue
        out += [_Arc(a.dxf.radius, math.radians((a.dxf.end_angle - a.dxf.start_angle) % 360))
                for a in found if a.dxf.radius >= shortest]
    return out


def _texts(entities) -> list[TextItem]:
    """TEXT/MTEXT, one item per line ("BEDROOM" over "12' x 14'" are two things)."""
    out = []
    for e in entities:
        kind = e.dxftype()
        if kind not in ("TEXT", "MTEXT"):
            continue
        text, height = (e.dxf.text, e.dxf.height) if kind == "TEXT" else (e.plain_text(), e.dxf.char_height)
        at = e.ocs().to_wcs(e.dxf.insert) if kind == "TEXT" else e.dxf.insert
        out += [TextItem(line.strip(), at[0], at[1], height) for line in text.splitlines() if line.strip()]
    return out


@lru_cache(maxsize=4)
def _read_text(lines: tuple, texts: tuple) -> tuple[tuple[TextItem, ...], tuple[Issue, ...]]:
    """`read_text`, remembered: one upload is read several times (preflight, split, each floor) and OCR is slow."""
    items, issues = read_text(list(lines), list(texts))
    return tuple(items), tuple(issues)


def room_word(text: str, settings: Settings) -> str | None:
    """The room word the letters read are close to, else None: OCR garbage never names a room."""
    letters = re.sub("[^A-Z]", "", text.upper())
    if len(letters) < 3:
        return None
    words = {w.replace(" ", ""): w for w in settings.room_words}
    hit = difflib.get_close_matches(letters, words, n=1, cutoff=settings.room_word_min_ratio)
    return words[hit[0]] if hit else None


def _span(segments) -> float:
    if not segments:
        return 0.0
    return max(max(c) - min(c) for c in zip(*(p for s in segments for p in (s.start, s.end))))


def _lines_of(e, settings: Settings, opened: bool) -> list[tuple[str, list]]:
    """(layer name without floor prefix, straight edges) of an entity. `opened`: an INSERT gives the lines in its block,
    as the reader builds them (`_explode_plan_inserts`), under the handle of the INSERT."""
    pieces = [e]
    if opened and e.dxftype() == "INSERT":
        try:
            pieces = _flatten(e, settings.max_block_depth)
        except (ValueError, TypeError, AttributeError, ZeroDivisionError, ezdxf.DXFError):  # the reader reports it
            return []
    out = []
    for v in pieces:
        if got := edges(v, lambda p: (p[0], p[1]), settings):
            name = e.dxf.layer if v.dxf.layer == "0" else v.dxf.layer
            out.append((strip_floor_prefix(name, settings).upper(), [replace(s, handle=e.dxf.handle, layer=name) for s in got[0]]))
    return out


def _dimension_entities(entities, unit_mm: float, unanimous: bool = False) -> list[Cue]:
    """The scale the DIMENSIONs state: typed text against the length between their points (a measured value only
    repeats the drawing's own numbers). `unanimous`: every one must agree, and then fewer are enough."""
    ratios = []
    for e in entities:
        try:
            if e.dxftype() != "DIMENSION" or e.dimtype not in (0, 1) or not (stated := _stated_mm(e.dxf.get("text", ""))):
                continue
            dx, dy = e.dxf.defpoint3.x - e.dxf.defpoint2.x, e.dxf.defpoint3.y - e.dxf.defpoint2.y
            a = math.radians(e.dxf.get("angle", 0.0))
            drawn = abs(dx * math.cos(a) + dy * math.sin(a)) if e.dimtype == 0 else math.hypot(dx, dy)
        except (AttributeError, ValueError, TypeError, ezdxf.DXFError):
            continue
        if drawn:
            ratios.append(stated / (drawn * unit_mm))
    run = _largest_run(ratios, SCALE.dim_agree_tol)
    least = max(SCALE.min_unanimous_dimensions, len(ratios)) if unanimous else max(SCALE.min_dimensions, len(ratios) // 2 + 1)
    if len(run) < least:
        return []
    return [Cue(median(run), "dimensions", run[0], run[-1], len(run), f"{len(run)} dimensions agree")]


def _allows(cue: Cue, ratio: float, slack: float = 1 + SCALE.dim_agree_tol) -> bool:
    return cue.low / slack <= ratio <= cue.high * slack


@dataclass(frozen=True)
class UnitGuess:
    unit: str | None = None  # the one common unit every cue allows and that gives a plausible footprint
    proven: bool = False  # by the dimension texts: used without asking
    why: str = ""
    walls: bool = False  # the drawing has pairs of lines that look like walls
    against: str | None = None  # the one unit all the typed dimensions and every other cue allow: may correct a header...
    thickness: Cue | None = None  # ...whose own unit gives walls of an impossible thickness
    sized: str | None = None  # the one unit that gives doors, and walls or stairs too, a possible size: may correct a header...
    sizes: tuple[Cue, ...] = ()  # ...in whose own unit none of them is anywhere near one

    def corrects(self, k: float) -> str | None:
        """The unit to read a drawing in whose stated unit is `k`, if that is wrong. A typed text or a dimension factor
        may be wrong in a right drawing, so the walls must rule out `k` too."""
        if self.against and self.thickness and UNIT_MM[self.against] != k and not _allows(self.thickness, k):
            return self.against
        if self.sized and UNIT_MM[self.sized] != k and not any(_allows(c, k, SCALE.object_slack) for c in self.sizes):
            return self.sized
        return None


def guess_units(doc) -> UnitGuess:
    """The unit the drawing was made in, from what it shows. Independent of the user's conventions, so every reader of
    the document agrees; worked out once per loaded document."""
    if (known := getattr(doc, "unit_guess", None)) is not None:
        return known
    s, entities, segments, named = DEFAULTS, list(doc.modelspace()), [], []

    def is_wall(name: str) -> bool:
        return (known_roles(s).get(name) or layer_hint_role(name, s) or "").startswith("wall")

    for e in entities:
        for name, lines in _lines_of(e, s, opened=is_wall(strip_floor_prefix(e.dxf.layer, s).upper())):
            if any(fnmatchcase(name, p) for p in s.non_floor_layer_patterns):
                continue
            segments += lines
            if is_wall(name):
                named += lines
        if len(segments) > s.perception_max_segments:
            break
    guess, (lo, hi) = UnitGuess(), s.plausible_footprint_mm
    if segments and len(segments) <= s.perception_max_segments:
        arcs = _arcs(entities, SCALE.swing_min_share * _span(segments))
        cues = [c for c in estimate_scale(segments, arcs, _texts(entities)).candidates if c.source != "note"]
        cues += _dimension_entities(entities, 1.0)
        span = _span(named or segments)
        fits = [n for n, mm in UNIT_MM.items() if lo <= span * mm <= hi and all(_allows(c, mm) for c in cues)]
        thickness = next((c for c in cues if c.source == "wall"), None)
        walls = thickness is not None
        if cues and len(fits) == 1:
            stated = [c for c in cues if c.source == "dimensions"]
            # texts equal to the drawn numbers only say that both use the same unit: something else must confirm it
            proven = any(not _allows(c, 1.0) for c in stated) or bool(stated) and len({c.source for c in cues}) > 1
            guess = UnitGuess(fits[0], proven, ", ".join(dict.fromkeys(c.detail for c in cues)), walls)
        else:
            guess = UnitGuess(walls=walls)
        typed = _dimension_entities(entities, 1.0, unanimous=True)
        if typed:
            fits = [n for n in fits if _allows(typed[0], UNIT_MM[n])]
            if len(fits) == 1:
                why = ", ".join(dict.fromkeys(c.detail for c in [*typed, *cues]))
                guess = replace(guess, why=guess.why or why, against=fits[0], thickness=thickness)
        sizes = tuple(c for c in cues if c.source in ("door", "wall", "stair"))
        if {"door"} < {c.source for c in sizes}:  # arcs alone may be furniture, line pairs alone may be anything
            fits = [n for n, mm in UNIT_MM.items() if lo <= span * mm <= hi and all(_allows(c, mm) for c in typed) and all(
                _allows(c, mm, SCALE.object_slack) if c.source in ("wall", "stair") else _allows(c, mm) for c in cues)]
            if len(fits) == 1:
                guess = replace(guess, why=guess.why or ", ".join(dict.fromkeys(c.detail for c in cues)), sized=fits[0], sizes=sizes)
    doc.unit_guess = guess
    return guess


def _proven_scale(cues, span: float, settings: Settings) -> float | None:
    """The scale stated by dimension texts or a scale note, when no other cue speaks against it."""
    lo, hi = settings.plausible_footprint_mm
    ratio = next((c.ratio for c in cues if c.source in ("dimensions", "note")), None)
    return ratio if ratio and lo <= span * ratio <= hi and all(_allows(c, ratio) for c in cues) else None


def _sheet_plans(entities, segments, sheet, settings: Settings) -> tuple[tuple[SheetPlan, ...], tuple[Issue, ...]]:
    """Every entity goes to the plan that has most of its lines (else the plan around it) or is reported."""
    where: dict[str, Counter] = defaultdict(Counter)
    for name, group in [*((n, p.segments) for n, p in enumerate(sheet.plans)),
                        ("sheet frame", sheet.frame), ("caption, title block or lettering", sheet.furniture)]:
        for s in group:
            where[s.handle][name] += 1
    members: list[set] = [set() for _ in sheet.plans]
    left: dict[tuple[str, str], list] = defaultdict(list)
    for e in entities:
        if got := where.get(e.dxf.handle):
            home = got.most_common(1)[0][0]
        else:
            try:
                box = ezbbox.extents([e], fast=True)
            except (ZeroDivisionError, AttributeError, ValueError, TypeError):  # no extent: zero-scale block, DIMENSION missing its text point
                box = None
            centre = (box.center.x, box.center.y) if box and box.has_data else None
            home = next((n for n, p in enumerate(sheet.plans) if centre and inside(p.bbox, centre, 0.0)),
                        "outside every plan")
        if isinstance(home, int):
            members[home].add(e.dxf.handle)
        else:
            left[(home, e.dxf.layer)].append(e)
    plans = tuple(SheetPlan(frozenset(m), p.bbox, p.title) for m, p in zip(members, sheet.plans, strict=True))
    return plans, tuple(_leftover_issues(left, settings))


def read_drawing(doc, k: float, settings: Settings, user_ratio: float | None = None,
                 units_from_user: bool = False, units_given: bool = False) -> Reading:
    """`k` = mm per drawing unit under the header's (or the user's) units. `units_given`: the user named the units, even
    if they are the header's."""
    mine = Reading() if user_ratio is None else Reading(
        factor=user_ratio, source="user_provided",
        issues=(_warn("scale_user_provided", f"read at your scale 1:{user_ratio:g}; every length depends on it"),))

    def layer(e) -> str:
        return strip_floor_prefix(e.dxf.layer, settings).upper()

    entities = [e for e in doc.modelspace()]
    plan_layers = settings.wall_layers | settings.floor_layers
    mapped = any(layer(e) in plan_layers for e in entities)
    conventional = any(layer(e) in known_roles(settings) for e in entities)
    aside = getattr(doc, "set_aside", None)
    paper = bool(aside and aside.sheet_size)
    read, on_plan = [], []
    for e in entities:
        if layer(e) in settings.ignore_layers or any(
                fnmatchcase(layer(e), p) for p in settings.non_floor_layer_patterns):
            continue
        for name, lines in _lines_of(e, settings, opened=paper and layer(e) in plan_layers):
            read += lines
            if name in plan_layers:
                on_plan += lines
    judged = on_plan if mapped else read
    span = _span(judged) * k
    lo, hi = settings.plausible_footprint_mm
    odd = bool(span) and (not lo <= span <= hi if mapped else
                          settings.auto_walls and not conventional and (span <= SCALE.paper_max_mm or span > hi))
    told = guess_units(doc) if user_ratio is None and not (paper or units_from_user or units_given) else UnitGuess()
    unit = told.corrects(k)
    why = (f"the walls have an impossible thickness, and the typed dimensions agree on {unit}" if unit == told.against
           else "the doors and the walls or stairs have impossible sizes")
    fixed = Reading(UNIT_MM[unit] / k, "inferred", unit, issues=(_warn(
        "units_corrected", f"in its stated units {why}, so it was read in {unit} (inferred from {told.why}). Change the "
        "scale if a known length is different"),)) if unit else None
    if fixed and not odd:
        return fixed
    if not (odd or paper):
        return mine
    if len(read) > settings.perception_max_segments:
        note = _warn("perception_skipped", f"the drawing has {len(read)} straight edges, over the limit of "
                     f"{settings.perception_max_segments}, so its sheet, text and scale were not read")
        return Reading(factor=mine.factor, source=mine.source, issues=(*mine.issues, note))

    texts = _texts(entities)
    sheet, items, issues, content = None, texts, [], read
    if read and not mapped and _span(read) * k <= SCALE.paper_max_mm:
        sheet = read_sheet(read, texts)
        framed = set(map(id, sheet.frame))
        content = [s for s in read if id(s) not in framed]
        items, text_issues = _read_text(tuple((s.start, s.end) for s in content), tuple(texts))
        issues += text_issues
        sheet = read_sheet(read, items)  # again, with the floor titles that were traced
        issues += [_warn("sheet_titles_limited", m) for m in sheet.limits]
    result = estimate_scale(content, _arcs(entities, SCALE.swing_min_share * _span(content)), items, unit_mm=k, user_ratio=user_ratio,
                            plans=[list(p.segments) for p in sheet.plans] if sheet and sheet.plans else None)
    issues += [_warn("scale_cues_limited", m) for m in result.limits]

    cues = [*_dimension_entities(entities, k), *result.candidates]
    seen = ", ".join(dict.fromkeys(c.detail for c in cues)) or "no cue"
    factor, source, units, blocked = 1.0, None, None, None
    if user_ratio is not None:
        factor, source = user_ratio, "user_provided"
        issues += mine.issues
    elif fixed:
        factor, source, units = fixed.factor, fixed.source, fixed.units
        issues += fixed.issues
    elif result.applied and result.units and not units_from_user:
        factor, source, units = result.ratio, "inferred", result.units
        issues.append(_warn("units_corrected", f"the drawing makes no sense in its stated units, so it was read in "
                            f"{units} (inferred from {seen}). Change the scale if a known length is different"))
    elif result.applied and not result.units and result.provenance == "inferred":
        factor, source = result.ratio, "inferred"
        issues.append(_warn("scale_inferred", f"the drawing is at a sheet scale; read at 1:{factor:.4g} (inferred "
                            f"from {seen}). Change the scale if a known length is different"))
    elif paper and (proven := _proven_scale(cues, _span(judged) * k, settings)):
        factor, source = proven, "inferred"
        issues.append(_warn("scale_inferred", f"the plan is on a paper layout; read at 1:{factor:.4g} (inferred from "
                            f"{seen}). Change the scale if a known length is different"))
    elif not paper and not units_from_user and (told := guess_units(doc)).proven and UNIT_MM[told.unit] != k:
        factor, source, units = UNIT_MM[told.unit] / k, "inferred", told.unit
        issues.append(_warn("units_corrected", f"the drawing makes no sense in its stated units, so it was read in "
                            f"{units} (inferred from {told.why}). Change the scale if a known length is different"))
    elif paper and result.ratio is None:
        blocked = Issue(
            code="scale_unconfirmed", severity="blocking",
            message=f"the plan is on the paper layout {aside.page}, at the size of the sheet, and nothing on it tells its "
            "real size: give the scale (1:N), or 1 if the sizes are right")
    elif result.ratio is not None and (paper or not result.applied):
        guess = result.ratio
        # exactly one other common unit giving a plausible footprint is the suggestion: the user confirms it once
        fits = [n for n, mm in UNIT_MM.items() if mm != k and lo <= _span(judged) * mm <= hi]
        if len(fits) > 1 and result.candidates:  # several plausible sizes: keep the units the strongest cue's spread allows
            top = result.candidates[0]
            fits = [n for n in fits if top.low <= UNIT_MM[n] / k <= top.high * (1 + 1e-6)]
        if len(fits) == 1 and not lo <= span <= hi:
            unit, guess = fits[0], UNIT_MM[fits[0]] / k
            how = f"the header's units give an implausible footprint and {unit} gives a plausible one"
            tips = [Suggestion(kind="units", value=unit, label=f"use units {unit}"),
                    Suggestion(kind="scale", value=f"{guess:.4g}", label=f"use scale 1:{guess:.4g} ({unit})")]
        else:
            how = f"best guess 1:{guess:.4g}, from {seen}"
            tips = [Suggestion(kind="scale", value=f"{guess:.4g}", label=f"use scale 1:{guess:.4g}")]
        blocked = Issue(
            code="scale_unconfirmed", severity="blocking",
            message=f"the drawing is only {span:.0f} mm across as drawn, so its real size is not certain: give the "
            f"scale (1:N), or 1 if the sizes are right. Suggested 1:{guess:.4g}: {how}",
            suggestions=tips)
    else:
        return mine

    plans, leftover, labels = (), (), []
    if sheet and sheet.plans:
        plans, leftover = _sheet_plans(entities, content, sheet, settings)
        known = set(texts)
        for t in items:
            if t in known or not (word := room_word(t.text, settings)):
                continue
            s = min(content, key=lambda s: math.dist((t.x, t.y), s.start))
            labels.append((word, (t.x, t.y), SourceRef(layer=s.layer, entity_handle=s.handle)))
    return Reading(factor, source, units, blocked, tuple(issues), plans, leftover, tuple(labels))


def floor_split(doc, k: float, settings: Settings, reading: Reading) -> Split:
    """Floor candidates: the plans of a sheet that has several, else the layer and spatial rules.
    `k` already includes the reading's factor."""
    if not reading.plans:
        return detect_floors(doc, k, settings)
    by_handle = {e.dxf.handle: e for e in doc.modelspace()}
    out = []
    for n, p in enumerate(reading.plans, 1):
        ents = [e for h, e in by_handle.items() if h in p.handles]
        out.append(Candidate(
            key=f"plan-{n}", bbox=tuple(v * k for v in p.bbox), title=p.title,
            entity_counts=dict(Counter(e.dxftype() for e in ents)),
            sources=[SourceRef(layer=e.dxf.layer, entity_handle=e.dxf.handle)
                     for e in ents[: settings.unmapped_ref_cap]],
            handles=p.handles))
    return Split(out, list(reading.leftover))
