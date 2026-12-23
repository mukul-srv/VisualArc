"""What counts as part of the drawing. `keep_drawn` runs once, when a file is loaded, and takes out of the loaded
document what the drawing hides and what it holds twice, so every reader (inventory, floor split, scale, walls,
overlay) sees the same content. Everything taken out is recorded and reported by `content_issues`.
A drawing that shows no walls is not refused while the file holds them: hidden wall layers are brought back, and with
nothing in the modelspace the plan is taken from its paper layout. A plan that is one block on layer 0, or on a layer
without a role, is opened, in either space. All are reported.

Visibility: an entity marked invisible, or on a layer that is off or frozen, is not drawn. In a block a layer-0
entity takes the layer of the INSERT. An INSERT on a frozen layer hides all its content; on a layer that is only
off it hides the content that is itself on an off layer (AutoCAD's rule; the ezdxf drawing add-on differs only in
that it also draws the content of an INSERT on a frozen layer)."""

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from functools import lru_cache
from itertools import combinations
from pathlib import PureWindowsPath

import shapely
from ezdxf import DXFError, bbox, units
from ezdxf.lldxf.tagwriter import TagCollector

from api.engine.adapters.dxf.interpret import UNIT_MM
from api.engine.adapters.dxf.split import strip_floor_prefix
from api.engine.canonical.model import Issue, SourceRef
from api.engine.conventions import known_roles, layer_hint_role
from api.engine.perceive.primitives import _flatten, edges
from api.engine.perceive.scale import _lines, estimate_scale
from api.engine.perceive.walls import _states, find_walls
from api.engine.settings import CHECK, SCALE, Settings

_LINEWORK = {"LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE", "INSERT", "MLINE"}
# handle, owner, colour, true colour, colour name, line weight, transparency, line type scale: not type, geometry or layer
_NOT_GEOMETRY = {5, 330, 62, 420, 430, 370, 440, 48}
_INVISIBLE = "marked invisible"


@dataclass
class SetAside:
    """What `keep_drawn` took out of a loaded document."""
    hidden: list[tuple] = field(default_factory=list)  # (modelspace entity, "off" | "frozen" | _INVISIBLE)
    hidden_in_blocks: dict[str, tuple[str, str, str]] = field(default_factory=dict)  # handle -> (layer, kind, why)
    duplicates: list = field(default_factory=list)  # modelspace entities
    duplicates_in_blocks: dict[str, object] = field(default_factory=dict)  # handle -> entity
    xrefs: dict[str, list] = field(default_factory=dict)  # wanted file -> the modelspace INSERTs that show it
    brought_back: dict[str, str] = field(default_factory=dict)  # hidden layer read because no visible one has walls -> why it was hidden
    versions: list[str] = field(default_factory=list)  # hidden layers left out: another version of the plan brought back
    page: str | None = None  # the paper layout the plan was taken from
    sheet_size: bool = False  # its lines would fit on a sheet of paper: they are not at real size
    other_pages: list[str] = field(default_factory=list)  # paper layouts with lines that were not read
    opened: dict[str, tuple[int, SourceRef]] = field(default_factory=dict)  # plan block on a layer without a role -> its pieces, its INSERT
    overlaid: set[str] = field(default_factory=set)  # opened blocks on top of another plan: two versions of it may be drawn


@dataclass
class _Look:
    """What a list of entities shows. Nothing in the document is changed yet."""
    kept: list
    aside: SetAside
    blocks: dict[str, list]  # block name -> its content as seen
    renamed: list[tuple]  # (INSERT, the block it shows)

    def linework(self) -> list[tuple[str, object]]:
        """(layer, entity) of the visible linework, block content included (once per block)."""
        out, seen, todo = [], set(), [(e.dxf.layer, e) for e in self.kept]
        names = {id(e): n for e, n in self.renamed}
        while todo:
            layer, e = todo.pop()
            if e.dxftype() != "INSERT":
                if e.dxftype() in _LINEWORK:
                    out.append((layer, e))
                continue
            name = names.get(id(e), e.dxf.name)
            if (name.lower(), layer.lower()) not in seen:
                seen.add((name.lower(), layer.lower()))
                todo += [(layer if x.dxf.layer == "0" else x.dxf.layer, x) for x in self.blocks.get(name.lower(), ())]
        return out


