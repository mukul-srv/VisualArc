"""Facade parts, one mesh per part so the viewer can finish each (plan space, mm, Z up).

Nothing here is drawn: every part is built from the walls and openings (provenance `inferred`) and no
canonical field is added. The exterior is the outline of the wall union (with enclosed voids that no floor
covers, i.e. courtyards, counted as outside), so slanted walls work the same as orthogonal ones.

Parts (id -> `FacadePart`):
- `<wall or junction id>-skin`: the exterior finish layer on the faces on the outline, `facade_skin_mm` thick,
  apertures cut out. The wall's own mesh is unchanged (still closed, still picked); the skin lies on it.
- `plinth-NNN`: band proud of the outline from the structural base, ground floor only; gaps at exterior doors
  (and the step). `<opening id>-sill` (windows), `-lintel` (windows and doors), `-reveal` (linings of the
  recess made by setting the frame back, see `Facade.insets`): exterior openings only.
- `<window id>-sunshade`: shade over exterior windows (`Floor.sunshade`), one for windows that touch; named after the first
- `<balcony id>-canopy`, `-posts`: the light roof over a covered veranda (`Balcony.canopy`) and its assumed posts
- `<balcony id>-flashing`: the metal strip up the wall over the canopy's high edge, where there is wall for it
- `<door id>-step`, `-canopy`, `-post`: at the main entrance (the exterior ground-floor door on the longest
  exterior face, ties broken by lowest y, then x), only where nothing else stands in the way.
What is skipped or chosen by rule goes to `Facade.issues`; nothing is dropped silently.
"""

import copy
import math
from dataclasses import dataclass, field
from itertools import pairwise

import numpy as np
import trimesh
from shapely import affinity, union_all
from shapely.geometry import LineString, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from shapely.strtree import STRtree

from api.engine.canonical.model import (
    FLAT_ROOFS,
    Balcony,
    Column,
    Floor,
    Issue,
    Opening,
    _axis,
)
from api.engine.geometry2d.canopy import canopy_top
from api.engine.settings import DEFAULTS, Settings


@dataclass
class FacadePart:
    part: str
    host: str  # id of the wall, junction or opening the part belongs to ("" for the plinth)
    mesh: trimesh.Trimesh
    extra: dict = field(default_factory=dict)


@dataclass
class Facade:
    parts: dict[str, FacadePart] = field(default_factory=dict)
    insets: dict[str, tuple[float, int]] = field(default_factory=dict)  # opening id -> (reveal depth, across sign)
    issues: list[Issue] = field(default_factory=list)


@dataclass
class _Face:
    """A straight piece of exterior face: local (s along `e` from `p0`, z up, w outward along `n`)."""

    host: str
    p0: np.ndarray
    e: np.ndarray
    n: np.ndarray  # (ey, -ex): right of e, so (e, z, n) is right-handed and winding survives
    length: float
    top: float  # top of the host element

    def matrix(self) -> np.ndarray:
        return np.array([[self.e[0], 0, self.n[0], self.p0[0]], [self.e[1], 0, self.n[1], self.p0[1]],
                         [0, 1, 0, 0], [0, 0, 0, 1]])

    def box(self, s0, s1, z0, z1, w0, w1) -> trimesh.Trimesh:
        m = trimesh.creation.box(bounds=[(s0, z0, w0), (s1, z1, w1)])
        m.apply_transform(self.matrix())
        return m

    def rect(self, s0, s1, w0, w1) -> Polygon:
        c = [self.p0 + self.e * s + self.n * w for s, w in ((s0, w0), (s1, w0), (s1, w1), (s0, w1))]
        return Polygon(c)

    def s_of(self, pt) -> float:
        return float(np.dot(np.array(pt) - self.p0, self.e))


def _lines(g):
    return [x for x in getattr(g, "geoms", [g]) if x.geom_type == "LineString" and x.length > 0]


def _polys(g):
    return [x for x in getattr(g, "geoms", [g]) if x.geom_type == "Polygon" and not x.is_empty]


