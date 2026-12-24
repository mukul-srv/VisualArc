"""Rooms: closed regions enclosed by the wall graph, named by TEXT/MTEXT labels inside them.

Wall rectangles plus junction fills are unioned; every hole of that union is a closed region.
A region the walls do not close is never found here, so a label that lies in no region is
reported (the usual sign of an open outline), as is a wall graph that encloses nothing.
Openings do not split walls, so doors and windows never open a room.
"""

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations, count, pairwise

from shapely import STRtree, union_all
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import linemerge, polygonize

from api.engine.canonical.model import Issue, Point2, SourceRef
from api.engine.geometry2d.union import unary_union
from api.engine.geometry2d.walls import (
    JunctionPiece,
    PairedWall,
    Segment,
    _ring,
    normal,
)
from api.engine.settings import CHECK, DEFAULTS, Settings

_OPENING_WORDS = re.compile(r"\b(door|doors|window|windows|sliding|dr|wd)\b", re.IGNORECASE)
_WORD = re.compile(r"[^\W\d_]{3}")  # a name, not a size or an area
_ROOM_WORD = re.compile(r"\b(" + "|".join(map(re.escape, {*DEFAULTS.room_words, *CHECK.room_words})) + r")\b", re.IGNORECASE)
_TIMES = re.compile(r"\d[\s\"'′″a-z.]*[x×*][\s.]*\d", re.IGNORECASE)  # two lengths
_UNITS = {"X", "Х", "M", "М", "MM", "CM", "FT", "IN", "SQ", "SQM", "SQFT", "QM"}  # and their Cyrillic twins
_AREA = re.compile(r"\d\s*(?:[mм][2²]|qm\b|sq\.?\s*(?:m|ft)\b)", re.IGNORECASE)


@dataclass(frozen=True)
class Label:
    text: str
    point: Point2  # plan mm
    ref: SourceRef
    inferred: bool = False  # read from traced strokes (OCR): names a closed room only where no drawn text does
    mid: Point2 | None = None  # the middle of the text as written; its point can lie past the wall of a narrow room


@dataclass(frozen=True)
class RoomPiece:
    id: str
    name: str
    name_from_label: bool
    polygon: list[Point2]
    holes: list[list[Point2]]  # free-standing wall pieces inside; the area excludes them
    area: float  # mm2, to the inner wall faces
    labels: list[Label]  # every label inside, in reading order
    name_inferred: bool = False


def name_passages(rooms: list[RoomPiece], ways: Sequence[tuple[str, Point2, float]], settings: Settings) -> dict[str, str]:
    """New names, by the numbered name they replace, of small spaces that are only the way through between two others: every
    opening is a passage with no door, and two of them face each other. `ways`: kind, middle and wall thickness of each opening."""
    out: dict[str, str] = {}
    taken = {r.name.upper() for r in rooms}
    free = (name for n in count(1) if (name := "Passage" if n == 1 else f"Passage {n}").upper() not in taken)
    for r in rooms:
        shape = Polygon(r.polygon)
        if r.name_from_label or r.labels or r.area >= settings.room_seed_area_m2[0] * 1e6:
            continue
        near = [(kind, at) for kind, at, t in ways if shape.distance(Point(at)) <= t / 2 + settings.tolerance_mm]
        c = shape.centroid
        if all(kind == "opening" for kind, _ in near) and any(
                (a[0] - c.x) * (b[0] - c.x) + (a[1] - c.y) * (b[1] - c.y) < -0.9 * c.distance(Point(a)) * c.distance(Point(b))
                for (_, a), (_, b) in combinations(near, 2)):
            out[r.name] = next(free)
    return out


def _reading(lab: Label) -> tuple[float, float]:
    return (-lab.point[1], lab.point[0])  # top to bottom, then left to right (plan y is up)


def _is_size(text: str) -> bool:
    """A room's size or area and nothing else (8'2" x 8'1", 12.5 m²): no name."""
    return bool(_AREA.search(text) or _TIMES.search(text)) and {w.upper() for w in re.findall(r"[^\W\d_²]+", text)} <= _UNITS


def _where(lab: Label) -> str:
    return f"{lab.text!r} at ({lab.point[0]:g}, {lab.point[1]:g})"