def _hidden_layers(doc) -> dict[str, str]:
    return {l.dxf.name.lower(): "frozen" if l.is_frozen() else "off"
            for l in doc.layers if l.is_frozen() or l.is_off()}


def _shape(e) -> tuple | None:
    """Equal for two entities of the same type, geometry, layer and line type; None when it cannot be told."""
    tags = TagCollector()
    try:
        e.export_entity(tags)
        if hasattr(e, "process_sub_entities"):  # polyline vertices, block attributes
            e.process_sub_entities(lambda s: s.export_entity(tags))
    except Exception:  # noqa: BLE001 - content ezdxf can hold but not write: never called a duplicate
        return None
    values = [(t.code, str(t.value)) for t in tags.tags if t.code not in _NOT_GEOMETRY]
    if e.dxftype() == "LINE":  # drawn from either end it is the same line
        ends = sorted(v for c, v in values if c in (10, 11))
        values = [*(v for v in values if v[0] not in (10, 11)), *ends]
    return e.dxftype(), *values


def _once(entities: list) -> tuple[list, list]:
    """(the entities without exact copies, the copies)."""
    seen, kept, copies = set(), [], []
    for e in entities:
        shape = _shape(e)
        (copies if shape is not None and shape in seen else kept).append(e)
        seen.add(shape)
    return kept, copies


def _look(doc, entities: list, layers: dict[str, str]) -> _Look:
    """`layers` = the hidden ones (`_hidden_layers`)."""
    aside = SetAside()
    done: dict[tuple[str, str | None], tuple[str, list, frozenset]] = {}

    def shown(e, off: str | None, inside: bool) -> tuple[str | None, str | None, frozenset]:
        """(why it is hidden or None, the block an INSERT should show, the missing files in it). `off` = the layer of
        the INSERT around it, when that is off; `inside` = in a block."""
        inherits = inside and e.dxf.layer == "0"
        layer = off if inherits and off else e.dxf.layer
        state = layers.get(layer.lower()) if off or not inherits else None
        if e.dxf.get("invisible", 0):
            return _INVISIBLE, None, frozenset()
        if e.dxftype() != "INSERT":
            return state, None, frozenset()
        if state == "frozen":
            return state, None, frozenset()
        name, kept, wants = block(e.dxf.name, layer if state else None)
        return (state if not kept and not wants else None), name, wants

    def block(name: str, off: str | None) -> tuple[str, list, frozenset]:
        """The block as seen through an INSERT on a visible layer (`off` None) or on the layer `off`."""
        key = (name.lower(), off and off.lower())
        if key in done:
            return done[key]
        layout = doc.blocks.get(name)
        if layout is None:
            return name, [], frozenset()
        content, wants = list(layout), set()
        head = layout.block
        if not content and head is not None and (head.is_xref or head.is_xref_overlay or head.dxf.xref_path):
            wants.add(PureWindowsPath(head.dxf.xref_path).name or name)  # the name only: a path tells where it was drawn
        kept = []
        for e in content:
            why, sub, inner = shown(e, off, True)
            wants |= inner
            if why:
                aside.hidden_in_blocks[e.dxf.handle] = (off if off and e.dxf.layer == "0" else e.dxf.layer, e.dxftype(), why)
                continue
            if sub and sub != e.dxf.name:  # the same block shows less here than elsewhere
                e = e.copy()
                e.dxf.name = sub
                doc.entitydb.add(e)
            kept.append(e)
        kept, copies = _once(kept)
        aside.duplicates_in_blocks.update((e.dxf.handle, e) for e in copies)
        new = name if off is None else f"{name} (visible part {len(done)})"
        done[key] = new, kept, frozenset(wants)
        return done[key]

    kept, renamed = [], []
    for e in entities:
        why, sub, wants = shown(e, None, False)
        if why:
            aside.hidden.append((e, why))
            continue
        if sub and sub != e.dxf.name:
            renamed.append((e, sub))
        for file in wants:
            aside.xrefs.setdefault(file, []).append(e)
        kept.append(e)
    kept, aside.duplicates = _once(kept)
    return _Look(kept, aside, {name.lower(): content for name, content, _ in done.values()}, renamed)


