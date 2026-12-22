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

from ezdxf import path as ezpath
from shapely import STRtree
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box
from shapely.ops import unary_union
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


class _OutOfTime(Exception):
    pass


@dataclass(frozen=True)
class _Seg:
    a: Pt
    b: Pt
    layer: str  # upper case, floor prefix stripped
    ref: SourceRef
    group: int  # the top-level entity it came from

    @property
    def length(self) -> float:
        return math.dist(self.a, self.b)


@dataclass(frozen=True)
class _Swing:
    centre: Pt
    ends: tuple[Pt, Pt]
    radius: float
    kind: str | None  # what its layer or block says
    ref: SourceRef
    group: int


@dataclass(frozen=True)
class _Text:
    text: str
    at: Pt
    ref: SourceRef


@dataclass
class _Drawing:
    segs: list[_Seg] = field(default_factory=list)
    swings: list[_Swing] = field(default_factory=list)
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


def check_drawing(
    doc, floor: Floor, *, scale: float, offset: Pt, handles: Collection[str] | None, wall_layers: Collection[str],
    opening_layers: dict[str, str], read_by_shape: bool, scale_proven: bool, scoped: bool, issues: Sequence[Issue] = (),
    edits: Sequence = (), edit_ids: Collection[str] = (), settings: Settings = DEFAULTS, limits: CheckThresholds = CHECK,
) -> Check:
    """Compare `floor` with the raw entities of `doc`. Never raises and never passes for lack of evidence."""
    floors = [CheckFloor(floor_id=floor.id, scale=scale, offset=offset)]
    try:
        run = _Run(doc, floor, scale, offset, handles, {w.upper() for w in wall_layers}, opening_layers, read_by_shape,
                   scale_proven, scoped, issues, edits, set(edit_ids), settings, limits)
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
    tree, seen, out = STRtree(points), set(), []
    for i in range(len(points)):
        if i in seen:
            continue
        seen.add(i)
        todo, group = [i], []
        while todo:
            j = todo.pop()
            group.append(j)
            for n in tree.query(points[j], predicate="dwithin", distance=reach):
                if int(n) not in seen:
                    seen.add(int(n))
                    todo.append(int(n))
        out.append(sorted(group))
    return out


def _near(boxes: Sequence[tuple[float, float, float, float]], reach: float, size: float) -> list[list[int]]:
    """Indexes of boxes close to each other, in groups no larger than `size` (or their largest box), so that the
    place of a finding still says where to look."""
    groups: list[tuple[list[float], list[int]]] = []
    for i, b in enumerate(boxes):
        for g, members in groups:
            both = [min(g[0], b[0]), min(g[1], b[1]), max(g[2], b[2]), max(g[3], b[3])]
            if max(b[0] - g[2], g[0] - b[2], b[1] - g[3], g[1] - b[3]) <= reach and (
                    max(both[2] - both[0], both[3] - both[1]) <= size or both == g):
                g[:] = both
                members.append(i)
                break
        else:
            groups.append((list(b), [i]))
    return [m for _, m in groups]


