"""DXF -> canonical Project, MVP-0 convention.

Walls = paired parallel LINE/LWPOLYLINE/2D POLYLINE/ARC/CIRCLE lines on A-WALL (curves cut into chords, arcs.py); floors = closed
LWPOLYLINE on A-FLOR; openings = closed rectangular LWPOLYLINE markers on
A-DOOR/A-GLAZ filling wall gaps (ADR-002). Everything is converted to mm via
$INSUNITS.
"""
import copy
import math
import re
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from fnmatch import fnmatchcase
from itertools import pairwise
from pathlib import Path

import ezdxf
from ezdxf import bbox as ezbbox
from ezdxf import units
from ezdxf.math import Matrix44
from shapely.geometry import Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from api.engine.adapters.dxf.arcs import (
    Arc,
    arc_from_bulge,
    bulge_is_flat,
    chords_needed,
    snap_markers,
    tessellate,
)
from api.engine.adapters.dxf.content import (
    content_issues,
    keep_drawn,
    paper_only,
    why_no_plan,
)
from api.engine.adapters.dxf.interpret import UNIT_MM, classify_block, dimension_check
from api.engine.adapters.dxf.split import FloorScope, strip_floor_prefix
from api.engine.canonical.model import (
    FLAT_ROOFS,
    Area,
    Balcony,
    Building,
    Ceiling,
    Check,
    CheckFloor,
    Column,
    Floor,
    FloorBoundary,
    Issue,
    Junction,
    LineGeometry,
    Measured,
    Param,
    PlanOffset,
    Project,
    Ramp,
    Roof,
    Room,
    Slab,
    SourceRef,
    Stair,
    Suggestion,
    Wall,
)
from api.engine.check_drawing import check_drawing
from api.engine.conventions import layer_hint, layer_hint_role
from api.engine.edits import (
    COORD_MAX,
    apply_geometry_edits,
    apply_room_edits,
    auto_read_issue,
    confirmed_walls,
    edit_ref,
    modified_thickness,
    opening_dimensions,
    swing_on,
    user_swing,
)
from api.engine.geometry2d.balconies import find_balconies
from api.engine.geometry2d.canopy import plan_canopies
from api.engine.geometry2d.floor import closed_outer_perimeter, usable_ring
from api.engine.geometry2d.openings import (
    Marker,
    _bbox,
    as_built,
    bounding_marker,
    build_openings,
    cut_walls_at_markers,
    cut_walls_at_turned_markers,
    marker_quad,
    marker_rect,
    on_marker_boundary,
    resolve_openings,
    swing_issues,
)
from api.engine.geometry2d.outdoor import DrawnLayer, find_outdoor
from api.engine.geometry2d.role import resolve_roles
from api.engine.geometry2d.roof_style import house_style_of, open_to_sky
from api.engine.geometry2d.roofs import drawn_outline, plan_roofs, wall_outlines
from api.engine.geometry2d.rooms import (
    Label,
    corridor_edges,
    find_rooms,
    name_passages,
    names_opening,
    unplaced,
    wrongly_closed,
)
from api.engine.geometry2d.singles import single_line_walls
from api.engine.geometry2d.stair_cabin import plan_cabin
from api.engine.geometry2d.stairs import Arrow, Outline, find_flights, outline_of
from api.engine.geometry2d.stairwell import stairwell_holes
from api.engine.geometry2d.terrace import infer_inside, plan_terrace
from api.engine.geometry2d.walls import (
    Segment,
    drawn_outlines,
    find_junctions,
    heal_gaps,
    level_lines,
    pair_walls,
    rotate,
)
from api.engine.geometry3d.facade import build_facade
from api.engine.geometry3d.roof_parts import build_roof_parts
from api.engine.parameters import PARAMS
from api.engine.perceive.complete import complete, open_passages
from api.engine.perceive.primitives import (
    _flatten,
    _poly,
    _wcs_xy,
    edges,
    floor_prefixes,
    steady,
)
from api.engine.perceive.reading import (
    Reading,
    UnitGuess,
    floor_split,
    guess_units,
    read_drawing,
)
from api.engine.perceive.symbols import (
    Hung,
    collect,
    door_pieces,
    hang,
    read_symbols,
    swings_left,
)
from api.engine.perceive.text import text_place
from api.engine.perceive.walls import find_walls
from api.engine.settings import DEFAULTS, Settings

# user-facing --units choices -> $INSUNITS code (kept small and explicit)
USER_UNITS = {
    "mm": units.MM,
    "cm": units.CM,
    "m": units.M,
    "in": units.IN,
    "ft": units.FT,
}


BLANK_TRACE = "visual_arc:blank-trace"  # $PROJECTNAME of the empty DXF a trace-from-image floor starts from


def make_blank_dxf(path: Path) -> None:
    """The source of a floor that is traced over an underlay: an empty mm drawing, marked as such. Without
    the mark an empty drawing stays a blocking `no_plan_geometry`."""
    doc = ezdxf.new("R2018", setup=False)
    doc.units = ezdxf.units.MM
    doc.header["$PROJECTNAME"] = BLANK_TRACE
    doc.saveas(path)


class InputError(ValueError):
    """Expected bad input (not a DXF, corrupt, too large): report, don't traceback."""


def _infer_boundaries(paired, pieces, rooms, settings: Settings):
    """Floor boundaries for a floor whose drawing has no floor outline at all: the interior of each space
    the walls close (inner wall faces), the same regions the rooms are built from, but only inside the closed
    OUTER wall loop: closed rooms behind an open outer wall are not a floor. Not closed, nothing is
    inferred and an issue says so. The boundary's sources are the walls that enclose it."""
    cap = settings.unmapped_ref_cap
    out = []
    inside, near = closed_outer_perimeter(paired, pieces, settings), settings.diagonal_tol_mm  # turned walls meet a room to coordinate noise
    for p in rooms if inside is not None else []:
        ring = Polygon(p.polygon)
        if not ring.is_valid or ring.area <= settings.tolerance_mm or not inside.buffer(near).covers(ring):
            continue
        refs = list(dict.fromkeys(
            s.ref for w in paired if w.rect().distance(ring) <= near for s in w.sources))
        out.append(FloorBoundary(id=f"fb-{len(out) + 1:03d}", polygon=p.polygon, sources=refs[:cap],
                                 source="inferred"))
    if not out:
        return [], Issue(
            code="floor_boundary_not_inferred",
            severity="warning",
            message="the drawing has no floor outline and its outer walls do not form a closed loop, so no "
            "floor boundary could be inferred: there is no slab, ceiling or walking surface. Close the "
            "outer wall outline, or draw the floor as a closed polyline on the floor layer",
        )
    return out, Issue(
        code="floor_boundary_inferred",
        severity="warning",
        message=f"the drawing has no floor outline: {len(out)} floor boundary polygon(s) inferred from the "
        "closed wall perimeter (the interior faces of the walls around each enclosed space). Check them, "
        "or draw the floor as a closed polyline on the floor layer to replace them",
        sources=list(dict.fromkeys(r for b in out for r in b.sources))[:cap],
    )


def _is_swing(v) -> bool:
    """A door swing among a block's virtual entities: an ARC, or the open ELLIPSE an uneven scale makes of it."""
    return v.dxftype() == "ARC" or (
        v.dxftype() == "ELLIPSE" and abs(v.dxf.end_param - v.dxf.start_param) % math.tau > 1e-6)


def _swing_centres(insert, mm) -> list[tuple[float, float]]:
    """Centres of an INSERT's swings (ELLIPSE centres are WCS already)."""
    return [mm(v.ocs().to_wcs(v.dxf.center) if v.dxftype() == "ARC" else v.dxf.center)
            for v in insert.virtual_entities() if _is_swing(v)]


def _block_rect(e, mm, settings: Settings):
    """Footprint of an INSERT as a plan rectangle (mm): the extents of its geometry without
    swing arcs. None when empty, flat (a line), or the block is rotated off the axes."""
    rot = getattr(e.dxf, "rotation", 0.0) % 90
    if min(rot, 90 - rot) > 1e-6 or _extrusion_issue(e, settings):
        return None
    try:
        box = ezbbox.extents(v for v in e.virtual_entities() if not _is_swing(v))
    except (ValueError, TypeError, AttributeError, ZeroDivisionError, ezdxf.DXFError):  # a zero-scale block
        return None
    if not box.has_data:
        return None
    (x0, y0), (x1, y1) = mm(box.extmin), mm(box.extmax)
    tol = settings.tolerance_mm
    return (x0, y0, x1, y1) if x1 - x0 > tol and y1 - y0 > tol else None


def _block_corners(e, mm, settings: Settings) -> list[tuple[float, float]] | None:
    """The corners of that footprint in the plan, for an INSERT at any angle."""
    if rect := _block_rect(e, mm, settings):
        x0, y0, x1, y1 = rect
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if _extrusion_issue(e, settings):
        return None
    turn = math.radians(e.dxf.get("rotation", 0.0) % 90) * (1 if e.dxf.extrusion[2] > 0 else -1)
    try:
        own = [v for v in e.virtual_entities() if not _is_swing(v)]
        for v in own:
            v.transform(Matrix44.z_rotate(-turn))
        box = ezbbox.extents(own)
    except (ValueError, TypeError, AttributeError, ZeroDivisionError, NotImplementedError, ezdxf.DXFError):
        return None
    if not box.has_data:
        return None
    (x0, y0, _), (x1, y1, _) = box.extmin, box.extmax
    return [mm(rotate(p, turn)) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]


def _column_outline(e, pts, settings: Settings) -> tuple[str, list[tuple[float, float]]] | None:
    """(shape, corners) of a closed straight-sided column outline at any angle; None when it is no valid polygon."""
    if rect := marker_rect(pts, settings.tolerance_mm):
        x0, y0, x1, y1 = rect
        return "rect", [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if len(pts) < 3 or any(b for *_, b in e.get_points("xyb")) or _extrusion_issue(e, settings):
        return None
    poly = Polygon(pts)
    if not poly.is_valid or poly.area <= settings.tolerance_mm:
        return None
    ring = [(x, y) for x, y in orient(poly.simplify(settings.tolerance_mm), 1.0).exterior.coords[:-1]]
    square = marker_rect(ring, settings.tolerance_mm) or marker_quad(ring, settings.diagonal_tol_mm)
    return "rect" if square else "polygon", ring


def _recognise(doc, e, k: float, cache: dict, settings: Settings):
    """Block symbol recognition for an INSERT, classified once per (block, scale) from the block definition,
    so every rotated or mirrored copy of a block gets the same answer."""
    sx, sy = abs(e.dxf.get("xscale", 1.0)), abs(e.dxf.get("yscale", 1.0))
    key = (e.dxf.name, round(sx, 6), round(sy, 6))
    if key not in cache:
        block = doc.blocks.get(e.dxf.name)
        cache[key] = None if block is None else classify_block(
            list(block), e.dxf.name, k * sx, settings, k * sy)
    return cache[key]


def _by_layer(entities, mm, settings: Settings) -> dict[str, DrawnLayer]:
    """The straight lines and closed outlines of each layer, for the outdoor areas."""
    out: dict[str, DrawnLayer] = {}
    for e in entities:
        for s in _drawn_lines([e], mm, settings):
            out.setdefault(s.layer, DrawnLayer([], [], [])).lines.append((s.start, s.end))
            out[s.layer].refs.append(_ref(e))
        if e.dxftype() == "LWPOLYLINE" and e.dxf.layer.upper() not in settings.ignore_layers and _is_closed(e, settings.tolerance_mm):
            pts = [mm(p) for p in _wcs_xy(e)]
            pts = pts[:-1] if len(pts) > 3 and pts[0] == pts[-1] else pts
            if len(pts) > 2 and Polygon(pts).is_valid:
                out.setdefault(e.dxf.layer, DrawnLayer([], [], [])).outlines.append((_ref(e), pts))
    return out


def _drawn_lines(entities, mm, settings: Settings) -> list[Segment]:
    """Every straight line of these entities on any layer, block contents included: evidence only (glazing)."""
    out: list[Segment] = []
    for e in entities:
        if e.dxf.layer.upper() in settings.ignore_layers:
            continue
        try:
            if e.dxftype() == "INSERT":
                out += _drawn_lines(e.virtual_entities(), mm, settings)
            elif got := edges(e, mm, settings):
                out += got[0]
        except (ValueError, TypeError, AttributeError, ZeroDivisionError, ezdxf.DXFError):  # a zero-scale block
            pass
    return out


def _explode_plan_inserts(entities, plan_layers: frozenset[str], settings: Settings):
    """INSERTs drawn on a wall or floor layer are read through their virtual entities (nested and mirrored
    blocks included; the expansion is bounded by `_check_blocks`). Each piece sits on the INSERT's layer
    with handle "<insert>/<n>", so its source points back at the INSERT. Pieces that cannot be made
    (zero scale, a bad block) are reported, never dropped."""
    out, issues, done = [], [], {}
    for e in entities:
        if e.dxftype() != "INSERT" or strip_floor_prefix(e.dxf.layer, settings).upper() not in plan_layers:
            out.append(e)
            continue
        try:
            pieces = _flatten(e, settings.max_block_depth)
        except (ValueError, TypeError, AttributeError, ZeroDivisionError, ezdxf.DXFError):
            pieces = []
        for v in pieces:  # CAD rule: only layer-0 contents take the INSERT's layer; others keep their own
            if v.dxf.layer == "0":
                v.dxf.layer = e.dxf.layer
        if not any(strip_floor_prefix(v.dxf.layer, settings).upper() in plan_layers for v in pieces):
            out.append(e)  # nothing on a plan layer (furniture block on a wall layer): reported as unsupported
            continue
        for n, v in enumerate(pieces):
            v.dxf.handle = f"{e.dxf.handle}/{n}"
            out.append(v)
        done.setdefault(e.dxf.name, []).append((e, len(pieces)))
    for name, ins in done.items():
        issues.append(Issue(
            code="block_exploded", severity="warning",
            message=f"block {name}: {len(ins)} INSERT(s) on a wall or floor layer were read through their "
            f"contents ({sum(n for _, n in ins)} entities, first INSERT handle {ins[0][0].dxf.handle}); "
            "each source is <insert handle>/<entity number>",
            sources=[_ref(e) for e, _ in ins[:settings.unmapped_ref_cap]]))
    return out, issues


def entity_extents(entities, fast: bool = False):
    """The extents of each entity, one by one: one that cannot be expanded (a zero-scale INSERT, a DIMENSION
    without its text point) is skipped here and reported by the reader."""
    for e in entities:
        try:
            ext = ezbbox.extents([e], fast=fast)
        except (ValueError, TypeError, AttributeError, ZeroDivisionError, ezdxf.DXFError):
            continue
        if ext.has_data:
            yield ext


def _coord_max(entities) -> float:
    """The largest absolute coordinate."""
    return max((abs(v) for ext in entity_extents(entities, fast=True) for v in (*ext.extmin, *ext.extmax)), default=0.0)


def _cells(insert) -> int:
    """How many times a MINSERT repeats its block (columns x rows); 1 for a plain INSERT."""
    return max(1, insert.dxf.get("column_count", 1)) * max(1, insert.dxf.get("row_count", 1))


def _check_blocks(doc, settings: Settings) -> None:
    """Bound what the modelspace INSERTs expand to, before anything walks them (inventory, floor split, read):
    the nesting depth, and the virtual entities in total. A self-referencing block is nesting without end."""
    spaces = doc.layouts if paper_only(doc) else [doc.modelspace()]  # `keep_drawn` then reads a paper layout
    msp_inserts = [e for space in spaces for e in space if e.dxftype() == "INSERT"]
    if not msp_inserts:
        return
    memo: dict[str, tuple[int, int]] = {}  # block -> (virtual entities, nesting height)
    too_deep = InputError(f"blocks are nested more than {settings.max_block_depth} deep "
                          "(provisional; see the T21 benchmark report)")

    def expanded(name: str, path: tuple[str, ...]) -> tuple[int, int]:
        if name in path:
            raise InputError(f"block {name!r} contains itself; block nesting must end")
        if len(path) >= settings.max_block_depth:
            raise too_deep
        if name not in memo:
            total, height = 0, 1
            for e in doc.blocks.get(name) or ():
                if e.dxftype() == "INSERT":
                    n, h = expanded(e.dxf.name, (*path, name))
                    total, height = total + max(1, n) * _cells(e), max(height, h + 1)
                else:
                    total += 1
                if total > settings.max_block_expansion:
                    break
            memo[name] = total, height
        if memo[name][1] + len(path) > settings.max_block_depth:
            raise too_deep
        return memo[name]

    total = 0
    for e in msp_inserts:
        total += max(1, expanded(e.dxf.name, ())[0]) * _cells(e)
        if total > settings.max_block_expansion:
            raise InputError(f"blocks expand to over {settings.max_block_expansion} entities, limit is "
                             f"{settings.max_block_expansion} (provisional; see the T21 benchmark report)")


_NUMERIC = ("start", "end", "center", "insert", "location", "radius", "start_angle", "end_angle",
            "xscale", "yscale", "rotation", "extrusion")


def _check_finite(doc) -> None:
    """NaN and inf coordinates would reach shapely and the JSON output; ezdxf's bbox skips NaN, so read them
    (the modelspace and every block definition: a block's content is drawn through its INSERTs)."""
    def bad(v) -> bool:
        return not all(math.isfinite(x) for x in (v if isinstance(v, (tuple, list)) else tuple(v) if hasattr(v, "__iter__") else (v,)))

    for e in (e for layout in (doc.modelspace(), *doc.blocks) for e in layout):  # block definitions too
        kind, dxf = e.dxftype(), e.dxf
        vals = [dxf.get(a) for a in _NUMERIC if dxf.hasattr(a)]
        if kind == "LWPOLYLINE":
            vals += list(e.get_points("xyb"))
        elif kind == "POLYLINE":
            vals += [(v.dxf.location.x, v.dxf.location.y, v.dxf.bulge) for v in e.vertices]
        if any(bad(v) for v in vals):
            raise InputError(f"{kind} {dxf.handle} has coordinates that are not finite numbers (nan or inf)")


SUBCLASS = "100"  # DXF group code of a subclass marker


# the groups of AcDbPolyline: count, flags, widths, elevation, thickness, vertices and extrusion
_POLYLINE_CODES = {"90", "70", "43", "38", "39", "10", "20", "40", "41", "42", "91", "210", "220", "230"}


def _add_polyline_subclasses(raw: bytes) -> tuple[bytes, int]:
    """Some writers leave the subclass markers (group 100) out of LWPOLYLINE, or only the second one. Put them back,
    each before the groups that belong to it, so ezdxf can read it. Returns the new bytes and the entities fixed."""
    lines = raw.decode("latin-1").split("\n")  # latin-1 round-trips every byte; ezdxf decodes the real text later
    pairs = [(lines[i], lines[i + 1]) for i in range(0, len(lines) - 1, 2)]
    out, fixed, i = [], 0, 0
    while i < len(pairs):
        if (pairs[i][0].strip(), pairs[i][1].strip()) != ("0", "LWPOLYLINE"):
            out.append(pairs[i])
            i += 1
            continue
        j = i + 1
        while j < len(pairs) and pairs[j][0].strip() != "0":
            j += 1
        body = pairs[i:j]
        if not any(c.strip() == SUBCLASS and v.strip() == "AcDbPolyline" for c, v in body):
            fixed += 1
            plain = [(c, v) for c, v in body[1:] if c.strip() != SUBCLASS and len(c.strip()) < 4]
            xdata = [(c, v) for c, v in body[1:] if len(c.strip()) >= 4]  # group 1000 and up closes an entity
            shape = [(c, v) for c, v in plain if c.strip() in _POLYLINE_CODES]
            # with no $ACADVER, or an old one, ezdxf reads the layer and the closed flag from before the first marker
            head = [(c, v) for c, v in plain if c.strip() not in ("10", "20", "40", "41", "42")]
            body = [body[0], *head, (SUBCLASS, "AcDbEntity"), *(p for p in plain if p not in shape),
                    (SUBCLASS, "AcDbPolyline"), ("90", str(sum(c.strip() == "10" for c, _ in shape))),
                    *(p for p in shape if p[0].strip() != "90"), *xdata]
        out += body
        i = j
    text = [x for pair in out for x in pair]
    return "\n".join(text + lines[len(pairs) * 2 :]).encode("latin-1"), fixed


def _read_tolerantly(path: Path):
    """Read a DXF whose LWPOLYLINEs lack subclass markers; None when that is not the problem."""
    fixed_bytes, fixed = _add_polyline_subclasses(path.read_bytes())  # NOSONAR: `path` is a stored upload or a CLI argument
    if not fixed:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp, path.name)
        copy.write_bytes(fixed_bytes)  # NOSONAR: `copy` is inside our own temp dir; only the file name of `path` is reused
        doc = ezdxf.readfile(copy)
    doc.read_note = f"{fixed} polyline(s) had no subclass markers; the file was read tolerantly"
    return doc