def _is_wall(layer: str, settings: Settings) -> bool:
    role = known_roles(settings).get(strip_floor_prefix(layer, settings).upper()) or layer_hint_role(layer, settings)
    return (role or "").startswith("wall")


def _edges(entities, settings: Settings) -> list:
    return [s for e in entities if (got := edges(e, lambda p: (p[0], p[1]), settings)) for s in got[0]]


def _box(segments: list) -> tuple[float, float, float, float]:
    xs, ys = zip(*(p for s in segments for p in (s.start, s.end)))
    return min(xs), min(ys), max(xs), max(ys)


def _extent(segments: list) -> float:
    x0, y0, x1, y1 = _box(segments) if segments else (0.0, 0.0, 0.0, 0.0)
    return (x1 - x0) * (y1 - y0)


def _squared(segments: list) -> list:
    """The lines turned so that the direction most of their length runs in lies on the axes, clean of float noise: a
    block shown at an angle holds the same walls."""
    if not segments:
        return []
    by_turn: dict[int, list] = defaultdict(list)  # whole degrees, a quarter turn counts as none
    for s in segments:
        turn = math.degrees(math.atan2(s.end[1] - s.start[1], s.end[0] - s.start[0])) % 90
        by_turn[round(turn) % 90].append((math.dist(s.start, s.end), turn))
    turn = max(max(by_turn.values(), key=lambda v: sum(d for d, _ in v)))[1]
    turn = math.radians(turn if min(turn, 90 - turn) > 1e-6 else 0.0)
    x0, y0, x1, y1 = _box(segments)
    cos, sin, step = math.cos(turn), math.sin(turn), max(x1 - x0, y1 - y0) * 1e-9 or 1.0

    def at(p):
        x, y = p[0] - x0, p[1] - y0
        return round((x * cos + y * sin) / step) * step, round((y * cos - x * sin) / step) * step

    return [replace(s, start=at(s.start), end=at(s.end)) for s in segments]


def _wall_pairs(segments: list) -> int:
    return max((c.count for c in estimate_scale(_squared(segments)).candidates if c.source == "wall"), default=0)


def _header_mm(doc) -> float | None:
    try:
        return units.conversion_factor(doc.header.get("$INSUNITS", 0) or None, units.MM)
    except (TypeError, ValueError):
        return None


def _shows_walls(doc, entities: list, settings: Settings, paired: bool = False) -> bool:
    """The automatic wall reading finds walls in these, in the header's units or (without any) in a common one.
    `paired`: walls with two faces only, not single lines that may be walls."""
    ks = [k] if (k := _header_mm(doc)) else UNIT_MM.values()
    found = (find_walls(entities, lambda p, k=k: (p[0] * k, p[1] * k), settings) for k in ks)
    return any(f.handles if paired else f.segments for f in found)