def names_opening(x: Label) -> bool:
    return bool(_OPENING_WORDS.search(x.text))


def unplaced(lost: Sequence[Label], settings: Settings) -> Issue:
    cap = settings.unmapped_ref_cap
    return Issue(
        code="room_label_unplaced", severity="warning",
        message=f"{len(lost)} text label(s) lie in no closed room (open outline, or outside "
        "the walls): " + "; ".join(_where(x) for x in lost[:cap]) + ("; ..." if len(lost) > cap else ""),
        sources=[x.ref for x in lost[:cap]],
    )


def free_ends(
    walls: list[PairedWall], pieces: list[JunctionPiece], settings: Settings,
    closing: Sequence[tuple[Point2, Point2]] = (),  # step lines of an edited wall: they close the rest of an end
) -> list[tuple[PairedWall, Point2]]:
    """(wall, end point) of every wall end not joined to another wall or junction."""
    tol, free = settings.tolerance_mm, []
    diagonal = any(w.start[0] != w.end[0] and w.start[1] != w.end[1] for w in walls)
    geoms = [(v.id, v.rect()) for v in walls] + [(None, Polygon(j.polygon)) for j in pieces]
    tree = STRtree([g for _, g in geoms])  # only what lies near a wall end can join it
    for w in walls:
        h = w.thickness / 2
        nx, ny = normal(w.start, w.end)
        for x, y in (w.start, w.end):
            cap = LineString([(x - nx * h, y - ny * h), (x + nx * h, y + ny * h)])  # across the wall end
            near = [geoms[i][1] for i in tree.query(cap.buffer(tol * 2000 if diagonal else tol)) if geoms[i][0] != w.id]
            others = unary_union(near)
            if diagonal:  # footprints of turned walls meet only to float noise: allow a thousandth of a mm
                others = others.buffer(tol * 1000, join_style="mitre")
            joined = cap.intersection(others).length
            if closing and tol < joined < w.thickness - tol:
                others = unary_union([others, *(LineString(c).buffer(tol * 1000) for c in closing)])
                joined = cap.intersection(others).length
            if joined < w.thickness - (settings.diagonal_tol_mm if diagonal else tol):  # a wedge tip is shaved
                free.append((w, (x, y)))
    return free


def _open_ends(
    walls: list[PairedWall], pieces: list[JunctionPiece], settings: Settings,
    closing: Sequence[tuple[Point2, Point2]] = (),
) -> list[Issue]:
    """Open wall ends: the outline is open there, so no room closes through them (a room elsewhere may still
    close)."""
    free = free_ends(walls, pieces, settings, closing)
    if not free:
        return []
    cap_n = settings.unmapped_ref_cap
    return [Issue(
        code="room_outline_open", severity="warning",
        message=f"{len(free)} wall end(s) are not joined to another wall, so the outline is open "
        "there and no room closes through them: "
        + "; ".join(f"{w.id} end at ({p[0]:g}, {p[1]:g})" for w, p in free[:cap_n])
        + ("; ..." if len(free) > cap_n else ""),
        sources=list(dict.fromkeys(s.ref for w, _ in free[:cap_n] for s in w.sources)),
    )]


def _seeded(union, regions: list[Polygon], labels: list[Label], settings: Settings,
            lines: Sequence[tuple[Point2, Point2]] = ()) -> list[tuple[Polygon, float]]:
    """(room, closing radius) for traced room names that lie in no closed region: the walls grown by a radius under
    half a door close the gaps, and the region that then encloses the name (and no other name's region, a region
    the walls already close, or an implausible size) is the room, grown back to the walls. The smallest radius
    that encloses it wins; a name nothing encloses places no room."""
    lo, hi = settings.room_seed_area_m2
    if labels and lines:  # lines that paired into no wall still stop a room (a face whose partner was not found)
        union = unary_union([union, *(LineString(s).buffer(settings.tolerance_mm) for s in lines)])
    out: list[tuple[Polygon, float]] = []
    for lab in labels:
        p = Point(lab.point)
        if any(g.covers(p) for g in [*regions, *(g for g, _ in out)]):
            continue
        for r in settings.room_seed_closing_mm:
            grown = union.buffer(r, join_style="mitre")
            ring = next((i for g in getattr(grown, "geoms", [grown]) if isinstance(g, Polygon)
                         for i in g.interiors if Polygon(i).covers(p)), None)
            if ring is None:
                continue
            room = Polygon(ring).buffer(r, join_style="mitre").difference(union)
            room = next((g for g in getattr(room, "geoms", [room]) if isinstance(g, Polygon) and g.covers(p)), None)
            if room is None or not lo <= room.area / 1e6 <= hi:
                continue
            taken = unary_union([*regions, *(g for g, _ in out)])
            room = room.difference(taken)
            room = next((g for g in getattr(room, "geoms", [room]) if isinstance(g, Polygon) and g.covers(p)), None)
            if room is not None and room.area / 1e6 >= lo:
                out.append((room, r))
                break
    return out