def _footprint(floor: Floor, solid, s: Settings):
    """The wall union with every enclosed void filled except courtyards (voids a floor covers < `facade_cover_ratio`)."""
    rings = [Polygon(b.polygon) for b in floor.boundaries] + [Polygon(r.polygon) for r in floor.rooms if len(r.polygon) >= 3]
    cover = unary_union(rings)
    out = []
    for g in _polys(solid):
        yard = [h for h in g.interiors
                if not cover.is_empty and Polygon(h).intersection(cover).area < s.facade_cover_ratio * Polygon(h).area]
        out.append(Polygon(g.exterior, yard))
    return unary_union(out)


def _faces(floor: Floor, base: float, lift: float, s: Settings):
    """(filled footprint, straight faces of its exterior outline, each tied to its host element)."""
    tol = s.facade_edge_tol_mm
    elements = []  # (id, polygon, top, wall)
    for w in sorted(floor.walls, key=lambda w: w.id):  # sorted: the result never depends on input order
        if w.height is None:
            continue
        rect = LineString([w.centreline.start, w.centreline.end]).buffer(w.thickness.value / 2, cap_style="flat")
        elements.append((w.id, rect, base + lift + w.height.value, w))
    tops = {e[0]: e[2] for e in elements}
    for j in sorted(floor.junctions, key=lambda j: j.id):
        elements.append((j.id, Polygon(j.polygon), max((tops[i] for i in j.wall_ids if i in tops), default=base), None))
    # joined on a fine grid: turned walls meet to round-off, and a hairline between them would read as an outer face
    footprint = _footprint(floor, union_all([e[1] for e in elements], grid_size=tol / 1000), s)
    near, covs, tree = footprint.boundary.buffer(tol), [], None
    faces: list[_Face] = []
    for el_id, poly, top, wall in elements:
        # a junction's outline edge can be short (the mitre of a bend in a curved wall): it still skins the V
        # between its neighbours' panels, so it only has to beat the edge tolerance
        least = s.facade_min_piece_mm if wall is not None else s.facade_bend_piece_mm
        ring = list(orient(poly, 1.0).exterior.coords)
        for a, b in pairwise(ring):
            seg = LineString([a, b])
            if seg.length < least:
                continue
            e = (np.array(b) - np.array(a)) / seg.length
            for ln in _lines(seg.intersection(near)):
                if covs:  # the same stretch seen from a neighbouring element
                    if tree is None:
                        tree = STRtree(covs)
                    hit = tree.query(ln, predicate="intersects")
                    if len(hit):
                        ln = ln.difference(unary_union([covs[i] for i in hit]))
                for piece in _lines(ln):
                    if piece.length < least:
                        continue
                    pts = sorted((np.array(piece.coords[0]), np.array(piece.coords[-1])), key=lambda q: float(np.dot(q, e)))
                    faces.append(_Face(el_id, pts[0], e, np.array([e[1], -e[0]]), piece.length, top))
                    covs.append(piece.buffer(tol))  # one union per stretch (over the hits only), not one per face
                    tree = None
    return footprint, faces


def _aperture(o: Opening, finished: float) -> tuple[float, float]:
    zb = finished + o.sill_height.value
    return zb, zb + o.height.value


def _clash(parts: dict[str, FacadePart], mesh: trimesh.Trimesh, host: str, tol: float) -> str | None:
    """Id of a part of another opening that `mesh` overlaps in volume (skin and plinth are checked in plan instead)."""
    lo, hi = mesh.bounds
    for k, v in parts.items():
        if v.host != host and v.part not in ("skin", "plinth") and np.all(
                np.minimum(hi, v.mesh.bounds[1]) - np.maximum(lo, v.mesh.bounds[0]) > tol):
            return k
    return None


def _plan_of(f: Floor):
    """Plan area a floor occupies: its walls and its floor boundaries."""
    rect = [LineString([w.centreline.start, w.centreline.end]).buffer(w.thickness.value / 2, cap_style="flat") for w in f.walls]
    return unary_union([*rect, *(Polygon(j.polygon) for j in f.junctions), *(Polygon(b.polygon) for b in f.boundaries)])


_MEMO: dict = {}  # last few builds: the reader records the facade issues, the GLB export asks again for the same floor


def build_facade(floor: Floor, ground: bool, s: Settings = DEFAULTS, above: tuple[Floor, ...] = ()) -> Facade:
    """`above`: the floors over this one; a canopy is not built where one of them reaches over the entrance.
    Keyed on the floors' content, so an edited floor is never served a stale build."""
    key = (floor.model_dump_json(), ground, repr(s), tuple(u.model_dump_json() for u in above))
    if key not in _MEMO:
        if len(_MEMO) >= 4:
            _MEMO.pop(next(iter(_MEMO)))
        _MEMO[key] = _build_facade(floor, ground, s, above)
    return copy.deepcopy(_MEMO[key])  # the exporters transform the meshes in place