def _hidden_plan(doc, look: _Look, layers: dict[str, str], settings: Settings) -> tuple[set[str], set[str]] | None:
    """(the hidden layers to read, those left out as another version of the same plan), names in lower case, when no
    visible layer holds walls but hidden ones do. Without any visible line, all that is hidden the same way comes back."""
    content: dict[str, list] = defaultdict(list)  # hidden layer -> its entities
    for e, why in look.aside.hidden:
        if why != _INVISIBLE:
            content[e.dxf.layer.lower()].append(e)
    for handle, (layer, _, why) in look.aside.hidden_in_blocks.items():
        if why != _INVISIBLE and (e := doc.entitydb.get(handle)) is not None:
            content[layer.lower()].append(e)
    content = {n: es for n, es in content.items() if n in layers}
    lined = {n for n, es in content.items() if any(e.dxftype() in _LINEWORK for e in es)}
    named = {n for n in lined if _is_wall(n, settings)}
    visible = look.linework()
    if not lined or visible and (
            not named or any(_is_wall(layer, settings) for layer, _ in visible) or _shows_walls(doc, look.kept, settings)):
        return None
    lines = {n: _edges(content[n], settings) for n in lined}
    size = {n: sum(math.dist(s.start, s.end) for s in lines[n]) for n in lined}
    pool = set(named)
    if not visible:
        by_state = Counter()
        for n in lined:
            by_state[layers[n]] += size[n]
        states = {layers[n] for n in named} or {max(sorted(by_state), key=lambda w: by_state[w])}
        pool |= {n for n in content if layers[n] in states}
    out: set[str] = set()
    if words := _states(pool, settings):  # before / after layers: the state with the most wall linework
        best = max(words, key=lambda w: sum(size.get(n, 0) for n in words[w] & (named or lined)))
        out = pool - words[best]

    def prefix(n: str) -> str:  # two floors may lie on each other: they are no versions of one plan
        return n[:len(n) - len(strip_floor_prefix(n, settings))]

    def strokes(n: str):  # shortcut: the 2000 longest lines are compared, raise it if versions on dense layers are missed
        longest = sorted(lines[n], key=lambda s: -math.dist(s.start, s.end))[:2000]
        return shapely.union_all([shapely.LineString([s.start, s.end]) for s in longest])

    chosen: list[str] = []
    for n in sorted((named or lined) & pool - out, key=lambda n: (-size[n], n)):
        if not lines[n] or not (named or _wall_pairs(lines[n])):
            continue
        mine = strokes(n)
        reach = settings.hidden_version_reach * max(mine.bounds[2] - mine.bounds[0], mine.bounds[3] - mine.bounds[1])
        if any(prefix(n) == prefix(m) and mine.length and
               mine.intersection(strokes(m).buffer(reach)).length >= settings.hidden_version_share * mine.length
               for m in chosen):
            out.add(n)
        else:
            chosen.append(n)
    return pool - out, out


def paper_only(doc) -> bool:
    """The modelspace has no lines at all, in blocks and hidden ones included: a plan can only be on a paper layout."""
    todo, seen = list(doc.modelspace()), set()
    while todo:
        e = todo.pop()
        if e.dxftype() in _LINEWORK:
            return False
        if e.dxftype() == "INSERT" and e.dxf.name.lower() not in seen:
            seen.add(e.dxf.name.lower())
            todo += doc.blocks.get(e.dxf.name) or ()
    return True


def _pages(doc) -> dict[str, list]:
    return {p.name: [e for e in p if e.dxftype() != "VIEWPORT"] for p in doc.layouts if not p.is_modelspace}


def _set_paper_units(doc, page: str, entities: list) -> bool:
    """Lines that fit on a sheet are in the layout's paper units, whatever the header says of the modelspace."""
    box = bbox.extents(entities, fast=True)
    if not box.has_data:
        return False
    code, mm = (units.IN, 25.4) if doc.layouts.get(page).dxf.get("plot_paper_units", 1) == 0 else (units.MM, 1.0)
    if fits := max(box.size.x, box.size.y) * mm <= SCALE.paper_max_mm:
        doc.header["$INSUNITS"] = code
    return fits


def _pieces(insert, flat: bool, settings: Settings) -> list:
    try:
        pieces = _flatten(insert, settings.max_block_depth if flat else 1)
        for v in pieces:
            if v.dxf.layer == "0":  # CAD rule: it is drawn on the layer of the INSERT
                v.dxf.layer = insert.dxf.layer
        return pieces
    except (ValueError, TypeError, AttributeError, ZeroDivisionError, DXFError):  # the reader reports it
        return []