def _own_outlines(region: Polygon, outlines: Sequence[Polygon], tree: STRtree, settings: Settings) -> list[Polygon]:
    """The outlines of one layer that lie in a region and are as large as a room."""
    near = (outlines[i] for i in sorted(tree.query(region, predicate="intersects")))
    return [o for o in near if o.area >= settings.room_seed_area_m2[0] * 1e6
            and o.intersection(region).area >= settings.room_outline_share * o.area]


def _traces_rooms(regions: Sequence[Polygon], outlines: Sequence[Polygon], tree: STRtree, settings: Settings) -> bool:
    """Whether a layer outlines most of these rooms, each as a whole: then what it draws are rooms, not rugs or tiles."""
    share, rooms = settings.room_outline_share, [g for g in regions if g.area >= settings.room_seed_area_m2[0] * 1e6]
    traced = sum(any(outlines[i].intersection(g).area >= share * max(g.area, outlines[i].area)
                     for i in tree.query(g, predicate="intersects")) for g in rooms)
    return traced >= settings.room_outline_rooms_min and 2 * traced >= len(rooms)


def _split_by_outlines(region: Polygon, layers: Mapping[str, tuple[Sequence[Polygon], STRtree]], others: Sequence[Polygon],
                       labels: Sequence[Label], settings: Settings) -> list[Polygon]:
    """The parts of a region that the drawing outlines as rooms: outlines of one layer that lie side by side and together
    fill it. It is cut along the edges they share; what no outline covers (a niche) stays with the part it borders most.
    Floor finishes, ceilings and rugs lie side by side too, so something must say that these are rooms: a room name or an
    area in each, the other rooms (`others`) traced on the same layer, or a layer of areas where nothing in the region is named."""
    slack, share = settings.role_face_tolerance_mm, settings.room_outline_share
    inside = [x for x in labels if region.covers(Point(x.mid or x.point))]
    said = [Point(x.mid or x.point) for x in inside if _ROOM_WORD.search(x.text) or _AREA.search(x.text)]
    for layer, (outlines, tree) in layers.items():
        own = _own_outlines(region, outlines, tree, settings)
        if len(own) < 2 or not (all(any(o.contains(p) for p in said) for o in own)
                                or not inside and any(w.startswith(settings.room_outline_words) for w in re.split(r"[\W\d_]+", layer.upper()))
                                or _traces_rooms(others, outlines, tree, settings)):
            continue
        near = STRtree(own)
        pairs = [(own[i], own[j]) for i, j in sorted(map(tuple, near.query(own, predicate="dwithin", distance=slack).T.tolist())) if i < j]
        if (unary_union(own).intersection(region).area < share * region.area
                or any(a.intersection(b).area > slack * a.length for a, b in pairs)):
            continue
        cuts = []
        for a, b in pairs:
            edge = a.exterior.intersection(b.buffer(slack))
            shared = [g for g in getattr(edge, "geoms", [edge]) if g.geom_type == "LineString" and not g.is_empty]
            merged = linemerge(shared) if shared else LineString()
            for line in getattr(merged, "geoms", [merged]):
                if line.length <= settings.wall_thickness_max_mm:
                    continue
                pts = list(line.coords)
                for _ in range(2):  # both ends: the reach of the slack round a corner; a curve may have points as close
                    tip = pts[0]
                    while len(pts) > 2 and math.dist(tip, pts[1]) <= 2 * slack:
                        pts.pop(0)
                    (p, q) = pts[:2]  # an outline may stop short of the wall
                    d = settings.complete_snap_mm / math.dist(p, q)
                    pts.insert(0, (p[0] + (p[0] - q[0]) * d, p[1] + (p[1] - q[1]) * d))
                    pts.reverse()
                cuts.append(LineString(pts))
        parts: list[list[Polygon]] = [[] for _ in own]
        rest = []
        for f in polygonize(unary_union([region.boundary, *cuts])):
            if not region.covers(f.representative_point()):
                continue
            size, at = max(((f.intersection(own[i]).area, -i) for i in near.query(f).tolist()), default=(0.0, 0))
            (parts[-at] if size >= f.area / 2 else rest).append(f)
        if not all(parts):
            continue
        rooms = []
        for p in parts:  # an outline that runs on through a wall cuts a bit off the space behind it
            whole = unary_union(p)
            first, *more = sorted(getattr(whole, "geoms", [whole]), key=lambda g: -g.area)
            rooms.append(first)
            rest += more
        for f in rest:
            border = [f.intersection(g).length for g in rooms]
            rooms[border.index(max(border))] = unary_union([rooms[border.index(max(border))], f])
        if all(isinstance(g, Polygon) for g in rooms):
            return rooms
    return [region]