def _build_facade(floor: Floor, ground: bool, s: Settings, above: tuple[Floor, ...]) -> Facade:
    out = Facade()
    if not floor.walls or any(w.height is None for w in floor.walls):
        return out
    base, finished = floor.elevation.value, floor.finished_level_mm
    lift = finished - base
    tol = s.facade_edge_tol_mm
    walls = {w.id: w for w in floor.walls}
    footprint, faces = _faces(floor, base, lift, s)
    openings = sorted(floor.openings, key=lambda o: o.id)
    hosted: dict[str, list[Opening]] = {}
    for o in openings:
        hosted.setdefault(o.wall_id, []).append(o)

    def face_of(o: Opening) -> _Face | None:
        mid = ((o.span.start[0] + o.span.end[0]) / 2, (o.span.start[1] + o.span.end[1]) / 2)
        for f in faces:
            if f.host == o.wall_id and -tol <= f.s_of(mid) <= f.length + tol:
                return f
        return None

    # skin: one part per host element, pieces of its exterior faces joined
    skins: dict[str, list[trimesh.Trimesh]] = {}
    for f in faces:
        holes = []
        for o in hosted.get(f.host, []):
            a, b = sorted(f.s_of(p) for p in (o.span.start, o.span.end))
            zb, zt = _aperture(o, finished)
            holes.append(box(a, zb, b, zt))
        profile = box(0, base, f.length, f.top)
        if holes:
            profile = profile.difference(unary_union(holes))
        for p in _polys(profile):
            m = trimesh.creation.extrude_polygon(p, s.facade_skin_mm)
            m.apply_transform(f.matrix())
            skins.setdefault(f.host, []).append(m)
    for host, ms in skins.items():
        out.parts[f"{host}-skin"] = FacadePart("skin", host, trimesh.util.concatenate(ms))

    ext = [(o, f) for o in openings if (f := face_of(o)) is not None]
    door_cuts = {}
    for o, f in ext:
        a, b = sorted(f.s_of(p) for p in (o.span.start, o.span.end))
        zb, zt = _aperture(o, finished)
        t = walls[o.wall_id].thickness.value
        if o.detail is not None:  # frame set back: the recess shows the reveal
            r = min(s.facade_reveal_mm, t / 2)
            perp = (0.0, 1.0) if _axis(o.span) == 0 else (1.0, 0.0) if _axis(o.span) == 1 else (
                -(o.span.end[1] - o.span.start[1]) / math.dist(o.span.start, o.span.end),
                (o.span.end[0] - o.span.start[0]) / math.dist(o.span.start, o.span.end))
            out.insets[o.id] = (r, 1 if float(np.dot(f.n, perp)) > 0 else -1)
            k = s.facade_skin_mm
            boxes = [f.box(a, a + k, zb, zt, -r, 0), f.box(b - k, b, zb, zt, -r, 0), f.box(a + k, b - k, zt - k, zt, -r, 0)]
            if o.kind == "window":
                boxes.append(f.box(a + k, b - k, zb, zb + k, -r, 0))
            out.parts[f"{o.id}-reveal"] = FacadePart("reveal", o.id, trimesh.util.concatenate(boxes))
        lo, hi = max(0.0, a - s.facade_lintel_bearing_mm), min(f.length, b + s.facade_lintel_bearing_mm)
        top = min(zt + s.facade_lintel_height_mm, f.top)
        if top - zt > tol:
            out.parts[f"{o.id}-lintel"] = FacadePart("lintel", o.id, f.box(lo, hi, zt, top, 0, s.facade_lintel_proud_mm))
        if top - zt <= tol:
            out.issues.append(Issue(code="facade_lintel_skipped", severity="warning",
                                    message=f"{o.id}: no room under the wall top for a lintel; not built"))
        if o.kind == "window" and o.sill_height.value >= s.facade_sill_thickness_mm:
            lo, hi = max(0.0, a - s.facade_sill_overhang_mm), min(f.length, b + s.facade_sill_overhang_mm)
            out.parts[f"{o.id}-sill"] = FacadePart(
                "sill", o.id, f.box(lo, hi, zb - s.facade_sill_thickness_mm, zb, 0, s.facade_sill_proud_mm))
        if ground:
            door_cuts[o.id] = (f, a, b)

    # entrance: the exterior door on the longest exterior face (rule, not drawn)
    entrance = None
    doors = [(o, f) for o, f in ext if ground and o.kind == "door"]
    if doors:
        def key(c):
            o, f = c
            mid = [(o.span.start[i] + o.span.end[i]) / 2 for i in (0, 1)]
            return (-f.length, mid[1], mid[0], o.id)

        o, f = min(doors, key=key)
        _, a, b = door_cuts[o.id]
        zb, zt = _aperture(o, finished)
        side, k = s.facade_step_side_mm, s.facade_skin_mm
        sa, sb = max(0.0, a - side), min(f.length, b + side)
        block = unary_union([Polygon(x.polygon) for x in floor.balconies])
        step_area = f.rect(sa, sb, k, k + s.facade_step_depth_mm)
        cs = s.facade_canopy_side_mm
        ca, cb = a - cs, b + cs
        fits = lambda area: not area.intersects(footprint.buffer(tol)) and not area.intersects(block)
        hit = None
        step = f.box(sa, sb, finished - max(lift, s.facade_step_min_mm), finished, k, k + s.facade_step_depth_mm)
        if not fits(step_area) or (hit := _clash(out.parts, step, o.id, tol)):
            out.issues.append(Issue(code="facade_entrance_no_room", severity="warning",
                                    message=f"{o.id}: no room outside for a door step; none built"
                                    + (f" (clashes with {hit})" if hit else "")))
        else:
            entrance = (o, f, sa, sb)
            out.parts[f"{o.id}-step"] = FacadePart("step", o.id, step)
            canopy_z = zt + s.facade_lintel_height_mm + s.facade_canopy_gap_mm
            depth = s.facade_canopy_depth_mm
            head = _under_eaves(floor, f.rect(ca, cb, k, k + depth), s) - s.canopy_gap_mm - s.facade_canopy_thickness_mm
            canopy_z = min(canopy_z, max(head, zt + s.facade_lintel_height_mm))
            slab = f.box(ca, cb, canopy_z, canopy_z + s.facade_canopy_thickness_mm, k, k + depth)
            area = f.rect(ca, cb, k, k + depth)
            if ca < 0 or cb > f.length or not fits(area):
                why = "no room outside"
            elif above and area.intersects(unary_union([_plan_of(u) for u in above])):
                why = "an upper floor reaches over the entrance"
            elif canopy_z + s.facade_canopy_thickness_mm > f.top:
                why = "below the wall top there is no height"
            elif canopy_z > head:
                why = "the eaves come too low over the door"
            elif clash := _clash(out.parts, slab, o.id, tol):
                why = f"it would meet {clash}; no room"
            else:
                why = None
            if why:
                out.issues.append(Issue(code="facade_canopy_skipped", severity="warning",
                                        message=f"{o.id}: {why} for a canopy; none built"))
            else:
                out.parts[f"{o.id}-canopy"] = FacadePart("canopy", o.id, slab)
                if s.facade_canopy_posts:
                    p = s.facade_post_mm
                    out.parts[f"{o.id}-post"] = FacadePart("post", o.id, trimesh.util.concatenate([
                        f.box(x0, x0 + p, base, canopy_z, k + depth - p, k + depth) for x0 in (ca, cb - p)]))
            out.issues.append(Issue(
                code="facade_entrance_inferred", severity="warning",
                message=f"Main entrance chosen by rule: {o.id} on the longest exterior face (not drawn)"))

    for b in floor.balconies:
        if b.canopy:
            _veranda(out, b, floor.balconies, floor.columns, finished, s)
            _flashing(out, floor, b, footprint, finished, s)

    if floor.sunshade:
        _sunshades(out, floor, ext, footprint, finished, s)

    if ground:  # plinth band round the outline; gaps at exterior doors and open passages (wider at the entrance step)
        band = footprint.buffer(s.facade_plinth_proud_mm, join_style="mitre",
                                mitre_limit=s.facade_mitre_limit).difference(footprint)
        cuts = []
        for oid, (f, a, b) in door_cuts.items():
            if floor_door(floor, oid):
                if entrance and entrance[0].id == oid:
                    a, b = entrance[2], entrance[3]
                cuts.append(f.rect(a, b, -2 * tol, s.facade_plinth_proud_mm + 2 * tol))
        if cuts:
            band = band.difference(unary_union(cuts))
        solids = []
        for p in _polys(band):
            if p.area <= tol * tol:
                continue
            m = trimesh.creation.extrude_polygon(p, s.facade_plinth_height_mm)
            m.apply_translation((0, 0, base))
            solids.append(m)
        if solids:
            plinth = trimesh.util.concatenate(solids)
            ok = plinth.nondegenerate_faces(height=s.facade_edge_tol_mm / 1000) & np.isfinite(plinth.face_angles).all(axis=1)
            plinth.update_faces(ok)  # near-collinear outline points (curved walls) give
            plinth.remove_unreferenced_vertices()  # degenerate faces, whose normals are NaN
            out.parts["plinth-001"] = FacadePart("plinth", "", plinth)
    out.parts = dict(sorted(out.parts.items()))
    out.issues.sort(key=lambda i: (i.code, i.message))
    return out