def _walled_sides(segments: list, k: float, settings: Settings) -> tuple[int, float]:
    """(how many of the four sides of what these lines cover have a wall of two faces along them, the short side in mm)."""
    walls: dict[str, list] = {"h": [], "v": []}  # axis -> (first face, second face, from, to)
    thin, thick = settings.wall_thickness_min_mm / k, settings.wall_thickness_max_mm / k
    for axis, lines in _lines(_squared(segments)).items():
        lines.sort()
        for i, (c, lo, hi) in enumerate(lines):
            for other, a, b in lines[i + 1:i + 1 + SCALE.max_scan]:
                if other - c > thick:
                    break
                shared = min(hi, b) - max(lo, a)
                if other - c >= thin and shared >= SCALE.wall_overlap_per_thickness * (other - c):
                    walls[axis].append((c, other, max(lo, a), min(hi, b)))
    if not (walls["h"] or walls["v"]):
        return 0, 0.0
    ends = {axis: [v for w in walls[axis] for v in w[:2]] + [v for w in walls[across] for v in w[2:]]
            for axis, across in (("h", "v"), ("v", "h"))}
    sides = sum(any(w[0] <= min(ends[axis]) + thick for w in walls[axis]) + any(w[1] >= max(ends[axis]) - thick for w in walls[axis])
                for axis in walls)
    return sides, min(max(v) - min(v) for v in ends.values()) * k


def _wall_blocks(doc, settings: Settings):
    """name -> does this block, or one inside it, hold lines on a wall layer? Told from its definition: a drawing may
    show thousands of symbols."""
    known: dict[str, bool] = {}

    def holds(name: str) -> bool:
        if (key := name.lower()) not in known:
            known[key] = False  # until told: a block that holds itself ends here
            known[key] = any(holds(e.dxf.name) if e.dxftype() == "INSERT" else  # NOSONAR: set twice on purpose, see above
                             e.dxftype() in _LINEWORK and _is_wall(e.dxf.layer, settings) for e in doc.blocks.get(name) or ())
        return known[key]

    return holds


def _says_nothing(layer: str, settings: Settings) -> bool:
    """The layer of an INSERT does not tell what the block is: layer 0, or a name without a role. One the reader reads
    as walls or floors (`_explode_plan_inserts`), openings, furniture or notes keeps its meaning; a name that only sounds
    like walls ("ref$0$A-WALL" of a bound reference) is not read there, so its block is looked into here."""
    name = strip_floor_prefix(layer, settings).upper()
    return name == "0" or (
        name not in known_roles(settings) and name not in settings.ignore_layers
        and layer_hint_role(layer, settings) in (None, "wall") and not any(
            fnmatchcase(name, p) for p in (*settings.non_floor_layer_patterns, *settings.auto_skip_layer_patterns)))


def _other_view(name: str, settings: Settings) -> bool:
    """The block's name says a detail, section, elevation or title block."""
    return bool(set(re.split(r"[^A-Z0-9]+", name.upper())) & set(CHECK.view_words)) or any(
        fnmatchcase(name.upper(), p) for p in settings.non_floor_layer_patterns)