def find_rooms(
    walls: list[PairedWall],
    pieces: list[JunctionPiece],
    labels: list[Label],
    settings: Settings = DEFAULTS,
    lines: Sequence[tuple[Point2, Point2]] = (),  # wall-like lines that made no wall: they still bar a seeded room
    closing: Sequence[tuple[Point2, Point2]] = (),  # see free_ends
    outlines: Mapping[str, Sequence[Polygon]] | None = None,  # layer -> the closed outlines on it, where it holds no wall
) -> tuple[list[RoomPiece], list[Issue]]:
    tol = settings.tolerance_mm
    parts = [w.rect() for w in walls] + [Polygon(j.polygon) for j in pieces]
    # turned walls meet their junction fills only to float noise: grow each piece by a thousandth of a mm so they
    # join, and give the same back to every closed region below. Orthogonal drawings need no buffer (eps = 0), but
    # rescaled ones (metres x 1000) leave abutting pieces ~1e-11 mm apart: snap to a tol grid so they touch
    eps = tol * 1000 if any(w.start[0] != w.end[0] and w.start[1] != w.end[1] for w in walls) else 0.0
    union = unary_union([p.buffer(eps, join_style="mitre") for p in parts]) if eps else union_all(parts, grid_size=tol)
    polys = [g for g in getattr(union, "geoms", [union]) if isinstance(g, Polygon)]
    regions: list[Polygon] = []
    issues: list[Issue] = []
    for poly in polys:
        for ring in poly.interiors:
            hole = Polygon(ring).buffer(eps, join_style="mitre") if eps else Polygon(ring)
            islands = [q for q in polys if q is not poly and hole.contains(q)]
            # a hollow one (a shaft) counts whole: the space in it is a region of its own
            region = hole.difference(unary_union([Polygon(q.exterior) for q in islands])) if islands else hole
            if isinstance(region, Polygon) and (region.area <= tol or eps and region.buffer(-settings.wall_min_size_mm / 2).is_empty):
                continue  # numerical sliver, or the slit a turned wall's square end leaves at an upright one
            if not isinstance(region, Polygon):
                x0, y0, x1, y1 = hole.bounds
                issues.append(Issue(
                    code="room_region_unusable", severity="warning",
                    message=f"closed region {x0:.1f},{y0:.1f}..{x1:.1f},{y1:.1f} is not a single "
                    "area once its free-standing wall pieces are removed; no room built for it",
                ))
                continue
            if islands:
                x0, y0, x1, y1 = hole.bounds
                issues.append(Issue(
                    code="room_has_obstruction", severity="warning",
                    message=f"closed region {x0:.1f},{y0:.1f}..{x1:.1f},{y1:.1f} holds "
                    f"{len(islands)} free-standing wall piece(s); their area is excluded from the room",
                ))
            regions.append(region)
    voids = [g for g in regions if g.area <= settings.room_void_area_m2 * 1e6
             and not any(g.covers(Point(x.mid or x.point)) for x in labels)]
    if voids:
        regions = [g for g in regions if g not in voids]
        issues.append(Issue(
            code="room_region_unusable", severity="warning",
            message=f"{len(voids)} closed space(s) of up to {settings.room_void_area_m2:g} m2 were left as voids in the walls, not rooms: "
            + "; ".join(f"{g.bounds[0]:.0f},{g.bounds[1]:.0f}..{g.bounds[2]:.0f},{g.bounds[3]:.0f}" for g in voids),
        ))
    layers = {k: (v, STRtree(v)) for k, v in (outlines or {}).items()}
    for region in regions[:] if layers else ():
        cut = _split_by_outlines(region, layers, [g for g in regions if g is not region], labels, settings)
        if len(cut) > 1:
            x0, y0, x1, y1 = region.bounds
            issues.append(Issue(
                code="room_split_by_outlines", severity="warning",
                message=f"closed region {x0:.1f},{y0:.1f}..{x1:.1f},{y1:.1f} has no wall inside, but the drawing outlines "
                f"{len(cut)} rooms in it; it was split along the edges they share (inferred, no wall was built there)",
            ))
            regions = [g for g in regions if g is not region] + cut
    seeded = _seeded(union, regions, [x for x in labels if x.inferred], settings, lines)
    regions += [g for g, _ in seeded]
    regions.sort(key=lambda g: (g.bounds[1], g.bounds[0]))
    if seeded:
        issues.append(Issue(
            code="room_closed_over_gaps", severity="warning",
            message=f"{len(seeded)} room(s) around a traced room name were closed over wall gaps of up to "
            f"{2 * max(r for _, r in seeded):g} mm (inferred, not drawn; a doorway or a broken wall line): "
            + "; ".join(f"{g.bounds[0]:.0f},{g.bounds[1]:.0f}..{g.bounds[2]:.0f},{g.bounds[3]:.0f}" for g, _ in seeded),
        ))
    issues += _open_ends(walls, pieces, settings, closing)
    if not regions:
        issues.append(Issue(
            code="no_closed_rooms", severity="warning",
            message="the walls enclose no closed region, so no rooms were built; "
            "check that wall outlines close",
        ))

    skipped = [x for x in labels if not x.inferred and names_opening(x)]
    if skipped:
        labels = [x for x in labels if x not in skipped]
        issues.append(Issue(
            code="room_label_opening_skipped", severity="warning",
            message=f"{len(skipped)} text label(s) name an opening, not a room, and were not used as room names: "
            + "; ".join(f"{x.text!r} at {_where(x)}" for x in skipped),
        ))
    inside: dict[int, list[Label]] = {i: [] for i in range(len(regions))}
    lost = []
    for lab in labels:
        hit = next((i for p in (lab.mid or lab.point, lab.point) for i, g in enumerate(regions) if g.covers(Point(p))), None)
        if hit is not None:
            inside[hit].append(lab)
        elif not lab.inferred:
            lost.append(lab)
    if lost:
        issues.append(unplaced(lost, settings))

    rooms, unnamed = [], []
    word = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, (*settings.room_words, *CHECK.room_words))) + r")(?!\w)", re.IGNORECASE)
    no_name = {*CHECK.furniture_words, *CHECK.up_words, *CHECK.down_words}
    for i, g in enumerate(regions):
        rid, labs = f"room-{i + 1:03d}", sorted(inside[i], key=_reading)
        labs = [x for x in labs if not x.inferred] or labs
        say = [x for x in labs if not _is_size(x.text) and not set(re.findall(r"[^\W\d_]+", x.text.upper()) or [""]) <= no_name]
        if say:
            # an open plan holds several rooms in one space: every one of them names it
            names: dict[str, str] = {}
            for x in labs:
                if word.search(x.text):
                    names.setdefault(x.text.casefold(), x.text)
            name = " / ".join(names.values()) or say[0].text
            if sum(not _is_size(x.text) for x in labs) > 1:
                issues.append(Issue(
                    code="room_name_ambiguous", severity="warning",
                    message=f"{rid} holds {len(labs)} labels ({'; '.join(_where(x) for x in labs)}); "
                    f"named {name!r}, " + ("after every label that is a room's name" if names else "the first in reading order"),
                    sources=[x.ref for x in labs],
                ))
        else:
            name = f"Room {i + 1}"
            unnamed.append(name + (f" (only furniture or a size is written there: {'; '.join(_where(x) for x in labs)})" if labs else ""))
        holes = [_ring(Polygon(h)) for h in g.interiors]
        rooms.append(RoomPiece(rid, name, bool(say), _ring(Polygon(g.exterior)), holes, g.area, labs,
                               bool(labs) and labs[0].inferred))
    if unnamed:
        issues.append(Issue(
            code="room_name_defaulted", severity="warning",
            message=f"no label inside {', '.join(unnamed)}; numbered names assumed",
        ))
    return rooms, issues


