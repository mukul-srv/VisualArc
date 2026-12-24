"""The drawing check: is the finished model what the DXF shows?

It reads the open document again, on its own, and never uses the reader's segments, wall pairs or symbols: a mistake
of the reader must not be able to confirm itself. The only thing taken from the reader is which layers it used as
walls, because that choice is one of the things tested. The cost of a false alarm is one look by the user; the cost
of a missed error is a wrong home marked as checked. Where the evidence is unclear, the result is therefore a finding.

Everything here is in model mm. Thresholds: CHECK in engine/settings.py.
"""

import logging
import math
import re
import time
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from itertools import pairwise
from statistics import median

import numpy as np
from ezdxf import path as ezpath
from ezdxf.tools.text import fast_plain_mtext
from shapely import (
    STRtree,
    box,
    contains,
    dwithin,
    line_interpolate_point,
    linestrings,
    prepare,
)
from shapely.geometry import LineString, MultiLineString, MultiPoint, Point, Polygon
from shapely.ops import polygonize
from shapely.prepared import prep

from api.engine.adapters.dxf.split import strip_floor_prefix
from api.engine.canonical.model import (
    Check,
    CheckFinding,
    CheckFloor,
    Floor,
    Issue,
    SourceRef,
)
from api.engine.conventions import says_wall
from api.engine.geometry2d.union import unary_union
from api.engine.perceive.text import text_place
from api.engine.settings import CHECK, DEFAULTS, CheckThresholds, Settings

log = logging.getLogger(__name__)
Pt = tuple[float, float]
Span = tuple[float, float]

_CURVES = {"LINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE", "LWPOLYLINE", "POLYLINE", "SOLID", "TRACE", "3DFACE", "HATCH",
           "MPOLYGON", "HELIX"}
_TEXTS = {"TEXT", "MTEXT", "ATTRIB"}
# no plan geometry of their own: a note, a mark or a window on the sheet
_NO_GEOMETRY = {"DIMENSION", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION", "LEADER", "MULTILEADER", "TOLERANCE", "POINT",
                "VIEWPORT", "ATTDEF", "XLINE", "RAY", "LIGHT", "SUN", "GEODATA", "ACAD_TABLE", "SEQEND", "VERTEX"}


# What may be wrong with one opening, the clearest first.
_OPENING_CODES = ("symbol_without_opening", "opening_type_differs", "opening_size_differs", "opening_without_symbol", "door_swing_differs",
                  "opening_place_unsure", "drawn_in_passage", "opening_edge_differs", "closed_stretch_in_wall", "opening_note_differs",
                  "gap_to_outside")


def _a(kind: str) -> str:
    return f"{'an' if kind == 'opening' else 'a'} {kind}"


class _OutOfTime(Exception):
    pass


@dataclass(frozen=True)
class _Seg:
    a: Pt
    b: Pt
    layer: str  # upper case, floor prefix stripped
    ref: SourceRef
    group: int  # the top-level entity it came from
    run: int = 0  # the smooth line or curve it is a piece of
    curved: bool = False
    block: str = ""  # the names of the blocks it is drawn in, the innermost last
    axis: bool = False  # drawn in the linetype of an axis
    fill: bool = False  # the edge of a hatch
    closed: int = 0  # the closed line it is a piece of
    filled: bool = False  # the edge of something filled: a hatch or a solid
    inserts: tuple[int, ...] = ()  # the INSERTs it is drawn in, the innermost last

    @property
    def length(self) -> float:
        return math.dist(self.a, self.b)


@dataclass(frozen=True)
class _Swing:
    centre: Pt
    ends: tuple[Pt, Pt]
    mid: Pt  # half way its turn: on the side the door opens to, also when the leaf turns back to the wall
    radius: float
    kind: str | None  # what its layer or block says
    ref: SourceRef
    group: int
    loose: bool = False  # of an unusual turn or size: a door only with its leaf


@dataclass(frozen=True)
class _Text:
    text: str
    at: Pt  # its insertion point
    ref: SourceRef
    mid: Pt  # the middle of the text as written
    tag: bool = False  # a value filled in on a door or window symbol: ROOM = Kitchen says where it belongs, and names no room here


@dataclass
class _Drawing:
    segs: list[_Seg] = field(default_factory=list)
    swings: list[_Swing] = field(default_factory=list)
    arcs: list[_Seg] = field(default_factory=list)  # the lines of `swings`: an arc like a door's may also be a wall
    runs: int = 0
    texts: list[_Text] = field(default_factory=list)
    dims: list[tuple[float, str, Pt, SourceRef]] = field(default_factory=list)  # length in drawing units, its text
    unread: list[tuple[str, Pt | None, SourceRef]] = field(default_factory=list)
    hidden: dict[str, list[SourceRef]] = field(default_factory=dict)
    group_kind: dict[int, str | None] = field(default_factory=dict)  # top-level block -> what its name says


@dataclass(frozen=True)
class _Wall:
    id: str
    o: Pt
    u: Pt
    length: float
    t: float
    edited: bool
    refs: tuple[SourceRef, ...]

    def to(self, p: Pt) -> Pt:
        x, y = p[0] - self.o[0], p[1] - self.o[1]
        return x * self.u[0] + y * self.u[1], y * self.u[0] - x * self.u[1]

    def at(self, s: float, v: float = 0.0) -> Pt:
        return self.o[0] + s * self.u[0] - v * self.u[1], self.o[1] + s * self.u[1] + v * self.u[0]

    def body(self, grow: float = 0.0) -> Polygon:
        h = self.t / 2 + grow
        return Polygon([self.at(-grow, -h), self.at(self.length + grow, -h), self.at(self.length + grow, h), self.at(-grow, h)])


@dataclass(frozen=True)
class _Symbol:
    """A door or window as drawn: the stretches of wall it may fill (a door in a corner has two readings)."""

    kind: str | None
    places: tuple[tuple[int, Span], ...]  # wall index, stretch along it
    at: Pt
    refs: tuple[SourceRef, ...]
    swing: bool = False
    # per place: its hinge along the wall (of a double door the wider leaf's, nan if they are alike), the side it opens to
    leaves: tuple[tuple[float, float], ...] = ()
    unsure: bool = False  # in a corner, and nothing says in which of the two walls
    pair: bool = False  # two leaves
    panel: bool = False  # one thin panel on a layer that says nothing, as wide as a garage door


def check_drawing(
    doc, floor: Floor, *, scale: float, offset: Pt, handles: Collection[str] | None, wall_layers: Collection[str],
    opening_layers: dict[str, str], read_by_shape: bool, scale_proven: bool, slabs_wanted: bool, issues: Sequence[Issue] = (),
    edits: Sequence = (), elsewhere: Collection[str] = (), settings: Settings = DEFAULTS, limits: CheckThresholds = CHECK,
) -> Check:
    """Compare `floor` with the raw entities of `doc`. Never raises and never passes for lack of evidence.
    `elsewhere`: entities that belong to other built floors, each with a check of its own."""
    floors = [CheckFloor(floor_id=floor.id, scale=scale, offset=offset)]
    try:
        run = _Run(doc, floor, scale, offset, handles, {w.upper() for w in wall_layers}, opening_layers, read_by_shape,
                   scale_proven, slabs_wanted, issues, edits, elsewhere, settings, limits)
        reason = run.all()
    except _OutOfTime:
        return Check(floors=floors, reason="The drawing check took too long, so the model was not compared with its drawing.")
    except Exception:  # the check must never fail a model that was read: it says it did not run
        log.exception("drawing check failed for %s", floor.id)
        return Check(floors=floors, reason="The drawing check failed, so the model was not compared with its drawing.")
    if reason:
        return Check(floors=floors, reason=reason, findings=run.findings)
    return Check(completed=True, floors=floors, findings=run.findings)


def _merge(spans: Iterable[Span], gap: float = 0.0) -> list[Span]:
    out: list[Span] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + gap:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _minus(whole: Span, cuts: Iterable[Span]) -> list[Span]:
    out, at = [], whole[0]
    for a, b in _merge(cuts):
        if a > at:
            out.append((at, min(a, whole[1])))
        at = max(at, b)
        if at >= whole[1]:
            break
    if at < whole[1]:
        out.append((at, whole[1]))
    return [(a, b) for a, b in out if b > a]


def _turn(a: tuple[Pt, Pt], b: tuple[Pt, Pt]) -> float:
    """Degrees between the directions of two lines."""
    p, q = (math.atan2(y1 - y0, x1 - x0) for (x0, y0), (x1, y1) in (a, b))
    return abs(math.degrees((q - p + math.pi) % math.tau - math.pi))


def _rel(a: Pt, b: Pt, p: Pt) -> Pt:
    """`p` as (along, sideways) of the line a-b."""
    n = math.dist(a, b)
    u, x, y = ((b[0] - a[0]) / n, (b[1] - a[1]) / n), p[0] - a[0], p[1] - a[1]
    return x * u[0] + y * u[1], y * u[0] - x * u[1]


def _on(a: Pt, b: Pt, s: float) -> Pt:
    n = math.dist(a, b)
    return a[0] + (b[0] - a[0]) * s / n, a[1] + (b[1] - a[1]) * s / n


def _polygons(geom) -> list[Polygon]:
    return [g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and not g.is_empty]


def _overlap(a: Span, b: Span) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


def _lines(geom) -> list:
    if geom.is_empty:
        return []
    return [g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "LineString"]


def _clusters(points: Sequence, reach: float) -> list[list[int]]:
    """Indexes of the geometries within `reach` of each other, chained; in input order."""
    if not points:
        return []
    tree, seen, out = STRtree(points), np.zeros(len(points), dtype=bool), []
    for i in range(len(points)):
        if seen[i]:
            continue
        seen[i] = True
        todo, group = [i], []
        while todo:
            j = todo.pop()
            group.append(j)
            near = _beside(tree, points[j], reach)
            near = near[~seen[near]]  # before the distances: thousands of lines may lie on one spot
            near = near[dwithin(tree.geometries[near], points[j], reach)]
            seen[near] = True
            todo += near.tolist()
        out.append(sorted(group))
    return out


def _beside(tree: STRtree, g, reach: float) -> np.ndarray:
    """Indexes of what may lie within `reach` of a geometry: the boxes around them do."""
    x0, y0, x1, y1 = g.bounds
    return tree.query(box(x0 - reach, y0 - reach, x1 + reach, y1 + reach))