def _open_plan_blocks(doc, entities: list, aside: SetAside, settings: Settings) -> list:
    """Layer 0 says nothing about an INSERT, nor does a layer without a role, so a whole plan may sit in one. A block with walls of its own on wall layers
    round a space of a room's size gives way to its content whatever is drawn outside it; a symbol with a piece on a wall
    layer, a key plan or a detail does not. Where no wall layer is drawn outside, so does each block that shows walls
    otherwise (a wall layer, or more wall-like pairs of lines than the rest has). One level deep at a time, so the doors
    in it stay blocks. Piece handles: "<insert>/<number>".
    Furniture has such pairs too: beside lines that read as walls a block must be large for it to be the plan, those
    lines being a sheet frame. With no walls anywhere, the wall reading itself tells which block holds them."""
    holds_walls, header = _wall_blocks(doc, settings), _header_mm(doc)
    silent = lru_cache(maxsize=None)(lambda layer: _says_nothing(layer, settings))

    def linework(e) -> list:
        return [v for v in _pieces(e, True, settings) if v.dxftype() in _LINEWORK]

    def on_walls(flat) -> list:
        return _edges([v for v in flat if _is_wall(v.dxf.layer, settings)], settings)

    for _ in range(settings.max_block_depth):
        blocks = [e for e in entities if e.dxftype() == "INSERT" and e.mcount == 1 and silent(e.dxf.layer)]
        inside = {id(e) for e in blocks}
        plain = [e for e in entities if id(e) not in inside and e.dxftype() in _LINEWORK]
        outside = any(_is_wall(e.dxf.layer, settings) for e in plain)
        named = {id(e): on_walls(linework(e)) for e in blocks
                 if (holds_walls(e.dxf.name) or _is_wall(e.dxf.layer, settings)) and not _other_view(e.dxf.name, settings)}

        def rooms(k: float, named=named) -> set[int]:
            sizes = {i: _walled_sides(lines, k, settings) for i, lines in named.items()}
            return {i for i, (sides, short) in sizes.items() if sides >= 3 and short >= settings.plan_block_min_side_mm}

        plans, drawn = rooms(header) if header else set(), on_walls(plain)
        if not plans and not (header and _walled_sides(drawn, header, settings)[0]):  # no unit in the header, or a wrong one
            large = settings.plan_block_min_share * _extent(drawn)
            plans = next((p for mm in UNIT_MM.values() if (p := {i for i in rooms(mm) if _extent(named[i]) >= large})), set())
        opened = {id(e): _pieces(e, False, settings) for e in blocks if id(e) in plans}
        # wall-layer lines outside that make no wall (a stray one) are no plan either
        if not outside or not plans and header and not _walled_sides(drawn, header, settings)[0]:
            opened |= _unnamed_plans(doc, [e for e in blocks if id(e) not in plans], plain, drawn, bool(plans) or outside, settings)
        if not opened:
            break
        # shortcut: by their boxes, so two buildings that interlock are doubted too; compare the walls if that ever happens
        plots = [(e.dxf.name, _box(lines)) for e in blocks if id(e) in opened and (lines := _edges(linework(e), settings))]
        plots += [("", _box(drawn))] if drawn else []
        for (a, p), (b, q) in combinations(plots, 2):
            shared = max(0.0, min(p[2], q[2]) - max(p[0], q[0])) * max(0.0, min(p[3], q[3]) - max(p[1], q[1]))
            if shared >= settings.plan_overlaid_share * max((r[2] - r[0]) * (r[3] - r[1]) for r in (p, q)) > 0:
                aside.overlaid |= {a, b} - {""}
        out = []
        for e in entities:
            if id(e) not in opened:
                out.append(e)
                continue
            for n, v in enumerate(opened[id(e)]):
                v.dxf.handle = f"{e.dxf.handle}/{n}"
                out.append(v)
            count, ref = aside.opened.get(e.dxf.name, (0, SourceRef(layer=e.dxf.layer, entity_handle=e.dxf.handle)))
            aside.opened[e.dxf.name] = count + len(opened[id(e)]), ref
        entities = out
    return entities