def load_doc(path: Path, max_bytes: int = DEFAULTS.max_dxf_bytes, settings: Settings = DEFAULTS):
    if not path.is_file():
        raise InputError(f"not a readable file: {path}")
    size = path.stat().st_size
    if size > max_bytes:
        raise InputError(
            f"file is {size / 2**20:.1f} MB, limit {max_bytes / 2**20:g} MB (provisional)"
        )
    try:
        try:
            doc = ezdxf.readfile(path)
        except ezdxf.DXFStructureError:
            if (doc := _read_tolerantly(path)) is None:
                raise
        _check_blocks(doc, settings)
        _check_finite(doc)
        keep_drawn(doc, settings)
        return doc
    except InputError:
        raise
    except ezdxf.DXFStructureError as e:
        raise InputError(f"corrupt or truncated DXF: {e}") from e
    except ezdxf.DXFError as e:
        raise InputError(f"not a DXF file: {e}") from e
    except (OSError, UnicodeDecodeError) as e:
        raise InputError(f"not a DXF file or unreadable: {e}") from e
    except StopIteration as e:  # ezdxf's tag loader runs out inside a header
        raise InputError("corrupt or truncated DXF: unexpected end of file") from e
    except Exception as e:  # hostile content: ezdxf can raise IndexError, KeyError, RecursionError, MemoryError...
        raise InputError("not a readable DXF") from e


def check_complexity(doc, settings: Settings = DEFAULTS) -> None:
    """Reject drawings above the provisional complexity limits (T21a), BEFORE the
    expensive interpretation. Counts what drives cost: wall-layer segments (a
    polyline contributes its edges) and opening markers, plus total entities."""
    msp = doc.modelspace()
    if len(msp) > settings.max_entities:
        raise InputError(
            f"drawing has {len(msp)} entities, limit is {settings.max_entities} "
            "(provisional; see the T21 benchmark report)"
        )
    opening_layers = settings.door_layers | settings.window_layers
    segments = markers = 0
    k = resolve_scale(doc) or 1.0  # drawing units -> mm, for the radii; unknown units are read again by read_dxf
    for e in msp:
        layer, kind = strip_floor_prefix(e.dxf.layer, settings).upper(), e.dxftype()
        if layer in settings.wall_layers:
            if kind == "LINE":
                segments += 1
            elif kind == "LWPOLYLINE":
                pts = e.get_points("xyb")
                edges = len(pts) if e.closed else len(pts) - 1
                segments += sum(_edge_chords(pts[i], pts[(i + 1) % len(pts)], k, settings) for i in range(edges))
            elif kind == "POLYLINE":
                vs = [(v.dxf.location.x, v.dxf.location.y, v.dxf.bulge) for v in e.vertices]
                segments += len(vs) + sum(_edge_chords(vs[i], vs[(i + 1) % len(vs)], k, settings) - 1
                                          for i in range(len(vs)) if vs[i][2])
            elif kind in ("ARC", "CIRCLE") and e.dxf.radius * k > settings.tolerance_mm:
                sweep = math.tau if kind == "CIRCLE" else (math.radians(e.dxf.end_angle - e.dxf.start_angle) % math.tau or math.tau)
                segments += _curve_chords(sweep, e.dxf.radius * k, settings)
        elif layer in opening_layers and kind in ("LWPOLYLINE", "INSERT"):
            markers += 1
    _within(segments, settings.max_wall_segments, f"wall segments on {settings.wall_label}")
    _within(markers, settings.max_opening_markers, "opening markers")


def _curve_chords(sweep: float, radius_mm: float, settings: Settings) -> int:
    """Wall segments one curve becomes: at most arc_max_chords (a curve that cannot be told from a line: 1)."""
    if not (math.isfinite(sweep) and math.isfinite(radius_mm)):
        return settings.arc_max_chords
    return min(chords_needed(sweep, radius_mm, settings), settings.arc_max_chords)


def _edge_chords(a, b, k: float, settings: Settings) -> int:
    """Wall segments of the polyline edge a->b (x, y, bulge of each end): 1, or its chords when bulged."""
    bulge = a[2]
    d = math.dist(a[:2], b[:2]) * k
    if not bulge or not (math.isfinite(bulge) and math.isfinite(d)):
        return 1 if not bulge else settings.arc_max_chords
    if d <= settings.tolerance_mm or bulge_is_flat((a[0] * k, a[1] * k), (b[0] * k, b[1] * k), bulge, settings):  # read as one straight edge
        return 1
    return _curve_chords(4 * math.atan(abs(bulge)), d * (1 + bulge**2) / (4 * abs(bulge)), settings)


def _within(count: int, limit: int, what: str) -> None:
    if count > limit:
        raise InputError(
            f"drawing has {count} {what}, limit is {limit} "
            "(provisional; see the T21 benchmark report)"
        )


def _header_unit(doc) -> int:
    """The $INSUNITS code, or 0 when it is not set or is no unit that can be converted."""
    code = doc.header.get("$INSUNITS", 0)
    if isinstance(code, bool) or not isinstance(code, int) or not code:
        return 0
    try:
        units.conversion_factor(code, units.MM)
    except (TypeError, ValueError):  # e.g. 21 US survey feet, or a code not in the table
        return 0
    return code


def _no_unit(doc) -> str:
    raw = doc.header.get("$INSUNITS", 0)
    return f"header $INSUNITS={raw!r} is not a known unit" if raw else "$INSUNITS is not set"


def _unit_tip(told: UnitGuess) -> tuple[str, list[Suggestion]]:
    if not told.unit:
        return "", []
    return (f". Read in {told.unit} the plan makes sense ({told.why})",
            [Suggestion(kind="units", value=told.unit, label=f"use units {told.unit}")])


def resolve_units(doc, user_units: str | None = None, override: bool = False, settings: Settings = DEFAULTS):
    """The one units rule: (k, blocking issues, overridden, from_user). k = drawing units -> mm, or None
    with the blocking issue that says why (units missing or conflicting). `override`: the user's units replace
    a header they say is wrong. `from_user`: the scale depends on the user's units. Without a usable header or the
    user's units, the unit the dimension texts prove is used (`guess_units`; read_dxf reports it)."""
    insunits = _header_unit(doc)
    user_code = USER_UNITS[user_units] if user_units else None
    conflict = bool(user_code and insunits and insunits != user_code)
    if conflict and not override and not ((told := guess_units(doc)).proven and told.unit == user_units):
        why, tips = _unit_tip(told)
        return None, [Issue(
            code="units_conflict",
            severity="blocking",
            message=f"--units {user_units} conflicts with header $INSUNITS="
            f"{insunits} ({_unit_label(insunits)}); fix the drawing or drop --units. "
            f"If the header is wrong, say so explicitly (--units-override) and your units are used{why}",
            suggestions=tips,
        )], False, False
    if not insunits and not user_code:
        told = guess_units(doc)
        if told.proven:
            return UNIT_MM[told.unit], [], False, False
        why, tips = _unit_tip(told)
        # lines that look like walls are read from any layer once the units are known: no reason to refuse yet
        return None, [*([] if told.walls and settings.auto_walls else _no_plan_geometry(doc, settings)), Issue(
            code="units_missing",
            severity="blocking",
            message=f"{_no_unit(doc)} and the drawing does not prove its unit; supply --units{why}",
            suggestions=tips,
        )], False, False
    # a header that agrees with --units stays source_extracted; only a missing header or an override
    # makes the scale depend on the user
    overridden = conflict
    from_user = not insunits or overridden
    return units.conversion_factor(user_code if from_user else insunits, units.MM), [], overridden, from_user


def resolve_scale(doc, user_units: str | None = None, override: bool = False) -> float | None:
    """Drawing units -> mm, or None when the units are missing or conflicting."""
    return resolve_units(doc, user_units, override)[0]


def read_scale(doc, settings: Settings = DEFAULTS, user_units: str | None = None, override: bool = False,
               scale_ratio: float | None = None, scale_from_user: bool = False) -> tuple[float | None, Reading]:
    """(mm per drawing unit as `read_dxf` uses it, the reading that gave it). None as `resolve_scale`."""
    k, _, _, from_user = resolve_units(doc, user_units, override, settings)
    if k is None:
        return None, Reading()
    if scale_from_user and scale_ratio is None:  # a PDF converted at the user's scale
        return k, Reading()
    reading = read_drawing(doc, k, settings, scale_ratio, from_user, bool(user_units))
    return k * reading.factor, reading


def _thickness_from_radii(walls: list, curves: list[Arc], settings: Settings) -> list:
    """A wall paired from the chords of two concentric arcs is as thick as the radii differ, not as its chords
    are apart (`dr * cos(theta / 2)`, a little less). Only a pair that already reads as that wall is corrected."""
    radii: dict[str, set[float]] = {}
    for a in curves:
        radii.setdefault(a.ref.entity_handle, set()).add(a.radius)
    out = []
    for w in walls:
        r = [radii.get(s.handle) for s in w.sources]
        if len(w.sources) == 2 and w.sources[0].handle != w.sources[1].handle and all(r) and all(max(x) - min(x) <= settings.diagonal_tol_mm for x in r):
            t = abs(sum(r[0]) / len(r[0]) - sum(r[1]) / len(r[1]))
            if (settings.wall_thickness_min_mm <= t <= settings.wall_thickness_max_mm
                    and abs(t - w.thickness) <= settings.diagonal_tol_mm):
                w = replace(w, thickness=t)
        out.append(w)
    return out


def _ref(e) -> SourceRef:
    return SourceRef(layer=e.dxf.layer, entity_handle=e.dxf.handle)


def _extrusion_issue(e, settings: Settings) -> Issue | None:
    """Only extrusion (0,0,+-1) maps onto the plan; anything else is not guessed."""
    x, y, _ = e.dxf.extrusion
    if (
        abs(x) <= settings.extrusion_tolerance
        and abs(y) <= settings.extrusion_tolerance
    ):
        return None
    return Issue(
        code="unsupported_extrusion",
        severity="warning",
        message=f"{e.dxftype()} {e.dxf.handle} has extrusion "
        f"{tuple(e.dxf.extrusion)} not parallel to Z; cannot be placed in "
        "the plan, ignored",
        sources=[_ref(e)],
    )