def _across(a: Pt, b: Pt, ends: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """`_rel` for both ends of many lines at once: (along, sideways), a row for each line."""
    n = math.dist(a, b)
    u, (x, y) = ((b[0] - a[0]) / n, (b[1] - a[1]) / n), np.moveaxis(ends - np.array(a), 2, 0)
    return x * u[0] + y * u[1], y * u[0] - x * u[1]


def _ends(segs: Sequence[_Seg]) -> np.ndarray:
    return np.array([(s.a, s.b) for s in segs], dtype=float).reshape(-1, 2, 2)


def _near(boxes: Sequence[tuple[float, float, float, float]], reach: float, size: float) -> list[list[int]]:
    """Indexes of boxes close to each other, in groups no larger than `size` (or their largest box), so that the
    place of a finding still says where to look."""
    groups: list[list[int]] = []
    held = np.empty((len(boxes), 4))  # the box of each group
    for i, b in enumerate(np.asarray(boxes, dtype=float).reshape(-1, 4)):
        g = held[:len(groups)]
        lo, hi = np.minimum(g[:, :2], b[:2]), np.maximum(g[:, 2:], b[2:])
        apart = np.maximum(b[:2] - g[:, 2:], g[:, :2] - b[2:]).max(axis=1)
        same = (lo == g[:, :2]).all(axis=1) & (hi == g[:, 2:]).all(axis=1)
        fit = np.flatnonzero((apart <= reach) & (((hi - lo).max(axis=1) <= size) | same))
        n = int(fit[0]) if len(fit) else len(groups)
        if n < len(groups):
            held[n] = (*lo[n], *hi[n])
            groups[n].append(i)
        else:
            held[n] = b
            groups.append([i])
    return groups


class _Run:
    def __init__(self, doc, floor, scale, offset, handles, wall_layers, opening_layers, read_by_shape, scale_proven,
                 slabs_wanted, issues, edits, elsewhere, settings, limits):
        self.doc, self.floor, self.k, self.offset, self.handles, self.elsewhere = doc, floor, scale, offset, handles, elsewhere
        self.wall_layers, self.opening_layers, self.read_by_shape = wall_layers, opening_layers, read_by_shape
        self.scale_proven, self.slabs_wanted, self.issues = scale_proven, slabs_wanted, issues
        missed = {r.entity_handle for i in issues if i.code in ("edit_target_missing", "edit_wall_not_built") for r in i.sources}
        self.edits = {e.id: e for e in edits if e.id not in missed}  # an edit that did not take effect excuses nothing
        self.s, self.c = settings, limits
        self.end = time.perf_counter() + limits.max_seconds
        self.findings: list[CheckFinding] = []
        self.layers: dict[str, str | None] = {}
        self.blocks: tuple[str, ...] = ()  # the blocks around the entity that is being read
        self.inserts: tuple[int, ...] = ()  # and their INSERTs, numbered as they are read
        self.inserted = 0
        self.quiet: dict[str, str] = {}
        self.ignored = {strip_floor_prefix(r.layer, settings).upper() for i in issues if i.code == "layer_ignored_by_user"
                        for r in i.sources if r.layer}
        self.told: set[SourceRef] = set()  # what a finding with a place already names
        self.left: list[_Seg] = []  # lines inside a wall that say nothing certain

    def tick(self) -> None:
        if time.perf_counter() > self.end:
            raise _OutOfTime

    def add(self, code: str, message: str, at: Pt | None = None, refs: Iterable[SourceRef] = ()) -> None:
        self.findings.append(CheckFinding(
            code=code, message=message, floor_id=self.floor.id,
            position=None if at is None else (round(at[0], 1), round(at[1], 1)),
            sources=(refs := list(dict.fromkeys(refs)))[: self.s.unmapped_ref_cap]))
        if at is not None:
            self.told.update(refs)

    def all(self) -> str | None:
        own = self.read(lambda h: self.handles is None or h in self.handles)
        self.d = own
        self.wall_segs = [s for s in own.segs if self.role(s.layer) == "wall"]
        self.walls = []
        for w in self.floor.walls:
            a, b = w.centreline.start, w.centreline.end
            n = math.dist(a, b)
            if n <= 0:
                self.add("wall_without_length", "A wall in the model has no length.", a, w.sources)
            else:
                self.walls.append(_Wall(w.id, a, ((b[0] - a[0]) / n, (b[1] - a[1]) / n), n, w.thickness.value,
                                        any(r.format == "edit" for r in w.sources), tuple(w.sources)))
        if not self.wall_segs:
            return "No wall lines were found in the drawing, so there is nothing to compare the model with."
        if not self.walls:
            self.add("no_walls_built", "The drawing shows walls, but none were built.", None, [s.ref for s in self.wall_segs])
        self.t = median(w.t for w in self.walls) if self.walls else self.s.wall_thickness_min_mm
        self.tol = self.wall_tol(self.t)
        self.seg_tree = STRtree([LineString([s.a, s.b]) for s in self.wall_segs])
        self.wall_tree = STRtree([w.body() for w in self.walls])
        self.solids = [(w.body(), w.refs) for w in self.walls]
        refs = {w.id: w.refs for w in self.walls}
        self.solids += [(Polygon(j.polygon), tuple(r for i in j.wall_ids for r in refs.get(i, ()))) for j in self.floor.junctions]
        self.solids += [(Polygon(c.polygon) if c.polygon else Point(c.centre).buffer(c.radius.value), tuple(c.sources))
                        for c in self.floor.columns]
        for p, refs in self.solids:
            if not p.is_valid:
                self.add("solid_not_valid", "A wall, corner or column in the model has an outline that crosses itself.",
                         p.representative_point().coords[0], refs)
        shut = unary_union([p.buffer(self.tol, join_style="mitre") for p, _ in self.solids if p.is_valid])
        # closed over gaps no wider than the tolerance, which are not spaces but rounding
        self.body = shut.buffer(-self.tol, join_style="mitre").simplify(self.c.outline_tol_mm)
        self.place_openings()
        self.edit_zones()
        self.trust_notes()
        for step in (self.not_built, self.not_drawn, self.flights, self.symbols, self.closed_stretches, self.asked, self.rooms, self.outdoor, self.ways, self.floors,
                     self.scale, self.left_over, self.not_used, self.notes):
            self.tick()
            step()
        self.findings = self.grouped()
        return None

    def wall_tol(self, t: float) -> float:
        return max(self.c.face_tol_mm, self.c.face_tol_ratio * t)

    def grouped(self) -> list[CheckFinding]:
        """The same finding at the same place becomes one, with a count."""
        out = []
        same = _grouped([f for f in self.findings if f.position], lambda f: (f.code, f.message))
        for group in same.values():
            for near in _clusters([Point(f.position) for f in group], self.c.symbol_gap_mm):
                f, refs = group[near[0]], [r for i in near for r in group[i].sources]
                out.append(f if len(near) == 1 else f.model_copy(update={
                    "message": f"{f.message} ({len(near)} times)",
                    "sources": list(dict.fromkeys(refs))[: self.s.unmapped_ref_cap]}))
        about = [f for f in out if f.code in _OPENING_CODES]  # an opening with several faults is one thing to look at
        out = [f for f in out if f.code not in _OPENING_CODES]
        for near in _near([(*f.position, *f.position) for f in about], self.c.group_mm, self.c.group_mm):
            group = sorted((about[i] for i in near), key=lambda f: _OPENING_CODES.index(f.code))
            out.append(group[0] if len(group) == 1 else group[0].model_copy(update={
                "message": " ".join(dict.fromkeys(f.message for f in group)),
                "sources": list(dict.fromkeys(r for f in group for r in f.sources))[: self.s.unmapped_ref_cap]}))
        out += [f for f in self.findings if not f.position]
        return sorted(out, key=lambda f: (f.code, f.position or (-math.inf, -math.inf), f.message))

    # ---- raw evidence ------------------------------------------------------------------------------------------------
    def mm(self, p) -> Pt:
        return p[0] * self.k - self.offset[0], p[1] * self.k - self.offset[1]

    def role(self, layer: str) -> str | None:
        """wall, or door / window / either (from the user's mapping, else the name), or None."""
        if layer not in self.layers:
            kind = "wall" if layer in self.wall_layers else self.opening_layers.get(layer)
            if kind is None and not self.annotation(layer):
                hints = [r for word, r in self.s.layer_name_hints if word in layer]
                kind = {"door": "door", "window": "window", "door or window": "either"}.get(next(iter(hints), ""))
                if kind and {"door", "window"} <= {*hints}:
                    kind = "either"
            self.layers[layer] = kind
        return self.layers[layer]

    def annotation(self, layer: str) -> bool:
        return any(fnmatchcase(layer, p) for p in self.s.auto_skip_layer_patterns)

    def harmless(self, s: _Seg) -> bool:
        """Whether a line says itself that it is no part of the building: by its layer, its block or its linetype."""
        return bool(self.kind(s))

    def kind(self, s: _Seg) -> str:
        """What such a line says it is (CheckThresholds.harmless_words), "own" for a layer that is read or ignored as a whole."""
        return self.layer_kind(s.layer) or next((k for b in s.block.split("|") if b and (k := self.block_kind(b))), "") or ("note" if s.axis else "")

    def layer_kind(self, layer: str) -> str:
        if layer not in self.quiet:
            if layer in self.s.floor_layers | self.s.roof_layers or layer in self.ignored:
                self.quiet[layer] = "own"
            else:
                self.quiet[layer] = self.says(layer) or ("thing" if re.match(self.c.service_layer_pattern, layer) and not self.building(layer) else "") or (
                    "note" if self.annotation(layer) and not self.named(layer) and not set(_words(layer)) & set(self.c.building_words) else "")
        return self.quiet[layer]

    def block_kind(self, name: str) -> str:
        return self.says(name) or ("thing" if set(_words(name)) & set(self.c.harmless_blocks) and not self.building(name) else "")

    def says(self, name: str) -> str:
        """What a name says its lines are. One that also speaks of a wall, a column, a stair or an opening says nothing."""
        words = _words(name)
        if self.building(name):
            return ""
        whole = not set(words) & set(self.c.building_words)
        return next((kind for kind, starts, full in self.c.harmless_words if any(
            w.startswith(starts) or whole and (w in full or w.removesuffix("S") in full) for w in words)), "")

    def building(self, name: str) -> bool:
        return self.named(name) or any(w in name for w, _ in (*self.s.layer_name_hints, *self.s.block_name_hints)) or any(
            w in name for w in self.c.stair_words)

    def read(self, wanted) -> _Drawing:
        d = _Drawing()
        for n, e in enumerate(self.doc.modelspace()):
            if n % self.c.tick_every == 0:
                self.tick()
            try:
                if wanted(e.dxf.handle):
                    self.blocks = self.inserts = ()
                    self.entity(d, e, n, e.dxf.layer, None, 0)
            except _OutOfTime:
                raise
            except Exception:  # noqa: BLE001 - broken data of any kind is reported, never skipped in silence
                d.unread.append((e.dxftype(), None, self.ref(e, None)))
        return d

    def ref(self, e, top) -> SourceRef:
        src = e if top is None else top
        return SourceRef(layer=str(src.dxf.get("layer", "0")), entity_handle=str(src.dxf.get("handle", "?")))

    def shown(self, e, layer: str) -> bool:
        if e.dxf.get("invisible", 0):
            return False
        if self.doc.layers.has_entry(layer):
            l = self.doc.layers.get(layer)
            return not (l.is_off() or l.is_frozen())
        return True

    def entity(self, d: _Drawing, e, group: int, parent_layer: str, top, depth: int) -> None:
        kind, raw = e.dxftype(), e.dxf.get("layer", "0")
        if top is not None and raw == "0":  # inside a block, layer 0 means the layer of the insert
            raw = parent_layer
        layer, ref = strip_floor_prefix(raw, self.s).upper(), self.ref(e, top)
        if not self.shown(e, raw):
            if self.role(layer):
                d.hidden.setdefault(raw, []).append(ref)
            elif kind in _CURVES or kind == "MLINE":
                return  # nobody sees it, and its layer claims nothing
        if kind == "INSERT":
            self.tick()
            block = self.doc.blocks.get(e.dxf.name)
            if block is None or block.block.is_xref or depth >= self.c.max_block_depth:
                d.unread.append(("XREF" if block is None or block.block.is_xref else kind, self.mm(e.dxf.insert), ref))
                return
            if d.group_kind.get(group) is None:
                name = e.dxf.name.upper()
                d.group_kind[group] = next((k for w, k in self.s.block_name_hints if w in name), None)
            parts = e.multi_insert() if e.mcount > 1 else [e]
            around, self.blocks, outer = self.blocks, (*self.blocks[:depth], e.dxf.name.upper()), self.inserts[:depth]
            for part in parts:
                self.inserted += 1
                self.inserts = (*outer, self.inserted)
                for a in part.attribs:
                    self.entity(d, a, group, raw, top or e, depth + 1)
                failed: list = []
                for v in part.virtual_entities(skipped_entity_callback=lambda x, why, to=failed: to.append(x)):
                    try:
                        self.entity(d, v, group, raw, top or e, depth + 1)
                    except _OutOfTime:
                        raise
                    except Exception:  # noqa: BLE001 - as in read()
                        d.unread.append((v.dxftype(), self.mm(e.dxf.insert), ref))
                d.unread += [(x.dxftype(), self.mm(e.dxf.insert), ref) for x in failed if x.dxftype() not in _NO_GEOMETRY]
            self.blocks, self.inserts = around, outer
        elif kind in _TEXTS:
            raw = e.plain_text() if kind != "ATTRIB" else e.dxf.text
            text = " ".join(raw.split())
            if text and not re.match(self.c.machine_tag_pattern, text):
                on = {self.role(layer), d.group_kind.get(group)}
                d.texts.append(replace(self.text(e, text, raw, ref), tag=kind == "ATTRIB" and bool(on & {"door", "window", "either"})))
        elif kind == "DIMENSION":
            self.dimension(d, e, ref)
        elif kind in ("ARC", "ELLIPSE"):
            self.arc(d, e, layer, ref, group)
        elif (width := self.width(e)) >= self.s.wall_thickness_min_mm:
            self.path(d, e, layer, ref, group, width=width)
        elif kind == "LWPOLYLINE" and e.has_arc or kind == "POLYLINE" and e.is_2d_polyline and e.has_arc:
            for v in e.virtual_entities():  # its arcs may be door swings
                self.arc(d, v, layer, ref, group) if v.dxftype() == "ARC" else self.path(d, v, layer, ref, group)
        elif kind in _CURVES:
            self.path(d, e, layer, ref, group)
        elif kind == "MLINE":
            for v in e.virtual_entities():
                self.path(d, v, layer, ref, group)
        elif kind not in _NO_GEOMETRY:
            d.unread.append((kind, None, ref))

    def text(self, e, text: str, raw: str, ref: SourceRef) -> _Text:
        at, mid = text_place(e, text, raw)
        return _Text(text, self.mm(at), ref, self.mm(mid))

    def width(self, e) -> float:
        """How wide a polyline is drawn, mm: a wall may be one thick line."""
        if e.dxftype() == "LWPOLYLINE":
            return self.k * max([e.dxf.get("const_width", 0), *(w for p in e.get_points("se") for w in p)])
        if e.dxftype() == "POLYLINE" and e.is_2d_polyline:
            return self.k * max([e.dxf.get("default_start_width", 0), e.dxf.get("default_end_width", 0),
                                 *(v.dxf.get(n, 0) for v in e.vertices for n in ("start_width", "end_width"))])
        return 0.0

    def path(self, d: _Drawing, e, layer, ref, group, width: float = 0.0, to: list[_Seg] | None = None) -> None:
        to = d.segs if to is None else to
        paths = ezpath.from_hatch(e) if e.dxftype() in ("HATCH", "MPOLYGON") else [ezpath.make_path(e)]
        lines = [[self.mm(v) for v in sub.flattening(self.s.arc_chord_sagitta_mm / self.k)] for p in paths for sub in p.sub_paths()]
        if any(not math.isfinite(c) for pts in lines for q in pts for c in q):
            raise ValueError("coordinates are not numbers")
        if width:  # its two edges, as if they were drawn
            areas = [LineString(pts).buffer(width / 2, cap_style="flat", join_style="mitre") for pts in lines if len(pts) > 1]
            lines = [list(r.coords) for a in areas for g in getattr(a, "geoms", [a]) for r in (g.exterior, *g.interiors)]
        filled = e.dxftype() in ("HATCH", "MPOLYGON", "SOLID", "TRACE")
        fill, blocks, axis = e.dxftype() in ("HATCH", "MPOLYGON"), "|".join(self.blocks), self.axis(e)
        for pts in lines:
            closed = len(pts) > 3 and math.dist(pts[0], pts[-1]) <= self.c.outline_tol_mm
            ring = d.runs + 1 if closed else 0
            pieces = [(a, b) for a, b in pairwise(pts) if math.dist(a, b) > self.s.tolerance_mm]
            runs: list[list[tuple[Pt, Pt]]] = []
            for a, b in pieces:
                if runs and _turn(runs[-1][-1], (a, b)) <= self.c.smooth_turn_deg:
                    runs[-1].append((a, b))
                else:
                    runs.append([(a, b)])
            for run in runs:
                d.runs += 1
                to += [_Seg(a, b, layer, ref, group, d.runs, len(run) > 1, blocks, axis and not closed, fill, ring, filled, self.inserts) for a, b in run]

    def axis(self, e) -> bool:
        name = e.dxf.get("linetype", "BYLAYER").upper()
        if name == "BYLAYER" and self.doc.layers.has_entry(layer := e.dxf.get("layer", "0")):
            name = self.doc.layers.get(layer).dxf.get("linetype", "").upper()
        return any(fnmatchcase(name, p) for p in self.c.axis_linetypes)

    def arc(self, d: _Drawing, e, layer, ref, group) -> None:
        true = e.dxftype() == "ARC"
        circular = true or math.isclose(abs(e.dxf.ratio), 1.0, abs_tol=self.s.block_rel_tolerance)
        turn = (e.dxf.end_angle - e.dxf.start_angle if true else math.degrees(e.dxf.end_param - e.dxf.start_param)) % 360
        centre = self.mm(e.ocs().to_wcs(e.dxf.center) if true else e.dxf.center)
        ends = self.mm(e.start_point), self.mm(e.end_point)
        mid = self.mm(next(iter(e.vertices([e.dxf.start_angle + turn / 2 if true else e.dxf.start_param + math.radians(turn / 2)]))))
        r = math.dist(centre, ends[0])
        (lo, hi), (small, large) = self.s.block_swing_span_deg, self.c.swing_radius_mm
        usual = circular and lo <= turn <= hi and small <= r <= large
        (lo, hi), (small, large) = self.c.loose_swing_span_deg, self.c.loose_swing_radius_mm
        kind = self.role(layer) or d.group_kind.get(group)
        if usual or lo <= turn <= hi and small <= r <= large and kind != "wall":
            d.swings.append(_Swing(centre, ends, mid, r, kind if kind != "wall" else None, ref, group, not usual))
        self.path(d, e, layer, ref, group, to=d.arcs if usual else None)

    def dimension(self, d: _Drawing, e, ref) -> None:
        if e.dimtype & 7 not in (0, 1) or not (e.dxf.hasattr("defpoint2") and e.dxf.hasattr("defpoint3")):
            return
        a, b = e.dxf.defpoint2, e.dxf.defpoint3
        length = math.dist((a.x, a.y), (b.x, b.y))
        if e.dimtype & 7 == 0:  # measured along its own direction only
            t = math.radians(e.dxf.get("angle", 0))
            length = abs((b.x - a.x) * math.cos(t) + (b.y - a.y) * math.sin(t))
        text = e.dxf.get("text", "")
        if not text or "<>" in text:  # what the CAD program wrote when it drew the dimension
            block = self.doc.blocks.get(e.dxf.get("geometry", "") or "")
            shown = [x.plain_text() for x in block.query("TEXT MTEXT")] if block is not None else []
            text = shown[0] if len(shown) == 1 else ""
        text = fast_plain_mtext(text)
        if text and length > 0:
            d.dims.append((length, text, self.mm(((a.x + b.x) / 2, (a.y + b.y) / 2)), ref))

    # ---- the user's own edits and other context ----------------------------------------------------------------------
    def edit_zones(self) -> None:
        """Where the user changed the model: a difference there is their decision, not a reading error. Only the place and
        the property they changed; the rest of the same wall or opening is still compared."""
        def zone(x, t=None):
            return LineString([x.start, x.end]).buffer((t or getattr(x, "thickness", self.t)) / 2 + self.tol, cap_style="square")

        made, gone, shaped = [], [], []  # built by the user; taken away by them; walls with another thickness or length
        for e in self.edits.values():
            old = getattr(e, "target", None)
            if e.op == "add_wall":
                made.append(zone(e))
            elif e.op in ("remove_wall", "remove_opening"):
                gone.append(zone(old))
            elif e.op in ("set_wall", "set_opening"):
                before, after = zone(old), zone(e)
                # beside a moved door the wall is closed now, up to its new edge
                gone.append(before.difference(after if e.op == "set_wall" else LineString([e.start, e.end]).buffer(self.t + self.tol, cap_style="flat")))
                if e.op == "set_wall":
                    shaped.append(after)
                    aside = max(abs(_rel(old.start, old.end, p)[1])
                                for p in (e.start, e.end))
                    made.append(after if aside > self.c.outline_tol_mm else after.difference(before))
        self.gone, self.made = unary_union(gone), unary_union(made)
        self.shaped = unary_union(shaped)
        self.own: dict[int, list[Span]] = {}  # the stretches of a wall that the user drew
        self.was: dict[int, float] = {}  # the thickness a wall had before the user changed it
        for i, w in enumerate(self.walls):
            ops = [self.edits[r.entity_handle] for r in w.refs if r.format == "edit" and r.entity_handle in self.edits]
            if any(e.op in ("add_wall", "set_wall") for e in ops):
                hit = LineString([w.at(0), w.at(w.length)]).intersection(self.made)
                self.own[i] = _merge(tuple(sorted(w.to(q)[0] for q in (g.coords[0], g.coords[-1]))) for g in _lines(hit))
            for e in ops:
                if e.op == "set_wall":
                    self.was[i] = self.history(e)[-1].target.thickness
            whole = sum(b - a for a, b in _minus((0.0, w.length), self.own.get(i, []))) <= self.c.bare_mm
            self.walls[i] = replace(w, edited=whole)

    def history(self, op) -> list:
        """An edit and the earlier ones whose result it changed, newest first."""
        out, ids = [op], list(self.edits)
        for e in (self.edits[n] for n in reversed(ids[:ids.index(op.id)])):
            old = getattr(out[-1], "target", None)
            if old and e.op == op.op and (e.start, e.end) == (old.start, old.end):
                out.append(e)
        return out

    def undone(self) -> list[tuple[_Wall, Span, str]]:
        """The openings that the user moved, changed or took away, as they were: a piece of wall, the stretch on it, the kind."""
        return [(_Wall("", e.start, ((e.end[0] - e.start[0]) / n, (e.end[1] - e.start[1]) / n), n, self.t, True, ()), (0.0, n), e.kind)
                for op in self.edits.values() if op.op in ("remove_opening", "set_opening")
                for e in (op.target,) if (n := math.dist(e.start, e.end)) > 0]

    def excuse(self, p: Pt) -> bool:
        return self.gone.intersects(Point(p)) or self.made.intersects(Point(p))

    def users(self, i: int, s: float) -> bool:
        """Whether the user drew wall `i` at `s`, or took away what stood there."""
        return any(a <= s <= b for a, b in self.own.get(i, [])) or self.gone.intersects(Point(self.walls[i].at(s)))

    def trust_notes(self) -> None:
        names = sorted({s.ref.layer for s in self.wall_segs})
        if self.read_by_shape and not all(says_wall(n, self.s) for n in names or [""]):
            self.add("walls_read_by_shape", "No layer name says which lines are walls, so they were recognised by their shape, "
                     f"on: {', '.join(names)}. Compare the walls with your drawing.", None, [s.ref for s in self.wall_segs])
        for kind, group in sorted(_grouped(self.d.unread, lambda u: u[0]).items()):
            what = "a linked file that is missing" if kind == "XREF" else f"{kind.lower()} objects that could not be read"
            self.add("unread_objects", f"The drawing holds {what} ({len(group)}). Anything they show is not in the model.",
                     group[0][1], [u[2] for u in group])
        for layer, refs in sorted(self.d.hidden.items()):
            self.add("hidden_layer_used", f"Objects on \"{layer}\" are hidden in the drawing but were read ({len(refs)}). "
                     "Check that they belong to this plan.", None, refs)

    def notes(self) -> None:
        """The doubts of the reader that the check cannot settle, last: what a finding already points at is not said twice."""
        def own(i: Issue) -> bool:  # the door of a wall the user took away
            return i.code == "edit_opening_removed" and any(
                r.entity_handle in self.edits and self.edits[r.entity_handle].op == "remove_wall" for r in i.sources)

        inside = {s.ref.entity_handle for s in self.d.segs if self.fitted.covers(LineString([s.a, s.b]))} | self.matched

        steps = {s.ref.entity_handle for s in self.treads([s for s in self.d.segs if self.steps.covers(LineString([s.a, s.b]))])}

        sure = {r.entity_handle for r in self.told} | {r.entity_handle for n in self.right for r in self.openings[n][2].sources}
        lines = _grouped(self.wall_segs, lambda s: s.ref.entity_handle)
        whole = [w.body(self.tol) for w in self.walls if w.length >= self.c.opening_min_mm]

        def pier(i: Issue) -> bool:
            """Whether short lines beside an opening are the end of a wall that is built up to them, not a pier on its own."""
            short = [LineString([s.a, s.b]) for r in i.sources for s in lines.get(r.entity_handle, ()) if s.length < self.c.opening_min_mm]
            return bool(short) and all(self.body.boundary.distance(s) <= self.tol and any(b.intersects(s) for b in whole) for s in short)

        def closed(i: Issue) -> bool:
            """Whether every wall of a note about a loose end is drawn closed there, with no wall ahead that it should meet."""
            walls = [w for w in self.walls if set(w.refs) & set(i.sources)]
            for w in walls:
                for s, way in ((0.0, -1), (w.length, 1)):
                    past = w.at(s + way * self.c.near_tols * self.tol)
                    if self.body.covers(Point(past)):
                        continue  # joined
                    cap = sum(b - a for a, b in self.along(w.at(s, -w.t / 2), w.at(s, w.t / 2), self.tol))
                    if cap < self.c.single_line_ratio * w.t or LineString([past, w.at(s + way * self.c.door_gap_mm)]).buffer(
                            w.t, cap_style="flat").intersects(self.body):
                        return False
            return bool(walls)

        def settled(i: Issue) -> bool:  # about a mark that the check itself matched with an opening of the model
            if i.code == "opening_from_symbol":
                return len(self.right) == len(self.openings) or bool(i.sources) and sure.issuperset(r.entity_handle for r in i.sources)
            if i.code == "short_cross_pair_unexplained":
                return pier(i)
            if i.code == "room_outline_open":
                return closed(i) and not any(f.code.startswith(("room", "space")) for f in self.findings)
            if i.code == "slab_hole_without_floor":  # the same as a floor that the check misses itself
                return any(f.code == "floor_missing" for f in self.findings)
            marks = [r.entity_handle for r in i.sources if self.role(r.layer or "") != "wall"]
            if i.code == "stair_direction_ambiguous":  # its own steps were taken for arrows
                return len(i.sources) > self.c.treads_min and steps.issuperset(r.entity_handle for r in i.sources[1:])
            if i.code == "opening_symbol_unplaced":  # the door of a cupboard, away from every wall
                return bool(i.sources) and all(self.layer_kind((r.layer or "").upper()) == "thing" for r in i.sources) and not any(
                    s.ref in i.sources and self.built.distance(LineString([s.a, s.b])) <= self.tol for s in (*self.d.segs, *self.d.arcs))
            return i.code in self.c.opening_mark_notes and bool(marks) and inside.issuperset(marks)

        doubts = [i for i in self.issues if i.severity == "blocking" or not (i.code in self.c.harmless_notes or own(i) or settled(i))]
        spots: dict[str | None, Pt] = {}
        for ref, at in [(s.ref, _on(s.a, s.b, s.length / 2)) for s in (*self.d.segs, *self.d.arcs)] + [(t.ref, t.at) for t in self.d.texts]:
            spots.setdefault(ref.entity_handle, at)
        told = {r.entity_handle for r in self.told}
        for group in _grouped(doubts, lambda i: i.code).values():
            group = [i for i in group if i.severity == "blocking" or not i.sources or any(r.entity_handle not in told for r in i.sources)]
            if not group:
                continue
            more = f" ({len(group)} notes like this)" if len(group) > 1 else ""
            refs = [r for i in group for r in i.sources]
            self.add("reader_note", group[0].message + more, next((spots[r.entity_handle] for r in refs if r.entity_handle in spots), None), refs)

    # ---- 1. drawn but not built --------------------------------------------------------------------------------------
    def not_built(self) -> None:
        zones = [p.buffer(self.tol, join_style="mitre") for p, _ in self.solids if p.is_valid]
        self.built = unary_union([*zones, self.gone])
        columns = [s for s in self.d.segs if s.layer in self.s.column_layers and self.role(s.layer) != "wall"]
        # what may prove a built solid; an arc like a door's is proof too, but alone it is no sign of a wall
        posts = [Polygon(c.polygon).buffer(self.tol) for c in self.floor.columns if c.polygon]
        columns += [s for s in self.d.segs if s.layer not in self.s.column_layers and self.role(s.layer) != "wall"
                    and any(p.covers(LineString([s.a, s.b])) for p in posts)]  # the posts of a veranda, drawn on its layer
        self.proof = self.wall_segs + columns + [
            s for s in self.d.arcs if self.role(s.layer) == "wall" or s.layer in self.s.column_layers]
        self.proof_tree = STRtree([LineString([s.a, s.b]) for s in self.proof])
        f = self.floor
        self.steps = unary_union([Polygon(x.polygon).buffer(self.t) for x in (*f.stairs, *f.ramps, *f.balconies)])
        rows = self.outside([s for s in self.treads(self.outside(self.wall_segs + columns, self.built))], self.steps)
        for near in _clusters([LineString([s.a, s.b]) for s in rows], self.s.tread_spacing_mm[1]):
            s = rows[near[len(near) // 2]]
            self.add("steps_not_built", f"{len(near)} wall lines at equal steps are not in the model. They may be walls or a stair.",
                     _on(s.a, s.b, s.length / 2), [rows[i].ref for i in near])
        for parts in self.stray(self.wall_segs + columns):
            total = sum(p.length for p in parts)
            longest = max(parts, key=lambda p: p.length)
            self.add("drawn_not_built", f"Wall lines in the drawing are not part of a wall in the model ({len(parts)} "
                     f"line{'s' if len(parts) > 1 else ''}, {total / 1000:.1f} m).", _on(longest.a, longest.b, longest.length / 2),
                     [p.ref for p in parts])

    def outside(self, segs: Sequence[_Seg], solid) -> list[_Seg]:
        """The parts of `segs` that lie outside `solid`."""
        ready, out = prep(solid), []
        for i, s in enumerate(segs):
            if i % self.c.tick_every == 0:
                self.tick()
            line = LineString([s.a, s.b])
            if not ready.intersects(line):
                out.append(s)
            elif not ready.covers(line):
                out += [replace(s, a=g.coords[0], b=g.coords[-1]) for g in _lines(line.difference(solid)) if g.length > self.tol]
        return out

    def stray(self, segs: Sequence[_Seg]) -> list[list[_Seg]]:
        """The parts of `segs` that belong to nothing that was built, in groups of one place each."""
        missing = self.not_treads(self.outside(segs, self.built))
        groups = _near([LineString([p.a, p.b]).bounds for p in missing], self.c.group_mm, self.c.group_max_mm)
        parts = [[missing[i] for i in g] for g in groups]
        return [g for g in parts if sum(p.length for p in g) >= self.c.stub_mm]  # less is an overshoot of the pen

    def not_treads(self, segs: list[_Seg]) -> list[_Seg]:
        """`segs` without the steps of a stair, which are one finding of their own."""
        steps = {id(s) for s in self.treads(segs)}
        return [s for s in segs if id(s) not in steps]

    def treads(self, segs: list[_Seg]) -> list[_Seg]:
        """At least four lines of one length, side by side at equal steps."""
        if len(segs) < self.c.treads_min:
            return []
        lo, hi = self.s.tread_spacing_mm
        steps: set[int] = set()
        tree, ends = STRtree([LineString([s.a, s.b]) for s in segs]), _ends(segs)
        for i, s in enumerate(segs):
            if i % self.c.tick_every == 0:
                self.tick()
            if i in steps or s.length <= self.c.opening_mm[0]:
                continue
            tol = self.s.block_rel_tolerance * lo
            row = {0.0: i}  # how far sideways: line
            near = _beside(tree, line := tree.geometries[i], self.c.treads_min * hi)
            along, side = _across(s.a, s.b, ends[near])
            ok = (near != i) & (abs(along.min(axis=1)) <= tol) & (abs(along.max(axis=1) - s.length) <= tol) & (abs(side[:, 0] - side[:, 1]) <= tol)
            ok[ok] = dwithin(tree.geometries[near[ok]], line, self.c.treads_min * hi)
            row.update(zip((side[ok].sum(axis=1) / 2).tolist(), near[ok].tolist(), strict=True))
            lines, order = np.array(list(row.values())), np.argsort(at := np.array(list(row)))
            step, at, found = at[(at >= lo) & (at <= hi)], at[order], []
            while len(step):  # all steps at once: of the lines one step further, the first of the row
                want = (len(found) + 1) * step
                p, q = np.searchsorted(at, want - tol), np.searchsorted(at, want + tol, "right")
                p += want - at[np.minimum(p, len(at) - 1)] > tol  # the sums above are rounded, the difference is not
                q -= at[q - 1] - want > tol
                step, p, q = step[go := q > p], p[go], q[go]
                first = np.minimum.reduceat(np.append(order, len(at)), np.column_stack([p, q]).ravel())[::2] if len(p) else p
                found = [*(f[go] for f in found), lines[first]]
                if len(found) >= self.c.treads_min - 1:
                    steps.update([i] * len(step), *(f.tolist() for f in found))
        return [segs[i] for i in sorted(steps)]

    def flights(self) -> None:
        """Every stair and ramp stands on its drawn outline, has the drawn steps and climbs the way its arrow points."""
        tree = STRtree([LineString([s.a, s.b]) for s in self.d.segs])
        for x in (*self.floor.stairs, *self.floor.ramps):
            if getattr(x, "roof_id", None) or any(r.format == "edit" for r in x.sources):
                continue  # not from the drawing: the reader or the user added it
            pts, at = [tuple(p) for p in x.polygon], Polygon(x.polygon).centroid.coords[0]
            what = "stair" if x.type == "stair" else "ramp"
            inside = [self.d.segs[i] for i in tree.query(Polygon(pts).buffer(self.tol), predicate="contains")]
            for a, b in pairwise([*pts, pts[0]]):
                spans = [(min(p, q), max(p, q)) for s in inside for (p, u), (q, v) in [(_rel(a, b, s.a), _rel(a, b, s.b))]
                         if max(abs(u), abs(v)) <= self.tol]
                if sum(q - p for p, q in _merge(spans)) < self.c.half_ratio * math.dist(a, b):
                    self.add("stair_not_drawn", f"The {what} in the model is not where the drawing shows one, or not of that size.", at, x.sources)
                    break
            if x.direction is None:
                continue
            turn = math.radians(x.turn + {"+x": 0, "+y": 90, "-x": 180, "-y": 270}[x.direction])
            up = math.cos(turn), math.sin(turn)
            foot = min(pts, key=lambda p: p[0] * up[0] + p[1] * up[1])
            top = foot[0] + up[0], foot[1] + up[1]
            if (way := self.arrow_way(x, inside)) is not None and way[0] * up[0] + way[1] * up[1] < 0:
                self.add("stair_direction_differs", f"The arrow of the drawing points the other way than the {what} in the model climbs.", at, x.sources)
            if getattr(x, "riser_count", None) is None:
                continue
            ends = [_rel(foot, top, p) for p in pts]
            long, wide = max(p for p, _ in ends), max(q for _, q in ends) - min(q for _, q in ends)
            rows = sorted((p + q) / 2 for s in inside for (p, u), (q, v) in [(_rel(foot, top, s.a), _rel(foot, top, s.b))]
                          if abs(p - q) <= self.c.symbol_gap_mm and abs(u - v) >= self.c.half_ratio * wide)
            lo, hi = self.s.tread_spacing_mm
            apart = [q - p for p, q in pairwise(rows)]
            gaps = [g for g in apart if lo <= g <= hi]
            if len(gaps) < self.c.treads_min - 1:
                gaps = apart  # lines at even distances are steps, also when the steps are of an odd size
                if len(gaps) < self.c.treads_min - 1 or max(gaps) - min(gaps) > 2 * self.tol:
                    continue  # no steps are drawn
            drawn, built = round(long / median(gaps)), x.riser_count - 1
            if abs(drawn - built) > 1:  # the last step may be the floor above or a line of its own
                self.add("stair_steps_differ", f"The drawing shows a stair of about {drawn} steps, the model has {built}. Check the "
                         "ceiling height and the stair rise.", at, x.sources)

    def arrow_way(self, x, inside: Sequence[_Seg]) -> Pt | None:
        """The way up that the head of a stair's arrow shows: two short strokes that lean back from one end of its line."""
        drawn, zone = {r.entity_handle for r in x.sources[1:]}, Polygon(x.polygon)
        said = {w for t in self.d.texts if zone.covers(Point(t.at)) for w in _words(t.text.upper())}
        if said & set(self.c.down_words) and said & set(self.c.up_words):
            return None
        for s in (s for s in inside if s.ref.entity_handle in drawn):
            heads = []
            for tail, tip in ((s.a, s.b), (s.b, s.a)):
                sides = set()
                for o in inside:
                    for near, far in ((o.a, o.b), (o.b, o.a)):
                        if o is not s and math.dist(near, tip) <= self.c.symbol_gap_mm and o.length <= self.c.half_ratio * s.length:
                            along, side = _rel(tip, tail, far)
                            if abs(side) > self.c.outline_tol_mm and along >= abs(side) / 2:
                                sides.add(side > 0)
                heads += [(tail, tip)] if len(sides) == 2 else []
            if len(heads) == 1:
                (a, b), = heads
                down = bool(said & set(self.c.down_words))
                return (a[0] - b[0], a[1] - b[1]) if down else (b[0] - a[0], b[1] - a[1])
        return None

    # ---- 2. built but not drawn --------------------------------------------------------------------------------------
    def along(self, a: Pt, b: Pt, tol: float, proof: bool = False) -> list[Span]:
        """The stretches of the line a-b that wall lines of the drawing run along (`proof`: or lines of columns)."""
        segs, tree = (self.proof, self.proof_tree) if proof else (self.wall_segs, self.seg_tree)
        out = []
        for i in sorted(int(n) for n in tree.query(LineString([a, b]), predicate="dwithin", distance=tol)):
            (p, vp), (q, vq) = _rel(a, b, segs[i].a), _rel(a, b, segs[i].b)
            # of a piece of a curve, which turns away from its neighbours, all that is near enough counts
            if abs(p - q) > abs(vp - vq) if segs[i].curved else (
                    abs(p - q) > self.tol and abs(vp - vq) <= max(tol, self.c.parallel_ratio * abs(p - q))):
                # only the part of a slightly turned line that is near enough
                lo, hi = 0.0, 1.0
                if abs(vq - vp) > 1e-9:
                    x, y = sorted(((-tol - vp) / (vq - vp), (tol - vp) / (vq - vp)))
                    lo, hi = max(lo, x), min(hi, y)
                elif abs(vp) > tol:
                    continue
                if hi > lo:
                    out.append(tuple(sorted((p + lo * (q - p), p + hi * (q - p)))))
        return _merge(out, self.tol)

    def face(self, w: _Wall, v: float, tol: float) -> list[Span]:
        """`along` for the line at distance `v` from the centreline of `w`."""
        return self.along(w.at(0, v), w.at(w.length, v), tol)

    def place_openings(self) -> None:
        index = {w.id: i for i, w in enumerate(self.walls)}
        self.openings: list[tuple[int, Span, object]] = []
        for o in self.floor.openings:
            if (i := index.get(o.wall_id)) is None:
                self.add("opening_without_wall", f"The model has {_a(o.kind)} that is in none of its walls.", o.span.start, o.sources)
            else:
                a, b = sorted(self.walls[i].to(p)[0] for p in (o.span.start, o.span.end))
                self.openings.append((i, (a, b), o))
        self.fitted = unary_union([self.opening_zone(self.walls[i], span, o.kind) for i, span, o in self.openings])

    def crossed(self, i: int) -> list[Span]:
        """Where junctions, columns and other walls take over the faces of wall `i`."""
        w = self.walls[i]
        axis, out = w.body(self.tol), []
        others = [Polygon(j.polygon).buffer(self.tol) for j in self.floor.junctions if w.id in j.wall_ids]
        others += [self.walls[n].body(self.tol) for n in sorted(int(n) for n in self.wall_tree.query(
            axis, predicate="dwithin", distance=self.c.near_tols * self.tol)) if n != i]
        for p in others:
            if p.intersects(axis) and not (hit := p.intersection(axis)).is_empty and hit.area > 0:
                s = [w.to(q)[0] for g in getattr(hit, "geoms", [hit]) if g.geom_type == "Polygon" for q in g.exterior.coords]
                if s:
                    out.append((min(s) - self.tol, max(s) + self.tol))
        return out

    def not_drawn(self) -> None:
        """The outline of everything solid must lie on drawn lines, whatever wall, corner or column a part of it belongs to."""
        self.guessed: list[_Wall] = []
        free = [Polygon([w.at(a, -h), w.at(b, -h), w.at(b, h), w.at(a, h)]) for n, (a, b), _ in self.openings
                for w in (self.walls[n],) for h in (w.t / 2 + self.wall_tol(w.t),)]
        # many drawings leave the end of a wall open; a wall that is too long shows on its faces
        free += [LineString([w.at(s, -w.t / 2), w.at(s, w.t / 2)]).buffer(self.tol, cap_style="square")
                 for w in self.walls for s in (0.0, w.length)]
        free = unary_union([*free, self.gone, self.made, self.shaped])
        faces: dict[int, list[Span]] = {}
        bare: dict[int, list[Span]] = {}
        other: list[LineString] = []
        for g in _polygons(self.body):
            for ring in (g.exterior, *g.interiors):
                self.tick()
                self.bare_parts(list(pairwise(ring.coords)), free, faces, bare, other)
        for i, w in enumerate(self.walls):
            if w.edited:
                continue
            opened = [s for n, s, _ in self.openings if n == i]
            if i in self.was:  # the drawing has it as it was before the user's change
                t = self.was[i]
                sides = [self.face(w, v, self.wall_tol(t)) for v in (t / 2, -t / 2)]
                solid = _minus((0.0, w.length), [*self.crossed(i), *opened, *self.own.get(i, [])])
                bare[i] = [p for s in solid for f in sides for p in _minus(s, f) if p[1] - p[0] > self.c.bare_mm]
            seen = [p for s in _merge(faces.get(i, [])) for p in _minus(s, opened)]
            spans = _merge(bare.get(i, []), self.s.tolerance_mm)
            axis = self.face(w, 0.0, self.wall_tol(w.t)) if spans else []
            most = self.c.single_line_ratio
            if spans and all(sum(_overlap(p, a) for a in axis) >= most * (p[1] - p[0]) for p in spans) and sum(
                    b - a for a, b in spans) > most * sum(b - a for a, b in seen):
                if i in self.was:
                    continue  # one line, and the user gave its thickness
                self.guessed.append(w)  # a wall drawn as one line: there, but its thickness is not in the drawing
                continue
            for a, b in spans:
                self.add("built_not_drawn", f"{(b - a) / 1000:.2f} m of a wall in the model has no wall lines on both sides "
                         "in the drawing.", w.at((a + b) / 2), w.refs)
        single = [w.body(self.tol) for w in self.guessed]
        other = [x for x in other if not any(p.intersects(x) for p in single)]  # the corner of a wall drawn as one line
        # two walls whose drawn faces stop short of their common corner: the model may fill it, and no more than it
        widest = max((w.t for w in self.walls), default=0.0)
        ends = [Polygon([w.at(s, v * (w.t / 2 + self.tol)) for s, v in (
            (-widest - self.tol, -1), (w.length + widest + self.tol, -1), (w.length + widest + self.tol, 1), (-widest - self.tol, 1))])
            for w in self.walls]
        other = [x for x in other if sum(p.covers(x) for p in ends) < 2]
        for near in _near([x.bounds for x in other], self.c.group_mm, self.c.group_max_mm):
            x = max((other[n] for n in near), key=lambda x: x.length)
            at = x.interpolate(0.5, normalized=True)
            self.add("built_not_drawn", f"{sum(other[n].length for n in near) / 1000:.2f} m of the outline of a column or a wall "
                     "corner in the model is not in the drawing.", at.coords[0], min(self.solids, key=lambda s: s[0].distance(at))[1])
        for i, w in enumerate(self.walls):
            self.tick()
            if not w.edited:
                self.opening_edges(i)
        if guessed := self.guessed:
            self.add("wall_thickness_assumed", f"{len(guessed)} wall{'s are' if len(guessed) > 1 else ' is'} drawn as one line, "
                     "so the thickness is assumed.", guessed[0].at(guessed[0].length / 2), [r for w in guessed for r in w.refs])
        self.walls_twice()

    def bare_parts(self, edges: list[tuple[Pt, Pt]], free, faces, bare, other) -> None:
        """Of one closed outline, what no drawn line runs along: by wall in `bare`, the rest in `other`."""
        start, spans, owners = 0.0, [], []
        for a, b in edges:
            n, mine = math.dist(a, b), []
            for i in sorted(int(x) for x in self.wall_tree.query(LineString([a, b]), predicate="dwithin", distance=self.tol)):
                w = self.walls[i]
                (sa, va), (sb, vb) = w.to(a), w.to(b)
                near = self.wall_tol(w.t)
                if abs(sa - sb) <= abs(va - vb) or max(abs(abs(v) - w.t / 2) for v in (va, vb)) > near:
                    continue
                lo, hi = sorted(min(max((s - sa) / (sb - sa), 0.0), 1.0) * n for s in (0.0, w.length))
                if hi > lo:
                    mine.append((i, (lo, hi)))
                    faces.setdefault(i, []).append(tuple(sorted(sa + x / n * (sb - sa) for x in (lo, hi))))
            owners.append(mine)
            drawn = [(max(p, lo), min(q, hi)) for i, (lo, hi) in mine
                     for p, q in self.along(a, b, self.wall_tol(self.walls[i].t), True) if min(q, hi) > max(p, lo)]
            rest = _minus((0.0, n), [p for _, p in mine])
            if rest:
                drawn += [(max(p, lo), min(q, hi)) for lo, hi in rest for p, q in self.along(a, b, self.tol, True)
                          if min(q, hi) > max(p, lo)]
            for p in _minus((0.0, n), drawn):
                for g in _lines(LineString([_on(a, b, p[0]), _on(a, b, p[1])]).difference(free)):
                    spans.append(tuple(start + math.dist(a, q) for q in (g.coords[0], g.coords[-1])))
            start += n
        # measured along the whole outline, so that a curve of short pieces is not a row of pen gaps
        spans = [p for p in _merge(spans, self.s.tolerance_mm) if p[1] - p[0] > self.c.bare_mm]
        start = 0.0
        for (a, b), mine in zip(edges, owners, strict=True):
            n = math.dist(a, b)
            for p in ((max(0.0, x - start), min(n, y - start)) for x, y in spans if x < start + n and y > start):
                for i, q in mine:
                    if (lo := max(p[0], q[0])) < (hi := min(p[1], q[1])):
                        bare.setdefault(i, []).append(tuple(sorted(self.walls[i].to(_on(a, b, x))[0] for x in (lo, hi))))
                other += [LineString([_on(a, b, x), _on(a, b, y)]) for x, y in _minus(p, [q for _, q in mine])]
            start += n

    def opening_edges(self, i: int) -> None:
        w = self.walls[i]
        t = self.was.get(i, w.t)
        tol = self.wall_tol(t)
        faces = [self.face(w, v, tol) for v in (t / 2, -t / 2)]
        for span, o in ((s, o) for n, s, o in self.openings if n == i):
            # wall lines that run into an opening from one side: it is wider than the gap in the drawing
            mid = (span[0] + self.c.near_tols * tol, span[1] - self.c.near_tols * tol)
            for f in faces:
                drawn = sum(_overlap(mid, p) for p in f)
                if self.c.bare_mm < drawn < mid[1] - mid[0] - self.c.bare_mm and "place" not in self.edited(o, i, sum(span) / 2):
                    self.add("opening_edge_differs", f"This {o.kind} is not as wide as the gap in the drawing.",
                             w.at(sum(span) / 2), o.sources)
                    break
            else:
                self.jamb_ends(w, span, o, faces, i)

    def jamb_ends(self, w: _Wall, span: Span, o, faces: list[list[Span]], i: int) -> None:
        """Where both faces stop at the same two places around an opening, the drawing says exactly how wide it is."""
        mid = sum(span) / 2
        if self.edited(o, i, mid) or not (gap := self.gap(w, faces, mid)):
            return
        off = [abs(p - q) for p, q in zip(gap, span, strict=True)]
        if self.c.jamb_tol_mm < max(off) <= self.c.opening_tol_mm:
            self.add("opening_edge_differs", f"This {o.kind} is not as wide as the gap in the drawing.", w.at(mid), o.sources)

    def gap(self, w: _Wall, faces: list[list[Span]], s: float) -> Span | None:
        """The gap around `s` where both faces of a wall stop at the same two places."""
        gaps = [next((g for g in _minus((0.0, w.length), f) if g[0] < s < g[1]), None) for f in faces]
        return None if None in gaps or any(abs(p - q) > self.c.jamb_tol_mm for p, q in zip(*gaps, strict=True)) else gaps[0]

    def is_gap(self, i: int, span: Span) -> bool:
        """Whether the wall lines of the drawing leave just this stretch of wall `i` open."""
        w = self.walls[i]
        gap = self.gap(w, [self.face(w, v, self.wall_tol(w.t)) for v in (w.t / 2, -w.t / 2)], sum(span) / 2)
        return gap is not None and max(abs(p - q) for p, q in zip(gap, span, strict=True)) <= self.c.jamb_tol_mm

    def walls_twice(self) -> None:
        for i, w in enumerate(self.walls):
            body = w.body()
            for n in sorted(int(n) for n in self.wall_tree.query(body, predicate="intersects")):
                x = self.walls[n]
                if n > i and not w.edited and not x.edited and body.intersection(x.body()).area >= self.c.same_wall_ratio * min(
                        body.area, x.body().area):
                    small = min(w, x, key=lambda q: q.length)
                    self.add("wall_twice", "Two walls of the model stand in the same place.", small.at(small.length / 2), w.refs + x.refs)

    def closed_stretches(self) -> None:
        for i, w in enumerate(self.walls):
            self.tick()
            if not w.edited:
                self.cross_lines(i, _minus((0.0, w.length), [*self.crossed(i), *(s for n, s, _ in self.openings if n == i),
                                                             *self.own.get(i, [])]))

    def cross_lines(self, i: int, solid: list[Span]) -> None:
        """Lines drawn straight across a wall that is solid in the model: the ends of a door or window, usually."""
        w, at, refs = self.walls[i], [], []
        for n in sorted(int(n) for n in self.seg_tree.query(w.body(), predicate="intersects")):
            s = self.wall_segs[n]
            (a, va), (b, vb) = w.to(s.a), w.to(s.b)
            mid = (a + b) / 2
            if abs(a - b) <= self.tol and min(va, vb) <= self.tol - w.t / 2 and max(va, vb) >= w.t / 2 - self.tol and (
                    any(p[0] + self.c.near_tols * self.tol < mid < p[1] - self.c.near_tols * self.tol for p in solid)
                    # at its very end: a closed piece of a longer wall, not the edge of a gap that is open from there on
                    or any(p[0] - self.c.near_tols * self.tol <= mid <= p[1] + self.c.near_tols * self.tol for p in solid) and self.runs_on(w, mid)) and not any(
                    math.dist(w.at(mid), q) <= self.c.symbol_gap_mm for q in self.frame_ends):  # the jamb of an opening that is there
                at.append(mid)
                refs.append(s.ref)
        places = [p for p in _merge([(a, a) for a in at], self.c.symbol_gap_mm) if not self.users(i, p[0])]
        if places:
            self.add("closed_stretch_in_wall", f"The drawing has {len(places)} line{'s' if len(places) > 1 else ''} across this wall. "
                     "A door or window may be missing here.", w.at((places[0][0] + places[-1][1]) / 2), refs)

    def runs_on(self, w: _Wall, s: float) -> bool:
        """Whether the wall ends at `s` while both its faces are drawn further: a closed piece of a longer wall."""
        if min(abs(s), abs(s - w.length)) > self.c.near_tols * self.tol:
            return False
        beyond = self.c.beyond_tols * self.tol
        probe = -beyond if s < w.length / 2 else w.length + beyond
        for v in (w.t / 2, -w.t / 2):
            p = w.at(probe, v)
            near = (self.wall_segs[int(n)] for n in self.seg_tree.query(Point(p), predicate="dwithin", distance=self.tol))
            if not any(abs(w.to(x.a)[1] - w.to(x.b)[1]) <= self.tol < abs(w.to(x.a)[0] - w.to(x.b)[0]) for x in near):
                return False
        return True

    # ---- 3. openings by symbol ---------------------------------------------------------------------------------------
    def edited(self, o, i: int, s: float) -> set[str]:
        """What the user decided about an opening at `s` of wall `i`: its kind, its place, its swing."""
        ops = [e for r in o.sources if r.format == "edit" and r.entity_handle in self.edits for e in self.history(self.edits[r.entity_handle])]
        if any(e.op == "add_opening" for e in ops) or any(a <= s <= b for a, b in self.own.get(i, [])):
            return {"kind", "place", "swing"}
        ops = [e for e in ops if e.op == "set_opening"]
        return ({"kind"} if any(e.kind != e.target.kind for e in ops) else set()) | (
            {"place"} if any(max(math.dist(e.start, e.target.start), math.dist(e.end, e.target.end)) > self.c.outline_tol_mm for e in ops)
            else set()) | ({"swing"} if any(e.swing for e in ops) else set())

    def on_walls(self, a: Pt, b: Pt, reach: float, inside: bool = False) -> list[tuple[int, Span, float]]:
        """Walls the line a-b runs along, nearest first: (wall, stretch, distance from the wall's body)."""
        out = []
        thinner = max((t - self.walls[i].t for i, t in self.was.items()), default=0.0)  # by the user; the drawing has the old faces
        for i in sorted(int(n) for n in self.wall_tree.query(
                LineString([a, b]), predicate="dwithin", distance=reach + self.tol + max(0.0, thinner) / 2)):
            w = self.walls[i]
            was = self.was.get(i, w.t)
            half = (was if inside else max(w.t, was)) / 2  # in a wall made thicker the old faces are no glass
            (sa, va), (sb, vb) = w.to(a), w.to(b)
            if abs(va - vb) > self.c.turned_ratio * abs(sa - sb):
                continue
            v = abs(va + vb) / 2
            if v > (half - self.tol if inside else half + reach):
                continue
            out.append((i, tuple(sorted((sa, sb))), max(0.0, v - half) + v * 1e-6))
        # of pieces of one wall in a row, the piece that the line is beside
        return sorted(out, key=lambda x: (round(x[2]), x[1][1] - x[1][0] - _overlap(x[1], (0.0, self.walls[x[0]].length)), x[2], x[0]))

    def swing_symbols(self) -> list[_Symbol]:
        out, used = [], set()
        reads = []
        self.turned_leaves: set[int] = set()  # the lines of leaves that stand open past a right angle or short of it
        self.d.swings = [s for s in self.d.swings if not s.loose or self.has_leaf(s)]
        for s in self.d.swings:
            self.tick()
            places = []
            for end in s.ends:
                if hits := self.on_walls(s.centre, end, self.c.swing_reach_ratio * self.t):
                    n, span, away = hits[0]
                    # of two readings, the stretch that wall lines already close is the less likely one
                    closed = sum(_overlap(span, f) for f in self.face(self.walls[n], self.walls[n].t / 2, self.tol))
                    places.append((closed > self.c.half_ratio * s.radius, away, n, span, end))
            if len(framed := [p for p in places if self.own_frame(s, self.walls[p[2]], p[3])]) == 1:
                places = framed
            if len(places) == 2:  # in a corner: the leaf is drawn open, so the door is in the other wall
                leaf = [LineString([g.a, g.b]) for g in self.leaf_lines(s) if self.role(g.layer) != "wall"]
                shut = [p for p in places if not any(g.distance(Point(p[4])) <= self.c.symbol_gap_mm for g in leaf)]
                if len(shut) != 1:  # or its mark fills one of the two walls
                    shut = [p for p in places if self.marked(self.walls[p[2]], p[3])]
                places = shut if len(shut) == 1 else [p for p in places if p[0] == min(q[0] for q in places)]
            reads.append([p[2:] for p in sorted(places, key=lambda p: p[:3])])
        for i, s in enumerate(self.d.swings):
            self.tick()
            if i in used:
                continue
            for j in range(i + 1, len(self.d.swings)):  # two leaves that meet are one door
                other = self.d.swings[j]
                pair = j not in used and next(((p, q) for p in reads[i] for q in reads[j] if p[0] == q[0]
                             and math.dist(p[2], q[2]) <= self.c.leaf_meet_ratio * min(s.radius, other.radius)
                             and math.dist(s.centre, other.centre) > max(s.radius, other.radius)), None)
                if pair:
                    used |= {i, j}
                    p, q = pair
                    span = (min(p[1][0], q[1][0]), max(p[1][1], q[1][1]))
                    w = self.walls[p[0]]
                    sides = [w.to(x.mid)[1] - w.to(x.centre)[1] for x in (s, other)]
                    wide = max((s, other), key=lambda x: x.radius)
                    uneven = abs(s.radius - other.radius) > self.c.opening_tol_mm  # else the model may name either end
                    self.turned_leaves |= {id(g) for x, y in ((s, p), (other, q)) if x.loose for g in self.leaf(x, y[2])}
                    out.append(_Symbol("window" if s.kind == other.kind == "window" and self.pane(p[0], span) else "door", ((p[0], span),), w.at(sum(span) / 2), (s.ref, other.ref), True,
                                       ((w.to(wide.centre)[0] if uneven else math.nan, sides[0]),) if sides[0] * sides[1] > 0 else (), pair=True))
                    break
            if i in used:
                continue
            leaf = any(g.group == s.group or self.role(g.layer) in ("door", "either") for g in self.leaf_lines(s))
            if reads[i]:
                leaves = []
                for n, _, end in reads[i]:
                    leaves.append((self.walls[n].to(s.centre)[0], self.walls[n].to(s.mid)[1] - self.walls[n].to(s.centre)[1]))
                    if s.loose:
                        self.turned_leaves |= {id(g) for g in self.leaf(s, end)}
                out.append(_Symbol("window" if s.kind == "window" and self.pane(*reads[i][0][:2]) else "door", tuple((p[0], p[1]) for p in reads[i]),
                                   self.walls[reads[i][0][0]].at(sum(reads[i][0][1]) / 2), (s.ref,), True, tuple(leaves), len(leaves) > 1))
            elif s.loose and any(math.dist(s.centre, self.walls[n].at(sum(p) / 2)) <= s.radius for n, p, _ in self.openings):
                continue  # it belongs to this door, which its other lines place
            elif s.kind in ("door", "either") or (leaf or s.loose) and s.kind is None and not self.annotation(s.ref.layer.upper()):
                out.append(_Symbol("door", (), s.centre, (s.ref,), True))
        return out

    def pane(self, i: int, p: Span) -> bool:
        """Whether glass of a window is drawn from side to side: a swing without it may be a door on the layer of the windows."""
        w = self.walls[i]
        for n in self.all_tree.query(LineString([w.at(p[0]), w.at(p[1])]), predicate="dwithin", distance=w.t / 2 + self.tol):
            s = self.d.segs[int(n)]
            (a, va), (b, vb) = w.to(s.a), w.to(s.b)
            if ("window" in (self.role(s.layer), self.d.group_kind.get(s.group)) and abs(va - vb) <= self.tol
                    and _overlap((min(a, b), max(a, b)), p) >= self.c.single_line_ratio * (p[1] - p[0])):
                return True
        return False

    def has_leaf(self, s: _Swing) -> bool:
        """Whether an unusual arc starts at a wall and a leaf that is no wall line runs from its centre to its other end."""
        reach = self.c.swing_reach_ratio * self.t + self.tol
        return bool(len(self.wall_tree.query(Point(s.centre), predicate="dwithin", distance=reach)) and self.leaf(s))

    def leaf(self, s: _Swing, shut: Pt | None = None) -> list[_Seg]:
        """The lines from the centre of an arc to an end of it, but not to the end `shut` where the door closes."""
        gap = self.c.symbol_gap_mm
        return [g for g in self.leaf_lines(s) if self.role(g.layer) != "wall" and any(
            math.dist(p, s.centre) <= gap and math.dist(q, e) <= gap for p, q in ((g.a, g.b), (g.b, g.a)) for e in s.ends if e != shut)]

    def own_frame(self, s: _Swing, w: _Wall, span: Span) -> bool:
        """Whether the block of a door draws a frame in this wall: lines in it that run past both ends of the leaf."""
        gap = self.c.symbol_gap_mm
        for n in self.all_tree.query(LineString([w.at(span[0]), w.at(span[1])]), predicate="dwithin", distance=w.t / 2):
            g = self.d.segs[int(n)]
            (a, va), (b, vb) = w.to(g.a), w.to(g.b)
            if (g.block and g.group == s.group and max(abs(va), abs(vb)) < w.t / 2 and abs(va - vb) <= self.tol
                    and min(a, b) < span[0] - gap and max(a, b) > span[1] + gap):
                return True
        return False

    def marked(self, w: _Wall, span: Span) -> bool:
        """Whether door lines run into the middle of a wall there: a leaf that stands open only lies along its face."""
        middle = LineString([w.at(span[0]), w.at(span[1])])
        near = self.all_tree.query(middle, predicate="dwithin", distance=self.c.outline_tol_mm)
        return any(self.role(self.d.segs[int(n)].layer) in ("door", "either") for n in near)

    def leaf_lines(self, s: _Swing) -> list[_Seg]:
        self.tick()
        points, near = self.all_tree.query([Point(p) for p in (s.centre, *s.ends)], predicate="dwithin", distance=self.c.symbol_gap_mm)
        return [self.d.segs[n] for n in np.intersect1d(near[points == 0], near[points > 0]).tolist()]

    def line_symbols(self, swings: Sequence[_Symbol]) -> list[_Symbol]:
        """Doors and windows drawn with lines: anything on their layers or in their blocks, and lines inside a wall."""
        known: dict[int, list[Span]] = {}  # the stretches of wall that the doors with a swing fill, with their frames
        for s in swings:
            for w, (a, b) in s.places:
                frame = max(self.c.opening_tol_mm, self.c.opening_tol_ratio * (b - a)) + self.c.symbol_gap_mm
                known.setdefault(w, []).append((a - frame, b + frame))
        swinging = {s.group for s in self.d.swings if s.kind in ("door", "either") or self.d.group_kind.get(s.group) == "door"}
        by_kind: dict[str, list[_Seg]] = {}
        inner: list[_Seg] = []
        for s in self.d.segs:
            if id(s) in self.turned_leaves:
                continue  # it may lie along the wall beside its door, and is no opening there
            role = self.role(s.layer)
            kind = role if role in ("door", "window", "either") else self.d.group_kind.get(s.group)
            if s.layer not in self.opening_layers and s.layer not in self.s.wall_layers and re.search(self.s.glass_wall_pattern, s.layer):
                kind = "either"
            if kind in ("door", "window", "either"):
                by_kind.setdefault(kind, []).append(s)
            elif not self.harmless(s):
                inner.append(s)
        out = []
        placed: dict[tuple[str, int], list[tuple[Span, tuple[SourceRef, ...]]]] = {}
        loose: list[tuple[str, list[_Seg]]] = []
        swing_points = [Point(p) for s in self.d.swings for p in (s.centre, *s.ends)]
        swing_tree = STRtree(swing_points) if swing_points else None
        for kind, segs in sorted(by_kind.items()):
            shapes = [LineString([s.a, s.b]) for s in segs]
            for group in _clusters(shapes, self.c.symbol_gap_mm):
                self.tick()
                part = [segs[i] for i in group]
                spans: dict[int, list[Span]] = {}
                for s in part:
                    if s.length > self.c.symbol_gap_mm and (hits := self.on_walls(s.a, s.b, self.tol)):
                        spans.setdefault(hits[0][0], []).append(hits[0][1])
                refs = tuple(dict.fromkeys(s.ref for s in part))
                near_swing = swing_tree is not None and any(
                    len(swing_tree.query(shapes[i], predicate="dwithin", distance=self.c.symbol_gap_mm)) for i in group)
                found = [(w, p) for w, ss in sorted(spans.items()) for p in _merge(ss, self.c.symbol_gap_mm)
                         if p[1] - p[0] >= self.c.opening_min_mm]
                if near_swing or any(s.group in swinging for s in part):
                    # the leaf and frame of a door already known from its swing; a window drawn against them is more than that
                    out += [_Symbol(kind, ((w, q),), self.walls[w].at(sum(q) / 2), refs) for w, p in found if w in known
                            for q in _minus(p, known[w]) if q[1] - q[0] >= self.c.opening_min_mm]
                    continue
                for w, p in found:
                    placed.setdefault((kind, w), []).append((p, refs))
                if not found and not all(self.fitted.covers(shapes[i]) for i in group):  # else the leaf, the sash or the sill of that opening
                    loose.append((kind, part))
        for (kind, w), parts in placed.items():  # two in one stretch of a wall are the panels of one: a sliding door, a sash window
            for p in _merge((p for p, _ in parts), -self.tol):
                out.append(_Symbol(kind, ((w, p),), self.walls[w].at(sum(p) / 2), tuple(dict.fromkeys(
                    r for q, refs in parts if _overlap(p, q) > 0 for r in refs))))
        slid, loose = self.slid_leaves(loose)
        self.slid = {r for s in slid for r in s.refs}
        out = slid + out
        # where doors of a layer are drawn with their leaf, plain lines from side to side on it are a window
        self.leaf_drawn = any(self.role(s.ref.layer.upper()) == "either" for s in self.d.swings) or bool(slid)
        for kind, part in loose:
            c = MultiPoint([q for s in part for q in (s.a, s.b)]).envelope.centroid
            out.append(_Symbol(kind, (), (c.x, c.y), tuple(dict.fromkeys(s.ref for s in part))))
        spans = {}
        long = _grouped([s for s in inner if s.length >= self.c.opening_min_mm], lambda s: s.layer)
        axes = {n for n, g in long.items() if sum(self.wall_axis(s) for s in g) > self.c.half_ratio * len(g)}
        for s in inner:  # a line inside a wall and along it: glass or a sliding leaf, whatever its layer
            if s.length >= self.c.opening_min_mm and not self.wall_axis(s) and not self.wall_face(s):
                for w, p, _ in self.on_walls(s.a, s.b, 0.0, inside=True)[:1]:
                    middle = max(abs(self.walls[w].to(q)[1]) for q in (s.a, s.b)) <= self.tol
                    if self.walls[w] in self.guessed or middle and s.layer in axes:
                        continue  # the wall's own single line, or a piece of its axis
                    if min(p[1], self.walls[w].length) - max(p[0], 0.0) < self.c.opening_min_mm and not all(
                            len(self.wall_tree.query(Point(q), predicate="dwithin", distance=self.c.symbol_gap_mm)) for q in (s.a, s.b)):
                        continue  # past the wall's end, and it does not bridge a gap to the next wall
                    spans.setdefault(w, []).append((p, s.ref, middle, s))
        for w, items in sorted(spans.items()):
            # the panels of one window touch; blocks with a gap between them are two windows
            for p in _merge([p for p, *_ in items], self.tol if all(s.block for *_, s in items) else self.c.symbol_gap_mm):
                mine = [i for i in items if _overlap(p, i[0])]
                n = self.walls[w].length
                if min(p[1], n) - max(p[0], 0.0) >= self.c.single_line_ratio * n and all(m for _, _, m, _ in mine) and not all(self.crossed_at(w, s) for s in p):
                    # the middle line of the whole wall; a window that fills it has a line across at each end
                    half = self.c.half_ratio * self.walls[w].t - self.tol
                    if not (p[0] < -half and p[1] > n + half or any(v == w and p[0] < a and b < p[1] for v, (a, b), _ in self.openings)):
                        self.left += [s for *_, s in mine]  # an axis runs on into the corners or through the openings; glass does not
                    continue
                across = [self.walls[w].to(q)[1] for *_, s in mine for q in (s.a, s.b)]
                out.append(_Symbol("window", ((w, p),), self.walls[w].at(sum(p) / 2), tuple(dict.fromkeys(r for _, r, *_ in mine)),
                                   panel=p[1] - p[0] >= self.c.garage_min_mm and self.tol < max(across) - min(across) <= self.c.leaf_max_mm))
        out = [replace(s, places=((w, q),), at=self.walls[w].at(sum(q) / 2), panel=False) if q != p else s
               for s in out for w, p in s.places for q in self.parts(w, p)] + [s for s in out if not s.places]
        for s in self.d.segs:  # the middle line of a whole wall, on a layer for something else; an axis runs on
            if s.length < self.c.opening_min_mm or s.axis or s.fill or s.closed or self.overhead(s.layer) or self.kind(s) in ("", "own"):
                continue
            for w, p, _ in self.on_walls(s.a, s.b, 0.0, inside=True)[:1]:
                x, half = self.walls[w], self.c.half_ratio * self.walls[w].t
                if (x not in self.guessed and -half <= p[0] and p[1] <= x.length + half and p[1] - p[0] >= self.c.single_line_ratio * x.length
                        and max(abs(x.to(q)[1]) for q in (s.a, s.b)) <= self.tol and not self.users(w, sum(p) / 2)
                        and not any(v == w and _overlap(p, span) > 0 for v, span, _ in self.openings)):
                    self.left.append(s)
        return out

    def parts(self, i: int, p: Span) -> list[Span]:
        """The windows or doors in one stretch of wall. Two that touch each have an end of their own, a line from face to face;
        of two ends in one place the file may keep one line, and then their glass ends there too. A bar has glass on both sides. A block that holds a whole
        sliding door, its panels side by side at different depths, is one too."""
        w, across, along = self.walls[i], [], []
        blocks: dict[tuple[int, ...], list[tuple[float, float, float]]] = {}
        for n in self.all_tree.query(LineString([w.at(p[0]), w.at(p[1])]).buffer(w.t / 2, cap_style="flat"), predicate="intersects"):
            s = self.d.segs[int(n)]
            if self.role(s.layer) == "wall" or self.harmless(s):
                continue
            (a, va), (b, vb) = w.to(s.a), w.to(s.b)
            if abs(a - b) <= self.tol and max(abs(min(va, vb) + w.t / 2), abs(max(va, vb) - w.t / 2)) <= self.tol:
                across.append(((a + b) / 2, s.ref))
            elif abs(va - vb) <= self.tol and max(abs(va), abs(vb)) < w.t / 2 - self.tol:
                along.append((min(a, b), max(a, b), s.ref))
                if s.block:
                    for depth in range(len(s.inserts)):
                        blocks.setdefault(s.inserts[:depth + 1], []).append((min(a, b), max(a, b), va))
        cuts = [p[0]]
        for a, b in _merge(((a, a) for a, _ in across), self.tol):
            x = (a + b) / 2
            if x - cuts[-1] < self.c.opening_min_mm or p[1] - x < self.c.opening_min_mm:
                continue
            before = {r for _, hi, r in along if abs(hi - x) <= self.tol}
            after = {r for lo, _, r in along if abs(lo - x) <= self.tol}
            if len({r for y, r in across if a <= y <= b}) > 1 or before and after and not before & after and not any(
                    lo < x - self.tol and x + self.tol < hi for lo, hi, _ in along):
                cuts.append(x)

        def whole(key: tuple[int, ...]) -> list[Span]:
            """The sliding doors in a block: those of the blocks in it if they are more than one, else the block itself."""
            on = blocks[key]
            inner = [x for k in blocks if k[:-1] == key for x in whole(k)]
            return inner if len(inner) > 1 or not any(c - a >= self.c.half_ratio * (b - a) and d > b and abs(u - v) > self.tol
                                                      for a, b, u in on for c, d, v in on) else [(min(a for a, *_ in on), max(b for _, b, _ in on))]

        slides = sorted(x for k in blocks if len(k) == 1 for x in whole(k))
        if len(slides) > 1 and all(a[1] <= b[0] + self.tol for a, b in pairwise(slides)):
            for x in (x for s in slides for x in s):
                if all(abs(x - y) >= self.c.opening_min_mm for y in (*cuts, p[1])):
                    cuts.append(x)
            cuts.sort()
        return list(zip(cuts, [*cuts[1:], p[1]], strict=True))

    def wall_face(self, s: _Seg) -> bool:
        """Whether a line of a wall layer is the face of a wall in the model, and only looks like glass in the end of the next one."""
        return self.role(s.layer) == "wall" and any(
            abs(abs(self.walls[i].to(s.a)[1]) - self.walls[i].t / 2) <= self.tol and abs(abs(self.walls[i].to(s.b)[1]) - self.walls[i].t / 2) <= self.tol
            and _overlap(p, (0.0, self.walls[i].length)) >= self.c.single_line_ratio * s.length for i, p, _ in self.on_walls(s.a, s.b, 0.0))

    def wall_axis(self, s: _Seg) -> bool:
        """Whether a line runs from the middle of one wall to the middle of another, across both: glass ends at a wall's face."""
        def met(p: Pt) -> bool:
            near = [self.walls[int(n)] for n in self.wall_tree.query(Point(p), predicate="dwithin", distance=self.t)]  # in the corner too
            return any(abs(w.to(p)[1]) <= self.tol and abs(w.to(s.a)[0] - w.to(s.b)[0]) <= self.c.turned_ratio * s.length for w in near)
        return not s.curved and met(s.a) and met(s.b)

    def slid_leaves(self, loose: list[tuple[str, list[_Seg]]]) -> tuple[list[_Symbol], list[tuple[str, list[_Seg]]]]:
        """Sliding doors drawn open: thin panels along the face of a wall, at a gap that they fill when they are shut.
        `loose`: symbols in no wall. Returns the doors and what is left."""
        beside: dict[int, list[tuple[Span, int]]] = {}
        for n, (_, part) in enumerate(loose):
            a, b = max(part, key=lambda s: s.length).a, max(part, key=lambda s: s.length).b
            for i, (lo, hi), _ in self.on_walls(a, b, self.c.swing_reach_ratio * self.t)[:1]:
                at = [self.walls[i].to(q) for s in part for q in (s.a, s.b)]
                if hi - lo >= self.c.opening_min_mm and max(v for _, v in at) - min(v for _, v in at) <= self.c.leaf_max_mm and (
                        max(s for s, _ in at) - min(s for s, _ in at) <= hi - lo + self.tol):
                    beside.setdefault(i, []).append(((lo, hi), n))
        out, used = [], set()
        for i, leaves in sorted(beside.items()):
            w = self.walls[i]
            faces = [self.face(w, v, self.wall_tol(w.t)) for v in (w.t / 2, -w.t / 2)]
            for g in _minus((0.0, w.length), faces[0]):
                wide, gap = g[1] - g[0], self.gap(w, faces, sum(g) / 2)
                mine = [(p, n) for p, n in leaves if n not in used and p[0] <= g[1] + wide / 2 and p[1] >= g[0] - wide / 2]
                if gap and mine and abs(sum(p[1] - p[0] for p, _ in mine) - wide) <= max(self.c.opening_tol_mm, self.c.opening_tol_ratio * wide):
                    used |= {n for _, n in mine}
                    out.append(_Symbol("door", ((i, gap),), w.at(sum(gap) / 2), tuple(dict.fromkeys(s.ref for _, n in mine for s in loose[n][1]))))
        return out, [x for n, x in enumerate(loose) if n not in used]

    def glazed(self, i: int, p: Span) -> bool:
        """Whether two lines or more in the wall run from one side of an opening to the other, and none only a part of the way."""
        w, full, part = self.walls[i], set(), False
        for n in self.all_tree.query(LineString([w.at(p[0]), w.at(p[1])]).buffer(w.t / 2, cap_style="flat"), predicate="intersects"):
            s = self.d.segs[int(n)]
            (a, va), (b, vb) = w.to(s.a), w.to(s.b)
            if abs(va - vb) > self.tol or max(abs(va), abs(vb)) > w.t / 2 - self.tol or abs(a - b) <= self.c.symbol_gap_mm or self.wall_axis(s):
                continue
            if max(abs(min(a, b) - p[0]), abs(max(a, b) - p[1])) <= self.c.symbol_gap_mm:
                full.add(round((va + vb) / 2))
            else:
                part = True
        return len(full) > 1 and not part

    def crossed_at(self, w: int, s: float) -> bool:
        """Whether a line is drawn across wall `w` at `s`, from face to face; the face of a wall it meets runs on."""
        x = self.walls[w]
        for n in self.all_tree.query(Point(x.at(s)), predicate="dwithin", distance=self.c.symbol_gap_mm):
            (a, va), (b, vb) = x.to(self.d.segs[int(n)].a), x.to(self.d.segs[int(n)].b)
            if abs(a - b) <= self.tol and max(abs(min(va, vb) + x.t / 2), abs(max(va, vb) - x.t / 2)) <= self.tol:
                return True
        return False

    def drawn_in(self, w: _Wall, span: Span) -> list[SourceRef]:
        """What is drawn in a gap of a wall, between its ends and its faces, but for the floor and notes."""
        lo, hi, half = span[0] + self.c.near_tols * self.tol, span[1] - self.c.near_tols * self.tol, w.t / 2 + self.tol
        if lo >= hi:
            return []
        gap, total, refs = Polygon([w.at(lo, -half), w.at(hi, -half), w.at(hi, half), w.at(lo, half)]), 0.0, []
        for s in [self.d.segs[int(n)] for n in self.all_tree.query(gap, predicate="intersects")] + self.d.arcs:
            solid = self.role(s.layer) == "wall" and not s.axis and not s.fill  # whatever else the name of its layer says
            if (solid or self.kind(s) not in ("finish", "note", "own")) and (n := gap.intersection(LineString([s.a, s.b])).length):
                total += n
                refs.append(s.ref)
        return refs if total > self.c.bare_mm else []

    def symbols(self) -> None:
        self.all_tree = STRtree([LineString([s.a, s.b]) for s in self.d.segs])
        found: list[_Symbol] = []
        swings = self.swing_symbols()
        for s in swings + self.line_symbols(swings):  # swings first: they say most
            same = None
            for n, f in enumerate(found):
                if any(w == v and _overlap(p, q) >= self.c.half_ratio * min(p[1] - p[0], q[1] - q[0]) for w, p in s.places[:1] for v, q in f.places):
                    same = n
                    break
            if same is None:
                found.append(s)
            else:
                f = found[same]
                merged = f.places
                if not f.swing and f.places:
                    (w, p), (_, q) = f.places[0], s.places[0]
                    merged = ((w, (min(p[0], q[0]), max(p[1], q[1]))),)
                found[same] = replace(f, places=merged, refs=tuple(dict.fromkeys(f.refs + s.refs)))
        pairs = []
        for i, (w, span, o) in enumerate(self.openings):
            for j, s in enumerate(found):
                for v, p in s.places:
                    if v == w and _overlap(span, p) > 0:
                        pairs.append((abs(sum(span) - sum(p)) / 2, i, j, p))
        got: dict[int, tuple[int, Span]] = {}
        self.matched: set[str | None] = set()
        unhung: list[tuple[Pt, tuple[SourceRef, ...]]] = []
        taken: set[int] = set()
        for _, i, j, p in sorted(pairs, key=lambda x: x[:3]):
            if i not in got and j not in taken:
                got[i] = (j, p)
                taken.add(j)
                self.matched |= {r.entity_handle for r in found[j].refs}
        self.right: set[int] = set()  # openings that the drawing shows as the model has them
        self.frame_ends: list[Pt] = []  # where the symbols end that are in the model or have a finding of their own
        ink = _grouped(self.d.segs, lambda s: s.ref)

        def framed(w: int, refs: tuple[SourceRef, ...]) -> None:
            x = self.walls[w]
            for ref in refs:
                along = [a for g in ink.get(ref, ()) if self.role(g.layer) != "wall" for (a, v) in (x.to(g.a), x.to(g.b)) if abs(v) <= x.t / 2 + self.tol]
                self.frame_ends += [x.at(a) for a in ((min(along), max(along)) if along else ())]

        for i, (w, span, o) in enumerate(self.openings):
            at = self.walls[w].at(sum(span) / 2)
            by = self.edited(o, w, sum(span) / 2)
            before = len(self.findings)
            if i not in got:
                if o.kind != "opening" and not by & {"kind", "place"}:  # an open passage has no symbol
                    self.add("opening_without_symbol", f"The model has a {o.kind} here, but the drawing shows only a gap.", at, o.sources)
                elif o.kind == "opening" and not by & {"kind", "place"} and (refs := self.drawn_in(self.walls[w], span)):
                    self.add("drawn_in_passage", "The model has an open passage here, but something is drawn in it. It may be a door, "
                             "glass or a wall.", at, refs)
                elif o.kind == "opening" and self.is_gap(w, span):
                    self.right.add(i)
                continue
            j, p = got[i]
            s, width = found[j], span[1] - span[0]
            if s.kind == "either" and self.leaf_drawn and self.glazed(w, p):
                s = replace(s, kind="window")
            if s.kind != o.kind and "kind" not in by:
                known = s.kind in ("door", "window")
                self.add("opening_type_differs", f"The drawing shows a {s.kind} here, the model has {_a(o.kind)}." if known else
                         f"The drawing does not say whether this is a door or a window; the model has {_a(o.kind)}.", at, s.refs)
            elif s.panel and "kind" not in by:
                self.add("opening_type_differs", f"Only a thin panel of {p[1] - p[0]:.0f} mm is drawn here. It may be a garage door, the "
                         f"model has {_a(o.kind)}.", at, s.refs)
            loose = max(self.c.opening_tol_mm, self.c.opening_tol_ratio * width) if s.swing else max(self.tol, self.c.symbol_gap_mm)
            # a frame on one side only moves the middle by half of what it takes from the width
            shift, wide = (loose / 2, loose) if s.swing else (loose, 2 * loose)
            if s.swing and p[1] - p[0] < width and self.is_gap(w, span):
                wide = max(wide, 2 * self.c.leaf_max_mm)  # the leaf hangs in a frame, and the gap itself is as wide as the model has it
            if "place" not in by and (abs(sum(span) - sum(p)) / 2 > shift or abs(width - (p[1] - p[0])) > wide):
                self.add("opening_size_differs", f"This {o.kind} is {width:.0f} mm wide in the model and {p[1] - p[0]:.0f} mm in the "
                         f"drawing, {abs(sum(span) - sum(p)) / 2:.0f} mm apart.", at, s.refs)
            if s.unsure and "place" not in by:
                self.add("opening_place_unsure", "A door is drawn in this corner, and nothing shows in which of the two walls it is.", at, s.refs)
            if o.kind == "door" and s.leaves and not by & {"kind", "swing"}:
                hinge, side = s.leaves[s.places.index((w, p))]
                if o.swing is None:
                    if not s.pair:
                        unhung.append((at, s.refs))
                elif not self.hung_as(o, w, span, hinge, side):
                    self.add("door_swing_differs", "This door opens another way in the drawing than in the model.", at, s.refs)
            framed(w, s.refs)
            if len(self.findings) == before:
                self.right.add(i)
        if unhung:
            self.add("door_swing_missing", f"The drawing shows which way {len(unhung)} door{'s open' if len(unhung) > 1 else ' opens'}, "
                     "but the model does not.", unhung[0][0], [r for _, refs in unhung for r in refs])
        for j, s in enumerate(found):
            # in a wall that the user drew, a drawn door is still a door: only what they took away is excused there
            if j not in taken and (self.left_behind(s.at) or not (
                    any(self.gone.intersects(Point(self.walls[w].at(sum(p) / 2))) for w, p in s.places) if s.places else self.excuse(s.at))):
                what = {"door": "a door", "window": "a window"}.get(s.kind or "", "a door or window")
                self.add("symbol_without_opening", f"The drawing shows {what} here, but the model has none.", s.at, s.refs)
                for w, _ in s.places[:1]:
                    framed(w, s.refs)
        self.named_openings()

    def left_behind(self, p: Pt) -> bool:
        """Whether a door or window drawn at `p` stood in a wall that the user moved, and is not in it at its new place."""
        for e in self.edits.values():
            if e.op != "set_wall" or self.later(e):
                continue
            old = self.history(e)[-1].target
            (s, v), (_, aside), n = _rel(old.start, old.end, p), _rel(old.start, old.end, e.start), math.dist(old.start, old.end)
            if abs(aside) <= self.tol or abs(v) > old.thickness / 2 + self.tol or not 0 <= s <= n:
                continue
            new = Point(p[0] - (old.end[1] - old.start[1]) / n * aside, p[1] + (old.end[0] - old.start[0]) / n * aside)
            spots = [LineString([o.span.start, o.span.end]) for *_, o in self.openings] + [
                LineString([x.target.start, x.target.end]) for x in self.edits.values() if x.op in ("set_opening", "remove_opening")]
            if not any(min(x.distance(new), x.distance(Point(p)) if i >= len(self.openings) else math.inf) <= self.c.group_mm for i, x in enumerate(spots)):
                return True
        return False

    def later(self, e) -> bool:
        """Whether a later edit changed or took away what this one made."""
        ids, line = list(self.edits), LineString([e.start, e.end])
        for x in (self.edits[n] for n in ids[ids.index(e.id) + 1:]):
            old = getattr(x, "target", None)
            if old and x.op != "add_opening" and LineString([old.start, old.end]).intersection(line.buffer(self.t, cap_style="flat")).length > self.c.bare_mm and (
                    ("wall" in x.op) >= ("wall" in e.op)):
                return True
        return False

    def asked(self) -> None:
        """What the user drew or changed must stand in the model as they asked: their edit excuses the drawing, not the model."""
        solid = unary_union([p for p, _ in self.solids if p.is_valid]).buffer(self.tol)
        for e in self.edits.values():
            if e.op not in ("add_wall", "set_wall", "add_opening", "set_opening") or self.later(e):
                continue
            line = LineString([e.start, e.end])
            at = line.interpolate(0.5, normalized=True).coords[0]
            if "wall" in e.op:
                side = [w for w in self.walls if w.body().intersection(line).length > self.c.bare_mm and max(abs(w.to(q)[1]) for q in (e.start, e.end)) <= self.tol]
                right = line.difference(solid).length <= self.c.bare_mm and side and all(abs(w.t - e.thickness) <= self.c.outline_tol_mm for w in side)
            else:
                right = any(o.kind == e.kind and all(line.distance(Point(q)) <= self.tol for q in (o.span.start, o.span.end))
                            and abs(math.dist(o.span.start, o.span.end) - line.length) <= 2 * self.tol for *_, o in self.openings)
            if not right:
                self.add("edit_not_built", f"You changed this {'wall' if 'wall' in e.op else e.kind}, but the model does not show it as you asked.", at)

    def hung_as(self, o, w: int, span: Span, hinge: float, side: float) -> bool:
        """Whether the door of the model has its hinge and its leaf where the arc has them."""
        a, b = o.span.start, o.span.end
        built = self.walls[w].to(a if o.swing.hinge == "start" else b)[0]
        if not math.isnan(hinge) and (abs(built - span[0]) < abs(built - span[1])) != (abs(hinge - span[0]) < abs(hinge - span[1])):
            return False
        u = self.walls[w].u
        if o.swing.opens_toward:
            sign = 1 if o.swing.opens_toward[0] == "+" else -1
            built = sign * (-u[1] if o.swing.opens_toward[1] == "x" else u[0])
        elif o.swing.side:
            along = (b[0] - a[0]) * u[0] + (b[1] - a[1]) * u[1]
            built = along if o.swing.side == "left" else -along
        else:
            return False
        return built * side > 0

    def named_openings(self) -> None:
        """A note such as SLIDING DOOR next to a wall names what is there."""
        spots = [(self.walls[w].at(sum(p) / 2), o, self.edited(o, w, sum(p) / 2), LineString([self.walls[w].at(s) for s in p])) for w, p, o in self.openings]
        for t in self.d.texts:
            words = set(re.findall(r"[^\W\d_]+", t.text.upper()))
            kinds = {k for w, k in (*self.s.block_name_hints, *self.s.layer_name_hints) if w in words and k in ("door", "window")}
            at = Point(t.at)
            if len(kinds) != 1 or len(t.text) > self.c.label_max_chars or self.excuse(t.at) or not len(
                    self.wall_tree.query(at, predicate="dwithin", distance=self.c.note_reach_mm)):
                continue
            kind = kinds.pop()
            near = sorted((d, n) for n, (*_, q) in enumerate(spots) if (d := q.distance(at)) <= self.c.note_reach_mm)
            if not any(spots[n][1].kind == kind or "kind" in spots[n][2] for _, n in near):
                self.add("opening_note_differs", f"\"{t.text}\" is written here, but the model has no {kind} nearby.",
                         spots[near[0][1]][0] if near else t.at, [t.ref])

    # ---- 4. rooms by label -------------------------------------------------------------------------------------------
    def words(self, text: str) -> set[str]:
        """The room words in a label (a word may be written with a number: BEDROOM 2)."""
        clean = " " + " ".join(re.findall(r"[^\W\d_]+", text.upper())) + " "
        hit = [w for w in (*self.s.room_words, *self.c.room_words) if f" {w} " in clean]
        return {w for w in hit if not any(w != x and f" {w} " in f" {x} " for x in hit)}

    def named_so(self, t: _Text) -> bool:
        """Whether a text without a known room word may still be the name of a room (ATELIER): a few plain words."""
        words = _words(t.text.upper())
        if len(words) == 1 and words[0] in self.c.service_words:
            return True
        said = set(words[-1:]) | set(words) - set(self.c.place_words)  # LEVEL 2 LOUNGE is a lounge
        return (0 < len(words) <= self.c.name_max_words and max(map(len, words)) >= 3 and not re.search('[=:"]', t.text)
                and not said & {*self.c.title_words, *self.c.harmless_blocks, *self.c.furniture_words} and not any(
                    w.startswith(starts) or w in full or w.removesuffix("S") in full for w in said for _, starts, full in self.c.harmless_words))

    def other_note(self, t: _Text) -> bool:
        """Whether the drawing shows that a text without a room word names something else: its layer is for pipes, wires or
        furniture, or it stands among the lines of an elevation, a section or a detail beside the plan."""
        if self.layer_kind(t.ref.layer.upper()) == "thing":
            return True
        plan = self.plan()
        if plan.distance(Point(t.at)) <= self.c.annex_reach_mm:
            return False
        near = [self.d.segs[int(n)] for n in self.all_tree.query(Point(t.mid), predicate="dwithin", distance=self.c.view_reach_mm)]
        return any(self.view(s, plan) for s in near)

    def rooms(self) -> None:
        renamed = [Point(e.point) for e in self.edits.values() if e.op == "rename_room"]
        rooms = [(r, Polygon(r.polygon, r.holes)) for r in self.floor.rooms]
        labels = [(t, w) for t in self.d.texts if not t.tag and len(t.text) <= self.c.label_max_chars and (w := self.words(t.text))]
        outside = [Polygon(b.polygon) for b in self.floor.balconies]
        inside: dict[int, list[tuple[_Text, set[str]]]] = {}
        for t, w in labels:
            here = [i for q in (t.mid, t.at) for i, (_, p) in enumerate(rooms) if p.covers(Point(q))]
            if here:
                inside.setdefault(here[0], []).append((t, w))
            elif not w & set(self.c.garden_words) and not self.excuse(t.at) and not any(p.covers(Point(q)) for p in outside for q in (t.mid, t.at)):
                self.add("room_missing", f"\"{t.text}\" is written in the drawing, but it is not inside a closed room of the model.",
                         t.at, [t.ref])
        # what the reader took for a name and could not place, or found next to another name
        asked = {r.entity_handle for i in self.issues if i.code in ("room_label_unplaced", "room_name_ambiguous") for r in i.sources}
        strange = [t for t in self.d.texts if not t.tag and t.ref.entity_handle in asked and not self.words(t.text) and self.named_so(t) and not self.other_note(t)]
        lost = [t for t in strange if not any(p.covers(Point(q)) for p in [*(p for _, p in rooms), *outside] for q in (t.mid, t.at))
                and not self.excuse(t.at)]
        if lost:
            self.add("room_missing", f"{', '.join(t.text for t in lost[:5])}{', ...' if len(lost) > 5 else ''}: written in the drawing, but in no "
                     "closed room of the model.", lost[0].at, [t.ref for t in lost])
        twice: list[list[_Text]] = []
        doubted: list[tuple[str, Pt, list[SourceRef]]] = []
        for i, (r, p) in enumerate(rooms):
            at = p.representative_point().coords[0]
            here = inside.get(i, [])
            also = [t for t in strange if p.covers(Point(t.mid)) or p.covers(Point(t.at))]
            also += [t for t, _ in here] if also else []
            also = also if len(also) > 1 and self.far([t.at for t in also]) else []  # else one name in two lines
            names = {frozenset(w): t for t, w in reversed(here)}
            twice += [also] if also else []
            one = len(names) == len(here) and all(w <= set(self.c.open_words) for _, w in here)
            if len(here) > 1 and not one and (len(names) > 1 or len({t.text for t, _ in here}) > 1 or self.far([t.at for t, _ in here])):
                self.add("rooms_joined", f"One room in the model holds {len(here)} room names: "
                         f"{', '.join(t.text for t, _ in here)}. A wall between them may be missing.", at, [t.ref for t, _ in here])
            if any(p.covers(q) for q in renamed):
                continue  # the user chose the name, not the walls
            named = r.name_source == "source_extracted"
            if here and not any(t.text in r.name or r.name in t.text for t, _ in here) and not self.words(r.name) & {
                    x for _, w in here for x in w}:
                self.add("room_name_differs", f"This room is \"{r.name}\" in the model and \"{here[0][0].text}\" in the drawing.", at,
                         [here[0][0].ref])
            elif named and not here:
                doubted.append((r.name, at, r.label_sources))
        if doubted:
            names = _grouped(doubted, lambda x: x[0])
            self.add("room_name_unsure", ", ".join(f"\"{n}\"" + (f" ({len(g)} times)" if len(g) > 1 else "") for n, g in names.items()) + (
                " was taken as a room name, but it may be another note." if len(names) == 1 else " were taken as room names, but they may be other notes."),
                doubted[0][1], [x for *_, refs in doubted for x in refs])
        if twice:  # one question: most of these are a piece of furniture
            self.add("rooms_joined", "More than one name stands in one room: " + "; ".join(" and ".join(t.text for t in g) for g in twice[:5])
                     + ("; ..." if len(twice) > 5 else "") + ". If they are rooms, a wall between them is missing.", twice[0][0].at,
                     [t.ref for g in twice for t in g])
        # every space the walls close is a room, and a wall always has another room, or none, on its other side
        self.spaces = [s for g in _polygons(self.body) for h in g.interiors
                       if not (s := Polygon(h)).buffer(-self.c.space_min_mm / 2).is_empty]
        cores = [s.buffer(-self.c.space_min_mm / 2) for s in self.spaces]
        held = unary_union([self.steps, *(Polygon(r.polygon) for r, _ in rooms)])
        for core in cores:
            for g in _polygons(core.difference(held).buffer(-self.c.space_min_mm / 4)):
                at = g.representative_point().coords[0]
                if not self.excuse(at):
                    self.add("space_without_room", "The walls close a space here, but the model has no room in it.", at)
        for r, p in rooms:
            across = [w for n in sorted(int(n) for n in self.wall_tree.query(p, predicate="intersects"))
                      if not (w := self.walls[n]).edited and p.intersection(w.body(-self.tol)).area > self.tol * w.t]
            if across or sum(p.intersects(core) for core in cores) > 1:
                at = across[0].at(across[0].length / 2) if across else p.representative_point().coords[0]
                self.add("rooms_joined", f"\"{r.name}\" runs through a wall of the model. It may be two rooms.", at,
                         [x for w in across for x in w.refs])

        self.outlined(rooms)

    def outdoor(self) -> None:
        """A named area outside the walls: its name is written on it, and lines of the drawing or the building close it."""
        areas: dict[tuple, list] = {}  # one that runs round the building is built in pieces: they are one area
        for b in self.floor.balconies:
            if b.name:
                areas.setdefault((b.name, b.sources[0].model_dump_json()), []).append(b)
        for b, *more in areas.values():
            p, gap = unary_union([Polygon(x.polygon) for x in (b, *more)]), self.s.outdoor_line_gap_mm
            refs = list(b.sources)
            if not any(" ".join(t.text.split()) == b.name and any(p.covers(Point(q)) for q in (t.mid, t.at)) for t in self.d.texts):
                self.add("built_not_drawn", f"\"{b.name}\" is built, but its name is not written there in the drawing.", p.centroid.coords[0], refs)
            near = p.boundary.buffer(gap)
            drawn = unary_union([self.body.buffer(gap), *(x.buffer(self.tol + 1) for s in self.d.segs
                                                         if s.a != s.b and (x := LineString([s.a, s.b])).intersects(near))])
            bare = p.boundary.difference(drawn)
            if bare.length > gap:
                self.add("built_not_drawn", f"{bare.length / 1000:.2f} m of the edge of \"{b.name}\" is not in the drawing.",
                         bare.representative_point().coords[0], refs)

    def ways(self) -> None:
        """Whether doors and passages lead into every room, and out of the building. What the drawing leaves out is asked
        about, never made up."""
        if not self.floor.rooms:
            return
        solid, open_air = self.body, unary_union([Polygon(b.polygon) for b in self.floor.balconies])
        spaces = [s for s in self.spaces if not open_air.contains(s.representative_point())]
        ways: dict[int, set[int]] = {}  # the spaces that an opening joins; -1 is outside
        # a door that the user took away was drawn: that is their decision, not a door left out
        built = [(self.walls[w], span, o.kind, o.sources if i in self.right else None) for i, (w, span, o) in enumerate(self.openings)]
        for x, span, kind, drawn in (*built, *((*u, None) for u in self.undone())):
            if kind == "window":
                continue
            ends = []
            for side in (1, -1):
                # the first free spot on this side of the wall: a wall or a lining may stand right behind it
                q = next((q for d in (0.5, 1, 2) if not solid.covers(q := Point(x.at(sum(span) / 2, side * (x.t / 2 + d * self.c.space_min_mm / 2))))), None)
                if q is not None:
                    ends.append(next((n for n, s in enumerate(spaces) if s.covers(q)), -1))
            if len(ends) < 2 or ends[0] == ends[1]:
                continue
            for a, b in (ends, ends[::-1]):
                ways.setdefault(a, set()).add(b)
            if kind == "opening" and -1 in ends and drawn is not None and span[1] - span[0] <= self.s.door_leaf_mm[1]:
                self.add("gap_to_outside", "This gap leads outside, and no door is drawn in it. It may be a door.", x.at(sum(span) / 2), drawn)
        rooms = [(r, n) for r in self.floor.rooms if (p := Polygon(r.polygon, r.holes)).area >= self.s.room_seed_area_m2[0] * 1e6
                 for n, s in enumerate(spaces) if s.covers(p.representative_point())]
        if not rooms:
            return
        if not ways:
            self.add("rooms_without_door", "No door in this plan leads into a room." if any(kind != "window" for *_, kind, _ in built)
                     else "No door is drawn in this plan, so no way leads into its rooms.")
            return
        groups: list[set[int]] = []
        for start in (-1, *range(len(spaces))):
            if not any(start in g for g in groups):
                group, todo = {start}, [start]
                while todo:
                    new = ways.get(todo.pop(), set()) - group
                    group |= new
                    todo += new
                groups.append(group)
        if len(groups[0]) == 1 and not self.floor.stairs and self.floor.elevation.value <= 0:  # else the stairs are the way out
            self.add("no_door_outside", "No door leads outside in this drawing. The entrance may be missing.")
        main = groups[0] if len(groups[0]) > 1 else max(groups, key=lambda g: sum(n in g for _, n in rooms))
        if cut := [r.name for r, n in rooms if n not in main]:
            self.add("rooms_without_door", f"No door is drawn between {', '.join(cut[:8])}{', ...' if len(cut) > 8 else ''} and the rest of the plan.")

    def outlined(self, rooms) -> None:
        """Outlines of one layer that lie side by side and together fill one room of the model: they may be rooms of their own."""
        share, layers = self.s.room_outline_share, {}
        for run in _grouped([s for s in self.d.segs if s.closed and not s.filled], lambda s: s.closed).values():
            s = run[0]
            if self.role(s.layer) or self.harmless(s) and not any(w.startswith(self.s.room_outline_words) for w in _words(s.layer)):
                continue
            if len(run) > 2 and (p := Polygon([g.a for g in run])).is_valid and p.area >= self.s.room_seed_area_m2[0] * 1e6:
                layers.setdefault(s.layer, []).append((p, s.ref))
        for r, p in rooms:
            for shapes in layers.values():
                self.tick()
                own = [(o, ref) for o, ref in shapes if o.intersection(p).area >= share * o.area]
                whole = unary_union([o for o, _ in own])
                if (len(own) < 2 or whole.area < share * sum(o.area for o, _ in own) or whole.intersection(p).area < share * p.area
                        or any(o.intersection(p).area >= share * p.area for o, _ in own)):
                    continue
                at = own[0][0].representative_point().coords[0]
                if not self.excuse(at):
                    self.add("rooms_joined", f"The drawing outlines {len(own)} spaces inside \"{r.name}\", but no wall parts them. They may be "
                             "rooms of their own.", at, [ref for _, ref in own])
                break

    def far(self, pts: list[Pt]) -> bool:
        return max(math.dist(p, q) for p in pts for q in pts) > self.c.group_mm

    def floors(self) -> None:
        """The floor reaches every room and no further than the walls, and every part of it has its slab."""
        bounds = [(b, Polygon(b.polygon, b.holes)) for b in self.floor.boundaries]
        if not bounds:
            self.add("floor_missing", "The model has walls but no floor.")
            return
        rooms = [Polygon(r.polygon) for r in self.floor.rooms]
        floor = unary_union([Polygon(b.polygon).buffer(self.tol) for b, _ in bounds])  # a hole is a stairwell
        inside = unary_union([*rooms, *self.spaces, *(Polygon(g.exterior) for g in _polygons(self.body))]).buffer(self.tol)
        small = self.c.floor_gap_mm / 2
        if bare := _polygons(unary_union([*rooms, *self.spaces]).difference(floor).buffer(-small)):
            self.add("floor_missing", "The model has no floor here, inside its walls." + (f" ({len(bare)} places)" if len(bare) > 1 else ""),
                     bare[0].representative_point().coords[0])
        for g in _polygons(floor.difference(inside).buffer(-small)):
            self.add("floor_beyond_walls", "The floor of the model goes past its walls here.", g.representative_point().coords[0])
        slabs = {s.boundary_id: Polygon(s.polygon, s.holes) for s in self.floor.slabs}
        for b, p in bounds if self.slabs_wanted else ():
            if b.id not in slabs or not slabs[b.id].symmetric_difference(p).buffer(-self.tol).is_empty:
                self.add("slab_differs", "The slab of the model does not match the floor here.", p.representative_point().coords[0],
                         b.sources)

    # ---- 5. scale ----------------------------------------------------------------------------------------------------
    def scale(self) -> None:
        dims = self.d.dims
        if self.handles is not None:  # one scale holds for the whole sheet
            dims = self.read_dims()
        good, bad, plain, loose = [], [], [], []
        # shortcut: a text without any number (EQ, SEE NOTE) claims no length, so it neither proves nor contradicts one
        for length, text, at, ref in dims:
            if length * self.k < self.s.dimension_min_mm or re.match(self.c.constraint_pattern, text):
                continue
            got = _stated(text)
            if got is None:
                loose.append((length, _numbers(text), text, at, ref))
                continue
            value, unit = got
            if unit is None:
                plain.append((length, value, text, at, ref))
            else:
                (good if self.agrees(value * unit, length) else bad).append((text, at, ref, length))
        common = self.plain_unit(plain) if plain else None
        for length, value, text, at, ref in plain if common else ():
            if self.agrees(value * common, length):
                good.append((text, at, ref, length))
            elif not any(self.agrees(value * u, length) for u in (10.0, 1000.0)):  # 8.0 among millimetres is metres
                bad.append((text, at, ref, length))
        loose += self.hand_dims()
        lo, hi = self.c.loose_number_ratio
        for length, numbers, text, at, ref in loose:  # no proof of the scale, but it may speak against it
            sizes = [value * u for value, unit in numbers for u in (
                [unit] if unit else [common, 1000.0] if common and value % 1 else [common] if common else (1.0, 10.0, 1000.0))]
            if not any(self.agrees(mm, length) for mm in sizes) and any(lo < mm / (length * self.k) < hi for mm in sizes):
                bad.append((text, at, ref, length))
        if bad:
            text, at, ref, length = bad[0]
            self.add("dimension_differs", f"{len(bad)} written dimension{'s do' if len(bad) > 1 else ' does'} not match the model: "
                     f"\"{text}\" is {length * self.k / 1000:.2f} m there.", at, [b[2] for b in bad])
        if not self.scale_proven and (self.lengths(good) < self.c.scale_min_dimensions or self.lengths(good) <= self.lengths(bad)):
            self.add("scale_not_proven", "Nothing in the drawing proves its real size. Confirm one length.")

    def lengths(self, dims) -> int:
        """How many different lengths were measured: the same one written twice proves no more than once."""
        out, last = 0, 0.0
        for length in sorted(d[3] for d in dims):
            if length > last * (1 + self.c.scale_tol_ratio):
                out, last = out + 1, length
        return out

    def hand_dims(self) -> list[tuple[float, list, str, Pt, SourceRef]]:
        """Dimensions drawn by hand: one length written alone at the middle of a line beside the plan that is as long as a part of it."""
        lines: dict[int, list[_Text]] = {}
        for t in self.d.texts:
            if _stated(t.text):
                for n in self.all_tree.query(Point(t.mid), predicate="dwithin", distance=self.c.group_mm):
                    lines.setdefault(int(n), []).append(t)
        plan, corners, out = self.plan(), [p for w in self.walls for p in w.body().exterior.coords[:-1]], []
        for n, texts in sorted(lines.items()):
            s, t = self.d.segs[n], texts[0]
            if len(texts) > 1 or s.curved or s.closed or s.length < self.c.opening_min_mm or plan.intersects(LineString([s.a, s.b])) or (
                    abs(_rel(s.a, s.b, t.mid)[0] - s.length / 2) > self.c.hand_middle_ratio * s.length):
                continue
            level = [_rel(s.a, s.b, p)[0] for p in corners]
            if all(any(abs(x - end) <= self.c.symbol_gap_mm for x in level) for end in (0.0, s.length)):
                out.append((s.length / self.k, _numbers(t.text), t.text, t.at, t.ref))
        return out

    def read_dims(self):
        d = _Drawing()
        for e in self.doc.modelspace().query("DIMENSION"):
            try:
                self.dimension(d, e, self.ref(e, None))
            except Exception:  # noqa: BLE001 - as in read()
                d.unread.append(("DIMENSION", None, self.ref(e, None)))
        known = {u[2] for u in self.d.unread}
        if lost := [u[2] for u in d.unread if u[2] not in known]:
            self.add("unread_objects", f"The drawing holds dimension objects that could not be read ({len(lost)}).", None, lost)
        return d.dims

    def agrees(self, mm: float, length: float) -> bool:
        return abs(mm - length * self.k) <= max(self.c.scale_tol_ratio * mm, self.c.face_tol_mm)

    def plain_unit(self, plain) -> float | None:
        """mm per unit of numbers written without a unit: the only one that gives walls and doors a possible size."""
        fits = []
        ends = MultiPoint([p for w in self.walls for p in (w.o, w.at(w.length))]).convex_hull if self.walls else Point(0, 0)
        ring = list(getattr(ends, "exterior", ends).coords)
        size = max(math.dist(p, q) for p in ring for q in ring)
        for unit in (1.0, 10.0, 1000.0):
            f = median(value * unit / (length * self.k) for length, value, *_ in plain)
            doors = [s[1] - s[0] for _, s, _ in self.openings]
            leaves = [s[1] - s[0] for _, s, o in self.openings if o.kind == "door"]
            lo, hi = self.s.wall_thickness_min_mm, self.s.wall_thickness_max_mm
            if lo <= self.t * f <= hi and self.c.building_mm[0] <= size * f <= self.c.building_mm[1] and (
                    not doors or self.c.opening_mm[0] <= median(doors) * f <= self.c.opening_mm[1]) and (
                    # feet taken for metres and inches for centimetres agree with their own numbers, but not with a door
                    not leaves or self.c.door_mm[0] <= median(leaves) * f <= self.c.door_mm[1]):
                fits.append(unit)
        return fits[0] if len(fits) == 1 else None

    # ---- 6. left over ------------------------------------------------------------------------------------------------
    def left_over(self) -> None:
        self.rest = _Drawing()
        for layer, lost in self.unread(self.d):
            far = max(lost, key=lambda s: s.length)
            self.add("wall_like_lines_unread", f"{len(lost)} line{'s' if len(lost) > 1 else ''} on \"{far.ref.layer}\" look like walls "
                     "or columns but were not read as such.", _on(far.a, far.b, far.length / 2), [s.ref for s in lost])
        if self.handles is None:
            return
        # The rest of the file, without the floors that are built from it too. A line of theirs inside this floor is no
        # line of theirs, unless its layer says so.
        rest = self.read(lambda h: h not in self.handles)
        far = self.outside(rest.segs, self.plan())
        inside = {s.ref for s in rest.segs} - {s.ref for s in far}
        mine = {s.ref for s in (*rest.segs, *rest.arcs) if s.ref.entity_handle not in self.elsewhere or (
            s.ref in inside and strip_floor_prefix(s.ref.layer, self.s) == s.ref.layer)}
        rest.segs, rest.arcs, rest.swings = ([s for s in x if s.ref in mine] for x in (rest.segs, rest.arcs, rest.swings))
        self.rest = rest
        lost = [s for s in rest.segs if self.role(s.layer) == "wall"] + [s for _, group in self.unread(rest) for s in group]
        if lost:
            self.add("outside_floors", f"{len(lost)} wall lines of the drawing are not part of this floor. Check that nothing "
                     "was left out.", _on(lost[0].a, lost[0].b, lost[0].length / 2), [s.ref for s in lost])

    def plan(self) -> Polygon:
        """The ground this floor covers."""
        f = self.floor
        inner = [Polygon(x.polygon) for x in (*f.rooms, *f.boundaries)] + [Polygon(g.exterior) for g in _polygons(self.body)]
        return unary_union([*inner, *([] if f.rooms or f.boundaries else [self.body.convex_hull])]).buffer(self.tol)

    def not_used(self) -> None:
        """Whatever is left of the drawing after all that: lines in or at the plan, and closed or wall-like shapes beside it,
        that the model does not show, no finding names, and that do not say themselves that they are something else."""
        zones = [(self.opening_zone(w, span, "door"), w, span) for w, span, _ in self.undone()]
        known = unary_union([self.built, self.steps, self.made, self.fitted, *(z for z, _, _ in zones)])
        zones += [(self.opening_zone(self.walls[i], span, o.kind), self.walls[i], span) for i, span, o in self.openings]
        doors = {s.ref for s in self.rest.swings if s.kind in ("door", "either")}
        plan, leaves = self.plan(), self.open_leaves()
        segs = [s for s in (*self.d.segs, *self.d.arcs, *self.rest.segs, *self.rest.arcs) if not self.harmless(s) and not self.view(s, plan)]
        over = [s for s in self.outside(segs, known) if s.length > self.tol and s.ref not in leaves]
        ready, shapes = prep(plan), [LineString([s.a, s.b]) for s in over]
        left = [s for s in (*self.left, *self.jambs(), *self.in_the_way(segs, zones)) if s.ref not in self.told]
        for near in _clusters(shapes, self.c.symbol_gap_mm):
            self.tick()
            part = [over[i] for i in near if over[i].ref not in self.told]
            if sum(s.length for s in part) < self.c.stub_mm:
                continue
            here = [over[i] for i in near if over[i].ref not in self.told and ready.intersects(shapes[i])]
            left += here if here else part if any(s.ref in doors for s in part) or self.annex([shapes[i] for i in near], plan) else []
        if left:
            far = max(left, key=lambda s: s.length)
            places = sorted(left, key=lambda s: -s.length)
            layers = sorted({s.layer: s.ref.layer if s.ref.layer.upper().endswith(s.layer) else s.layer for s in left}.values())
            self.add("drawn_not_used", f"Lines on these layers were not used for the model: {', '.join(layers)}. "
                     "Check that nothing is missing.", _on(far.a, far.b, far.length / 2), [s.ref for s in places])

    def view(self, s: _Seg, plan) -> bool:
        """Whether a line beside the plan is on a layer named for another view of the building: an elevation, a section, a detail."""
        return bool(set(_words(s.layer)) & set(self.c.view_words)) and not plan.intersects(LineString([s.a, s.b]))

    def open_leaves(self) -> set[SourceRef]:
        """The swings and leaves of doors that the check found in the model; both may reach further than the gap is wide."""
        out, ink = {r for r in self.slid if r.entity_handle in self.matched}, _grouped((*self.d.segs, *self.d.arcs), lambda s: s.ref)
        for s in self.d.swings:
            if s.ref.entity_handle in self.matched:
                own = [*(g for g in self.leaf_lines(s) if self.role(g.layer) in ("door", "either")), *(self.leaf(s) if s.loose else ())]
                out |= {s.ref} | {g.ref for g in own
                        if _short(MultiPoint([q for x in ink[g.ref] for q in (x.a, x.b)])) <= self.c.leaf_max_mm}
        return out

    def opening_zone(self, w: _Wall, span: Span, kind: str) -> Polygon:
        """Where the lines of a door or window lie: its gap with the frame, and the sweep of its leaf or its sill."""
        width = span[1] - span[0]
        f = max(self.c.opening_tol_mm, self.c.opening_tol_ratio * width)
        h = w.t / 2 + (width + f if kind == "door" else self.c.sill_mm)
        return Polygon([w.at(span[0] - f, -h), w.at(span[1] + f, -h), w.at(span[1] + f, h), w.at(span[0] - f, h)])

    def jambs(self) -> list[_Seg]:
        """Lines on other layers straight across a wall that is solid in the model."""
        out = []
        for i, w in enumerate(self.walls):
            solid = _minus((0.0, w.length), [*self.crossed(i), *(s for n, s, _ in self.openings if n == i), *self.own.get(i, [])])
            found = []
            for n in self.all_tree.query(w.body(), predicate="intersects"):
                s = self.d.segs[int(n)]
                (a, va), (b, vb) = w.to(s.a), w.to(s.b)
                if (abs(a - b) <= self.tol and min(va, vb) <= self.tol - w.t / 2 and max(va, vb) >= w.t / 2 - self.tol
                        and self.role(s.layer) != "wall" and not s.fill and not self.harmless(s) and not self.users(i, (a + b) / 2)
                        and any(p + self.c.near_tols * self.tol < (a + b) / 2 < q - self.c.near_tols * self.tol for p, q in solid)):
                    found.append(((a + b) / 2, s))
            at = sorted(a for a, _ in found)
            if len(at) < self.s.block_min_treads or median(b - a for a, b in pairwise(at)) >= self.c.opening_min_mm:  # else a hatch
                out += [s for _, s in found]
        return out

    def annex(self, lines: list[LineString], plan) -> bool:
        """Whether lines beside the plan may be a building: they close a space, and are not the frame around the plan."""
        return not self.frame(lines, plan) and any(not p.buffer(-self.c.lone_space_mm / 2).is_empty for p in polygonize(unary_union(lines)))

    def frame(self, lines: list[LineString], plan) -> bool:
        """Whether lines are the frame of the sheet: one closed rectangle, perhaps with a title table
        in it, well away from the plan on every side."""
        (x0, y0, x1, y1), (a0, b0, a1, b1) = MultiLineString(lines).bounds, plan.bounds
        if min(a0 - x0, b0 - y0, x1 - a1, y1 - b1) < self.c.lone_space_mm:
            return False  # not well away on every side, whatever they close
        parts = list(polygonize(unary_union(lines)))
        around = next((p for p in parts if p.contains(plan)), None)
        if around is None or around.exterior.distance(plan) < self.c.lone_space_mm:
            return False
        sheet = unary_union(parts)
        return sheet.geom_type == "Polygon" and around.area >= self.c.sheet_share * sheet.area and (
            sheet.area >= self.s.roof_rect_fill * sheet.minimum_rotated_rectangle.area)

    def named(self, layer: str) -> bool:
        """Whether the layer's name says it holds walls or columns, whatever else it says."""
        return any(w in layer for w in (*(w for w, r in self.s.layer_name_hints if r == "wall"), *self.c.solid_words))

    def unread(self, d: _Drawing) -> list[tuple[str, list[_Seg]]]:
        """Lines that may be walls, on layers nobody read as walls: every line where the layer's name says so, else double ones."""
        by_layer: dict[str, list[_Seg]] = {}
        ground = self.plan()
        for s in d.segs:
            if self.view(s, ground):
                continue
            if self.role(s.layer) != "wall" and s.layer not in self.s.column_layers:
                by_layer.setdefault(s.layer, []).append(s)
        for s in d.arcs:
            by_layer.setdefault(s.layer, []).append(s)
        out = self.quiet_shapes(d)
        for layer, segs in sorted(by_layer.items()):
            if self.role(layer) is None and self.named(layer) and layer not in self.s.column_layers:
                lost = [p for g in self.stray(segs) for p in g]
            else:
                out_of = self.outside(self.outside(segs, self.built), self.steps)
                shapes = [LineString([s.a, s.b]) for s in out_of]
                frames = {i for g in _clusters(shapes, self.c.symbol_gap_mm) if self.frame([shapes[i] for i in g], ground) for i in g}
                lost = self.wall_like([s for i, s in enumerate(out_of) if i not in frames], self.layer_kind(layer))
            if lost:
                out.append((layer, lost))
        return out

    def quiet_shapes(self, d: _Drawing) -> list[tuple[str, list[_Seg]]]:
        """What looks like a building among the lines that say they are something else: a column, a stretch of wall, a stair,
        a space beside the plan, a second ring of walls around it."""
        groups: dict[tuple[str, str], list[_Seg]] = {}
        squares = self.filled_squares(d.segs)
        for s in d.segs:
            if self.role(s.layer) != "wall" and (not s.fill or s.closed in squares) and (kind := self.kind(s)) not in ("", "own"):
                groups.setdefault((s.layer, kind), []).append(s)
        plan, out = self.plan(), []
        for (layer, kind), segs in sorted(groups.items()):
            self.tick()
            free = self.outside(self.outside(segs, self.built), self.steps)
            if not free:
                continue
            shapes = [LineString([s.a, s.b]) for s in free]
            tree, ink = STRtree(shapes), MultiLineString(shapes)
            found = [p for p in self.closed_shapes(segs, free) if self.solid_shape(p, "note" if any(
                p.symmetric_difference(q).area <= (1 - self.c.solid_fill) * p.area for q in squares.values()) else kind, tree) and p.intersects(plan)]
            found += self.yard_spaces(ink, plan) + self.rings(ink, plan)
            ground = prep(unary_union([p.exterior.buffer(self.c.outline_tol_mm) for p in found]))
            lost = [s for s, shape in zip(free, shapes, strict=True) if ground.covers(shape)]
            if kind == "note":
                lost += [s for s in self.treads(free) if plan.covers(LineString([s.a, s.b])) and s.length <= self.c.stair_max_mm]
                lost += self.between_walls(segs)
            elif not self.overhead(layer):
                lost += [s for s in self.treads(free) if plan.covers(LineString([s.a, s.b])) and s.length <= self.c.stair_max_mm and sum(
                    shapes[n].crosses(LineString([s.a, s.b])) for n in tree.query(LineString([s.a, s.b]), predicate="intersects")) < 2]  # tiles
                lost += self.parting(self.between_walls(segs), segs)
            if lost:
                out.append((layer, list({id(s): s for s in lost}.values())))
        return out

    def overhead(self, layer: str) -> bool:
        return any(w.startswith(self.c.overhead_words) for w in _words(layer))

    def filled_squares(self, segs: Sequence[_Seg]) -> dict[int, Polygon]:
        """The filled squares and circles as large as a column, by their closed line."""
        out, (lo, hi) = {}, self.c.column_mm
        for k, g in _grouped((s for s in segs if s.filled and s.closed), lambda s: s.closed).items():
            if len(g) > 2 and (p := Polygon([s.a for s in g])).is_valid and p.area and self.full(p):
                a, b = _sides(p)
                if lo <= a and b <= min(hi, self.c.square_ratio * a):
                    out[k] = p
        return out

    def thick(self, lines, by: float):
        """Lines with a width. Each on its own first: one buffer around thousands of crossing lines takes minutes, and no clock stops it."""
        lines = list(getattr(lines, "geoms", lines))
        tree, met = STRtree(lines), 0
        for n in range(0, len(lines), self.c.tick_every):
            self.tick()
            met += tree.query(lines[n:n + self.c.tick_every], predicate="crosses").shape[1] / 2
            if met > self.c.crossings_max:
                raise _OutOfTime
        return unary_union([g.buffer(by, quad_segs=4) for g in lines])

    def closed_shapes(self, segs: Sequence[_Seg], free: Sequence[_Seg]) -> list[Polygon]:
        """The rectangles and circles that lines close, alone or with a wall: closed lines as drawn, and what `free` cuts off."""
        def large(p: Polygon) -> bool:
            a, b = _sides(p)
            return a >= self.s.wall_thickness_min_mm and b >= self.c.column_mm[0] and self.full(p)

        whole = {k: g for k, g in _grouped(segs, lambda s: s.closed).items() if k}
        out = [Polygon([s.a for s in g]) for g in whole.values() if len(g) > 2]
        out = [p for p in out if p.is_valid and p.area and large(p) and p.difference(self.built).area >= p.area / 2]
        thin = self.c.outline_tol_mm
        ink = [LineString([s.a, s.b]) for s in free]
        lines, near = self.thick(ink, thin), STRtree(ink)
        holes, tree = [r for g in _polygons(unary_union([lines, self.built])) for r in g.interiors], STRtree(out)
        for n, r in enumerate(holes):  # the rest are rooms of the model
            if n % self.c.tick_every == 0:
                self.tick()
            for p in _polygons(Polygon(r).buffer(thin, join_style="mitre")):
                if (large(p) and p.exterior.intersection(self.thick(near.geometries[near.query(p, predicate="dwithin", distance=2 * thin)], 2 * thin)
                                                         ).length >= self.c.drawn_share * p.length
                        and not any(p.symmetric_difference(q).area <= (1 - self.c.solid_fill) * p.area for q in tree.geometries[tree.query(p)])):
                    out.append(p)
        return out

    def full(self, p: Polygon) -> bool:
        """Whether a shape is a rectangle or a circle."""
        return p.area >= self.c.solid_fill * p.minimum_rotated_rectangle.area or (
            4 * math.pi * p.area >= self.c.solid_fill * p.length ** 2)

    def solid_shape(self, p: Polygon, kind: str, ink: STRtree) -> bool:
        """Whether a closed shape on a layer of notes or furniture is a stretch of wall or a column."""
        a, b = _sides(p)
        lo, hi = self.c.column_mm
        if self.s.wall_thickness_min_mm <= a <= self.widest() and b >= self.c.pair_joined_min_mm:
            if not self.alone(p, ink):
                return False
            against = p.exterior.intersection(self.built.buffer(self.tol)).length  # a shelf or a heater stands along a wall
            touches = against > 0
            return against < b / 2 and (kind != "thing" or touches or b >= self.c.pair_min_mm)
        return (kind != "thing" and a >= lo and b <= hi and self.alone(p, ink)
                and not any(p.contains(Point(q)) for t in self.d.texts for q in (t.at, t.mid)))

    def widest(self) -> float:
        return self.c.quiet_wall_ratio * max((w.t for w in self.walls), default=self.s.wall_thickness_max_mm)

    def alone(self, p: Polygon, ink: STRtree) -> bool:
        """Whether no other line of its layer meets the shape: it is no tile, no cell of a table and no part of a symbol."""
        tol = self.c.outline_tol_mm
        near = p.buffer(self.c.symbol_gap_mm).difference(p.exterior.buffer(tol))
        return sum(ink.geometries[i].intersection(near).length for i in ink.query(near, predicate="intersects")) <= tol

    def yard_spaces(self, ink, plan) -> list[Polygon]:
        """Spaces as large as a room that lines close beside the plan, some of them open for a door."""
        half, out = self.c.door_gap_mm / 2, []
        # a shape that hangs on a line all around the plan is a cell of the title table, or a part of the plot
        sheet = [g for g in _polygons(self.thick(ink, self.c.outline_tol_mm)) if any(Polygon(r).contains(plan) for r in g.interiors)]
        drawn, inner = self.thick(ink, self.c.symbol_gap_mm), plan.buffer(-self.t)
        for grow in (self.c.outline_tol_mm, half):
            self.tick()
            solid = unary_union([self.thick(ink, grow), self.built] if grow < half else [self.thick(ink, grow)])
            for p in (p for g in _polygons(solid) for r in g.interiors
                      if Polygon(r).area >= (self.c.annex_mm - 2 * grow) ** 2 / 2 for p in _polygons(Polygon(r).buffer(grow, join_style="mitre"))):
                if (not p.intersects(inner) and p.distance(plan) <= self.c.annex_reach_mm
                        and not p.buffer(-self.c.annex_mm / 2).is_empty
                        and p.exterior.intersection(drawn).length >= self.c.annex_drawn * p.length
                        and not any(g.intersects(p.exterior) for g in sheet)
                        and all(self.named_so(t) or not re.search(r"[^\W\d_]{3}", t.text) for t in self.d.texts if p.contains(Point(t.mid)))):
                    out.append(p)
        return out

    def rings(self, ink, plan) -> list[Polygon]:
        """The two faces of a wall all around the plan, nearer than the frame of a sheet."""
        around = [Polygon(r) for g in _polygons(self.thick(ink, self.c.outline_tol_mm)) for r in g.interiors]
        around = sorted((p for p in around if p.contains(plan) and p.exterior.distance(plan) < self.c.lone_space_mm), key=lambda p: p.area)
        return [q for a, b in pairwise(around) for p in (a, b) for q in _polygons(p.buffer(self.c.outline_tol_mm, join_style="mitre"))
                if self.s.wall_thickness_min_mm <= a.exterior.distance(b.exterior) <= self.widest()]

    def in_line(self, segs: Sequence[_Seg]) -> list[list[_Seg]]:
        """Straight lines grouped with those that go on from them, across a doorway at most and never through a wall:
        a wall may be drawn in pieces."""
        def split(items: list, key, tol: float) -> list[list]:
            items = sorted(items, key=key)
            cuts = [0, *(n for n in range(1, len(items)) if key(items[n]) - key(items[n - 1]) > tol), len(items)]
            return [items[p:q] for p, q in pairwise(cuts)]

        if not segs:
            return []
        out, shut = [[s] for s in segs if s.curved or not s.length], prep(self.built)
        zero = segs[0].a  # near the plan, so that a tiny turn moves no line sideways
        for same in _grouped((s for s in segs if not s.curved and s.length), lambda s: (s.layer, s.axis)).values():
            for turned in split(same, lambda s: (math.atan2(s.b[1] - s.a[1], s.b[0] - s.a[0]) + 0.01) % math.pi, self.c.parallel_ratio / 10):
                turn = math.atan2(turned[0].b[1] - turned[0].a[1], turned[0].b[0] - turned[0].a[0])
                ahead = zero[0] + math.cos(turn), zero[1] + math.sin(turn)
                for row in split(turned, lambda s, to=ahead: _rel(zero, to, _on(s.a, s.b, s.length / 2))[1], self.c.outline_tol_mm):
                    spans = sorted(((*sorted((_rel(zero, ahead, s.a)[0], _rel(zero, ahead, s.b)[0])), n) for n, s in enumerate(row)))
                    chain, end = [row[spans[0][2]]], spans[0][1]
                    for p, q, n in spans[1:]:
                        if p - end > self.c.door_mm[1] or p > end and shut.intersects(Point(_on(zero, ahead, (p + end) / 2))):
                            out.append(chain)
                            chain = []
                        chain, end = [*chain, row[n]], max(end, q)
                    out.append(chain)
        return out

    def between_walls(self, segs: Sequence[_Seg]) -> list[_Seg]:
        """Single lines from one wall to another that stop at both: an axis goes on, a line for a floor finish says so."""
        shut, out, whole = prep(self.built), [], list(segs)
        for row in self.in_line(segs):
            a = max((p for s in row for p in (s.a, s.b)), key=lambda p: math.dist(p, row[0].a))
            b = max((p for s in row for p in (s.a, s.b)), key=lambda p: math.dist(p, a))
            if len(row) > 1 and sum(s.length for s in row) >= self.c.half_ratio * math.dist(a, b):
                whole.append(replace(max(row, key=lambda s: s.length), a=a, b=b))
        for s in whole:
            line = LineString([s.a, s.b])
            if s.length >= self.c.pair_joined_min_mm and not s.curved and not s.axis and shut.intersects(Point(s.a)) and shut.intersects(Point(s.b)) and (
                    line.intersection(self.built).length <= 2 * self.c.near_tols * self.tol) and not self.steps.intersects(line):
                out.append(s)
        return out

    def parting(self, lines: Sequence[_Seg], segs: Sequence[_Seg]) -> list[_Seg]:
        """Those `lines` from wall to wall that part a room in two, and are none of a row or a grid of `segs`."""
        rooms, wide, out = [Polygon(r.polygon, r.holes) for r in self.floor.rooms], self.c.part_min_mm, []
        for s in lines:
            line = LineString([s.a, s.b])
            cut = LineString([_on(s.a, s.b, -self.t), _on(s.a, s.b, s.length + self.t)]).buffer(self.c.outline_tol_mm)
            if not any(sum(not g.buffer(-wide / 2).is_empty for g in _polygons(r.difference(cut))) > 1
                       for r in rooms if r.intersection(line).length >= self.c.half_ratio * s.length):
                continue
            for o in segs:
                (a, va), (b, vb) = _rel(s.a, s.b, o.a), _rel(s.a, s.b, o.b)
                if (self.tol < abs(va + vb) / 2 <= wide and abs(va - vb) <= self.c.parallel_ratio * abs(a - b)
                        and _overlap((0.0, s.length), (min(a, b), max(a, b))) >= self.c.half_ratio * s.length) or line.crosses(LineString([o.a, o.b])):
                    break
            else:
                out.append(s)
        return out

    def in_the_way(self, segs: Sequence[_Seg], zones: Sequence[tuple[Polygon, _Wall, Span]]) -> list[_Seg]:
        """What stands in the sweep of a door or at a window and is no part of it: a column, a pier, a stretch of wall."""
        out = []
        tree = STRtree([LineString([s.a, s.b]) for s in segs])
        whole = _grouped([s for s in segs if s.closed], lambda s: s.closed)
        for zone, w, span in zones:
            self.tick()
            near = [segs[int(i)] for i in sorted(tree.query(zone, predicate="intersects"))]
            swing = {s.group for s in self.d.arcs if s.block and zone.intersects(Point(s.a))}  # the symbol draws its own frame
            near = [s for s in near if s.group not in swing and not s.fill]
            near = list({id(s): s for n in near for s in (whole[n.closed] if n.closed else [n])}.values())
            free = self.outside(near, self.built)
            free = self.not_treads(free)

            def sill(shape, w=w, span=span) -> bool:  # a sill or a step lies at the wall, as wide as the opening
                at = [w.to(q) for q in shape]
                along = (min(a for a, _ in at), max(a for a, _ in at))
                return (_overlap(along, span) >= self.c.sill_share * (span[1] - span[0])
                        and min(abs(v) for _, v in at) <= w.t / 2 + self.tol + self.c.leaf_max_mm)

            shapes = [p for p in self.closed_shapes(near, free) if zone.buffer(self.tol).intersection(p).area >= p.area / 2]
            for p in shapes:
                a, _ = _sides(p)
                if a >= self.c.column_mm[0] and not sill(p.exterior.coords):
                    edge = p.exterior.buffer(self.c.outline_tol_mm)
                    out += [s for s in free if edge.covers(LineString([s.a, s.b]))]
            long = [s for s in free if s.length >= self.c.stub_wall_mm and not s.curved]
            ends, layers = _ends(long), np.array([s.layer for s in long])
            mids = np.array([_on(s.a, s.b, s.length / 2) for s in long]).reshape(-1, 2)
            at = np.array([(w.to(s.a), w.to(s.b)) for s in long]).reshape(-1, 2, 2)
            first, last, off = at[:, :, 0].min(axis=1), at[:, :, 0].max(axis=1), abs(at[:, :, 1]).min(axis=1)
            prepare([zone, self.built])
            for i, s in enumerate(long):
                self.tick()
                along, side = _across(s.a, s.b, ends[:i])
                away, both = abs(side.sum(axis=1)) / 2, np.minimum(along.max(axis=1), s.length) - np.maximum(along.min(axis=1), 0.0)
                pairs = (abs(side[:, 0] - side[:, 1]) <= self.c.parallel_ratio * abs(along[:, 0] - along[:, 1])) & (
                    self.c.leaf_max_mm <= away) & (away <= self.widest()) & (both >= self.c.stub_wall_mm)
                sills = (np.minimum(np.maximum(last[:i], last[i]), span[1]) - np.maximum(np.minimum(first[:i], first[i]), span[0])
                         >= self.c.sill_share * (span[1] - span[0])) & (np.minimum(off[:i], off[i]) <= w.t / 2 + self.tol + self.c.leaf_max_mm)
                pairs = np.flatnonzero(pairs & ~sills & (layers[:i] == s.layer))
                middle = line_interpolate_point(linestrings(np.stack([np.broadcast_to(mids[i], (len(pairs), 2)), mids[pairs]], axis=1)), 0.5, normalized=True)
                pairs = pairs[contains(zone, middle) & ~contains(self.built, middle)]
                out += [long[n] for n in (i, *pairs)] if len(pairs) else []
        return list({id(s): s for s in out}.values())

    def wall_like(self, segs: list[_Seg], kind: str) -> list[_Seg]:
        """Double lines as far apart as the faces of a wall. `kind`: on a layer for notes or furniture, where only a pair
        that starts at a wall counts."""
        drawn_on = bool(kind)
        if kind:
            row = {id(s): g[0].run for g in self.in_line(segs) for s in g}
            segs = [replace(s, run=row[id(s)]) for s in segs]
        shapes = [LineString([s.a, s.b]) for s in segs]
        tree = STRtree(shapes)
        lo, hi = self.s.wall_thickness_min_mm - self.c.face_tol_mm, (self.widest() if drawn_on else self.s.wall_thickness_max_mm) + self.c.face_tol_mm
        double: dict[int, float] = {}
        length: dict[int, float] = {}
        joined: set[int] = set()
        near_wall = prep(self.built.buffer(self.tol))

        ends = _ends(segs)
        runs, curved = np.array([s.run for s in segs]), np.array([s.curved for s in segs])

        def beside(i: int, reach: float) -> tuple[np.ndarray, np.ndarray]:
            """The lines parallel to line i, some of them further than `reach`: (how far sideways, stretch of line i)."""
            s, near = segs[i], np.sort(tree.query(shapes[i].envelope.buffer(reach)))
            along, side = _across(s.a, s.b, ends[near])
            lo, hi = np.maximum(along.min(axis=1), 0.0), np.minimum(along.max(axis=1), s.length)
            ratio = np.where(s.curved & curved[near], self.c.turned_ratio, self.c.parallel_ratio)
            ok = (runs[near] != s.run) & (hi > lo) & (abs(side[:, 0] - side[:, 1]) <= ratio * abs(along[:, 0] - along[:, 1]))
            return side[ok].mean(axis=1), np.column_stack((lo[ok], hi[ok]))

        for s in segs:
            length[s.run] = length.get(s.run, 0.0) + s.length
            if any(near_wall.intersects(Point(p)) for p in (s.a, s.b)):
                joined.add(s.run)
        least = {run: self.c.pair_min_mm if kind in ("thing", "own") or run not in joined else self.c.pair_joined_min_mm for run in length}
        for i, s in enumerate(segs):
            if i % self.c.tick_every == 0:
                self.tick()
            if length[s.run] < least[s.run] - self.tol:
                continue  # too short, whatever runs beside it
            most = min(hi, self.widest() + self.c.face_tol_mm) if s.axis else hi  # further apart, they are two axes
            far, spans = beside(i, hi)
            ok = (lo <= abs(far)) & (abs(far) <= most)
            far, spans = far[ok], spans[ok]
            if len(far):
                n = self.s.block_min_treads
                offsets = np.sort(np.append(beside(i, n * abs(far).max())[0], 0.0))
                on = self.evenly(offsets, far, n)
                steps, rest = far[on], np.flatnonzero(~on)
                for k in range(0, len(steps), 32):  # and every second or third of such lines; a few steps at a time settle most
                    v, step = far[rest][:, None], steps[k:k + 32]
                    rest = rest[~(abs(v - np.round(v / step) * step) <= self.c.face_tol_mm).any(axis=1)]
                spans = spans[rest]
            double[s.run] = double.get(s.run, 0.0) + sum(b - a for a, b in _merge(map(tuple, spans.tolist())))
        long = [s for s in segs if double.get(s.run, 0.0) >= least[s.run]]
        if not drawn_on:
            return long
        lone = self.lone_spaces([s for s in long if s.run not in joined], hi)
        return [s for s in long if s.run in joined or any(p.distance(LineString([s.a, s.b])) <= max(hi, self.c.door_gap_mm) for p in lone)]

    def lone_spaces(self, segs: list[_Seg], reach: float) -> list[Polygon]:
        """The spaces that double lines close beside what was built: rooms, whatever their layer says. Inside the built
        plan such lines are a rug or a table; around it they are the frame of the sheet."""
        if not segs:
            return []
        plan = unary_union([Polygon(g.exterior) for g in _polygons(self.body)])
        half = max(reach, self.c.door_gap_mm) / 2
        lines = unary_union([LineString([s.a, s.b]).buffer(half) for s in segs])
        return [p for g in _polygons(lines) for h in g.interiors if not (p := Polygon(h)).intersects(plan)
                and not p.buffer(half - self.c.lone_space_mm / 2).is_empty]

    def evenly(self, offsets: np.ndarray, steps: np.ndarray, count: int) -> np.ndarray:
        """Which of `steps` go on and on in `offsets` (in order): treads, tiles or a hatch, not the two faces of a wall."""
        total, ends = np.ones(len(steps), dtype=int), np.append(offsets, np.inf)
        for way in (1, -1):
            on = np.ones(len(steps), dtype=bool)
            for k in range(1, count):
                at = way * k * steps
                on &= ends[np.searchsorted(offsets, at - self.c.face_tol_mm)] <= at + self.c.face_tol_mm
                total += on
        return total >= count


def _words(name: str) -> list[str]:
    return re.findall(r"[^\W\d_]+", name)


def _sides(p: Polygon) -> list[float]:
    """The two sides of the rectangle around a shape, the shorter first."""
    return sorted(math.dist(a, b) for a, b in pairwise(list(p.minimum_rotated_rectangle.exterior.coords)[:3]))


def _short(points: MultiPoint) -> float:
    box = points.minimum_rotated_rectangle
    return _sides(box)[0] if box.geom_type == "Polygon" else 0.0


def _grouped(items, key) -> dict:
    out: dict = {}
    for i in items:
        out.setdefault(key(i), []).append(i)
    return out


_FEET = re.compile(r"""^\s*(?:(\d+(?:\.\d+)?)\s*')?\s*-?\s*(?:(\d+(?:\.\d+)?)?(?:\s*(\d+)/(\d+))?\s*(?:"|''))?\s*$""")
_NUMBER = re.compile(r"""(?:\d+(?:\.\d+)?\s*'(?!')\s*-?\s*)?\d+(?:\.\d+)?(?:[ -]\d+/\d+|/\d+)?\s*(?:"|'')|\d+(?:\.\d+)?\s*'(?!')|\d+/\d+|"""
                     r"""\d+(?:[.,]\d+)?\s*(?:(?:mm|cm|m)\b)?""", re.IGNORECASE)
_TIMES = re.compile(r"(\d+)\s*[x×@*]\s*(\d+(?:[.,]\d+)?\s*(?:(?:mm|cm|m)\b)?)", re.IGNORECASE)
_THOUSANDS = re.compile(r"""(?<![\d.,'’])\d{1,3}(?:[ \u00a0\u2009\u202f'’]\d{3})+(?![\d"'’/])""")  # 9 000 and 8'000, but not 8'100"
_METRIC = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*(mm|cm|m)?\s*$", re.IGNORECASE)


def _joined(text: str) -> str:
    """The text without the separators of thousands. Long runs of spaces and digits are cut short (no length has 15
    digits): the patterns below would try every way to split them, for minutes."""
    text = _THOUSANDS.sub(lambda m: re.sub(r"\D", "", m[0]), text)
    return re.sub(r"\d{16,}", lambda m: m[0][:15], re.sub(r"\s{3,}", "  ", text))


def _stated(text: str) -> tuple[float, float | None] | None:
    """(number, mm per unit or None when no unit is written) of a dimension text; None when it is not one length."""
    text = _joined(text)
    if m := _METRIC.match(text):
        unit = {"mm": 1.0, "cm": 10.0, "m": 1000.0}.get((m[2] or "").lower())
        return float(m[1].replace(",", ".")), unit
    if (m := _FEET.match(text)) and any(m.groups()):
        feet, inch, n, d = m.groups()
        if d is None or int(d):
            return float(feet or 0) * 12 + float(inch or 0) + (int(n) / int(d) if n else 0), 25.4
    return None


def _numbers(text: str) -> list[tuple[float, float | None]]:
    """Every length that may be written in a text with other words: CLEAR 9000, L=9000, 9000 (3 BAYS), 3 x 1200."""
    text = _joined(text)
    out = [n for m in _NUMBER.finditer(text) if (n := _stated(m[0]))]
    out += [(int(m[1]) * n[0], n[1]) for m in _TIMES.finditer(text) if (n := _stated(m[2]))]
    big = any(v >= 100 for v, _ in out)
    return [(v, unit) for v, unit in out if unit or v % 1 or v >= 100 or not big]  # beside a length, 3 is a count