def _under_eaves(floor: Floor, area: Polygon, s: Settings) -> float:
    """The lowest underside of a sloped roof's eaves over `area`; no limit where none hangs over it."""
    low = math.inf
    for r in floor.roofs:
        if r.kind not in FLAT_ROOFS and r.base_elevation and r.pitch:
            out = r.overhang.value if r.overhang else 0.0
            if Polygon(r.polygon).buffer(out, join_style="mitre").intersects(area):
                low = min(low, r.base_elevation.value - out * math.tan(math.radians(r.pitch.value)))
    return low


def _pillars(b: Balcony, columns: list[Column], s: Settings) -> list[Polygon]:
    """The drawn columns under the canopy as squares or rectangles that a beam can end on."""
    area, feet = Polygon(b.polygon).buffer(s.outdoor_line_gap_mm), []
    for x in columns:
        if x.polygon and len(x.polygon) == 4:
            feet.append(Polygon(x.polygon))
        elif x.shape == "circle":
            (cx, cy), h = x.centre, x.radius.value / math.sqrt(2)
            feet.append(affinity.rotate(box(cx - h, cy - h, cx + h, cy + h), b.canopy.fall_deg))
    return [p for p in feet if area.covers(p)]


def _veranda(out: Facade, b: Balcony, balconies: list[Balcony], columns: list[Column], finished: float, s: Settings) -> None:
    c, t = b.canopy, b.canopy.thickness.value
    sheet = trimesh.creation.extrude_polygon(Polygon(c.polygon), t)
    sheet.vertices[:, 2] += [finished - t + canopy_top(c, (x, y)) for x, y in sheet.vertices[:, :2]]  # sheared: still closed
    out.parts[f"{b.id}-canopy"] = FacadePart("veranda_roof", b.id, sheet, {"covering": c.covering})
    posts = []
    for p in c.posts:
        posts.append(trimesh.creation.extrude_polygon(Polygon(p), max(canopy_top(c, q) for q in p) - t))
        posts[-1].apply_translation((0, 0, finished))
    under = lambda q: canopy_top(c, q) - t
    area, own = Polygon(b.polygon), [Polygon(p) for p in c.posts] or _pillars(b, columns, s)
    # the post on a corner that two areas share belongs to one of them and carries the beams of both
    shapes = own + [p for x in balconies if x is not b and x.canopy for p in map(Polygon, x.canopy.posts) if p.distance(area) < s.canopy_post_mm]
    deep = min(s.canopy_beam_mm, min((under(q) for p in own or shapes for q in p.exterior.coords), default=0.0) - s.canopy_clear_mm)
    for i, p in enumerate(shapes if deep >= s.canopy_beam_min_mm else []):  # a beam from each post to the next in its row
        for j, q in enumerate(shapes[i + 1 :], i + 1):
            run = p.union(q).convex_hull
            if j >= len(own) and not area.covers(run.centroid):
                continue  # over the area next door
            if run.area > 1.05 * math.sqrt(p.area) * (p.distance(q) + 2 * math.sqrt(p.area)):
                continue  # not in one row
            if any(o is not p and o is not q and o.intersects(run) for o in shapes):
                continue
            gap = run.difference(p.union(q))  # nothing when the posts touch or stand in each other
            for g in getattr(gap, "geoms", [gap]):
                if isinstance(g, Polygon) and g.area > s.tolerance_mm**2:
                    beam = trimesh.creation.extrude_polygon(g, deep)
                    beam.vertices[:, 2] += [finished + under(v) - deep for v in beam.vertices[:, :2]]
                    posts.append(beam)
    if posts:
        out.parts[f"{b.id}-posts"] = FacadePart("veranda_post", b.id, trimesh.util.concatenate(posts))