def _longest(shape) -> LineString:
    """The longest straight run in what two outlines share."""
    lines = [g for g in getattr(shape, "geoms", [shape]) if g.geom_type == "LineString"]
    return max((LineString(c) for g in lines for c in pairwise(g.coords)), key=lambda s: s.length, default=LineString())


def corridor_edges(closed: Sequence[RoomPiece], edges: Sequence[JunctionPiece], drawn: Sequence[Segment], settings: Settings) -> list[Polygon]:
    """The virtual edges that cut a corridor in two: as wide as the long space behind them, where a doorway is narrower,
    with nothing drawn in them. Two rooms that each have a name, and one too small for a room, stay parted."""
    slack, deep, out = settings.role_face_tolerance_mm, settings.bridged_opening_width_mm[0], []
    wide = settings.wall_thickness_min_mm / 2
    rooms = [(r, Polygon(r.polygon, r.holes)) for r in closed]
    for shape in (Polygon(e.polygon) for e in edges):
        beside = [(r, p, _longest(p.intersection(shape.exterior))) for r, p in rooms if p.distance(shape) <= slack]
        for (r, p, a), (other, q, b) in combinations([x for x in beside if x[2].length > settings.wall_thickness_max_mm], 2):
            x0, y0, x1, y1 = a.union(b).bounds  # one edge can close a second gap round a corner: only the part between the two
            gap, tall = box(x0, y0, x1, y1), a.bounds[3] - a.bounds[1] > a.bounds[2] - a.bounds[0]
            # a wall can lean a few mm into the gap; a doorway has more wall than that past each end
            inner = box(x0 + slack, y0 + wide, x1 - slack, y1 - wide) if tall else box(x0 + wide, y0 + slack, x1 - wide, y1 - slack)
            if (r.name_from_label and other.name_from_label or min(p.area, q.area) < settings.room_seed_area_m2[0] * 1e6
                    or gap.buffer(-slack).is_empty or gap.difference(shape).area > slack * gap.length
                    or any(LineString([s.start, s.end]).intersection(inner).length > slack for s in drawn)):
                continue
            long = y1 - y0 if tall else x1 - x0
            sides = ((box(x1, y0 - wide, x1 + deep, y1 + wide), box(x0 - deep, y0 - wide, x0, y1 + wide)) if tall
                     else (box(x0 - wide, y1, x1 + wide, y1 + deep), box(x0 - wide, y0 - deep, x1 + wide, y0)))
            if any(long >= deep and room.area >= settings.room_corridor_ratio * long**2 and abs(room.intersection(side).area - long * deep) <= wide * deep / 2
                   for room in (p, q) for side in sides):
                out.append(gap.buffer(-slack))
    return out


def wrongly_closed(found: Sequence[RoomPiece], closed: Sequence[RoomPiece], settings: Settings) -> list[Polygon]:
    """Where closing more rooms must not reach, given the rooms the drawn walls close: a room that was changed (split is
    right only where it holds a name for every part), and a new room that nothing names (a passage, a porch)."""
    slack, out = settings.role_face_tolerance_mm, []
    was, now = ([Polygon(r.polygon, r.holes) for r in rs] for rs in (found, closed))
    for r, p in zip(found, was, strict=True):
        parts = [q for q in now if q.intersection(p).area > slack * p.length]
        same = len(parts) == 1 and parts[0].symmetric_difference(p).area <= slack * p.length
        if not same and not 1 < len(parts) <= sum(bool(_WORD.search(x.text)) for x in r.labels):
            out.append(p.buffer(-slack))
    new = [q for r, q in zip(closed, now, strict=True) if not r.name_from_label
           and all(q.intersection(p).area <= slack * p.length for p in was)]
    return out + [q.buffer(slack) for q in new]