def _is_closed(e, tol: float) -> bool:
    """Closed flag, or first vertex repeated at the end."""
    pts = e.get_points("xy")
    return bool(e.closed) or (len(pts) > 1 and math.dist(pts[0], pts[-1]) <= tol)


def _arc_issue(e) -> Issue:
    return Issue(
        code="unsupported_arc",
        severity="warning",
        message=f"{e.dxftype()} {e.dxf.handle} has arc segments that are not read (not on a wall layer, or a "
        "zero-length chord or a sweep of nearly a full turn); ignored",
        sources=[_ref(e)],
    )


def _straight_issue(e, n: int | None = None) -> Issue:
    return Issue(
        code="arc_treated_straight",
        severity="warning",
        message=f"{e.dxftype()} {e.dxf.handle} has {'a curve' if n is None else f'{n} bulged edge(s)'} too shallow "
        "(a sagitta within the tolerance) or too large (a radius over the limit) to cut into chords; read as straight",
        sources=[_ref(e)],
    )


def _bulged_wall(e, mm, curves: list[Arc], segments: list[Segment], settings: Settings) -> Issue | None:
    """A wall LWPOLYLINE with bulges: straight pieces stay wall lines, bulged ones become arcs. None when read
    as drawn; a warning when a bulge was read as straight, or when it is a zero-length edge (not read)."""
    xy, raw, closed = _poly(e)
    pts = [mm(p) for p in xy]
    flip = -1 if e.dxf.extrusion[2] < 0 else 1  # a bulge turns the other way seen from the plan
    bulges = [flip * b for b in raw]
    n = len(pts) if closed else len(pts) - 1
    parts: list[Arc | Segment] = []
    flat = 0
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % len(pts)]
        if not bulges[i] or bulge_is_flat(a, b, bulges[i], settings):
            flat += bool(bulges[i])
            parts.append(Segment(e.dxf.handle, e.dxf.layer, a, b))
        elif arc := arc_from_bulge(_ref(e), a, b, bulges[i], settings):
            parts.append(arc)
        else:
            return _arc_issue(e)  # a bulge on a zero-length piece: not guessed
    segments += [p for p in parts if isinstance(p, Segment)]
    curves += [p for p in parts if isinstance(p, Arc)]
    return _straight_issue(e, flat) if flat else None


def _polyline_wall(e, mm, curves: list[Arc], segments: list[Segment], settings: Settings) -> list[Issue]:
    """A wall-layer old-style POLYLINE: a 2D one is read like an LWPOLYLINE (bulges, closed flag, extrusion);
    3D polylines, meshes and curve/spline-fitted ones are reported and not read. Vertex widths are not wall
    thickness: ignored, and reported when present."""
    if not e.is_2d_polyline or e.dxf.flags & (2 | 4):  # DXF flags: curve fit, spline fit
        kind = "3D polyline, mesh or curve/spline-fitted polyline"
        return [Issue(code="unsupported_entity", severity="warning", sources=[_ref(e)],
                      message=f"POLYLINE {e.dxf.handle} on {e.dxf.layer} is a {kind}; unsupported, ignored")]
    if bad := _extrusion_issue(e, settings):
        return [bad]
    issues = []
    if e.dxf.default_start_width or e.dxf.default_end_width or any(
            v.dxf.start_width or v.dxf.end_width for v in e.vertices):
        issues.append(Issue(code="polyline_width_ignored", severity="warning", sources=[_ref(e)],
                            message=f"POLYLINE {e.dxf.handle} has vertex widths; they are not wall thickness and "
                            "are ignored (walls take their thickness from the paired lines)"))
    if bad := _bulged_wall(e, mm, curves, segments, settings):
        issues.append(bad)
    return issues


def _wall_arc(e, k: float, mm, curves: list[Arc], segments: list[Segment], settings: Settings) -> Issue | None:
    """A wall ARC or CIRCLE as an Arc in plan coordinates (mm). None when read."""
    r = e.dxf.radius * k
    if r <= settings.tolerance_mm:
        return _arc_issue(e)
    c = mm(e.ocs().to_wcs(e.dxf.center))
    if e.dxftype() == "CIRCLE":
        if r > settings.arc_max_radius_mm:  # no chord of a circle that size is a wall: reported, not read
            return _straight_issue(e)
        curves.append(Arc(_ref(e), c, r, 0.0, math.tau))
        return None
    a0, a1 = math.radians(e.dxf.start_angle), math.radians(e.dxf.end_angle)
    sweep = (a1 - a0) % math.tau or math.tau
    if e.dxf.extrusion[2] < 0:  # mirrored about the y axis: the arc runs from the mirrored end angle
        a0 = math.pi - a0 - sweep
    if r > settings.arc_max_radius_mm:  # read as the straight chord between its end points
        p = [(c[0] + r * math.cos(t), c[1] + r * math.sin(t)) for t in (a0, a0 + sweep)]
        segments.append(Segment(e.dxf.handle, e.dxf.layer, p[0], p[1]))
        return _straight_issue(e)
    curves.append(Arc(_ref(e), c, r, a0 % math.tau, sweep))
    return None


def _unit_label(code: int) -> str:
    # ezdxf's unit_name maps every unlisted code to "unitless", which misleads
    try:
        return units.InsertUnits(code).name
    except (TypeError, ValueError):
        return "unknown"


def _on_plan_layer(entities, settings: Settings) -> bool:
    plan = settings.wall_layers | settings.floor_layers
    return any(strip_floor_prefix(e.dxf.layer, settings).upper() in plan for e in entities)


def _no_plan_geometry(doc, settings: Settings) -> list[Issue]:
    """Blocking issue when nothing in the file lies on a layer the reader builds a plan from: a title
    sheet, a detail or a differently layered drawing. Nothing is interpreted."""
    if why := why_no_plan(doc, settings):
        return [why]
    if _on_plan_layer(doc.modelspace(), settings):
        return []
    held = Counter((e.dxf.layer, e.dxftype()) for e in doc.modelspace()).most_common()
    what = ", ".join(f"{n} {kind} on layer {layer}" for (layer, kind), n in held[:3]) + (", ..." if len(held) > 3 else "")
    return [
        Issue(
            code="no_plan_geometry",
            severity="blocking",
            message=f"this file does not look like a floor plan: it holds {what or 'nothing'}, nothing on a wall or floor layer "
            f"(expected layers: {settings.wall_label}), and no two lines that run side by side as the faces of a wall do. It may be "
            "a title sheet, a border or text drawn as lines. Upload the file that holds the plan; if this is the plan, map its "
            "layers under Layer conventions",
        )
    ]


def _units_where(insunits, user_units) -> str:
    return f"header $INSUNITS={insunits} ({_unit_label(insunits)})" if insunits else f"--units {user_units}"


def _units_implausible(longest: float, k: float, where: str, settings: Settings, severity: str) -> Issue:
    """The longest extent (mm, read with factor `k`) is no building. Suggest the one other unit that makes it
    plausible; nothing is rescaled."""
    lo, hi = settings.plausible_footprint_mm
    fits = [u for u, mm in UNIT_MM.items() if mm != k and lo <= longest / k * mm <= hi]
    # several fit: offer the one nearest the middle of the plausible range (log scale); the user confirms it
    best = min(fits, key=lambda u: abs(math.log(longest / k * UNIT_MM[u] / math.sqrt(lo * hi))), default=None)
    tips = [Suggestion(kind="units", value=best, label=f"choose units {best} (scale factor x{UNIT_MM[best] / k:g})")] if best else []
    return Issue(
        code="units_implausible",
        severity=severity,
        message=f"the wall lines span {longest:g} mm at their longest, outside the plausible "
        f"{lo:g}-{hi:g} mm for a building plan, using {where}. The drawing may be in other "
        "units; nothing was changed. If so, choose the real units (override the header) "
        "and generate again",
        suggestions=tips,
    )


_TAG = re.compile(r"(?m)^\s*@\w[\w.\-]*\s*=.*$")  # a line of text a CAD program keeps data in, not a name


def _aggregate(issues: list[Issue], settings: Settings) -> list[Issue]:
    """Many warnings of one code become one that keeps every message; sources are capped. Blocking issues and
    warnings with a suggestion to act on stay as they are."""
    def plain(i: Issue) -> bool:
        return i.severity == "warning" and not i.suggestions

    groups: dict[str, list[Issue]] = {}
    for i in filter(plain, issues):
        groups.setdefault(i.code, []).append(i)
    out, done, cap = [], set(), settings.unmapped_ref_cap
    for i in issues:
        group = groups.get(i.code, []) if plain(i) else []
        if len(group) <= settings.aggregate_issues_over:
            out.append(i)
        elif i.code not in done:
            done.add(i.code)
            refs = list(dict.fromkeys(r for x in group for r in x.sources))
            more = f" (first {cap} of {len(refs)} sources listed)" if len(refs) > cap else ""
            out.append(Issue(code=i.code, severity="warning", sources=refs[:cap],
                             message=f"{len(group)} notes{more}: " + " | ".join(x.message for x in group)))
    return out