def _flashing(out: Facade, floor: Floor, b: Balcony, footprint, finished: float, s: Settings) -> None:
    """The metal strip up the wall along the canopy's high edge, where there is wall left under the eaves for it."""
    c, k = b.canopy, s.facade_skin_mm
    ring = list(Polygon(c.polygon).exterior.coords)
    high = max(canopy_top(c, p) for p in ring)
    edges = [LineString(e) for e in pairwise(ring) if min(canopy_top(c, p) for p in e) > high - s.facade_edge_tol_mm]
    on_wall = [g for e in edges for g in _lines(e.intersection(footprint.buffer(s.facade_edge_tol_mm)))]
    strips = []
    for g in on_wall:
        left = [g.buffer(d, cap_style="flat").intersection(Polygon(c.polygon)) for d in (k, k + s.canopy_flashing_t_mm)]
        above = min((r.base_elevation.value - finished - s.canopy_flashing_t_mm for r in floor.roofs
                     if r.kind not in FLAT_ROOFS and r.base_elevation and Polygon(r.polygon).distance(g) < k + s.canopy_flashing_t_mm),
                    default=math.inf)
        tall = min(s.canopy_flashing_mm, above - high)
        for p in _polys(left[1].difference(left[0])) if tall >= s.canopy_flashing_mm / 3 else []:
            m = trimesh.creation.extrude_polygon(p, 1.0)
            m.vertices[:, 2] = [finished + (high + tall if z > 0.5 else canopy_top(c, (x, y))) for x, y, z in m.vertices]
            strips.append(m)
    if strips:
        out.parts[f"{b.id}-flashing"] = FacadePart("veranda_flashing", b.id, trimesh.util.concatenate(strips))