def _unnamed_plans(doc, blocks: list, plain: list, drawn: list, found: bool, settings: Settings) -> dict[int, list]:
    """The blocks to open where no wall is drawn on a wall layer outside them, id -> pieces. `drawn`: the lines that are
    on one. `found`: a piece on a wall layer opens a block only when it is a wall of two faces, as another block is the
    plan or lines on a wall layer are drawn."""
    rest, lines_max = _edges(plain, settings), settings.perception_max_segments
    least = _wall_pairs(rest) if len(rest) <= lines_max else lines_max
    walls_outside = bool(rest) and _shows_walls(doc, plain, settings, paired=True)
    large = settings.plan_block_min_share * _extent(rest if walls_outside else drawn)
    ks = [k] if (k := _header_mm(doc)) else list(UNIT_MM.values())
    flats = {id(e): [v for v in _pieces(e, True, settings) if v.dxftype() in _LINEWORK] for e in blocks}
    edged = {i: _edges(flat, settings) for i, flat in flats.items()}
    size = {i: _extent(lines) for i, lines in edged.items()}
    # a layer of its own may be the drafter's furniture: a block there is a plan only when it is large beside all the rest
    largest = settings.plan_block_min_share * max([_extent(rest), *size.values()])
    blocks = [e for e in blocks if e.dxf.layer == "0" or size[id(e)] >= largest]
    opened: dict[int, list] = {}
    for e in blocks:
        lines, named = edged[id(e)], [v for v in flats[id(e)] if _is_wall(v.dxf.layer, settings)]
        if found and named:
            shows = size[id(e)] >= large and any(_walled_sides(_edges(named, settings), k, settings)[0] for k in ks)
        else:
            shows = not found and bool(named) or size[id(e)] >= large and len(lines) <= lines_max and _wall_pairs(lines) > least
        if shows:
            opened[id(e)] = _pieces(e, False, settings)
    if not opened and not walls_outside:  # a stretched plan has several wall thicknesses, too few pairs of each
        for e in blocks:
            for n, v in enumerate(flats[id(e)]):  # the wall reading orders lines by handle
                v.dxf.handle = f"{e.dxf.handle}/{n}"
            if size[id(e)] >= large and _shows_walls(doc, flats[id(e)], settings, paired=True):
                opened[id(e)] = _pieces(e, False, settings)
    return opened


def keep_drawn(doc, settings: Settings) -> None:
    """Leave only what the drawing shows, once, in the modelspace and the blocks it uses. Needs blocks that end
    (`reader._check_blocks`)."""
    msp = doc.modelspace()
    doc.set_aside = SetAside()
    if len(msp) > settings.max_entities:  # refused by check_complexity: no work on it
        return
    layers, entities = _hidden_layers(doc), list(msp)
    look = _look(doc, entities, layers)
    if plan := _hidden_plan(doc, look, layers, settings):
        back, versions = ({doc.layers.get(n).dxf.name: layers[n] for n in sorted(names)} for names in plan)
        look = _look(doc, entities, {n: why for n, why in layers.items() if n not in plan[0]})
        look.aside.brought_back, look.aside.versions = back, list(versions)
    elif paper_only(doc):
        pages = {name: es for name, es in _pages(doc).items() if len(es) + len(msp) <= settings.max_entities}

        def evidence(name: str) -> tuple[int, int, int]:
            drawn = _look(doc, pages[name], layers).linework()
            return (sum(_is_wall(layer, settings) for layer, _ in drawn),
                    _wall_pairs(_edges([e for _, e in drawn], settings)), len(drawn))

        found = {name: n for name in pages if (n := evidence(name))[2]}
        if found:
            best = max(found, key=lambda name: found[name])
            look = _look(doc, [*entities, *pages[best]], layers)
            look.aside.page, look.aside.other_pages = best, sorted(set(found) - {best})
            look.aside.sheet_size = _set_paper_units(
                doc, best, [e for e in look.kept if e.dxftype() in _LINEWORK or e.dxftype() == "INSERT"])
    doc.set_aside = look.aside
    for name, content in look.blocks.items():  # applied last: a block is judged by its full content
        (doc.blocks.get(name) if name in doc.blocks else doc.blocks.new(name)).entity_space.entities[:] = content
    for e, name in look.renamed:
        e.dxf.name = name
    msp.entity_space.entities[:] = _open_plan_blocks(doc, look.kept, look.aside, settings)


def _refs(entities, settings: Settings) -> list[SourceRef]:
    return [SourceRef(layer=e.dxf.layer, entity_handle=e.dxf.handle) for e in entities[:settings.unmapped_ref_cap]]


def _kinds(kinds) -> str:
    return ", ".join(f"{n} {kind}" for kind, n in sorted(Counter(kinds).items()))