def read_dxf(
    path: Path,
    wall_height: float | None = None,
    max_bytes: int | None = None,
    user_units: str | None = None,
    units_override: bool = False,  # the user says the header's units are wrong: theirs are used
    door_height: float | None = None,
    window_height: float | None = None,
    window_sill: float | None = None,
    ceiling_height: float | None = None,
    settings: Settings = DEFAULTS,
    floor_id: str = "floor-0",
    floor_name: str = "Level 0",
    floor_elevation: float | None = None,  # mm; None = defaulted 0 + warning
    scope: FloorScope | None = None,  # one confirmed floor of a consolidated DXF
    building_type: str | None = None,  # None: no presets, missing heights block (CLI)
    elevation_assumed: str | None = None,  # why floor_elevation is an assumption, if it is
    params: dict[str, float | str] | None = None,  # user-given project parameters (parameters.py)
    roof: bool = True,  # False: not the top floor of its project, so no roof
    stairs_below: Sequence[tuple[str, Sequence]] = (),  # (id, polygon) of the stairs of the floor below, in this frame
    edits: Sequence = (),  # the user's edits of this floor, in order (engine/edits.py)
    scale_from_user: bool = False,  # the scale is the user's, whatever the header says (a PDF converted at their scale)
    doc=None,  # an already loaded document of `path` (the upload parses once)
    style_hint: str | None = None,  # the house style the labels of another floor of the building tell
    scale_ratio: float | None = None,  # the user's scale (real size / size in the drawing's units): always wins
    _any_layer: bool = False,  # the second try, when the wall layers give no walls: walls are read from any layer
) -> Project:
    again = dict(locals(), _any_layer=True)
    if building_type is not None and building_type not in dict(settings.building_presets):
        raise ValueError(f"unknown building type {building_type!r}")
    preset = settings.preset(building_type) if building_type else None
    if preset:  # opening defaults follow the building type; still tagged `defaulted`
        settings = replace(
            settings,
            default_door_height_mm=preset.door_height,
            default_window_height_mm=preset.window_height,
            default_window_sill_mm=preset.window_sill,
        )
    for name, v in (
        ("wall height", wall_height),
        ("door height", door_height),
        ("window height", window_height),
        ("ceiling height", ceiling_height),
    ):
        if v is not None and v <= 0:
            raise ValueError(f"{name} must be > 0 mm, got {v}")
    if scale_ratio is not None and not (math.isfinite(scale_ratio) and scale_ratio > 0):
        raise ValueError("the scale ratio must be a positive number")
    if window_sill is not None and window_sill < 0:
        raise ValueError(f"window sill must be >= 0 mm, got {window_sill}")
    given = {k: v for k, v in {"ceiling_height": ceiling_height, "window_sill": window_sill,
                               "wall_height": wall_height, **(params or {})}.items()
             if v is not None}
    if unknown := set(given) - set(PARAMS):
        raise ValueError(f"unknown parameters {sorted(unknown)}")
    if given.get("slab_thickness", 1) <= 0:
        raise ValueError("slab thickness must be > 0 mm")
    doc = load_doc(path, settings.max_dxf_bytes if max_bytes is None else max_bytes, settings) if doc is None else doc
    check_complexity(doc, settings)
    blank = doc.header.get("$PROJECTNAME") == BLANK_TRACE and len(doc.modelspace()) == 0  # see make_blank_dxf
    wall_layers, floor_layers = settings.wall_layers, settings.floor_layers
    ignored = set(settings.ignore_layers)
    ref_cap = settings.unmapped_ref_cap
    project = {"id": path.stem, "source_file": path.name}

    insunits = _header_unit(doc)
    k, blocked, overridden, from_user = resolve_units(doc, user_units, units_override, settings)
    told = guess_units(doc) if k is not None and not insunits and not user_units else None  # proven, else k is None
    from_user = from_user or scale_from_user
    if k is None:
        return Project(**project, issues=blocked)
    if _coord_max(doc.modelspace()) * k > COORD_MAX:
        raise InputError(f"coordinates beyond {COORD_MAX:g} mm are not supported: check the units and the drawing origin")

    # A drawing at a sheet scale or in the wrong units (engine/perceive/reading.py; `read_scale` for other callers).
    # A converted PDF already has the user's scale.
    reading = Reading()
    if not blank and (scale_ratio is not None or not scale_from_user):
        reading = read_drawing(doc, k, settings, scale_ratio, from_user, bool(user_units))
        k *= reading.factor
        if told and reading.source is None:
            reading = replace(reading, source="inferred", units=told.unit)
    drawing_scale = k  # for Project.check: model = drawing * scale - offset (see mm below)
    scaled = reading.source == "inferred"  # lengths then rest on an inference, not on the file alone

    # The floor offset is applied here, at the single point where coordinates enter
    # (after unit scaling, before every geometry rule): downstream code sees plain
    # plan coordinates, and a pure translation cannot change any length or thickness.
    ox, oy = scope.offset if scope else (0.0, 0.0)

    def mm(p) -> tuple[float, float]:
        return (p[0] * k - ox, p[1] * k - oy)

    issues: list[Issue] = []
    if note := getattr(doc, "read_note", None):
        issues.append(Issue(code="dxf_read_tolerantly", severity="warning", message=f"{note}; check the result"))
    issues += content_issues(doc, settings)
    if overridden:
        issues.append(
            Issue(
                code="units_overridden",
                severity="warning",
                message=f"header $INSUNITS={insunits} ({_unit_label(insunits)}) was overridden: "
                f"scaled to mm using the units you gave ({user_units}, user_provided)",
            )
        )
    elif told:
        issues.append(Issue(
            code="units_inferred", severity="warning",
            message=f"{_no_unit(doc)}, so the drawing was read in {told.unit}, which its dimensions prove ({told.why}). "
            "Choose the units if a known length is different"))
    elif from_user and not scale_from_user:  # (a PDF reports its own scale note)
        issues.append(
            Issue(
                code="units_user_provided",
                severity="warning",
                message=f"{_no_unit(doc)}; scaled to mm using user-supplied "
                f"--units {user_units}",
            )
        )
    if reading.blocked:
        return Project(**project, issues=[*issues, reading.blocked, *reading.issues])
    issues += reading.issues
    from_user = from_user or reading.source == "user_provided"  # after the units notes: they are about the units
    if scope is None:  # a consolidated file must be split and confirmed first
        split = floor_split(doc, k, settings, reading)
        lo, hi = settings.plausible_footprint_mm
        spans = [max(c.bbox[2] - c.bbox[0], c.bbox[3] - c.bbox[1]) for c in split.candidates]
        if len(split.candidates) > 1 and not any(lo <= s <= hi for s in spans):
            # every candidate is the wrong size for a building: the units are the likely cause, not several floors
            return Project(
                **project,
                parameters=reading.params(),
                issues=[*issues, _units_implausible(max(spans), k, _units_where(insunits, user_units or told and told.unit), settings, "blocking"),
                        *dimension_check(doc.modelspace(), k, settings)],  # the dimensions name the real unit
            )
        if len(split.candidates) > 1:
            keys = ", ".join(c.key for c in split.candidates)
            return Project(
                **project,
                parameters=reading.params(),
                issues=[
                    *issues,  # the units note too: the form keys the units override on it
                    Issue(
                        code="floor_split_unconfirmed",
                        severity="blocking",
                        message=f"This drawing holds {len(split.candidates)} floors ({keys}). "
                        "Confirm which to build, with a name and elevation for each, before generating.",
                    ),
                    *split.issues,
                    *dimension_check(doc.modelspace(), k, settings),  # wrong units often show as a split
                ],
            )

    # No entity on any wall or floor layer: read the walls from whatever layers hold them (engine/perceive/).
    # Not for several floor prefixes in one read: their floors may lie on top of each other.
    only = scope.handles if scope else reading.plans[0].handles if reading.plans else None
    entities = [e for e in doc.modelspace() if only is None or e.dxf.handle in only]
    entities, exploded = _explode_plan_inserts(entities, wall_layers | floor_layers, settings)
    issues += exploded
    mm = steady(entities, mm, settings)
    if not scope:
        issues += reading.leftover
    zero_scaled: dict[str, list] = {}  # block name -> its INSERTs with a zero scale (no geometry: skipped, reported)
    for e in (x for x in doc.modelspace() if not scope or x.dxf.handle in scope.handles):
        if e.dxftype() == "INSERT" and any(e.dxf.get(a, 1.0) == 0 for a in ("xscale", "yscale", "zscale")):
            zero_scaled.setdefault(e.dxf.name, []).append(e)
    for name, ins in zero_scaled.items():
        issues.append(
            Issue(
                code="insert_zero_scale",
                severity="warning",
                message=f"block {name}: {len(ins)} INSERT(s) have a zero scale (first handle {ins[0].dxf.handle}), "
                "so they have no size and were skipped. Fix the scale in the CAD file if they are meant to show",
                sources=[_ref(e) for e in ins[:settings.unmapped_ref_cap]],
            )
        )
    auto = None
    can_infer = settings.auto_walls and not blank and (
        scope or len(floor_prefixes(entities, settings)) <= settings.auto_walls_max_floor_prefixes)
    if _any_layer:
        settings = replace(settings, wall_layer="", wall_role_layers=(), wall_extra=())
        no_pairs, wall_layers = wall_layers, settings.wall_layers
    if can_infer and (_any_layer or not _on_plan_layer(entities, settings)):
        auto = find_walls(entities, mm, settings)
    inferred_walls = bool(auto and auto.segments)
    if inferred_walls:
        settings = replace(settings, merge_across_layers=True,
                           merge_wall_fragments_handles=frozenset(s.handle for s in auto.segments),
                           drawn_outlines=auto.outlines)
    segments: list[Segment] = list(auto.segments) if auto else []
    curves: list[Arc] = []  # wall-layer arcs, cut into chords after the loop (concentric faces share a count)
    boundaries: list[FloorBoundary] = []
    unusable_floor = False  # a floor outline is drawn, but it means nothing: the floor may be inferred
    tags: list[SourceRef] = []  # texts with CAD data lines (`_TAG`)
    floor_layer_seen = False  # anything on a floor-outline layer: the user's own outline rules, no autofill
    unmapped: dict[str, list] = {}  # layer -> entities, in drawing order
    opening_kind = {
        **dict.fromkeys(settings.window_layers, "window"),
        **dict.fromkeys(settings.door_layers, "door"),
    }
    user_ignored: dict[str, list] = {}  # layer -> entities the user mapped to "ignore"
    markers: list[Marker] = list(auto.markers) if auto else []
    block_markers: dict[str, list[SourceRef]] = {}  # block name -> its INSERTs used as markers
    decorative: dict[str, list] = {}  # opening layer -> ignored symbol entities
    swings = []  # ARCs on the door layer (orphan check)
    arc_centres: list[tuple[float, float]] = list(auto.swings) if auto else []  # centres of door-swing-like ARCs (mm)
    labels: list[Label] = []  # TEXT/MTEXT: room-name candidates, placed later
    labels += [Label(word, mm(at), ref, inferred=True) for word, at, ref in reading.labels
               if only is None or ref.entity_handle in only]
    column_layers, balcony_layers = settings.column_layers, settings.balcony_layers
    cols: list[tuple] = []  # (ref, "rect" | "polygon", lowest y and x, corners) | (ref, "circle", centre, radius mm)
    balc: list[tuple] = []  # (ref, ring)
    stair_layers, ramp_layers = settings.stair_layers, settings.ramp_layers
    outlines: list[Outline] = []
    arrows: list[Arrow] = []
    roof_polys: list[tuple] = []  # (ref, ring) on the roof-plan layer
    rec_cache: dict[tuple, object] = {}  # (block name, scale) -> its recognition, classified once
    symbols: dict[tuple, list] = {}  # (block name, layer, recognition) -> its INSERTs
    for e in entities:
        layer, kind = strip_floor_prefix(e.dxf.layer, settings).upper(), e.dxftype()
        if kind == "INSERT" and layer not in wall_layers | floor_layers | ignored:
            # a block holding an ARC may be a door symbol: evidence only, where a gap is (blocks on a wall,
            # floor or ignored layer are no openings; their expansion is bounded by _check_blocks)
            try:
                arc_centres += _swing_centres(e, mm)
            except (ValueError, TypeError, AttributeError, ZeroDivisionError, ezdxf.DXFError):  # a zero-scale block
                pass
        elif kind == "ARC" and layer in settings.door_layers:
            arc_centres.append(mm(e.ocs().to_wcs(e.dxf.center)))
        if kind == "INSERT" and layer not in opening_kind and layer not in ignored and (
            rec := _recognise(doc, e, k, rec_cache, settings)
        ):  # a door/window/stair symbol on any other layer (26a): mapped or reported, never dropped
            symbols.setdefault((e.dxf.name, e.dxf.layer, rec), []).append(e)
            continue
        if layer in opening_kind:  # ADR-002 §2
            if kind == "INSERT":
                # a block: its footprint (bounding box of the geometry, swing arcs left out) is the marker
                # when it is a rectangle; anything else is reported and not placed (source = block)
                rect = _block_rect(e, mm, settings)
                if rect is None:
                    issues.append(
                        Issue(
                            code="unsupported_opening_block",
                            severity="warning",
                            message=f"INSERT {e.dxf.handle} (block {e.dxf.name}) on "
                            f"{e.dxf.layer}: the block has no rectangular footprint (a flat leaf "
                            "line, a rotation that is not a quarter turn or no geometry), so no "
                            "opening was made from it; draw a closed rectangular LWPOLYLINE "
                            "marker filling the wall gap",
                            sources=[_ref(e)],
                        )
                    )
                else:
                    markers.append(Marker(opening_kind[layer], _ref(e), rect))
                    block_markers.setdefault(e.dxf.name, []).append(_ref(e))
            elif kind == "LWPOLYLINE" and _is_closed(e, settings.tolerance_mm):
                pts = [mm(p) for p in _wcs_xy(e)]
                if pts and math.dist(pts[0], pts[-1]) <= settings.tolerance_mm:
                    pts.pop()  # closed by repeating the first vertex
                plain = bool(pts) and not _extrusion_issue(e, settings) and not any(b for *_, b in e.get_points("xyb"))
                rect = marker_rect(pts, settings.tolerance_mm) if plain else None
                quad = (marker_quad(pts, settings.diagonal_tol_mm)
                        if plain and rect is None and settings.diagonal_walls else None)
                if quad is not None:  # a rectangle turned to a diagonal wall
                    markers.append(Marker(opening_kind[layer], _ref(e), _bbox(quad), quad=quad))
                elif rect is None:
                    if around := bounding_marker(pts, settings):
                        markers.append(Marker(opening_kind[layer], _ref(e), around[0], quad=around[1], guessed=True))
                    issues.append(
                        Issue(
                            code="invalid_opening_marker",
                            severity="warning",
                            message=f"closed LWPOLYLINE {e.dxf.handle} on "
                            f"{e.dxf.layer} is not a plain rectangle; "
                            + ("read as the rectangle around its corners" if around
                               else "its corners enclose no usable area, so no opening was made from it"),
                            sources=[_ref(e)],
                        )
                    )
                else:
                    markers.append(Marker(opening_kind[layer], _ref(e), rect))
            else:
                decorative.setdefault(e.dxf.layer, []).append(e)
                if kind == "ARC" and layer in settings.door_layers:
                    swings.append(e)
            continue
        if layer in ignored:  # the user's explicit choice; still reported below
            user_ignored.setdefault(e.dxf.layer, []).append(e)
            continue
        if kind in ("TEXT", "MTEXT") and not any(
            fnmatchcase(layer, p) for p in settings.non_floor_layer_patterns
        ):
            drawn = (e.dxf.text if kind == "TEXT" else e.plain_text()).strip()
            text = _TAG.sub("", drawn).strip()
            if text != drawn:
                tags.append(_ref(e))
            if text:
                at = e.ocs().to_wcs(e.dxf.insert) if kind == "TEXT" else e.dxf.insert
                labels.append(Label(text, mm(at), _ref(e), mid=mm(text_place(e, text, drawn)[1])))
        floor_layer_seen |= layer in floor_layers
        if inferred_walls:
            if e.dxf.handle in auto.handles:  # taken as walls, or reported as noise
                continue
            if kind == "ARC":  # not a wall, but evidence that a gap beside it is a door
                arc_centres.append(mm(e.ocs().to_wcs(e.dxf.center)))
        if layer not in wall_layers | floor_layers | column_layers | balcony_layers | stair_layers | ramp_layers | settings.roof_layers:
            unmapped.setdefault(e.dxf.layer, []).append(e)
            continue
        if layer in wall_layers and kind == "LINE":
            if abs(e.dxf.end.z - e.dxf.start.z) * k > settings.diagonal_tol_mm:
                issues.append(Issue(
                    code="line_not_planar", severity="warning",
                    message=f"wall LINE {e.dxf.handle} slopes in Z (from {e.dxf.start.z * k:g} to {e.dxf.end.z * k:g} mm); "
                    "it is read flattened onto the plan, its slope is not built",
                    sources=[_ref(e)]))
            segments.append(
                Segment(e.dxf.handle, e.dxf.layer, mm(e.dxf.start), mm(e.dxf.end))
            )
        elif layer in wall_layers and kind == "POLYLINE":
            issues += _polyline_wall(e, mm, curves, segments, settings)
        elif kind == "LWPOLYLINE" and (bad := _extrusion_issue(e, settings)):
            issues.append(bad)
        elif layer in wall_layers and kind == "LWPOLYLINE" and any(b for *_, b in e.get_points("xyb")):
            if bad := _bulged_wall(e, mm, curves, segments, settings):
                issues.append(bad)
        elif kind == "LWPOLYLINE" and any(b for *_, b in e.get_points("xyb")):
            issues.append(_arc_issue(e))
        elif layer in wall_layers and kind in ("ARC", "CIRCLE"):
            if bad := _extrusion_issue(e, settings) or _wall_arc(e, k, mm, curves, segments, settings):
                issues.append(bad)
        elif layer in wall_layers and kind == "LWPOLYLINE":
            pts = [mm(p) for p in _wcs_xy(e)]
            ring = pts + pts[:1] if e.closed else pts
            segments += [
                Segment(e.dxf.handle, e.dxf.layer, a, b) for a, b in pairwise(ring)
            ]
        elif layer in floor_layers and kind == "LWPOLYLINE":
            pts = [mm(p) for p in _wcs_xy(e)]
            if len(pts) > 3 and pts[0] == pts[-1]:
                pts.pop()  # closed by repeating the first point
            elif not e.closed:
                pts = []
            if len(pts) < 3:
                issues.append(
                    Issue(
                        code="open_floor_boundary",
                        severity="warning",
                        message=f"floor polyline {e.dxf.handle} is not a "
                        "closed polygon, ignored",
                        sources=[_ref(e)],
                    )
                )
                continue
            pts, bad = usable_ring(pts, _ref(e), settings)
            if bad:
                issues.append(bad)
            if pts is None:
                unusable_floor = True
                continue
            boundaries.append(
                FloorBoundary(
                    id=f"fb-{len(boundaries) + 1:03d}", polygon=pts, sources=[_ref(e)]
                )
            )
        elif layer in stair_layers | ramp_layers and kind == "LINE":
            arrows.append(Arrow("stair" if layer in stair_layers else "ramp", _ref(e),
                                mm(e.dxf.start), mm(e.dxf.end)))
        elif layer in stair_layers | ramp_layers and kind == "LWPOLYLINE":
            pts = [mm(p) for p in _wcs_xy(e)]
            closed = _is_closed(e, settings.tolerance_mm)
            if len(pts) > 1 and math.dist(pts[0], pts[-1]) <= settings.tolerance_mm:
                pts.pop()
            what = "stair" if layer in stair_layers else "ramp"
            straight = closed and not _extrusion_issue(e, settings) and not any(b for *_, b in e.get_points("xyb"))
            rect = marker_rect(pts, settings.tolerance_mm) if closed else None
            outline = outline_of(what, _ref(e), pts, settings) if rect or straight else None
            if outline is None:
                issues.append(
                    Issue(
                        code=f"invalid_{what}",
                        severity="warning",
                        message=f"{what} polyline {e.dxf.handle} is not a closed "
                        f"rectangle (4 vertices); no {what} built from it",
                        sources=[_ref(e)],
                    )
                )
            else:
                outlines.append(outline)
        elif layer in settings.roof_layers and kind == "LWPOLYLINE":
            pts = [mm(p) for p in _wcs_xy(e)]
            if len(pts) > 3 and pts[0] == pts[-1]:
                pts.pop()
            elif not e.closed:
                pts = []
            if len(pts) < 3 or Polygon(pts).area <= settings.tolerance_mm or not Polygon(pts).is_valid:
                issues.append(
                    Issue(
                        code="invalid_roof",
                        severity="warning",
                        message=f"roof polyline {e.dxf.handle} is not a closed, valid polygon "
                        "with area; no roof built from it",
                        sources=[_ref(e)],
                    )
                )
            else:
                roof_polys.append((_ref(e), pts))
        elif layer in balcony_layers and kind == "LWPOLYLINE":
            pts = [mm(p) for p in _wcs_xy(e)]
            if len(pts) > 3 and pts[0] == pts[-1]:
                pts.pop()
            elif not e.closed:
                pts = []
            # tolerance_mm doubles as the positive-area threshold in mm2 (see Settings)
            if len(pts) < 3 or Polygon(pts).area <= settings.tolerance_mm or not Polygon(pts).is_valid:
                issues.append(
                    Issue(
                        code="invalid_balcony",
                        severity="warning",
                        message=f"balcony polyline {e.dxf.handle} is not a closed, valid "
                        "polygon with area; no balcony built from it",
                        sources=[_ref(e)],
                    )
                )
            else:
                balc.append((_ref(e), pts))
        elif layer in column_layers and kind == "CIRCLE" and not (bad := _extrusion_issue(e, settings)):
            cols.append((_ref(e), "circle", mm(e.ocs().to_wcs(e.dxf.center)), e.dxf.radius * k))
        elif layer in column_layers and kind == "LWPOLYLINE":
            pts = [mm(p) for p in _wcs_xy(e)]
            closed = _is_closed(e, settings.tolerance_mm)
            if len(pts) > 1 and math.dist(pts[0], pts[-1]) <= settings.tolerance_mm:
                pts.pop()
            made = _column_outline(e, pts, settings) if closed else None
            if made is None:
                issues.append(
                    Issue(
                        code="invalid_column",
                        severity="warning",
                        message=f"column polyline {e.dxf.handle} is not a closed, valid "
                        "outline with straight sides; no column built from it. Circles are also read",
                        sources=[_ref(e)],
                    )
                )
            else:
                shape, ring = made
                cols.append((_ref(e), shape, (min(x for x, _ in ring), min(y for _, y in ring)), ring))
        else:
            if kind == "CIRCLE" and layer in column_layers:
                issues.append(bad)  # tilted circle: reported, not placed
                continue
            issues.append(
                Issue(
                    code="unsupported_entity",
                    severity="warning",
                    message=f"{kind} {e.dxf.handle} on {e.dxf.layer} "
                    "unsupported in MVP-0, ignored",
                    sources=[_ref(e)],
                )
            )

    chords, chord_issues, markers = tessellate(curves, settings, markers)
    segments += chords
    issues += chord_issues
    _within(len(segments), settings.perception_max_wall_lines if inferred_walls else settings.max_wall_segments,
            f"wall segments on {settings.wall_label} (after cutting curves into chords)")
    markers, snap_issues = snap_markers(markers, chords, settings)
    issues += snap_issues
    issues += dimension_check(entities, k, settings)
    if auto:
        issues += auto.issues
    for (bname, blayer, rec), ents in symbols.items():
        refs = [_ref(e) for e in ents]
        if rec.confident:
            placed_refs: list[SourceRef] = []
            for e in ents:
                if rec.kind == "stair":
                    corners = _block_corners(e, mm, settings)
                    if corners and (outline := outline_of("stair", _ref(e), corners, settings)):
                        outlines.append(outline)
                        placed_refs.append(_ref(e))
                    continue
                rect = _block_rect(e, mm, settings)
                if rec.kind in ("door", "window") and rect:
                    markers.append(Marker(rec.kind, _ref(e), rect))
                    block_markers.setdefault(e.dxf.name, []).append(_ref(e))
                    placed_refs.append(_ref(e))
            conf = "high (geometry and name agree)" if rec.name else "medium (geometry only, the name says nothing)"
            placed = len(placed_refs)
            how = (f"{placed} mapped from the block's bounding box (source = block)" if placed else
                   "none placed as a marker (no rectangular footprint)" + (
                       "; the opening comes from the wall gap it sits in, if any" if rec.kind == "door" else ""))
            issues.append(Issue(
                code="block_symbol_recognised", severity="warning",
                message=f"{len(ents)} INSERT(s) of block {bname!r} on {blayer} recognised as {rec.kind}, "
                f"confidence {conf}; {rec.why}; {how}. Check them; map the layer to override",
                sources=refs[:ref_cap]))
            if not rec.name:  # placed on geometry alone: one note per element, with a way to confirm or remove it
                issues += [Issue(
                    code="block_element_inferred", severity="warning",
                    message=f"{rec.kind} from block {bname!r} ({r.entity_handle}) was inferred from block geometry "
                    f"alone, confidence medium (the block name says nothing); confirm it or remove it",
                    sources=[r],
                    suggestions=[Suggestion(kind="confirm_inferred", value=rec.kind,
                                            label=f"confirm the {rec.kind}, or delete it in the plan editor")])
                    for r in placed_refs]
        else:
            cands = rec.candidates
            issues.append(Issue(
                code="block_symbol_ambiguous", severity="warning",
                message=f"{len(ents)} INSERT(s) of block {bname!r} on {blayer} may be a "
                f"{' or '.join(cands)} ({rec.why}) but this is not certain enough to use; nothing was "
                "made from them. Confirm by mapping their layer",
                sources=refs[:ref_cap],
                suggestions=[Suggestion(kind="layer_role", value=c,
                                        label=f"map layer {blayer} to {c} under Layer conventions") for c in cands]))
    for name, ents in unmapped.items():
        counts = Counter(e.dxftype() for e in ents)
        listed = ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))
        if counts.keys() & {"TEXT", "MTEXT"}:
            listed += " (TEXT/MTEXT inside a closed room still name it)"
        more = f"; first {ref_cap} of {len(ents)} listed" if len(ents) > ref_cap else ""
        hints = ""
        if hint := layer_hint(name, settings):  # a suggestion from the name, never applied
            hints += f"; suggestion (not applied): {hint}"
        lines = [Segment(e.dxf.handle, e.dxf.layer, mm(e.dxf.start), mm(e.dxf.end)) for e in ents if e.dxftype() == "LINE"]
        if 0 < len(lines) <= settings.max_wall_segments and (pairs := len(pair_walls(lines, settings)[0])):
            hints += (f"; its lines hold {pairs} parallel line pair(s) at wall-like distances: if it holds "
                      "walls, map it to wall to include them (not applied)")
        issues.append(
            Issue(
                code="unmapped_layer",
                severity="warning",
                message=f"layer {name} is not a mapped layer ("
                f"{', '.join(sorted(wall_layers))}, {settings.floor_label}); ignored {listed}{more}{hints}",
                sources=[_ref(e) for e in ents[:ref_cap]],
                suggestions=[Suggestion(kind="layer_role", value=role.split(" or ")[0],
                                        label=f"map layer {name} to {role} under Layer conventions")]
                if (role := layer_hint_role(name, settings)) else [],
            )
        )
    for name, ents in user_ignored.items():
        issues.append(
            Issue(
                code="layer_ignored_by_user",
                severity="warning",
                message=f"layer {name} was mapped to ignore in the project conventions; "
                f"{len(ents)} entities not read",
                sources=[_ref(e) for e in ents[:ref_cap]],
            )
        )
    for name, ents in decorative.items():
        counts = Counter(e.dxftype() for e in ents)
        listed = ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))
        more = f"; first {ref_cap} of {len(ents)} listed" if len(ents) > ref_cap else ""
        issues.append(
            Issue(
                code="opening_symbol_ignored",
                severity="warning",
                message=f"opening layer {name}: ignored decorative {listed} "
                f"(swings, leaves, glass, tags are never geometry){more}",
                sources=[_ref(e) for e in ents[:ref_cap]],
            )
        )
    if tags:
        issues.append(Issue(code="cad_tags_ignored", severity="warning", sources=tags[:ref_cap],
                            message=f"{len(tags)} text(s) hold data of the CAD program (@NAME=value), which was not read as a room name"))
    if _any_layer and inferred_walls:  # the note is written for a drawing without mapped layers
        why = f"the wall layers ({', '.join(sorted(no_pairs))}) hold no lines that make walls, so"
        issues = [i.model_copy(update={"message": i.message.replace("nothing is on a mapped wall or floor layer, so", why)})
                  if i.code == "layers_auto_mapped" else i for i in issues]
    if not inferred_walls:
        segments = level_lines(segments, settings)
        settings = replace(settings, drawn_outlines=drawn_outlines(segments, settings))
    edit_ids = {e.id for e in edits}
    thickness_edits = modified_thickness(edits, settings)
    confirmed = confirmed_walls(edits)
    issues += auto_read_issue(edits)

    def resolve(segs, mks):
        segs, iss = cut_walls_at_markers(segs, [m for m in mks if m.quad is None], settings)
        segs, turned = cut_walls_at_turned_markers(segs, mks, settings)
        segs, healed = heal_gaps(segs, mks, settings)
        return segs, resolve_openings(segs, mks, settings, tuple(arc_centres)), [*iss, *turned, *healed]

    on_walls, by_layer = {s.layer for s in segments}, {}
    for e in entities:  # rooms may be outlined on a layer of their own
        if e.dxftype() == "LWPOLYLINE" and not {e.dxf.layer, e.dxf.layer.upper()} & {*on_walls, *settings.ignore_layers} and _is_closed(e, settings.tolerance_mm):
            pts = [mm(p) for p in _wcs_xy(e)]
            if len(pts) > 3 and (shape := Polygon(pts)).is_valid:
                by_layer.setdefault(e.dxf.layer, []).append(shape)
    room_outlines = {k: v for k, v in by_layer.items() if len(v) > 1}

    def close_rooms(ps, juncs, segs, found=None):
        """(fills, virtual edges, their issues, the rooms with them, the rooms' issues): the gaps between wall ends closed,
        but for those that cut a corridor. With `found` (the rooms the drawn walls close) none of those is changed; no
        rooms = nothing to close."""
        drawn, avoid, last = _drawn_lines(entities, mm, settings), [], math.inf
        traced_, steps_ = [(s.start, s.end) for s in segs] if inferred_walls else (), [(s.start, s.end) for s in segs if s.step]
        while True:
            fills_, virt_, iss_ = complete(ps, juncs, settings, drawn, avoid)
            if found is not None and not 0 < len(fills_) + len(virt_) < last:
                return fills_, virt_, iss_, [], []
            last = len(fills_) + len(virt_)
            closed_, notes_ = find_rooms(ps, [*juncs, *fills_, *virt_], labels, settings, traced_, steps_, room_outlines)
            wrong = [c for c in corridor_edges(closed_, virt_, drawn, settings) if c not in avoid]
            wrong += wrongly_closed(found, closed_, settings) if found else []
            if not wrong:
                return fills_, virt_, iss_, closed_, notes_
            avoid += wrong

    def drawn_as(gap: Marker) -> Marker:
        """An unmarked gap as what the symbol that fills it says: a symbol that made no opening by itself still names it."""
        b = box(*gap.rect)
        s = next((s for s in lost_symbols if (a := box(*s.rect)).intersection(b).area >= settings.symbol_fill_ratio * a.union(b).area), None)
        return replace(gap, kind=s.kind, ref=s.ref) if s else gap

    added: set[str] = set()  # the handles behind wall lines that were added for a symbol, not drawn
    lines, arcs_drawn, block_names = collect(entities, mm, settings)
    if settings.read_symbols:  # read once without them: the walls and gaps the symbols are put on
        lost_symbols: list[Marker] = []
        with_swing = {a.ref.entity_handle for a in arcs_drawn
                      if settings.door_leaf_mm[0] <= a.radius <= settings.door_leaf_mm[1]}
        pieces = {id(m) for m in door_pieces(markers, arcs_drawn, settings)}
        markers = [m for m in markers if id(m) not in pieces]
        firm = [m for m in markers if m.ref.entity_handle not in with_swing]
        _, first, _ = resolve(segments, firm)
        found, symbol_issues = read_symbols(first, lines, arcs_drawn, settings, block_names)
        drawn_markers, drawn_segments = markers, segments
        settled, beside = None, []
        while True:  # a symbol that makes no opening must leave the walls and the other markers as they were
            read = {m.ref.entity_handle for m, _ in found}
            markers = [m for m in drawn_markers if m.ref.entity_handle not in read] + [m for m, _ in found]
            segments = drawn_segments + [s for _, own in found for s in own]
            read_once = resolve(segments, markers)[1] if found or len(firm) < len(markers) else first
            made = {id(o.marker) for o in read_once.openings}
            if settled and any(id(m) not in made for m, _ in settled):  # a door of the second look took the place of one that fits
                found, beside = settled, []
                continue
            if all(id(m) in made for m, _ in found):
                if settled is not None:
                    break
                # the openings close wall outlines, whose corners show where a door beside one of them is
                settled, left = found, swings_left(arcs_drawn, read_once, settings) if found else []
                beside = read_symbols(read_once, lines, left, settings, block_names)[0] if left else []
                beside = [f for f in beside if f[0].ref.entity_handle in {a.ref.entity_handle for a in left}]
                if not beside:
                    break
                found = [*found, *beside]
                continue
            lost_symbols += [m for m, _ in found if id(m) not in made]
            found = [f for f in found if id(f[0]) in made]
        added, placed = {s.handle for _, own in found for s in own}, made
        named = [m for o in read_once.openings if o.marker.inferred and o.kind == "opening" and (m := drawn_as(o.marker)).kind != "opening"]
        if named:
            trial = resolve(segments, [*markers, *named])[1]
            if {id(o.marker) for o in trial.openings} >= {id(m) for m in named} | made & {id(m) for m in markers}:
                markers, read_once = [*markers, *named], trial
            else:
                named = []
        # a doorway beside a corner has one wall end, so it is no gap in a wall: it shows as two rooms with an open edge
        # between them, once the rooms are closed
        gaps, ps, juncs = [], read_once.walls, read_once.junctions
        if ps and (inferred_walls or settings.close_rooms_when_none):
            was = None if inferred_walls else find_rooms(ps, juncs, labels, settings, outlines=room_outlines)[0]
            _, edges_, _, closed_, _ = close_rooms(ps, juncs, segments, was)
            if was is None or len(closed_) > len(was):
                gaps = [(drawn_as(m), *rest) for m, *rest in open_passages(edges_, closed_, ps, lines, settings)]
        while gaps:  # one that does not fit stays an open edge
            trial_ = [*segments, *(s for _, own, _ in gaps for s in own)], [*markers, *(m for m, _, _ in gaps)]
            got_ = [o.marker for o in resolve(*trial_)[1].openings]
            made = {id(m) for m in got_}
            fits = [g for g in gaps if id(g[0]) in made]
            lost_ = [box(*o.marker.rect) for o in read_once.openings if o.marker not in got_]
            if fits and lost_:  # nor may one take the place of a door or window
                fits.remove(min(fits, key=lambda g: box(*g[0].rect).distance(lost_[0])))
            if len(fits) == len(gaps):
                segments, markers = trial_
                break
            gaps = fits
        by_symbol = {m.ref.entity_handle for m in (*named, *(g[0] for g in gaps)) if m.kind != "opening"}
        lost_symbols = [m for m in lost_symbols if m.ref.entity_handle not in by_symbol]
        if late := [m.ref for m, _ in beside if id(m) in placed or m.ref.entity_handle in by_symbol]:
            symbol_issues = [i for i in symbol_issues if i.code != "opening_symbol_unplaced" or any(r not in late for r in i.sources)]
            symbol_issues.append(Issue(
                code="opening_from_symbol", severity="warning", sources=late[:ref_cap],
                message=f"{len(late)} door(s) read from the swing arc beside a corner that the other openings close; "
                "inferred, check them"))
        issues += symbol_issues
        if lost_symbols:
            lost_refs = list(dict.fromkeys(m.ref for m in lost_symbols))
            issues.append(Issue(code="opening_symbol_unplaced", severity="warning", sources=lost_refs[:ref_cap],
                                message=f"{len(lost_refs)} door or window symbol(s) lie on a wall or gap where no opening "
                                "fits (another wall or opening is there); none made from them"))
        for m, own, across in gaps:
            added |= {s.handle for s in own if across}
            if m.kind != "opening":
                continue  # named with the symbols
            x0, y0, x1, y1 = m.rect
            issues.append(Issue(
                code="unmarked_gap_bridged", severity="warning", sources=[m.ref],
                message=f"unmarked gap {x0:g},{y0:g}..{x1:g},{y1:g} ({max(x1 - x0, y1 - y0):g} mm) between a wall end and a wall "
                "bridged as an open passage (inferred, not drawn): two rooms meet there and no swing, leaf or glass is drawn in "
                "it. Mark it on the door or window layer to say otherwise"))

    word = re.compile(r"\b(" + "|".join(map(re.escape, settings.room_words)) + r")\b", re.IGNORECASE)
    wanted = [x for x in labels if word.search(x.text)]
    joined = inferred_walls or settings.close_rooms_when_none

    def read_rooms(ps, juncs, segs):
        tl = [(x.start, x.end) for x in segs] if inferred_walls else ()
        fills_, virt_, iss_ = complete(ps, juncs, settings) if joined_now[0] else ([], [], [])
        got, _ = find_rooms(ps, [*juncs, *fills_, *virt_], labels, settings, tl)
        hit = {r.ref.entity_handle for p in got for r in p.labels}
        # room-word labels closed in are the evidence a room is real; without any label, the room count
        return (sum(x.ref.entity_handle in hit for x in wanted), 0 if wanted else len(got)), fills_, virt_, iss_

    joined_now = [False]

    def fallback_gain(r, segs):
        """The extra single-line walls, and whether they open rooms the double-line walls leave open."""
        extra_ = single_line_walls(r.segments, r.walls, settings)
        if not extra_:
            return extra_, None
        joined_now[0] = inferred_walls
        base_ = read_rooms(r.walls, r.junctions, segs)
        if base_[0] == (0, 0) and joined:
            joined_now[0] = True
            base_ = read_rooms(r.walls, r.junctions, segs)
        if base_[0] != (0, 0) and base_[0][0] >= len(wanted):
            return extra_, None
        joined_now[0] = joined
        trial_ = read_rooms([*r.walls, *extra_], r.junctions, segs)
        if not r.walls and not trial_[0][0]:  # single lines alone (a sheet frame, a box) are a plan only by named rooms
            return extra_, None
        return extra_, trial_ if trial_[0] > base_[0] else None

    # The fallback is decided on the drawing as read, before the user's edits: an edit that closes the rooms must not
    # make the single-line walls vanish on replay (the unbuilt walls would then block the save).
    keep_singles = False

    def from_any_layer() -> Project | None:
        """The wall layers hold no walls: the same drawing with its walls read from whatever layer has them."""
        if not can_infer or auto is not None:
            return None
        got = read_dxf(**{**again, "doc": doc})
        return got if any(f.walls for b in got.buildings for f in b.floors) and any(
            i.code == "layers_auto_mapped" for i in got.issues) else None

    def hung(r):
        """(opening, how it hangs) for each opening of a reading; None for one that is no door."""
        half = {w.id: w.thickness / 2 for w in r.walls}
        doors = [o for o in r.openings if o.kind == "door"]
        ways = hang([(*o.span, half[o.wall_id]) for o in doors], lines, arcs_drawn, {s.handle for s in segments} - added, settings)
        way = {id(o): w for o, w in zip(doors, ways, strict=True)}
        return [(o, way.get(id(o))) for o in r.openings]

    hung0 = []
    if edits:
        segs0, res0, _ = resolve(copy.deepcopy(segments), copy.deepcopy(markers))
        keep_singles = fallback_gain(res0, segs0)[1] is not None
        if not res0.walls and not keep_singles and (other := from_any_layer()):
            return other
        hung0 = hung(res0)
        # an edit acts on the opening the user saw
        spots = [tuple((a + b) / 2 for a, b in zip(e.target.start, e.target.end, strict=True))
                 for e in edits if e.op in ("set_opening", "remove_opening")]
        markers, read_as, left_out = as_built(markers, res0, any(e.op in ("add_wall", "set_wall") for e in edits),
                                              spots, settings.edit_match_tolerance_mm)
        segments = [*segments, *res0.fills]
        issues += left_out
        segments, markers, edit_issues = apply_geometry_edits(segments, markers, edits, settings)
        issues += edit_issues
    segments, res, more_issues = resolve(segments, markers)
    if edits:  # what was assumed for the markers no edit replaced is still said
        said, left = {(i.code, r.entity_handle) for i in res.issues for r in i.sources[:1]}, {m.ref for m in markers}
        res.issues += [i for i in read_as if i.sources[0] in left and (i.code, i.sources[0].entity_handle) not in said]
    issues += more_issues
    paired, pieces = _thickness_from_radii(res.walls, curves, settings), res.junctions
    if any(a is not b for a, b in zip(paired, res.walls, strict=True)):  # the joints fill what the corrected walls leave
        pieces = find_junctions([*res.segments, *res.closures], paired, settings)[0]
    virtual = []  # edges that close a room outline and are not built
    extra, trial = fallback_gain(res, segments)
    if not edits and not paired and trial is None and (other := from_any_layer()):
        return other
    if extra and (trial is not None or keep_singles):
        if trial is None:  # replay: the unedited read needed them
            joined_now[0] = joined
            trial = read_rooms([*paired, *extra], res.junctions, segments)
        paired = [*paired, *extra]
        if not inferred_walls:  # the inferred path completes right below
            pieces, virtual = [*pieces, *trial[1]], trial[2]
            issues += trial[3]
        issues.append(Issue(
            code="single_line_walls_used", severity="warning",
            message=f"{len(extra)} single-line wall(s) were read at an assumed thickness of "
            f"{settings.raster_single_thickness_mm:g} mm (defaulted: a single line shows no thickness) because "
            + ("the double-line walls leave rooms open" if res.walls else "the drawing has no double-line walls")
            + "; check them and set the real thickness",
            sources=[x.sources[0].ref for x in extra][:settings.unmapped_ref_cap]))
        on = Counter(x.sources[0].ref.layer for x in extra)  # an unmapped layer's lines now partly read: say so
        issues = [i.model_copy(update={"message": f"{i.message}; {on[i.sources[0].layer]} of its lines were then "
                                       "read as single-line walls (single_line_walls_used)"})
                  if i.code == "unmapped_layer" and i.sources and on[i.sources[0].layer] else i for i in issues]
    if inferred_walls:
        fills, virtual, completion_issues, _, _ = close_rooms(paired, pieces, segments)
        pieces = [*pieces, *fills]
        issues += completion_issues
    hung_now = hung(res)
    used = {w.ref.entity_handle for _, w in hung_now if isinstance(w, Hung)}
    for e in (e for e in swings if e.dxf.handle not in used):
        centre = mm(e.ocs().to_wcs(e.dxf.center))
        if not on_marker_boundary(centre, [*markers, *(o.marker for o in res.openings if o.marker.inferred or o.marker.placed)], settings.tolerance_mm):
            issues.append(
                Issue(
                    code="orphan_door_swing",
                    severity="warning",
                    message=f"door-layer ARC {e.dxf.handle} centred at "
                    f"({centre[0]:g}, {centre[1]:g}) is not on any opening marker; "
                    "possible unmarked door",
                    sources=[_ref(e)],
                )
            )

    for name, refs in block_markers.items():
        issues.append(
            Issue(
                code="opening_from_block",
                severity="warning",
                message=f"{len(refs)} opening(s) read from the bounding box of block {name!r} "
                "(source = block, not a drawn marker); check the sizes",
                sources=refs[:ref_cap],
            )
        )
    curved = {a.ref.entity_handle for a in curves}
    for i in res.issues:
        if i.code == "short_cross_pair_unexplained" and i.sources and all(r.entity_handle in curved for r in i.sources):
            continue  # the short pier an opening on a curve leaves beside its chord: said by opening_snapped_to_chord
        issues.append(i)
    roles, role_issues = resolve_roles(paired, pieces, settings)
    if segments:  # the extent of every wall line, so a drawing whose walls could not be paired is checked too
        xs = [v for s in segments for v in (s.start[0], s.end[0])]
        ys = [v for s in segments for v in (s.start[1], s.end[1])]
        longest, lo, hi = max(max(xs) - min(xs), max(ys) - min(ys)), *settings.plausible_footprint_mm
        if not lo <= longest <= hi:
            issues.append(_units_implausible(longest, k, _units_where(insunits, user_units or told and told.unit), settings, "warning"))
    if not paired and blank:  # a floor made from an image to trace over: empty until the user draws walls
        issues.append(Issue(code="trace_floor_empty", severity="warning",
                            message="nothing is traced on this floor yet: draw the walls over the underlay in the plan editor"))
    elif not paired:
        issues += _no_plan_geometry(doc, settings)
        issues.append(
            Issue(
                code="no_walls",
                severity="blocking",
                message=f"no paired wall lines found on {settings.wall_label}"
                + (", and the lines, outlines and hatches of the other layers do not read as walls either" if can_infer else ""),
                # every usable segment is unpaired here; polyline pieces share a ref
                sources=list(dict.fromkeys(s.ref for s in res.segments)),
            )
        )

    height = None
    if wall_height is not None:
        height = Measured(value=wall_height, source="user_provided")
    elif paired and preset:
        wall_height = preset.wall_height
        height = Measured(value=wall_height, source="defaulted")
        issues.append(
            Issue(
                code="wall_height_defaulted",
                severity="warning",
                message=f"Wall height assumed {wall_height:g} mm ({building_type} default); "
                "not in the DXF",
            )
        )
    elif paired:
        issues.append(
            Issue(
                code="wall_height_missing",
                severity="blocking",
                message="DXF has no wall height; supply --wall-height (mm)",
            )
        )
    if paired and height is not None and height.source == "user_provided" and height.value < settings.min_standard_wall_height_mm:
        issues.append(
            Issue(
                code="wall_height_below_standard",
                severity="warning",
                message=f"wall height {height.value:g} mm is below the standard {settings.min_standard_wall_height_mm:g} mm; "
                "kept as given, so tall furniture is lowered or left out",
            )
        )
    # A ceiling above the walls leaves a gap (a roof at the wall tops with the ceiling, and a stair to it,
    # hidden above it). An ASSUMED wall height (the preset's) is raised to the ceiling, so the model stays
    # whole, and the issue below says so. A wall height the user gave is a known measurement and is never
    # altered: it stays, and the same issue warns about the gap instead.
    ceil_target = ceiling_height if ceiling_height is not None else (
        preset.ceiling_height if (paired and preset) else None)
    ceiling_over_walls = None  # (wall height as it was, raised?)
    if height is not None and ceil_target is not None and ceil_target > height.value + settings.tolerance_mm:
        raised = height.source == "defaulted"
        ceiling_over_walls = (height.value, raised)
        if raised:
            for i, it in enumerate(issues):  # the "assumed" note must report the value actually used
                if it.code == "wall_height_defaulted":
                    issues[i] = Issue(
                        code="wall_height_defaulted", severity="warning",
                        message=f"Wall height assumed {height.value:g} mm ({building_type} default) and "
                        f"raised to {ceil_target:g} mm to meet the ceiling; not in the DXF")
            wall_height = ceil_target
            height = Measured(value=ceil_target, source="inferred")
    # a user-given lintel (opening head) height sizes openings that have no height of their own;
    # the preset's nominal heights stay when the lintel is only the assumed default
    door_h, window_h = door_height, window_height
    if (lintel := given.get("lintel_height")) is not None:
        door_h = lintel if door_h is None else door_h
        sill = window_sill if window_sill is not None else settings.default_window_sill_mm
        if window_h is None and lintel > sill:
            window_h = lintel - sill
        elif window_h is None and any(f.kind == "window" for f in res.openings):
            issues.append(
                Issue(
                    code="lintel_below_sill",
                    severity="warning",
                    message=f"lintel height {lintel:g} mm is not above the window sill "
                    f"{sill:g} mm; window heights not derived from it",
                )
            )
    openings, opening_issues = build_openings(
        res.openings,
        wall_height,
        {"door": (door_h, None), "window": (window_h, window_sill), "opening": (door_h, None)},
        from_user,
        settings,
        opening_dimensions(edits, settings),
    )
    issues += opening_issues
    if scaled:
        openings = [o.model_copy(update={"width": Measured(value=o.width.value, source="inferred")})
                    if o.width.source == "source_extracted" else o for o in openings]
    # a door the user moved or resized without a word on its swing keeps the one it had: read from the drawing, or set
    set_swing, kept = {}, {}
    for e in (e for e in edits if e.op in ("add_opening", "set_opening") and e.kind == "door"):
        earlier = e if e.swing or e.op == "add_opening" else set_swing.get(e.target.handles[0])
        if earlier and earlier.swing:
            set_swing[e.id] = earlier
        elif e.op == "set_opening":
            mid = [(a + b) / 2 for a, b in zip(e.target.start, e.target.end, strict=True)]
            kept[e.id] = next((kept[h] for h in e.target.handles if h in kept), None) or min(
                (x for x in hung0 if x[0].marker.ref.entity_handle in e.target.handles),
                key=lambda x: math.dist(mid, [(a + b) / 2 for a, b in zip(*x[0].span, strict=True)]), default=None)
    before, after = ([o.marker.ref.entity_handle for o, _ in x] for x in (hung0, hung_now))
    kept |= {o.marker.ref.entity_handle: (o, w) for o, w in hung0  # moved with its wall
             if before.count(o.marker.ref.entity_handle) == after.count(o.marker.ref.entity_handle) == 1}
    swing_of, unhung, unsure = {}, [], []
    for o, way in hung_now:
        handle, run = o.marker.ref.entity_handle, o.span
        if (was := kept.get(handle)) and isinstance(was[1], Hung):
            way, run = was[1], was[0].span
        if isinstance(way, Hung):
            swing_of[o.span] = swing_on(o.span, run, way.hinge, way.side, way.second, "source_extracted", way.ref, settings)
        elif o.kind == "door" and handle not in set_swing:
            (unsure if way else unhung).append(o.marker.ref)
    issues += swing_issues(unhung, unsure, settings)
    openings = [o.model_copy(update={"swing": swing_of.get((tuple(o.span.start), tuple(o.span.end)))}) for o in openings]
    openings = [  # a swing the user set stands over the one read from the arc
        o.model_copy(update={"swing": user_swing(set_swing[o.sources[0].entity_handle], (o.span.start, o.span.end), settings)})
        if o.sources[0].entity_handle in set_swing else o
        for o in openings
    ]

    walls = [
        Wall(
            id=w.id,
            centreline=LineGeometry(start=w.start, end=w.end),
            thickness=Measured(
                value=w.thickness,
                source="user_modified" if any(s.handle in thickness_edits for s in w.sources)
                else "user_provided" if any(s.handle in confirmed for s in w.sources)
                else "defaulted" if w.single
                else "inferred" if inferred_walls or scaled or w.cavity or (added and added.issuperset(s.handle for s in w.sources))
                else "user_provided" if from_user else "source_extracted",
            ),
            height=height,
            sources=[edit_ref(s.ref, edit_ids) for s in w.sources],
            role=roles[w.id][0],
            role_source=roles[w.id][1],
        )
        for w in paired
    ]
    junctions = [
        Junction(id=j.id, polygon=j.polygon, wall_ids=j.wall_ids) for j in pieces
    ]
    if floor_elevation is not None and elevation_assumed:
        issues.append(
            Issue(code="elevation_defaulted", severity="warning", message=elevation_assumed)
        )
        elevation = Measured(value=floor_elevation, source="defaulted")
    elif floor_elevation is None:
        issues.append(
            Issue(
                code="elevation_defaulted",
                severity="warning",
                message="floor elevation assumed 0 mm; DXF plan carries no elevation",
            )
        )
        elevation = Measured(value=0, source="defaulted")
    else:
        elevation = Measured(value=floor_elevation, source="user_provided")
    issues += role_issues
    if scope:
        issues += scope.notes
    outline = [*pieces, *virtual]
    steps = [(s.start, s.end) for s in segments if s.step]
    traced_lines = [(s.start, s.end) for s in segments] if inferred_walls else ()
    found, room_issues = find_rooms(paired, outline, labels, settings, traced_lines, steps, room_outlines) if paired else ([], [])
    if paired and not inferred_walls and settings.close_rooms_when_none:
        # drawn walls that leave rooms open: as for traced walls, join the open ends that nearly meet and close
        # the room outline over doorways (inferred, reported); kept only when it makes more rooms and leaves the others
        fills, virtual, completion_issues, closed, closed_issues = close_rooms(paired, pieces, segments, found)
        if len(closed) > len(found):
            before = f"only {len(found)} room(s)" if found else "no room"
            found, room_issues, outline = closed, closed_issues, [*pieces, *fills, *virtual]
            pieces = [*pieces, *fills]
            issues += completion_issues
            issues.append(Issue(
                code="room_closed_over_gaps", severity="warning",
                message=f"the drawn walls close {before}, so {len(closed)} room(s) were closed by joining wall ends "
                f"within {settings.complete_snap_mm:g} mm and outlining openings of up to "
                f"{settings.complete_virtual_max_mm:g} mm, or wider where window or door lines span them "
                "(inferred, not drawn)"))
    if paired and not boundaries and (unusable_floor or not floor_layer_seen) and settings.infer_floor_boundary:
        inferred, note = _infer_boundaries(paired, outline, found, settings)
        if unusable_floor:
            note = note.model_copy(update={"message": note.message.replace("no floor outline", "no usable floor outline")})
        boundaries += inferred
        issues.append(note)
    # Floor convention (model.py): `elevation` is the underside of the slab, the finished floor is the
    # slab thickness higher. Wall, ceiling and roof heights are measured from the finished floor.
    slab_param = given.get("slab_thickness", preset.slab_thickness if preset else None)
    floor_t = slab_param if (boundaries and slab_param) else 0.0
    ceil_h = ceilings = None
    ceil_src = "user_provided"
    if ceiling_height is None and paired and preset:
        ceiling_height, ceil_src = preset.ceiling_height, "defaulted"
        issues.append(
            Issue(
                code="ceiling_height_defaulted",
                severity="warning",
                message=f"Ceiling height assumed {ceiling_height:g} mm ({building_type} "
                "default); not in the DXF",
            )
        )
    if ceiling_height is not None:
        ceil_h = Measured(value=ceiling_height, source=ceil_src)
        # derived sum, so "inferred" (not the user's own number); the floor
        # elevation it builds on is still reported by elevation_defaulted
        top = Measured(value=elevation.value + floor_t + ceiling_height, source="inferred")
        ceilings = [
            Ceiling(
                id=b.id.replace("fb-", "ceiling-", 1),
                polygon=b.polygon,
                elevation=top,
                height=ceil_h,
                sources=b.sources,
            )
            for b in boundaries
        ]
        if not boundaries:
            issues.append(
                Issue(
                    code="ceiling_not_built",
                    severity="warning",
                    message="ceiling height given but no floor boundary on "
                    f"{settings.floor_label}; no ceiling built",
                )
            )
        if (
            wall_height is not None
            and wall_height > ceiling_height + settings.tolerance_mm
            and ("wall_height" in given or "ceiling_height" in given)  # not just the preset's own pair
        ):
            issues.append(
                Issue(
                    code="walls_above_ceiling",
                    severity="warning",
                    message=f"wall height {wall_height:g} mm exceeds ceiling height {ceiling_height:g} mm: "
                    "the storey is the ceiling height, so stairs and the next floor follow the ceiling "
                    "and the walls rise above it (roof sits on the walls); set both to move the storey",
                )
            )
        if ceiling_over_walls is not None:
            was, raised = ceiling_over_walls
            issues.append(
                Issue(
                    code="ceiling_above_walls",
                    severity="warning",
                    message=f"ceiling height {ceiling_height:g} mm exceeds wall height {was:g} mm; "
                    + ("the assumed walls were raised to the ceiling" if raised else
                       "the wall height you gave is kept, so there is a gap above the walls"),
                )
            )
    elif paired:
        issues.append(
            Issue(
                code="ceiling_height_missing",
                severity="blocking",
                message="DXF has no ceiling height; supply --ceiling-height (mm)",
            )
        )
    if not paired and labels:
        issues.append(Issue(
            code="rooms_not_built", severity="warning",
            message=f"no walls, so no rooms were built; {len(labels)} text label(s) not used",
            sources=[x.ref for x in labels[: settings.unmapped_ref_cap]],
        ))
    thick = {w.id: w.thickness.value for w in walls}
    passages = name_passages(found, [
        (o.kind, tuple((a + b) / 2 for a, b in zip(o.span.start, o.span.end, strict=True)), thick.get(o.wall_id, 0.0)) for o in openings], settings)
    issues += [i if i.code != "room_name_defaulted" else i.model_copy(update={
        "message": re.sub(r"\bRoom \d+\b", lambda m: passages.get(m[0], m[0]), i.message)}) for i in room_issues]
    rooms = [
        Room(
            id=p.id, name=passages.get(p.name, p.name),
            name_source="inferred" if p.name_inferred else "source_extracted" if p.name_from_label else "defaulted",
            polygon=p.polygon, holes=p.holes, area=Area(value=p.area, source="inferred"),
            label_sources=[x.ref for x in p.labels],
        )
        for p in found
    ]
    if named := [p for p in found if p.name_inferred]:
        issues.append(Issue(
            code="room_names_from_text", severity="warning",
            message="room name(s) read from lettering traced as lines (inferred): "
            + ", ".join(f"{p.id} {p.name}" for p in named),
            sources=[p.labels[0].ref for p in named[:ref_cap]]))
    rooms, rename_issues = apply_room_edits(rooms, edits)
    issues += rename_issues
    if any(e.op == "rename_room" for e in edits):  # a room the user named is no longer defaulted
        left = ", ".join(r.name for r in rooms if r.name_source == "defaulted")
        issues = [i if i.code != "room_name_defaulted"
                  else i.model_copy(update={"message": f"no label inside {left}; numbered names assumed"})
                  for i in issues if left or i.code != "room_name_defaulted"]
    columns = []
    for n, c in enumerate(sorted(cols, key=lambda c: (c[2][1], c[2][0])), 1):  # y, then x
        ref = c[0]
        if c[1] != "circle":
            columns.append(Column(
                id=f"col-{n:03d}", shape=c[1], polygon=c[3],
                height=ceil_h, sources=[ref]))
        else:
            columns.append(Column(
                id=f"col-{n:03d}", shape="circle", centre=c[2],
                radius=Measured(value=c[3], source="user_provided" if from_user
                                else "inferred" if scaled else "source_extracted"),
                height=ceil_h, sources=[ref]))
    if columns and ceil_h is None:
        issues.append(Issue(
            code="column_height_missing", severity="warning",
            message=f"{len(columns)} column(s) have no height (no ceiling height, e.g. no walls "
            "to default it from); recorded without one and not extruded",
            sources=[c.sources[0] for c in columns[: settings.unmapped_ref_cap]]))
    stairs, ramps = [], []
    if outlines or arrows:
        flights, flight_issues = find_flights(outlines, arrows, settings)
        issues += flight_issues
        slab_t = given.get("slab_thickness", preset.slab_thickness if preset else None)
        slab_p = "user_provided" if "slab_thickness" in given else "defaulted"
        rise_p = given.get("stair_rise", preset.stair_rise if preset else None)
        run_p = given.get("stair_run", preset.stair_run if preset else None)
        total = None
        if ceil_h is not None and slab_t is not None:  # derived sum, so inferred
            # the storey is the CEILING height (vertical convention, model.py): the next floor's slab
            # starts at this ceiling plane, so the stair rises ceiling + slab to the next finished floor
            total = Measured(value=ceil_h.value + slab_t, source="inferred")
        elif flights:
            issues.append(Issue(
                code="stair_rise_unknown", severity="warning",
                message="total rise (ceiling height + slab thickness) is unknown "
                f"({'no ceiling height' if ceil_h is None else 'no slab thickness'}); no steps or "
                "ramp slope built", sources=[f.ref for f in flights[: settings.unmapped_ref_cap]]))
        for f in flights:
            srcs = [f.ref, *([f.arrow] if f.arrow else [])]
            if f.kind == "ramp":
                ok = total is not None and f.direction is not None
                slope = total.value / f.length if ok else None
                if ok and slope > settings.ramp_max_slope:
                    issues.append(Issue(
                        code="ramp_slope_steep", severity="warning",
                        message=f"{f.id}: rises {total.value:g} mm (ceiling + slab, a full floor) "
                        f"over {f.length:g} mm = 1:{1 / slope:.1f}, steeper than the 1:"
                        f"{1 / settings.ramp_max_slope:g} limit; built as drawn",
                        sources=srcs))
                ramps.append(Ramp(
                    id=f.id, polygon=f.polygon, direction=f.direction, turn=f.turn,
                    rise=total if ok else None,
                    thickness=Measured(value=slab_t, source=slab_p) if ok and slab_t else None,
                    slope=slope, sources=srcs))
                continue
            kw = {}
            if total is not None and f.direction is not None and not rise_p:
                issues.append(Issue(
                    code="stair_rise_param_missing", severity="warning",
                    message=f"{f.id}: no stair rise parameter (choose a building type or set "
                    "the parameter), so the steps cannot be counted; no steps built",
                    sources=srcs))
            if total is not None and f.direction is not None and rise_p:
                n = round(total.value / rise_p)
                if n > settings.max_risers:
                    issues.append(Issue(
                        code="stair_too_many_risers", severity="warning",
                        message=f"{f.id}: total rise {total.value:g} mm over {rise_p:g} mm risers is {n} risers, "
                        f"more than the limit of {settings.max_risers}; check the units and the stair rise "
                        "parameter; no steps built", sources=srcs))
                elif n < 2:
                    issues.append(Issue(
                        code="stair_too_low", severity="warning",
                        message=f"{f.id}: total rise {total.value:g} mm is under 1.5 risers of "
                        f"{rise_p:g} mm; no steps built", sources=srcs))
                else:
                    going = f.length / (n - 1)
                    kw = {"riser_count": n,
                          "riser_height": Measured(value=total.value / n, source="inferred"),
                          "tread_depth": Measured(value=going, source="inferred")}
                    if run_p and abs(going - run_p) > settings.stair_run_tolerance * run_p:
                        issues.append(Issue(
                            code="stair_run_mismatch", severity="warning",
                            message=f"{f.id}: the drawn length {f.length:g} mm over {n - 1} treads "
                            f"gives {going:g} mm treads, not the {run_p:g} mm stair run parameter "
                            "(more than the tolerance); built as drawn", sources=srcs))
            stairs.append(Stair(
                id=f.id, polygon=f.polygon, direction=f.direction, turn=f.turn, total_rise=total,
                rise_param=None if rise_p is None else Measured(
                    value=rise_p, source="user_provided" if "stair_rise" in given else "defaulted"),
                run_param=None if run_p is None else Measured(
                    value=run_p, source="user_provided" if "stair_run" in given else "defaulted"),
                sources=srcs, **kw))
    roofs = []
    # The house style decides what no floor plan shows: roof type and covering, parapet, window shades. The user's
    # choice wins, then this floor's labels, then those of another floor of the building (`style_hint`).
    style_name, style_from, style_refs = (preset.house_style if preset else "classic"), None, []
    told = None
    if "house_style" in given:
        style_name = given["house_style"]
    elif preset and preset.roof_type not in (None, "flat"):
        told = house_style_of(rooms, settings)
        if told:
            style_name, style_from, style_refs = told[0], f"the room label {told[1]!r}", told[2]
        elif style_hint:
            style_name, style_from = style_hint, "a room label on another floor of this building"
    style = settings.house_style(style_name)
    style_src = "user_provided" if "house_style" in given else "inferred" if told else "defaulted"
    req_t = given.get("roof_type", style.roof_type or (preset.roof_type if preset else None))
    pitch_v = given.get("roof_pitch", style.roof_pitch or (preset.roof_pitch if preset else None))
    by = f"{building_type} default" if style_src == "defaulted" and not style_from else f"{style_name} house style"
    courts = open_to_sky(rooms, settings)
    if not roof and roof_polys:
        issues.append(Issue(
            code="roof_not_top_floor", severity="warning",
            message=f"{len(roof_polys)} roof-plan outline(s) on a floor that is not the top of its "
            "project; no roof built here",
            sources=[ref for ref, _ in roof_polys[: settings.unmapped_ref_cap]]))
    if roof and not paired and roof_polys:
        issues.append(Issue(
            code="roof_without_walls", severity="warning",
            message=f"{len(roof_polys)} roof-plan outline(s) but no walls, so no roof was built "
            "(its base elevation comes from the wall height)",
            sources=[ref for ref, _ in roof_polys[: settings.unmapped_ref_cap]]))
    if roof and paired:
        t_src = "user_provided" if "roof_type" in given else "defaulted"
        p_src = "user_provided" if "roof_pitch" in given else "defaulted"
        if req_t is None:
            issues.append(Issue(
                code="roof_type_unknown", severity="warning",
                message="no roof type (choose a building type or set the parameter); no roof built"))
        else:
            shapes = ([w.rect() for w in paired] + [Polygon(j.polygon) for j in pieces]
                      + [Polygon(b.polygon) for b in boundaries])
            outs = ([drawn_outline(pts, ref, shapes, settings) for ref, pts in roof_polys] if roof_polys
                    else wall_outlines(shapes, settings))
            plans, roof_issues = plan_roofs(outs, req_t, pitch_v, replace(
                settings, roof_overhang_mm=style.overhang_mm, roof_verge_mm=style.verge_mm), assumed=t_src == "defaulted",
                                            pitch_given=p_src == "user_provided")
            issues += roof_issues
            base = None if height is None else Measured(
                value=elevation.value + floor_t + height.value, source="inferred")
            if plans and base is None:
                issues.append(Issue(
                    code="roof_base_unknown", severity="warning",
                    message="no wall height, so the roof has no base elevation; roof recorded "
                    "but not built"))
            for pl in plans:
                kw: dict = {}
                over = Polygon(pl.outline.polygon)
                holes = [c for c in courts if over.is_valid and Polygon(c.polygon).within(over.buffer(-settings.tolerance_mm))]
                for c in courts:
                    if c not in holes and over.is_valid and over.intersection(Polygon(c.polygon)).area > settings.tolerance_mm:
                        issues.append(Issue(
                            code="roof_courtyard_skipped", severity="warning", sources=c.label_sources,
                            message=f"{pl.id}: {c.name!r} is open to the sky but reaches the roof edge, so the roof was left over it"))
                if holes and pl.kind not in FLAT_ROOFS:
                    issues.append(Issue(
                        code="roof_courtyard_flat", severity="warning", sources=[ref for c in holes for ref in c.label_sources],
                        message=f"{pl.id}: a {pl.kind} roof cannot be built round the open {holes[0].name!r} yet; a flat roof was built"))
                    pl = replace(pl, kind="flat")
                kw["holes"] = [c.polygon for c in holes]
                kw["covering"] = style.deck if pl.kind in FLAT_ROOFS else style.covering
                if pl.kind in FLAT_ROOFS:
                    kw["thickness"] = Measured(value=settings.roof_thickness_mm, source="defaulted")
                    kw["parapet_height"] = Measured(
                        value=settings.terrace_parapet_mm if pl.kind == "terrace" else style.parapet_mm,
                        source="defaulted")
                    if pl.kind == "terrace":  # the user's railing height wins over the terrace default
                        kw["railing_height"] = (
                            Measured(value=given["railing_height"], source="user_provided") if "railing_height" in given
                            else Measured(value=settings.terrace_railing_mm, source="defaulted"))
                else:
                    # a drawn roof-plan outline is the roof edge: its clearance to the walls is the overhang
                    src = ("defaulted" if pl.outline.overhang is None
                           else "inferred" if pl.eave > 0 else "source_extracted")
                    kw.update(
                        overhang=Measured(value=pl.eave, source=src),
                        verge_overhang=Measured(value=pl.verge, source=src),
                        edge_thickness=Measured(value=settings.roof_edge_mm, source="defaulted"),
                        pitch=Param(value=pl.pitch or pitch_v, unit="deg",
                                    source="inferred" if pl.pitch else p_src),  # a shed's own default is computed
                        ridge_axis=pl.ridge_axis, ridge_deg=pl.ridge_deg, rise_deg=pl.rise_deg,
                        ridge_height=Measured(value=pl.ridge_height, source="inferred"),
                    )
                new_roof = Roof(
                    id=pl.id, kind=pl.kind, requested=pl.requested, polygon=pl.outline.polygon,
                    outline_source=pl.outline.source, base_elevation=base,
                    type_param=Param(value=req_t, unit="none", source=t_src),
                    sources=pl.outline.refs, **kw)
                roofs.append(new_roof)
                if new_roof.kind != "terrace":  # a terrace is built after its stair is placed (below)
                    notes: list = []
                    build_roof_parts(new_roof, settings, notes)  # what the build repaired or left out is recorded, not silent
                    issues += [Issue(code=c, severity="warning", message=f"{pl.id}: {m}", sources=pl.outline.refs)
                               for c, m in dict(notes).items()]
            if plans and style_from and t_src == "defaulted":
                issues.append(Issue(
                    code="roof_style_assumed", severity="warning",
                    message=f"Roof assumed {req_t}{' with a parapet' if req_t == 'flat' else ''} ({by}) because of "
                    f"{style_from}; choose another house style or roof type to change it",
                    sources=style_refs))
            elif plans and t_src == "defaulted":
                issues.append(Issue(
                    code="roof_type_defaulted", severity="warning",
                    message=f"Roof type {req_t} assumed for the project ({by})"
                    + (f" at {pitch_v:g} deg pitch"
                       if any(p.kind not in ("flat", "shed", "terrace") for p in plans) and p_src == "defaulted" else "")
                    + "; not in the DXF"))
            elif p_src == "defaulted" and any(p.kind not in ("flat", "shed", "terrace") for p in plans):
                issues.append(Issue(
                    code="roof_pitch_defaulted", severity="warning",
                    message=f"Roof pitch assumed {pitch_v:g} deg ({by}); "
                    "not in the DXF"))
    balconies = []
    if balc:
        pieces_b, balc_issues = find_balconies(
            balc, paired, pieces, [p.polygon for p in found], settings)
        issues += balc_issues
        railing_h = given.get("railing_height", preset.railing_height if preset else None)
        rail_src = "user_provided" if "railing_height" in given else "defaulted"
        slab_b = given.get("slab_thickness", preset.slab_thickness if preset else None)
        slab_src = "user_provided" if "slab_thickness" in given else "defaulted"
        if railing_h is not None and rail_src == "defaulted":
            issues.append(Issue(
                code="railing_height_defaulted", severity="warning",
                message=f"Balcony railing height assumed {railing_h:g} mm ({building_type} "
                "default); not in the DXF", sources=[p.ref for p in pieces_b]))
        if railing_h is None:
            issues.append(Issue(
                code="railing_height_missing", severity="warning",
                message="no railing height (choose a building type or set the parameter); "
                "balcony railings not built", sources=[p.ref for p in pieces_b]))
        for p in pieces_b:
            balconies.append(Balcony(
                id=p.id, polygon=p.polygon,
                thickness=None if slab_b is None else Measured(value=slab_b, source=slab_src),
                railing_height=None if railing_h is None else Measured(value=railing_h, source=rail_src),
                railing_thickness=None if railing_h is None else Measured(
                    value=settings.railing_thickness_mm, source="defaulted"),
                railings=p.railings if railing_h is not None else [],
                sources=[p.ref]))
    outdoor, posts = find_outdoor(
        labels, _by_layer(entities, mm, settings),
        [*(w.rect() for w in paired), *(Polygon(x.polygon) for x in [*pieces, *found])],
        [Polygon(b.polygon) for b in balconies]
        + [Polygon(c.polygon) if c.polygon else Point(c.centre).buffer(c.radius.value) for c in columns],
        settings) if paired else ([], [])
    for n, (ref, pts) in enumerate(posts, len(columns) + 1):
        columns.append(Column(id=f"col-{n:03d}", shape="polygon", polygon=pts, height=ceil_h, sources=[ref]))
    if outdoor:
        slab_b = given.get("slab_thickness", preset.slab_thickness if preset else None)
        for p in outdoor:
            balconies.append(Balcony(
                id=f"balcony-{len(balconies) + 1:03d}", name=p.name, covered=p.covered, polygon=p.polygon,
                thickness=None if slab_b is None else Measured(value=slab_b, source="user_provided" if "slab_thickness" in given else "defaulted"),
                sources=[p.label, *p.refs]))
        # their names, and what else is written on them, have a place now
        areas = [Polygon(p.polygon) for p in [*found, *outdoor]]
        lost = [x for x in labels if not x.inferred and not names_opening(x) and not any(a.covers(Point(q)) for a in areas for q in (x.mid or x.point, x.point))]
        issues = [i for i in issues if i.code != "room_label_unplaced"] + ([unplaced(lost, settings)] if lost else [])
        issues.append(Issue(
            code="outdoor_area_inferred", severity="warning",
            message="outdoor area(s) built from their name and the lines round them: " + ", ".join(dict.fromkeys(p.name for p in outdoor))
            + "; no railing is drawn, so none is built",
            sources=[p.label for p in outdoor]))
    floor_polys = [Polygon(b.polygon) for b in boundaries]
    hard_solids = ([w.rect() for w in paired] + [Polygon(j.polygon) for j in pieces]
                   + [Polygon(b.polygon) for b in balconies] + [Polygon(r.polygon) for r in ramps]
                   + [Polygon(c.polygon) if c.polygon else Point(c.centre).buffer(c.radius.value) for c in columns])
    if not roof and given.get("roof_type") == "terrace" and not any(not s.roof_id for s in stairs) \
            and not (boundaries and ceil_h is not None and slab_param):
        issues.append(Issue(
            code="terrace_no_stair", severity="warning", sources=[],
            message=f"{floor_name}: the building has a terrace but no stair is drawn up from this floor and none can be "
            "inferred (it needs a closed floor outline, a ceiling height and a slab thickness); draw one on the stair layer"))
    if not roof and given.get("roof_type") == "terrace" and boundaries and ceil_h is not None and slab_param \
            and not any(not s.roof_id for s in stairs):
        # a lower floor of a terraced building without a drawn stair: infer one for its own storey, in the
        # same search as the top floor's, so equal outlines stack their stairs
        r_p = given.get("stair_rise", preset.stair_rise if preset else settings.terrace_stair_rise_mm)
        n_p = given.get("stair_run", preset.stair_run if preset else settings.terrace_stair_run_mm)
        st = infer_inside(
            floor_polys, hard_solids + [Polygon(s.polygon) for s in stairs], openings, ceil_h.value + slab_param,
            Measured(value=r_p, source="user_provided" if "stair_rise" in given else "defaulted"), Measured(value=n_p, source="user_provided" if "stair_run" in given else "defaulted"),
            "stair-inferred", [b.sources[0] for b in boundaries[:1]], settings)
        if st is None:
            issues.append(Issue(
                code="terrace_no_stair", severity="warning", sources=[b.sources[0] for b in boundaries[:1]],
                message=f"{floor_name}: the building has a terrace but no clear position for a stair up from this floor; "
                "draw one on the stair layer"))
        else:
            stairs.append(st)
            issues.append(Issue(
                code="terrace_stair_inferred", severity="warning", sources=st.sources,
                message=f"{floor_name}: no stair is drawn up to the next floor, so a straight stair of "
                f"{st.riser_count} risers was added; confirm or draw your own",
                suggestions=[Suggestion(kind="confirm_inferred", value="stair", label="keep the inferred stair")]))
    if any(r.kind == "terrace" for r in roofs):  # needs the balconies, stairs and openings of this floor
        solids = hard_solids + [Polygon(b.polygon) for b in boundaries]
        z_floor = elevation.value + floor_t
        t_rise, t_run = given.get("stair_rise", preset.stair_rise if preset else None), given.get("stair_run", preset.stair_run if preset else None)
        for i, rf in enumerate(roofs):
            if rf.kind != "terrace":
                continue
            tp = plan_terrace(
                rf, stairs, solids + [Polygon(s.polygon) for s in stairs] + [Polygon(o.polygon) for o in roofs if o is not rf],
                openings, walls, z_floor, elevation.value <= 0,
                None if t_rise is None else Measured(value=t_rise, source="user_provided" if "stair_rise" in given else "defaulted"),
                None if t_run is None else Measured(value=t_run, source="user_provided" if "stair_run" in given else "defaulted"),
                settings, inside=(floor_polys, hard_solids), floor_name=floor_name)
            issues += tp.issues
            if tp.kind == "inferred":
                stairs.append(tp.access)
            rf = roofs[i] = rf.model_copy(update={"access": tp.access, "access_kind": tp.kind,
                                                  "deck_opening": tp.opening, "gap": tp.gap})
            notes = []
            build_roof_parts(rf, settings, notes)
            issues += [Issue(code=c, severity="warning", message=f"{rf.id}: {m}", sources=rf.sources) for c, m in dict(notes).items()]
    if style.stair_cabin:
        for i, rf in enumerate(roofs):
            if rf.kind == "flat":
                roofs[i], cabin_issues = plan_cabin(rf, stairs, elevation.value + floor_t, settings)
                issues += cabin_issues
    balconies, columns, canopy_issues = plan_canopies(
        balconies, columns, roofs, [*(w.rect() for w in paired), *(Polygon(x.polygon) for x in [*pieces, *boundaries])],
        ceil_h and ceil_h.value, req_t in ("gable", "hip", "shed"), style.covering, settings)
    issues += canopy_issues
    if style_from and style.sunshade_mm and paired and not any(i.code == "roof_style_assumed" for i in issues):
        issues.append(Issue(
            code="house_style_assumed", severity="warning", sources=style_refs,
            message=f"Shades over the windows assumed ({by}) because of {style_from}; choose another house style to change it"))
    slabs = []
    if boundaries and slab_param:
        slab_src = "user_provided" if "slab_thickness" in given else "defaulted"
        # one slab per floor boundary, filling the room between the structural base and the finished
        # floor; the walls start at the base too (they run down beside the slab), so nothing floats
        slabs = [
            Slab(
                id=b.id.replace("fb-", "slab-", 1),
                boundary_id=b.id,
                boundary_ids=[b.id],
                polygon=b.polygon,
                thickness=Measured(value=slab_param, source=slab_src),
                sources=b.sources,
            )
            for b in boundaries
        ]
    if paired:  # spaces the walls enclose that no floor outline covers get no slab and no walking surface
        # grown: beside turned walls an outline and its floor differ by coordinate noise along the whole edge
        floors_union = unary_union([Polygon(b.polygon) for b in boundaries]).buffer(settings.diagonal_tol_mm, join_style="mitre")
        bare = [
            h for o in wall_outlines([w.rect() for w in paired] + [Polygon(j.polygon) for j in pieces], settings)
            for h in o.holes if Polygon(h).difference(floors_union).area > 1.0  # mm2: below that is float noise
        ]
        if bare:
            issues.append(Issue(
                code="slab_hole_without_floor", severity="warning",
                message=f"{len(bare)} enclosed space(s) have no closed polyline on {settings.floor_label}, so "
                "they get no floor slab and no walking surface (a courtyard is fine; a room needs its outline)",
                sources=[s for b in boundaries for s in b.sources[:1]][: settings.unmapped_ref_cap]))
    # Stairwell openings. The ceiling is open over this floor's own stairs (they climb to the floor above,
    # when there is one); the slab and floor surface are open over the stairs of the floor below
    # (`stairs_below`, in this floor's frame), which arrive here whether or not this floor draws them.
    clipped = set()

    def opened(items, over):
        out = []
        for it in items:
            holes, bad = stairwell_holes(it.polygon, over, settings)
            clipped.update(bad)
            out.append(it.model_copy(update={"holes": holes}) if holes else it)
        return out

    if ceilings:  # under a roof only the stair that comes up through it opens the ceiling
        up = stairs if not roof else [r.access for r in roofs if r.deck_opening and r.access]
        ceilings = opened(ceilings, [(s.id, s.polygon) for s in up if not s.roof_id] + [(c.id, c.polygon) for c in courts])
    if stairs_below:
        slabs, boundaries = opened(slabs, list(stairs_below)), opened(boundaries, list(stairs_below))
    issues += [Issue(
        code="stairwell_clipped", severity="warning",
        message=f"{s}: the stair reaches past the floor outline, so the opening over it stops at the "
        "edge; check the headroom there", sources=[]) for s in sorted(clipped)]
    # one report for the default, whichever of slabs, balconies, stairs or ramps use it
    slab_default = given.get("slab_thickness") is None and preset is not None
    if slab_default and (
        slabs or balconies or any(s.total_rise for s in stairs) or any(r.thickness for r in ramps)
    ):
        issues.append(
            Issue(
                code="slab_thickness_defaulted",
                severity="warning",
                message=f"Slab thickness assumed {preset.slab_thickness:g} mm ({building_type} "
                "default); not in the DXF",
            )
        )
    effective = {"house_style": style_name, "roof_type": req_t, "roof_pitch": pitch_v}
    parameters = {
        name: Param(value=given[name], unit=unit, source="user_provided")
        if name in given
        else Param(value=effective.get(name, getattr(preset, name)), unit=unit,
                   source=style_src if name == "house_style" else "defaulted")
        for name, unit in PARAMS.items()
        if name in given or preset
    }
    parameters |= reading.params()
    floor = Floor(
        id=floor_id,
        name=floor_name,
        elevation=elevation,
        ceiling_height=ceil_h,
        ceilings=ceilings or [],
        slabs=slabs,
        rooms=rooms,
        columns=columns,
        balconies=balconies,
        stairs=stairs,
        ramps=ramps,
        sunshade=Measured(value=style.sunshade_mm, source="defaulted") if style.sunshade_mm else None,
        roofs=roofs,
        walls=walls,
        junctions=junctions,
        boundaries=boundaries,
        openings=openings,
        plan_offset=PlanOffset(x=ox, y=oy, source="user_provided") if scope else None,
    )
    if walls and all(w.height is not None for w in walls):  # the facade's choices and skips are recorded, not silent
        issues += build_facade(floor, True, settings).issues  # a floor read alone is its building's lowest, as the GLB export sees it
    if inferred_walls or reading.source:  # a drawing read as drawn keeps one issue per finding
        issues = _aggregate(issues, settings)
    frame = [CheckFloor(floor_id=floor.id, scale=drawing_scale, offset=(ox, oy))]
    if blank:
        check = Check(floors=frame, reason="This floor was traced by hand, so there is no drawing to compare it with.")
    elif scale_from_user:  # the document is our own conversion: it cannot disprove what the conversion lost
        check = Check(floors=frame, reason="A PDF or picture has no wall layers to compare the model with.")
    else:
        check = check_drawing(
            doc, floor, scale=drawing_scale, offset=(ox, oy), handles=only, elsewhere=scope.others if scope else (),
            read_by_shape=inferred_walls,
            wall_layers={strip_floor_prefix(s.layer, settings) for s in auto.segments} if inferred_walls else wall_layers,
            opening_layers=opening_kind, scale_proven=from_user, slabs_wanted=bool(slab_param), issues=issues, edits=edits,
            settings=settings)
    return Project(
        **project, buildings=[Building(id="bldg-0", floors=[floor])], issues=issues,
        parameters=parameters,
        check=check,
    )