class _Run:
    def __init__(self, doc, floor, scale, offset, handles, wall_layers, opening_layers, read_by_shape, scale_proven,
                 scoped, issues, edits, edit_ids, settings, limits):
        self.doc, self.floor, self.k, self.offset, self.handles = doc, floor, scale, offset, handles
        self.wall_layers, self.opening_layers, self.read_by_shape = wall_layers, opening_layers, read_by_shape
        self.scale_proven, self.scoped, self.issues = scale_proven, scoped, issues
        self.edits, self.edit_ids, self.s, self.c = edits, edit_ids, settings, limits
        self.end = time.monotonic() + limits.max_seconds
        self.findings: list[CheckFinding] = []
        self.layers: dict[str, tuple[str, str | None]] = {}

    def tick(self) -> None:
        if time.monotonic() > self.end:
            raise _OutOfTime

    def add(self, code: str, message: str, at: Pt | None = None, refs: Iterable[SourceRef] = ()) -> None:
        self.findings.append(CheckFinding(
            code=code, message=message, floor_id=self.floor.id,
            position=None if at is None else (round(at[0], 1), round(at[1], 1)),
            sources=list(dict.fromkeys(refs))[: self.s.unmapped_ref_cap]))

    def all(self) -> str | None:
        own = self.read(lambda h: self.handles is None or h in self.handles)
        self.d = own
        self.wall_segs = [s for s in own.segs if self.role(s.layer) == "wall"]
        self.walls = []
        for w in self.floor.walls:
            a, b = w.centreline.start, w.centreline.end
            n = math.dist(a, b)
            if n > 0:
                self.walls.append(_Wall(w.id, a, ((b[0] - a[0]) / n, (b[1] - a[1]) / n), n, w.thickness.value,
                                        any(r.format == "edit" for r in w.sources), tuple(w.sources)))
        if not self.wall_segs:
            return "No wall lines were found in the drawing, so there is nothing to compare the model with."
        if not self.walls:
            self.add("no_walls_built", "The drawing shows walls, but none were built.", None, [s.ref for s in self.wall_segs])
        self.t = median(w.t for w in self.walls) if self.walls else self.s.wall_thickness_min_mm
        self.tol = max(self.c.face_tol_mm, self.c.face_tol_ratio * self.t)
        self.seg_tree = STRtree([LineString([s.a, s.b]) for s in self.wall_segs])
        self.place_openings()
        self.excused = self.edit_zones()
        self.trust_notes()
        for step in (self.not_built, self.not_drawn, self.symbols, self.rooms, self.scale, self.left_over):
            self.tick()
            step()
        self.findings = self.grouped()
        return None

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
                hint = next((r for word, r in self.s.layer_name_hints if word in layer), None)
                kind = {"door": "door", "window": "window", "door or window": "either"}.get(hint or "")
            self.layers[layer] = (layer, kind)
        return self.layers[layer][1]

    def annotation(self, layer: str) -> bool:
        return any(fnmatchcase(layer, p) for p in self.s.auto_skip_layer_patterns)

    def read(self, wanted) -> _Drawing:
        d = _Drawing()
        for n, e in enumerate(self.doc.modelspace()):
            if n % 200 == 0:
                self.tick()
            try:
                if wanted(e.dxf.handle):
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
        if self.role(layer) and not self.shown(e, raw):
            d.hidden.setdefault(raw, []).append(ref)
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
            for part in parts:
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
        elif kind in _TEXTS:
            text = " ".join((e.plain_text() if kind != "ATTRIB" else e.dxf.text).split())
            at = e.dxf.insert if kind == "MTEXT" else e.get_placement()[1]
            if text:
                d.texts.append(_Text(text, self.mm(at if kind == "MTEXT" else e.ocs().to_wcs(at)), ref))
        elif kind == "DIMENSION":
            self.dimension(d, e, ref)
        elif kind == "ARC":
            self.arc(d, e, layer, ref, group)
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

    def path(self, d: _Drawing, e, layer, ref, group) -> None:
        paths = ezpath.from_hatch(e) if e.dxftype() in ("HATCH", "MPOLYGON") else [ezpath.make_path(e)]
        for p in paths:
            for sub in p.sub_paths():
                pts = [self.mm(v) for v in sub.flattening(self.s.arc_chord_sagitta_mm / self.k)]
                if any(not math.isfinite(c) for q in pts for c in q):
                    raise ValueError("coordinates are not numbers")
                d.segs += [_Seg(a, b, layer, ref, group) for a, b in pairwise(pts) if math.dist(a, b) > self.s.tolerance_mm]

    def arc(self, d: _Drawing, e, layer, ref, group) -> None:
        turn = (e.dxf.end_angle - e.dxf.start_angle) % 360
        r = abs(e.dxf.radius) * self.k
        lo, hi = self.s.block_swing_span_deg
        if lo <= turn <= hi and self.c.swing_radius_mm[0] <= r <= self.c.swing_radius_mm[1]:
            kind = self.role(layer) or d.group_kind.get(group)
            d.swings.append(_Swing(self.mm(e.ocs().to_wcs(e.dxf.center)), (self.mm(e.start_point), self.mm(e.end_point)), r,
                                   kind if kind != "wall" else None, ref, group))
        else:
            self.path(d, e, layer, ref, group)

    def dimension(self, d: _Drawing, e, ref) -> None:
        if e.dimtype & 7 not in (0, 1) or not (e.dxf.hasattr("defpoint2") and e.dxf.hasattr("defpoint3")):
            return
        a, b = e.dxf.defpoint2, e.dxf.defpoint3
        length = math.dist((a.x, a.y), (b.x, b.y))
        if e.dimtype & 7 == 0:  # measured along its own direction only
            t = math.radians(e.dxf.get("angle", 0))
            length = abs((b.x - a.x) * math.cos(t) + (b.y - a.y) * math.sin(t))
        text = e.dxf.get("text", "")
        if text in ("", "<>"):  # what the CAD program wrote when it drew the dimension
            block = self.doc.blocks.get(e.dxf.get("geometry", "") or "")
            shown = [x.plain_text() for x in block.query("TEXT MTEXT")] if block is not None else []
            text = shown[0] if len(shown) == 1 else ""
        if text and length > 0:
            d.dims.append((length, text, self.mm(((a.x + b.x) / 2, (a.y + b.y) / 2)), ref))

    # ---- the user's own edits and other context ----------------------------------------------------------------------
    def edit_zones(self):
        """Where the user changed the model: a difference there is their decision, not a reading error."""
        zones = []
        for e in self.edits:
            for x in (e, getattr(e, "target", None)):
                if x is None or not hasattr(x, "start"):
                    continue
                t = getattr(x, "thickness", None) or getattr(getattr(e, "target", None), "thickness", None) or self.t
                zones.append(LineString([x.start, x.end]).buffer(t / 2 + self.tol, cap_style="square"))
        zones += [w.body(self.tol) for w in self.walls if w.edited]
        return unary_union(zones) if zones else Polygon()

    def excuse(self, p: Pt) -> bool:
        return not self.excused.is_empty and self.excused.intersects(Point(p))

    def trust_notes(self) -> None:
        if self.read_by_shape:
            names = sorted({s.ref.layer for s in self.wall_segs})
            self.add("walls_read_by_shape", "No layer name says which lines are walls, so they were recognised by their shape, "
                     f"on: {', '.join(names)}. Compare the walls with your drawing.", None, [s.ref for s in self.wall_segs])
        for kind, group in sorted(_grouped(self.d.unread, lambda u: u[0]).items()):
            what = "a linked file that is missing" if kind == "XREF" else f"{kind.lower()} objects that could not be read"
            self.add("unread_objects", f"The drawing holds {what} ({len(group)}). Anything they show is not in the model.",
                     group[0][1], [u[2] for u in group])
        for layer, refs in sorted(self.d.hidden.items()):
            self.add("hidden_layer_used", f"Objects on \"{layer}\" are hidden in the drawing but were read ({len(refs)}). "
                     "Check that they belong to this plan.", None, refs)
        for i in self.issues:
            if i.code == "layer_states_separated" or i.severity == "blocking":
                self.add("reader_note", i.message, None, i.sources)

    # ---- 1. drawn but not built --------------------------------------------------------------------------------------
    def not_built(self) -> None:
        solids = [w.body(self.tol) for w in self.walls]
        solids += [Polygon(j.polygon).buffer(self.tol) for j in self.floor.junctions]
        for c in self.floor.columns:
            solids.append((Polygon(c.polygon) if c.polygon else Point(c.centre).buffer(c.radius.value)).buffer(self.tol))
        built = unary_union([s for s in solids if s.is_valid] + ([self.excused] if not self.excused.is_empty else []))
        self.built, missing = built, []
        ready = prep(built)
        for i, s in enumerate(self.wall_segs):
            if i % 200 == 0:
                self.tick()
            line = LineString([s.a, s.b])
            if not ready.covers(line):
                missing += [(g, s.ref) for g in _lines(line.difference(built)) if g.length > self.tol]
        for group in _near([g.bounds for g, _ in missing], self.c.group_mm, self.c.group_max_mm):
            self.tick()
            parts = [missing[i] for i in group]
            total = sum(g.length for g, _ in parts)
            if total < self.c.stub_mm:  # an overshoot of the pen, not a wall
                continue
            longest = max(parts, key=lambda p: p[0].length)[0]
            self.add("drawn_not_built", f"Wall lines in the drawing are not part of a wall in the model ({len(parts)} "
                     f"line{'s' if len(parts) > 1 else ''}, {total / 1000:.1f} m).", longest.interpolate(0.5, normalized=True).coords[0],
                     [r for _, r in parts])

    # ---- 2. built but not drawn --------------------------------------------------------------------------------------
    def along(self, w: _Wall, v: float, tol: float) -> list[Span]:
        """The stretches of the line at distance `v` from the centreline that wall lines of the drawing run along."""
        line = LineString([w.at(0, v), w.at(w.length, v)])
        out = []
        for i in sorted(int(n) for n in self.seg_tree.query(line, predicate="dwithin", distance=tol)):
            s = self.wall_segs[i]
            (a, va), (b, vb) = w.to(s.a), w.to(s.b)
            if abs(a - b) > self.tol and abs(va - vb) <= max(tol, self.c.parallel_ratio * abs(a - b)):
                # only the part of a slightly turned line that is near enough
                lo, hi = 0.0, 1.0
                if abs(vb - va) > 1e-9:
                    x, y = sorted(((v - tol - va) / (vb - va), (v + tol - va) / (vb - va)))
                    lo, hi = max(lo, x), min(hi, y)
                elif abs(va - v) > tol:
                    continue
                if hi > lo:
                    out.append(tuple(sorted((a + lo * (b - a), a + hi * (b - a)))))
        return _merge(out, self.tol)

    def place_openings(self) -> None:
        index = {w.id: i for i, w in enumerate(self.walls)}
        self.openings: list[tuple[int, Span, object]] = []
        for o in self.floor.openings:
            if (i := index.get(o.wall_id)) is not None:
                a, b = sorted(self.walls[i].to(p)[0] for p in (o.span.start, o.span.end))
                self.openings.append((i, (a, b), o))

    def crossed(self, i: int) -> list[Span]:
        """Where junctions, columns and other walls take over the faces of wall `i`."""
        w = self.walls[i]
        axis, out = w.body(self.tol), []
        others = [Polygon(j.polygon).buffer(self.tol) for j in self.floor.junctions if w.id in j.wall_ids]
        others += [x.body(self.tol) for n, x in enumerate(self.walls) if n != i]
        for p in others:
            if p.intersects(axis) and not (hit := p.intersection(axis)).is_empty and hit.area > 0:
                s = [w.to(q)[0] for g in getattr(hit, "geoms", [hit]) if g.geom_type == "Polygon" for q in g.exterior.coords]
                if s:
                    out.append((min(s) - self.tol, max(s) + self.tol))
        return out

    def not_drawn(self) -> None:
        guessed: list[_Wall] = []
        self.guessed = guessed
        for i, w in enumerate(self.walls):
            self.tick()
            if w.edited:
                continue
            tol = max(self.c.face_tol_mm, self.c.face_tol_ratio * w.t)
            crossed = self.crossed(i)
            opened = [s for n, s, _ in self.openings if n == i]
            solid = [p for p in _minus((0.0, w.length), [*crossed, *opened])]
            faces = [self.along(w, v, tol) for v in (w.t / 2, -w.t / 2)]
            bare = [p for f in faces for s in solid for p in _minus(s, f) if p[1] - p[0] > self.c.bare_mm]
            bare = [p for p in _merge(bare) if not self.excuse(w.at((p[0] + p[1]) / 2))]
            if bare:
                axis = self.along(w, 0.0, tol)
                if all(sum(_overlap(p, a) for a in axis) >= 0.9 * (p[1] - p[0]) for p in bare) and sum(b - a for a, b in bare) > 0.9 * sum(
                        b - a for a, b in solid):
                    guessed.append(w)  # a wall drawn as one line: there, but its thickness is not in the drawing
                else:
                    for a, b in bare:
                        self.add("built_not_drawn", f"{(b - a) / 1000:.2f} m of a wall in the model has no wall lines on both sides "
                                 "in the drawing.", w.at((a + b) / 2), w.refs)
            self.cross_lines(i, solid)
            for span, o in ((s, o) for n, s, o in self.openings if n == i):
                # wall lines that run into an opening from one side: it is wider than the gap in the drawing
                mid = (span[0] + 2 * tol, span[1] - 2 * tol)
                for f in faces:
                    drawn = sum(_overlap(mid, p) for p in f)
                    if self.c.bare_mm < drawn < mid[1] - mid[0] - self.c.bare_mm and not self.edited(o):
                        self.add("opening_edge_differs", f"This {o.kind} is not as wide as the gap in the drawing.",
                                 w.at(sum(span) / 2), o.sources)
                        break
        if guessed:
            self.add("wall_thickness_assumed", f"{len(guessed)} wall{'s are' if len(guessed) > 1 else ' is'} drawn as one line, "
                     "so the thickness is assumed.", guessed[0].at(guessed[0].length / 2), [r for w in guessed for r in w.refs])

    def cross_lines(self, i: int, solid: list[Span]) -> None:
        """Lines drawn straight across a wall that is solid in the model: the ends of a door or window, usually."""
        w, at, refs = self.walls[i], [], []
        for n in sorted(int(n) for n in self.seg_tree.query(w.body(), predicate="intersects")):
            s = self.wall_segs[n]
            (a, va), (b, vb) = w.to(s.a), w.to(s.b)
            mid = (a + b) / 2
            if abs(a - b) <= self.tol and min(va, vb) <= self.tol - w.t / 2 and max(va, vb) >= w.t / 2 - self.tol and (
                    any(p[0] + 2 * self.tol < mid < p[1] - 2 * self.tol for p in solid) or self.runs_on(w, mid)):
                at.append(mid)
                refs.append(s.ref)
        places = [p for p in _merge([(a, a) for a in at], self.c.symbol_gap_mm) if not self.excuse(w.at(p[0]))]
        if places:
            self.add("closed_stretch_in_wall", f"The drawing has {len(places)} line{'s' if len(places) > 1 else ''} across this wall. "
                     "A door or window may be missing here.", w.at((places[0][0] + places[-1][1]) / 2), refs)

    def runs_on(self, w: _Wall, s: float) -> bool:
        """Whether the wall ends at `s` while both its faces are drawn further: a closed piece of a longer wall."""
        if min(abs(s), abs(s - w.length)) > 2 * self.tol:
            return False
        probe = -4 * self.tol if s < w.length / 2 else w.length + 4 * self.tol
        for v in (w.t / 2, -w.t / 2):
            p = w.at(probe, v)
            near = (self.wall_segs[int(n)] for n in self.seg_tree.query(Point(p), predicate="dwithin", distance=self.tol))
            if not any(abs(w.to(x.a)[1] - w.to(x.b)[1]) <= self.tol < abs(w.to(x.a)[0] - w.to(x.b)[0]) for x in near):
                return False
        return True

    # ---- 3. openings by symbol ---------------------------------------------------------------------------------------
    def edited(self, o) -> bool:
        return any(r.format == "edit" for r in o.sources) or self.excuse(
            ((o.span.start[0] + o.span.end[0]) / 2, (o.span.start[1] + o.span.end[1]) / 2))

    def on_walls(self, a: Pt, b: Pt, reach: float, inside: bool = False) -> list[tuple[int, Span, float]]:
        """Walls the line a-b runs along, nearest first: (wall, stretch, distance from the wall's body)."""
        out = []
        for i in sorted(int(n) for n in self.wall_tree.query(LineString([a, b]), predicate="dwithin", distance=reach + self.tol)):
            w = self.walls[i]
            (sa, va), (sb, vb) = w.to(a), w.to(b)
            if abs(va - vb) > self.c.turned_ratio * abs(sa - sb):
                continue
            v = abs(va + vb) / 2
            if v > (w.t / 2 - self.tol if inside else w.t / 2 + reach):
                continue
            out.append((i, tuple(sorted((sa, sb))), max(0.0, v - w.t / 2) + v * 1e-6))
        return sorted(out, key=lambda x: (x[2], x[0]))

    def swing_symbols(self) -> list[_Symbol]:
        out, used = [], set()
        reads = []
        for s in self.d.swings:
            places = []
            for end in s.ends:
                if hits := self.on_walls(s.centre, end, self.c.swing_reach_ratio * self.t):
                    n, span, away = hits[0]
                    # of two readings, the stretch that wall lines already close is the less likely one
                    closed = sum(_overlap(span, f) for f in self.along(self.walls[n], self.walls[n].t / 2, self.tol))
                    places.append((closed > 0.5 * s.radius, away, n, span, end))
            reads.append([p[2:] for p in sorted(places, key=lambda p: p[:3])])
        for i, s in enumerate(self.d.swings):
            if i in used:
                continue
            for j in range(i + 1, len(self.d.swings)):  # two leaves that meet are one door
                other = self.d.swings[j]
                pair = next(((p, q) for p in reads[i] for q in reads[j] if p[0] == q[0]
                             and math.dist(p[2], q[2]) <= self.c.leaf_meet_ratio * min(s.radius, other.radius)
                             and math.dist(s.centre, other.centre) > max(s.radius, other.radius)), None)
                if j not in used and pair:
                    used |= {i, j}
                    p, q = pair
                    span = (min(p[1][0], q[1][0]), max(p[1][1], q[1][1]))
                    out.append(_Symbol("door", ((p[0], span),), self.walls[p[0]].at(sum(span) / 2), (s.ref, other.ref), True))
                    break
            if i in used:
                continue
            leaf = any(g.group == s.group or self.role(g.layer) in ("door", "either") for g in self.leaf_lines(s))
            if reads[i]:
                out.append(_Symbol("door", tuple((p[0], p[1]) for p in reads[i]),
                                   self.walls[reads[i][0][0]].at(sum(reads[i][0][1]) / 2), (s.ref,), True))
            elif s.kind in ("door", "either") or leaf and s.kind is None and not self.annotation(s.ref.layer.upper()):
                out.append(_Symbol("door", (), s.centre, (s.ref,), True))
        return out

    def leaf_lines(self, s: _Swing) -> list[_Seg]:
        near = self.all_tree.query(Point(s.centre), predicate="dwithin", distance=self.c.symbol_gap_mm)
        return [g for g in (self.d.segs[int(n)] for n in sorted(near))
                if any(LineString([g.a, g.b]).distance(Point(e)) <= self.c.symbol_gap_mm for e in s.ends)]

    def line_symbols(self) -> list[_Symbol]:
        """Doors and windows drawn with lines: anything on their layers or in their blocks, and lines inside a wall."""
        swinging = {s.group for s in self.d.swings if s.kind in ("door", "either") or self.d.group_kind.get(s.group) == "door"}
        by_kind: dict[str, list[_Seg]] = {}
        inner: list[_Seg] = []
        for s in self.d.segs:
            role = self.role(s.layer)
            kind = role if role in ("door", "window", "either") else self.d.group_kind.get(s.group)
            if kind in ("door", "window", "either"):
                by_kind.setdefault(kind, []).append(s)
            elif not self.annotation(s.layer) and s.layer not in self.s.floor_layers:
                inner.append(s)
        out = []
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
                    continue  # the leaf and frame of a door already known from its swing
                out += [_Symbol(kind, ((w, p),), self.walls[w].at(sum(p) / 2), refs) for w, p in found]
                if not found:
                    c = MultiPoint([q for s in part for q in (s.a, s.b)]).envelope.centroid
                    out.append(_Symbol(kind, (), (c.x, c.y), refs))
        spans = {}
        for s in inner:  # a line inside a wall and along it: glass or a sliding leaf, whatever its layer
            if s.length >= self.c.opening_min_mm:
                for w, p, _ in self.on_walls(s.a, s.b, 0.0, inside=True)[:1]:
                    if self.walls[w] in self.guessed:
                        continue  # the wall's own single line
                    if min(p[1], self.walls[w].length) - max(p[0], 0.0) < self.c.opening_min_mm and not all(
                            len(self.wall_tree.query(Point(q), predicate="dwithin", distance=self.c.symbol_gap_mm)) for q in (s.a, s.b)):
                        continue  # past the wall's end, and it does not bridge a gap to the next wall
                    spans.setdefault(w, []).append((p, s.ref))
        for w, items in sorted(spans.items()):
            for p in _merge([p for p, _ in items], self.c.symbol_gap_mm):
                out.append(_Symbol("window", ((w, p),), self.walls[w].at(sum(p) / 2),
                                   tuple(dict.fromkeys(r for q, r in items if _overlap(p, q)))))
        return out

    def symbols(self) -> None:
        self.wall_tree = STRtree([w.body() for w in self.walls])
        self.all_tree = STRtree([LineString([s.a, s.b]) for s in self.d.segs])
        found: list[_Symbol] = []
        for s in self.swing_symbols() + self.line_symbols():  # swings first: they say most
            same = None
            for n, f in enumerate(found):
                if any(w == v and _overlap(p, q) >= 0.5 * min(p[1] - p[0], q[1] - q[0]) for w, p in s.places[:1] for v, q in f.places):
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
        taken: set[int] = set()
        for _, i, j, p in sorted(pairs, key=lambda x: x[:3]):
            if i not in got and j not in taken:
                got[i] = (j, p)
                taken.add(j)
        for i, (w, span, o) in enumerate(self.openings):
            at = self.walls[w].at(sum(span) / 2)
            if self.edited(o):
                continue
            if i not in got:
                self.add("opening_without_symbol", f"The model has a {o.kind} here, but the drawing shows only a gap.", at, o.sources)
                continue
            j, p = got[i]
            s, width = found[j], span[1] - span[0]
            if s.kind != o.kind:
                known = s.kind in ("door", "window")
                self.add("opening_type_differs", f"The drawing shows a {s.kind} here, the model has a {o.kind}." if known else
                         f"The drawing does not say whether this is a door or a window; the model has a {o.kind}.", at, s.refs)
            loose = max(self.c.opening_tol_mm, self.c.opening_tol_ratio * width) if s.swing else max(self.tol, self.c.symbol_gap_mm)
            if abs(sum(span) - sum(p)) / 2 > loose or abs(width - (p[1] - p[0])) > 2 * loose:
                self.add("opening_size_differs", f"This {o.kind} is {width:.0f} mm wide in the model and {p[1] - p[0]:.0f} mm in the "
                         f"drawing, {abs(sum(span) - sum(p)) / 2:.0f} mm apart.", at, s.refs)
        for j, s in enumerate(found):
            if j not in taken and not self.excuse(s.at):
                what = {"door": "a door", "window": "a window"}.get(s.kind or "", "a door or window")
                self.add("symbol_without_opening", f"The drawing shows {what} here, but the model has none.", s.at, s.refs)

        self.named_openings()

    def named_openings(self) -> None:
        """A note such as SLIDING DOOR next to a wall names what is there."""
        spots = [(self.walls[w].at(sum(p) / 2), o) for w, p, o in self.openings]
        for t in self.d.texts:
            words = set(re.findall(r"[^\W\d_]+", t.text.upper()))
            kinds = {k for w, k in (*self.s.block_name_hints, *self.s.layer_name_hints) if w in words and k in ("door", "window")}
            at = Point(t.at)
            if len(kinds) != 1 or len(t.text) > self.c.label_max_chars or self.excuse(t.at) or not len(
                    self.wall_tree.query(at, predicate="dwithin", distance=self.c.note_reach_mm)):
                continue
            kind = kinds.pop()
            near = sorted((d, n) for n, (q, _) in enumerate(spots) if (d := math.dist(q, t.at)) <= self.c.note_reach_mm)
            if not any(spots[n][1].kind == kind or self.edited(spots[n][1]) for _, n in near):
                self.add("opening_note_differs", f"\"{t.text}\" is written here, but the model has no {kind} nearby.",
                         spots[near[0][1]][0] if near else t.at, [t.ref])

    # ---- 4. rooms by label -------------------------------------------------------------------------------------------
    def words(self, text: str) -> set[str]:
        """The room words in a label (a word may be written with a number: BEDROOM 2)."""
        clean = " " + " ".join(re.findall(r"[^\W\d_]+", text.upper())) + " "
        hit = [w for w in (*self.s.room_words, *self.c.room_words) if f" {w} " in clean]
        return {w for w in hit if not any(w != x and f" {w} " in f" {x} " for x in hit)}

    def rooms(self) -> None:
        renamed = [Point(e.point) for e in self.edits if e.op == "rename_room"]
        rooms = [(r, Polygon(r.polygon, r.holes)) for r in self.floor.rooms]
        labels = [(t, w) for t in self.d.texts if len(t.text) <= self.c.label_max_chars and (w := self.words(t.text))]
        outside = [Polygon(b.polygon) for b in self.floor.balconies]
        inside: dict[int, list[tuple[_Text, set[str]]]] = {}
        for t, w in labels:
            here = [i for i, (_, p) in enumerate(rooms) if p.covers(Point(t.at))]
            if here:
                inside.setdefault(here[0], []).append((t, w))
            elif not w & set(self.c.garden_words) and not self.excuse(t.at) and not any(p.covers(Point(t.at)) for p in outside):
                self.add("room_missing", f"\"{t.text}\" is written in the drawing, but it is not inside a closed room of the model.",
                         t.at, [t.ref])
        for i, (r, p) in enumerate(rooms):
            at = p.representative_point().coords[0]
            here = inside.get(i, [])
            if any(p.covers(q) for q in renamed):
                continue
            names = {frozenset(w): t for t, w in reversed(here)}
            if len(here) > 1 and (len(names) > 1 or len({t.text for t, _ in here}) > 1 or self.far([t.at for t, _ in here])):
                self.add("rooms_joined", f"One room in the model holds {len(here)} room names: "
                         f"{', '.join(t.text for t, _ in here)}. A wall between them may be missing.", at, [t.ref for t, _ in here])
            named = r.name_source == "source_extracted"
            if here and not any(t.text in r.name or r.name in t.text for t, _ in here) and not self.words(r.name) & {
                    x for _, w in here for x in w}:
                self.add("room_name_differs", f"This room is \"{r.name}\" in the model and \"{here[0][0].text}\" in the drawing.", at,
                         [here[0][0].ref])
            elif named and not here:
                self.add("room_name_unsure", f"\"{r.name}\" was taken as a room name, but it may be another note.", at, r.label_sources)
        # every space the walls close is a room
        ring = unary_union([w.body(self.s.tolerance_mm) for w in self.walls] + [Polygon(j.polygon) for j in self.floor.junctions])
        for g in getattr(ring, "geoms", [ring]):
            for hole in getattr(g, "interiors", []):
                space = Polygon(hole)
                core = space.buffer(-self.c.space_min_mm / 2)
                if not core.is_empty and not any(p.intersects(core) for _, p in rooms) and not self.excuse(
                        core.representative_point().coords[0]):
                    self.add("space_without_room", "The walls close a space here, but the model has no room in it.",
                             core.representative_point().coords[0])

    def far(self, pts: list[Pt]) -> bool:
        return max(math.dist(p, q) for p in pts for q in pts) > self.c.group_mm

    # ---- 5. scale ----------------------------------------------------------------------------------------------------
    def scale(self) -> None:
        dims = self.d.dims
        if self.handles is not None:  # one scale holds for the whole sheet
            dims = self.read_dims()
        good, bad, plain = [], [], []
        for length, text, at, ref in dims:
            got = _stated(text)
            if got is None or length * self.k < self.s.dimension_min_mm:
                continue
            value, unit = got
            if unit is None:
                plain.append((length, value, text, at, ref))
            else:
                (good if self.agrees(value * unit, length) else bad).append((text, at, ref, length))
        if plain:
            unit = self.plain_unit(plain)
            if unit is not None:
                for length, value, text, at, ref in plain:
                    (good if self.agrees(value * unit, length) else bad).append((text, at, ref, length))
        if bad:
            text, at, ref, length = bad[0]
            self.add("dimension_differs", f"{len(bad)} written dimension{'s do' if len(bad) > 1 else ' does'} not match the model: "
                     f"\"{text}\" is {length * self.k / 1000:.2f} m there.", at, [b[2] for b in bad])
        if not self.scale_proven and (len(good) < self.c.scale_min_dimensions or len(good) <= len(bad)):
            self.add("scale_not_proven", "Nothing in the drawing proves its real size. Confirm one length.")

    def read_dims(self):
        d = _Drawing()
        for e in self.doc.modelspace().query("DIMENSION"):
            try:
                self.dimension(d, e, self.ref(e, None))
            except Exception:  # noqa: BLE001 - as in read()
                d.unread.append(("DIMENSION", None, self.ref(e, None)))
        return d.dims

    def agrees(self, mm: float, length: float) -> bool:
        return abs(mm - length * self.k) <= max(self.c.scale_tol_ratio * mm, self.c.face_tol_mm)

    def plain_unit(self, plain) -> float | None:
        """mm per unit of numbers written without a unit: the only one that gives walls and doors a possible size."""
        fits = []
        for unit in (1.0, 10.0, 1000.0):
            f = median(value * unit / (length * self.k) for length, value, *_ in plain)
            doors = [s[1] - s[0] for _, s, _ in self.openings]
            size = max(math.dist(a, b) for w in self.walls for x in self.walls for a, b in [(w.o, x.at(x.length))]) if self.walls else 0
            lo, hi = self.s.wall_thickness_min_mm, self.s.wall_thickness_max_mm
            if lo <= self.t * f <= hi and self.c.building_mm[0] <= size * f <= self.c.building_mm[1] and (
                    not doors or self.c.opening_mm[0] <= median(doors) * f <= self.c.opening_mm[1]):
                fits.append(unit)
        return fits[0] if len(fits) == 1 else None

    # ---- 6. left over ------------------------------------------------------------------------------------------------
    def left_over(self) -> None:
        read = self.s.stair_layers | self.s.ramp_layers | self.s.roof_layers | self.s.balcony_layers | self.s.floor_layers
        read = read | self.s.column_layers
        by_layer: dict[str, list[_Seg]] = {}
        for s in self.d.segs:
            if s.length >= self.c.pair_min_mm and self.role(s.layer) is None and s.layer not in read and not self.annotation(s.layer):
                by_layer.setdefault(s.layer, []).append(s)
        for layer, segs in sorted(by_layer.items()):
            pairs = self.wall_like(segs)
            loose = [s for s in pairs if not self.built.covers(LineString([s.a, s.b]))]
            if loose:
                far = max(loose, key=lambda s: s.length)
                self.add("wall_like_lines_unread", f"{len(loose)} long double lines on \"{loose[0].ref.layer}\" look like walls but "
                         "were not read as walls.", ((far.a[0] + far.b[0]) / 2, (far.a[1] + far.b[1]) / 2), [s.ref for s in loose])
        if self.handles is None:
            return
        rest = self.read(lambda h: h not in self.handles)
        lost = [s for s in rest.segs if self.role(s.layer) == "wall"]
        if self.scoped and lost:  # the other floors of the file are checked with their own floor
            pts = [p for s in self.wall_segs for p in (s.a, s.b)]
            area = prep(box(*MultiPoint(pts).bounds).buffer(self.t))
            lost = [s for s in lost if area.intersects(LineString([s.a, s.b]))]
        if lost:
            self.add("outside_floors", f"{len(lost)} wall lines lie outside the plan that was built.", lost[0].a, [s.ref for s in lost])

    def wall_like(self, segs: list[_Seg]) -> list[_Seg]:
        shapes = [LineString([s.a, s.b]) for s in segs]
        tree, out = STRtree(shapes), set()
        lo, hi = self.s.wall_thickness_min_mm, self.c.pair_max_mm
        for i, s in enumerate(segs):
            if i % 200 == 0:
                self.tick()
            u = ((s.b[0] - s.a[0]) / s.length, (s.b[1] - s.a[1]) / s.length)
            for j in (int(n) for n in tree.query(shapes[i], predicate="dwithin", distance=hi)):
                if j == i:
                    continue
                rel = [((p[0] - s.a[0]) * u[0] + (p[1] - s.a[1]) * u[1], (p[1] - s.a[1]) * u[0] - (p[0] - s.a[0]) * u[1])
                       for p in (segs[j].a, segs[j].b)]
                if abs(rel[0][1] - rel[1][1]) <= self.c.parallel_ratio * segs[j].length and lo <= abs(rel[0][1]) <= hi and _overlap(
                        (0.0, s.length), tuple(sorted((rel[0][0], rel[1][0])))) >= self.c.pair_min_mm:
                    out.add(i)
                    break
        return [segs[i] for i in sorted(out)]


def _grouped(items, key) -> dict:
    out: dict = {}
    for i in items:
        out.setdefault(key(i), []).append(i)
    return out


_FEET = re.compile(r"""^\s*(?:(\d+(?:\.\d+)?)\s*')?\s*-?\s*(?:(\d+(?:\.\d+)?)?(?:\s*(\d+)/(\d+))?\s*(?:"|''))?\s*$""")
_METRIC = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*(mm|cm|m)?\s*$", re.IGNORECASE)


def _stated(text: str) -> tuple[float, float | None] | None:
    """(number, mm per unit or None when no unit is written) of a dimension text; None when it is not one length."""
    if m := _METRIC.match(text):
        unit = {"mm": 1.0, "cm": 10.0, "m": 1000.0}.get((m[2] or "").lower())
        return float(m[1].replace(",", ".")), unit
    if (m := _FEET.match(text)) and any(m.groups()):
        feet, inch, n, d = m.groups()
        if d is None or int(d):
            return float(feet or 0) * 12 + float(inch or 0) + (int(n) / int(d) if n else 0), 25.4
    return None