def _sunshades(out: Facade, floor: Floor, ext, footprint, finished: float, s: Settings) -> None:
    """A concrete shade over every exterior window, on top of its lintel; windows whose shades touch share one."""
    tol, rows = s.facade_edge_tol_mm, {}
    for o, f in ext:
        if o.kind == "window":
            a, b = sorted(f.s_of(p) for p in (o.span.start, o.span.end))
            z = _aperture(o, finished)[1] + s.facade_lintel_height_mm
            rows.setdefault((id(f), round(z)), (f, z, []))[2].append(
                (max(0.0, a - s.facade_lintel_bearing_mm), min(f.length, b + s.facade_lintel_bearing_mm), o.id))
    blocks = unary_union([footprint.buffer(tol), *(Polygon(b.polygon) for b in floor.balconies)])
    for f, z, spans in rows.values():
        runs: list[list] = []
        for a, b, oid in sorted(spans):
            if runs and a <= runs[-1][1] + tol:
                runs[-1][1] = max(runs[-1][1], b)
            else:
                runs.append([a, b, oid])
        for a, b, oid in runs:
            k, top = s.facade_skin_mm, z + s.facade_sunshade_mm
            slab = f.box(a, b, z, top, k, floor.sunshade.value)
            if top > f.top:
                why = "there is no height under the wall top"
            elif f.rect(a, b, k, floor.sunshade.value).buffer(-tol).intersects(blocks):
                why = "there is no room outside"
            elif hit := _clash(out.parts, slab, oid, tol):
                why = f"it would meet {hit}"
            else:
                out.parts[f"{oid}-sunshade"] = FacadePart("sunshade", oid, slab)
                continue
            out.issues.append(Issue(code="facade_sunshade_skipped", severity="warning",
                                    message=f"{oid}: {why} for a window shade; none built"))


def floor_door(floor: Floor, oid: str) -> bool:
    return any(o.id == oid and o.kind != "window" for o in floor.openings)