def content_issues(doc, settings: Settings) -> list[Issue]:
    """What `keep_drawn` set aside, one warning per reason."""
    aside, out = getattr(doc, "set_aside", None) or SetAside(), []
    if aside.brought_back:
        more = (f". Also hidden, another version of the same plan, not read: {', '.join(aside.versions)}"
                if aside.versions else "")
        out.append(Issue(
            code="hidden_walls_built", severity="warning",
            message="the drawing shows no walls, so its hidden layers were read: "
            + ", ".join(f"{n} ({why})" for n, why in aside.brought_back.items()) + more
            + ". If this is not the plan you want, make the right layers visible in the CAD file and upload it again",
            sources=_refs([e for e in doc.modelspace() if e.dxf.layer.lower() in {n.lower() for n in aside.brought_back}],
                          settings)))
    if aside.page:
        more = f". Other layouts with lines, not read: {', '.join(aside.other_pages)}" if aside.other_pages else ""
        out.append(Issue(
            code="plan_read_from_paper", severity="warning",
            message=f"the model space of the drawing has no lines, so the plan was read from the paper layout "
            f"{aside.page}{more}. Check its size"))
    for name, (count, ref) in aside.opened.items():
        out.append(Issue(
            code="block_exploded", severity="warning",
            message=f"block {name} on layer {ref.layer} holds the plan, so it was read through its contents ({count} entities, "
            f"first INSERT handle {ref.entity_handle}); each source is <insert handle>/<entity number>", sources=[ref]))
    if aside.overlaid:
        out.append(Issue(
            code="plans_overlaid", severity="warning",
            message=f"block {', '.join(sorted(aside.overlaid))} lies on top of another plan and both were built, so the model may mix two versions of "
            "the building. If so, hide or remove one of them in the CAD file and upload it again",
            sources=[aside.opened[n][1] for n in sorted(aside.overlaid)][:settings.unmapped_ref_cap]))
    if aside.hidden or aside.hidden_in_blocks:
        groups: dict[tuple[str, str], list[str]] = {}
        for e, why in aside.hidden:
            groups.setdefault((e.dxf.layer, why), []).append(e.dxftype())
        for layer, kind, why in aside.hidden_in_blocks.values():
            groups.setdefault((layer, why), []).append(f"{kind} inside blocks")
        out.append(Issue(
            code="hidden_content_not_built", severity="warning",
            message="the drawing hides these, so they were not read: "
            + "; ".join(f"layer {layer} ({why}): {_kinds(kinds)}" for (layer, why), kinds in sorted(groups.items()))
            + ". To include them, make them visible in the CAD file and upload it again",
            sources=_refs([e for e, _ in aside.hidden], settings)))
    if aside.duplicates or aside.duplicates_in_blocks:
        copies = [*aside.duplicates, *aside.duplicates_in_blocks.values()]
        out.append(Issue(
            code="duplicates_counted_once", severity="warning",
            message=f"{len(copies)} exact copies of an entity in the same place were counted once: "
            + "; ".join(f"layer {layer}: {_kinds(e.dxftype() for e in copies if e.dxf.layer == layer)}"
                        for layer in sorted({e.dxf.layer for e in copies})),
            sources=_refs(aside.duplicates, settings)))
    for file, inserts in sorted(aside.xrefs.items()):
        out.append(Issue(
            code="external_reference_missing", severity="warning",
            message=f"the drawing shows another file, {file}, that is not part of the upload, so its content is "
            f"missing ({len(inserts)} reference(s)). Bind it into the drawing in the CAD program and upload it again",
            sources=_refs(inserts, settings)))
    return out


def why_no_plan(doc, settings: Settings) -> Issue | None:
    """The blocking reason when a drawing gives no walls because all it holds is marked invisible, object by object."""
    aside = getattr(doc, "set_aside", None) or SetAside()
    if any(e.dxftype() in _LINEWORK for e in doc.modelspace()):
        return None
    hidden = [e for e, why in aside.hidden if why == _INVISIBLE and e.dxftype() in _LINEWORK]
    return Issue(code="wall_layers_hidden", severity="blocking",
                 message="every line of the drawing is marked invisible, so there is nothing to build: "
                 + ", ".join(sorted({e.dxf.layer for e in hidden}))
                 + ". Make them visible in the CAD file and upload it again",
                 sources=_refs(hidden, settings)) if hidden else None
