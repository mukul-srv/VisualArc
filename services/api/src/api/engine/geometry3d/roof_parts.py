"""Roof meshes, one per part so the viewer can material them (plan space, mm, Z up).

Flat: `surface` (the slab), `parapet` (wall round the edge, and its finish down over the slab's edge), `coping` (cap on it).
Over a stair that comes up through it: `cabin` (walls), `cabin_roof`, `cabin_door`. Courtyards (`Roof.holes`) stay open.
Terrace: a flat deck whose kerb (`parapet`, `coping`) is open at the doorway and over a stairwell, plus a railing
on every open edge (`post`, `handrail`, `baluster`, see `railing.py`) and a guard along an inferred outside stair.
Pitched (gable, hip, shed): a thin sheet, no solid wedge. Its underside passes through the wall tops
(eaves sit on the walls) and rises at the pitch; the sheet overhangs the outline (eaves, verges)
along the same planes, so the eave edge hangs below the wall tops. Parts: `surface` (top faces),
`soffit` (underside), `fascia` (the sheet's edge), `ridge` (cap on ridges and hips), `gutter`,
`gable_wall` (wall under the sheet up to the ridge, or to the high side of a shed). Surface, soffit and
fascia close one shell; every other part is a closed solid of its own.
"""

import itertools
import math
from functools import lru_cache

import numpy as np
import trimesh
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import linemerge, unary_union
from shapely.validation import make_valid

from api.engine.canonical.model import FLAT_ROOFS, Measured, Roof, Stair
from api.engine.geometry2d.roofs import (
    Frame,
    eave_ring,
    oriented_frame,
    rect_like,
    rise_direction,
    skeleton_ring,
)
from api.engine.geometry2d.skeleton import SkeletonError, straight_skeleton
from api.engine.geometry2d.stairs import turned
from api.engine.geometry3d.railing import railing
from api.engine.settings import DEFAULTS, Settings

_FLAT_TOL = 1e-6  # mm: planes this close at a face's corners are one plane


def _solid(vertices, tris) -> trimesh.Trimesh:
    """Triangles of a convex solid, each wound to face away from the centroid."""
    v = np.array(vertices, dtype=float)
    c = v.mean(axis=0)
    faces = []
    for a, b, d in tris:
        if len({a, b, d}) < 3:
            continue
        n = np.cross(v[b] - v[a], v[d] - v[a])
        faces.append((a, b, d) if np.dot(n, (v[a] + v[b] + v[d]) / 3 - c) > 0 else (a, d, b))
    return trimesh.Trimesh(v, faces, process=True)


def _mesh(tris: list) -> trimesh.Trimesh | None:
    """Merged mesh of (3, 3) triangles (equal corners become one vertex)."""
    if not tris:
        return None
    v = np.array(tris, dtype=float).reshape(-1, 3)
    return trimesh.Trimesh(v, np.arange(len(v)).reshape(-1, 3), process=True)


def _triangulate(xy: list[tuple[float, float]]) -> list[tuple[int, int, int]]:
    """Ear clipping of a simple CCW polygon that keeps every vertex (earcut would drop collinear ones,
    which leaves a T-junction against the neighbouring roof face)."""
    n = len(xy)
    scale = max(max(p[0] for p in xy) - min(p[0] for p in xy), max(p[1] for p in xy) - min(p[1] for p in xy))
    eps = 1e-9 * scale * scale

    def cross(a, b, c):
        return (xy[b][0] - xy[a][0]) * (xy[c][1] - xy[a][1]) - (xy[b][1] - xy[a][1]) * (xy[c][0] - xy[a][0])

    idx, out = list(range(n)), []
    while len(idx) > 3:
        m = len(idx)
        pick = None
        for k in range(m):
            a, b, c = idx[k - 1], idx[k], idx[(k + 1) % m]
            if cross(a, b, c) > eps and not any(
                j not in (a, b, c) and cross(a, b, j) >= -eps and cross(b, c, j) >= -eps and cross(c, a, j) >= -eps
                for j in idx
            ):
                pick = k
                break
        if pick is None:  # no proper ear: clip the flattest vertex (a collinear one)
            pick = min(range(m), key=lambda k: abs(cross(idx[k - 1], idx[k], idx[(k + 1) % m])))
        m = len(idx)
        out.append((idx[pick - 1], idx[pick], idx[(pick + 1) % m]))
        idx.pop(pick)
    out.append(tuple(idx))
    return out


def _plane_z(face: np.ndarray):
    """z(x, y) of the plane through a planar 3D polygon (Newell normal)."""
    nx = ny = nz = 0.0
    for i, p in enumerate(face):
        q = face[(i + 1) % len(face)]
        nx += (p[1] - q[1]) * (p[2] + q[2])
        ny += (p[2] - q[2]) * (p[0] + q[0])
        nz += (p[0] - q[0]) * (p[1] + q[1])
    c = face.mean(axis=0)
    return lambda x, y: c[2] - (nx * (x - c[0]) + ny * (y - c[1])) / nz


def _is_ridge(fa: np.ndarray, fb: np.ndarray) -> bool:
    """Convex edge (ridge or hip): the plane of face b lies above face a, else a valley."""
    zb = _plane_z(fb)
    diffs = [zb(x, y) - z for x, y, z in fa]
    return max(diffs, key=abs) > _FLAT_TOL  # coplanar facets: float noise is not a ridge


def _sheet(faces: list[np.ndarray], drop: float) -> tuple[dict[str, trimesh.Trimesh], list]:
    """Top faces -> surface, soffit (the faces `drop` lower, facing down) and fascia (a vertical strip
    on every edge no other face shares). Also returns those edges."""
    top, bottom, edges = [], [], {}
    key = lambda p: tuple(np.round(p, 6))
    for f in faces:
        for i, j, k in _triangulate([(p[0], p[1]) for p in f]):
            top.append(f[[i, j, k]])
            bottom.append(f[[i, k, j]] - [0, 0, drop])
        for i, p in enumerate(f):
            q = f[(i + 1) % len(f)]
            edges[key(p), key(q)] = (p, q)
    free = [(p, q) for (kp, kq), (p, q) in edges.items() if (kq, kp) not in edges]
    fascia = []
    for p, q in free:
        pb, qb = p - [0, 0, drop], q - [0, 0, drop]
        fascia += [np.array([p, pb, qb]), np.array([p, qb, q])]
    parts = {"surface": _mesh(top), "soffit": _mesh(bottom), "fascia": _mesh(fascia)}
    return parts, free


def _dihedral_deg(fa: np.ndarray, fb: np.ndarray) -> float:
    """Angle between the planes of two roof faces."""
    normals = []
    for f in (fa, fb):
        z = _plane_z(f)
        n = np.array([z(0, 0) - z(1, 0), z(0, 0) - z(0, 1), 1.0])
        normals.append(n / np.linalg.norm(n))
    return math.degrees(math.acos(min(1.0, float(normals[0] @ normals[1]))))


def _polys(g) -> list[Polygon]:
    return [p for p in getattr(g, "geoms", [g]) if isinstance(p, Polygon) and p.area > 1.0]  # 1 mm2: float slivers


def _prism(poly: Polygon, bottom, top) -> trimesh.Trimesh:
    """Closed solid over a polygon (holes allowed) between two height functions of (x, y)."""
    m = trimesh.creation.extrude_polygon(orient(poly, 1.0), 1.0)
    v = np.array(m.vertices)
    m.vertices = np.column_stack([v[:, :2], [(top if z > 0.5 else bottom)(x, y) for x, y, z in v]])
    return m


def _caps(faces: list[np.ndarray], arcs: list, covering: str | None, s: Settings, notes: list) -> trimesh.Trimesh | None:
    """Ridge and hip tiles: on each roof face, one band along the face's convex arcs, lying on the face.
    A band is cut by its own face, so two bands meet in a clean mitre along the arc they share, end flush
    with the roof edge and never enter a valley."""
    h, low, half, per_face = s.roof_ridge_cap_h_mm, s.roof_ridge_cap_edge_mm, s.roof_ridge_cap_w_mm / 2, {}
    if covering in ("shingle", "slate", "metal"):  # a folded strip or sheet, not a round tile
        h, low = s.roof_ridge_strip_mm, s.roof_ridge_strip_mm / 2
    for p, q, ia, ib in arcs:
        fa, fb = faces[ia], faces[ib]
        if math.dist(p[:2], q[:2]) < s.tolerance_mm or not _is_ridge(fa, fb) or _dihedral_deg(fa, fb) < s.roof_cap_min_dihedral_deg:
            continue
        for i in (ia, ib):
            per_face.setdefault(i, []).append(LineString([p[:2], q[:2]]))
    solids, covered = [], 0.0
    for i, lines in per_face.items():
        chain = linemerge(lines) if len(lines) > 1 else lines[0]
        band = chain.buffer(half, cap_style="flat", join_style="mitre", mitre_limit=s.roof_mitre_limit)
        z = _plane_z(faces[i])
        for piece in _polys(band.intersection(Polygon(faces[i][:, :2]))):
            covered += piece.area
            solids.append(_prism(piece, z, lambda x, y, z=z, c=chain: z(x, y) + h - (h - low) * min(c.distance(Point(x, y)) / half, 1)))
    if covered > s.roof_cap_max_share * sum(Polygon(f[:, :2]).area for f in faces):  # the cap is too big for this roof
        notes.append(("roof_ridge_cap_omitted", "every ridge and hip is too short or narrow for the cap; the caps were left out"))
        return None
    return trimesh.util.concatenate(solids) if solids else None


def _sweep(chain: LineString, section: np.ndarray) -> trimesh.Trimesh | None:
    """A CCW cross-section of (distance to the right of the line, z) carried along the line with mitred corners;
    None where an edge is too short for the mitres at its ends."""
    ring, pts = chain.is_ring, np.array(chain.coords)[:, :2]
    if ring:
        pts = pts[:-1]
    n, k = len(pts), len(section)
    step = np.roll(pts, -1, axis=0) - pts
    step = (step if ring else step[:-1]) / np.linalg.norm(step if ring else step[:-1], axis=1)[:, None]
    right = np.column_stack([step[:, 1], -step[:, 0]])
    before, after = (np.roll(right, 1, axis=0), right) if ring else (np.vstack([right[:1], right]), np.vstack([right, right[-1:]]))
    turn = 1 + (before * after).sum(axis=1)
    if turn.min() < 0.2:  # a needle corner
        return None
    at = pts[:, None] + ((before + after) / turn[:, None])[:, None] * section[None, :, :1]
    runs = (np.roll(at, -1, axis=0) - at)[: len(step)]
    if (np.einsum("ijk,ik->ij", runs, step) < 1.0).any():
        return None
    v = np.concatenate([at, np.broadcast_to(section[None, :, 1:], (n, k, 1))], axis=2).reshape(-1, 3)
    faces = []
    for i in range(len(step)):
        a, b = i * k, (i + 1) % n * k
        for j in range(k):
            m = (j + 1) % k
            faces += [(a + j, b + m, b + j), (a + j, a + m, b + m)]
    if not ring:
        ends = _triangulate([tuple(q) for q in section])
        last = (n - 1) * k
        faces += [t for a, b, c in ends for t in ((a, c, b), (last + a, last + b, last + c))]
    mesh = trimesh.Trimesh(v, faces, process=False)
    if mesh.volume < 0:
        mesh.invert()
    return mesh


def _gutter(free: list, s: Settings) -> trimesh.Trimesh | None:
    """An open half-round channel along the horizontal eaves, mitred at the corners, just below the roof edge; square
    round an outline whose edges are too short for that."""
    w, t, h = s.roof_gutter_w_mm, s.roof_gutter_wall_mm, s.roof_gutter_h_mm
    mitre = {"join_style": "mitre", "mitre_limit": s.roof_mitre_limit}
    eaves: dict[float, list] = {}
    for p, q in free:
        if abs(p[2] - q[2]) < s.tolerance_mm and math.dist(p[:2], q[:2]) > s.tolerance_mm:
            eaves.setdefault(round(p[2], 3), []).append(LineString([p[:2], q[:2]]))
    solids = []
    for z, lines in eaves.items():
        merged = linemerge(lines) if len(lines) > 1 else lines[0]
        for chain in getattr(merged, "geoms", [merged]):
            top, arc = z - s.roof_gutter_drop_mm, np.linspace(math.pi, 0, s.roof_gutter_facets + 1)
            bowl = lambda d, a: np.column_stack([w / 2 + (w / 2 - d) * np.cos(a), top - (h - d) * np.sin(a)])  # noqa: B023
            if (channel := _sweep(chain, np.vstack([bowl(0, arc), bowl(t, arc[::-1])]))) is not None:
                solids.append(channel)
                continue
            if chain.is_ring:
                strip = Polygon(chain).buffer(w, **mitre).difference(Polygon(chain))
            else:
                strip = chain.buffer(-w, cap_style="flat", single_sided=True, **mitre)
            rim = strip.difference(strip.buffer(-t, **mitre))
            for g, z0, z1 in ((strip, top - h, top - h + t), (rim, top - h + t, top)):
                solids += [_prism(p, lambda x, y, z0=z0: z0, lambda x, y, z1=z1: z1) for p in _polys(g)]
    return trimesh.util.concatenate(solids) if solids else None


def _between(poly: Polygon, z0: float, top) -> trimesh.Trimesh | None:
    """Solid over a simple polygon from the plane z = z0 up to z = top(x, y); parts where both are
    equal collapse (their triangles are dropped)."""
    ring = list(orient(poly, 1.0).exterior.coords)[:-1]
    tris = []
    for i, j, k in _triangulate(ring):
        tris.append(np.array([(*ring[i], top(*ring[i])), (*ring[j], top(*ring[j])), (*ring[k], top(*ring[k]))]))
        tris.append(np.array([(*ring[i], z0), (*ring[k], z0), (*ring[j], z0)]))
    for i, a in enumerate(ring):
        b = ring[(i + 1) % len(ring)]
        ta, tb = top(*a), top(*b)
        bi, bj, tj, ti = (*a, z0), (*b, z0), (*b, tb), (*a, ta)
        tris += [np.array([bi, bj, tj]), np.array([bi, tj, ti])]
    tris = [t for t in tris if len({tuple(np.round(p, 6)) for p in t}) == 3]
    return _mesh(tris)


def _flat(r: Roof, z0: float, s: Settings, notes: list) -> dict[str, trimesh.Trimesh]:
    shape = Polygon(r.polygon, r.holes)
    if not shape.is_valid:  # only reachable for a fallback over an invalid outline: keep every lobe
        shape = make_valid(shape)
        notes.append(("roof_outline_repaired", "the roof outline was not a valid polygon; it was repaired and every part kept"))
    pieces = [g for g in getattr(shape, "geoms", [shape]) if isinstance(g, Polygon) and g.area > s.tolerance_mm]
    thick = r.thickness.value if r.thickness else s.roof_thickness_mm
    ph = r.parapet_height.value if r.parapet_height else 0.0
    top = z0 + thick
    pt, co, ch = s.roof_parapet_thickness_mm, s.roof_coping_overhang_mm, min(s.roof_coping_mm, ph)
    mitre = {"join_style": "mitre", "mitre_limit": s.roof_mitre_limit}
    solids: dict[str, list] = {"surface": [], "parapet": [], "coping": []}
    band = s.roof_band_mm if r.kind == "flat" else 0.0  # the slab edge shows as a drip course under the parapet
    opening = Polygon(r.deck_opening) if r.deck_opening else Polygon()  # a terrace's stairwell
    gap = Polygon(r.gap) if r.gap else Polygon()  # a terrace's doorway
    if r.cabin:  # its walls replace the parapet and coping where it stands on the roof edge
        hut = Polygon(r.cabin.polygon)
        lip = unary_union([LineString(e).buffer(co + 1, cap_style="flat") for e in _edges(hut.exterior)])
        gap = unary_union([gap, hut.buffer(s.facade_skin_mm, **mitre), lip.difference(shape)])
    for poly in pieces:
        face = poly.buffer(s.facade_skin_mm, **mitre)  # flush with the finish of the wall below
        ring = face.difference(poly.buffer(-pt, **mitre)).difference(gap)
        cope = poly.buffer(co, **mitre).difference(poly.buffer(-(pt + co), **mitre)).difference(gap)
        # hides the edge of the slab
        collar = (poly.buffer(s.facade_skin_mm + band, **mitre).difference(gap) if band else face).difference(poly)
        for name, g, z, h in (("surface", poly.difference(opening), z0, thick), ("parapet", collar, z0, thick),
                              ("parapet", ring, top, ph - ch), ("coping", cope, top + ph - ch, ch)):
            if name != "surface" and ph <= 0:
                continue
            for p in _polys(g):
                if h > 0:
                    m = trimesh.creation.extrude_polygon(orient(p, 1.0), h)
                    m.apply_translation((0, 0, z))
                    solids[name].append(m)
    out = {k: trimesh.util.concatenate(v) for k, v in solids.items() if v}
    return out | _cabin(r, top, s) if r.cabin else out


def _cabin(r: Roof, top: float, s: Settings) -> dict[str, trimesh.Trimesh]:
    c = r.cabin
    mitre = {"join_style": "mitre", "mitre_limit": s.roof_mitre_limit}
    walls = Polygon(c.polygon).buffer(s.facade_skin_mm, **mitre).difference(Polygon(c.inside))
    a, b, b2, a2 = (np.array(p, dtype=float) for p in c.door)  # a-b on the inside face, a2-b2 on the outside
    deep, h, dh = float(np.linalg.norm(a2 - a)), c.height.value, c.door_height.value
    across = lambda d0, d1: Polygon([a + (a2 - a) * d0 / deep, b + (b2 - b) * d0 / deep, b + (b2 - b) * d1 / deep, a + (a2 - a) * d1 / deep])
    doorway = across(-s.facade_skin_mm, deep + 2 * s.facade_skin_mm)
    leaf = s.cabin_leaf_mm / 2

    def up(shape, z: float, height: float) -> list:
        out = [trimesh.creation.extrude_polygon(orient(p, 1.0), height) for p in _polys(shape)]
        for m in out:
            m.apply_translation((0, 0, z))
        return out

    return {
        "cabin": trimesh.util.concatenate(up(walls.difference(doorway), top, dh) + up(walls, top + dh, h - dh)),
        "cabin_roof": trimesh.util.concatenate(up(Polygon(c.polygon).buffer(s.cabin_eave_mm, **mitre), top + h, c.roof_thickness.value)),
        "cabin_door": trimesh.util.concatenate(up(across(deep / 2 - leaf, deep / 2 + leaf), top, dh)),
    }


def _edges(line) -> list:
    """Straight (start, end) pairs of a line or a collection of lines."""
    out = []
    for g in getattr(line, "geoms", [line]):
        c = list(g.coords)
        out += list(itertools.pairwise(c)) if len(c) > 1 else []
    return out


def _guard(st: Stair, top: float, rh: float, s: Settings) -> list:
    """Both sides of an outside stair as (edges, base, top) runs: the handrail follows the nosings and
    ends level with the deck railing, half a kerb past the head so it meets the doorway posts."""
    xs, ys = zip(*turned(st.polygon, -st.turn), strict=True)  # the flight's own frame
    horizontal, sign = st.direction[1] == "x", 1 if st.direction[0] == "+" else -1
    lo, hi = (min(xs), max(xs)) if horizontal else (min(ys), max(ys))
    sides = (min(ys), max(ys)) if horizontal else (min(xs), max(xs))
    start, g, riser, n = (lo if sign > 0 else hi), st.tread_depth.value, st.riser_height.value, st.riser_count
    zf, run = top - st.total_rise.value, (n - 1) * g
    ext = s.roof_parapet_thickness_mm / 2
    base = lambda t: top if t >= run else zf + riser * min(max(math.ceil(t / g), 1), n - 1)
    high = lambda t: top + rh if t >= run else zf + riser * (1 + t / g) + rh
    runs = []
    for c in sides:
        a, b = (start, c), (start + sign * (run + ext), c)
        e = (a, b) if horizontal else ((a[1], a[0]), (b[1], b[0]))
        runs.append(([tuple(turned(e, st.turn))], base, high))
    return runs


def _railings(r: Roof, z0: float, s: Settings, notes: list) -> dict[str, trimesh.Trimesh]:
    thick = r.thickness.value if r.thickness else s.roof_thickness_mm
    ph = r.parapet_height.value if r.parapet_height else 0.0
    top, rh = z0 + thick, r.railing_height.value if r.railing_height else s.terrace_railing_mm
    if rh <= ph:
        notes.append(("terrace_railing_low", f"the railing height {rh:g} mm is not above the kerb ({ph:g} mm); no railing built"))
        return {}
    deck = Polygon(r.polygon, r.holes)
    if not deck.is_valid:
        deck = make_valid(deck)
    gap = Polygon(r.gap) if r.gap else Polygon()
    mitre = {"join_style": "mitre", "mitre_limit": s.roof_mitre_limit}
    runs = []
    for g in getattr(deck, "geoms", [deck]):
        if isinstance(g, Polygon) and g.area > s.tolerance_mm:
            inner = g.buffer(-s.roof_parapet_thickness_mm / 2, **mitre)  # centre line of the kerb
            for p in getattr(inner, "geoms", [inner]):
                for line in (p.exterior, *p.interiors):
                    runs.append((_edges(line.difference(gap)), lambda t: top + ph, lambda t: top + rh))
    if r.deck_opening:  # round a stairwell, on the deck, just outside the opening
        ring = Polygon(r.deck_opening).buffer(s.terrace_post_mm / 2 + s.tolerance_mm, **mitre).exterior
        runs.append((_edges(ring.difference(gap)), lambda t: top, lambda t: top + rh))
    if r.access is not None and r.access_kind == "inferred":
        runs += _guard(r.access, top, rh, s)
    bays = sum(max(1, math.ceil(math.dist(a, b) / s.terrace_post_pitch_mm)) for edges, _, _ in runs for a, b in edges)
    if bays > s.terrace_max_bays:
        notes.append(("terrace_railing_too_long", f"the railing would need {bays} bays, limit {s.terrace_max_bays}; no railing built"))
        return {}
    parts: dict[str, list] = {}
    for edges, base, high in runs:
        for k, m in railing(edges, base, high, s).items():
            parts.setdefault(k, []).append(m)
    return {k: trimesh.util.concatenate(v) for k, v in parts.items()}


def _hip(r: Roof, z0: float, tan: float, o: float, v: float, et: float, s: Settings, notes: list):
    sk = straight_skeleton(skeleton_ring(r.polygon, o, s), s.tolerance_mm, s.roof_skeleton_max_events, s.roof_skeleton_max_queue)  # SkeletonError: the caller builds a flat roof
    zq = z0 + et - o * tan  # sheet top at the eave edge
    xyz = np.array([(x, y, zq + t * tan) for x, y, t in sk.nodes])
    faces = [xyz[c] for c in sk.faces]
    return faces, [(xyz[a], xyz[b], ea, eb) for a, b, ea, eb in sk.arcs], []


def _gable(r: Roof, z0: float, tan: float, o: float, v: float, et: float, s: Settings, notes: list):
    f = oriented_frame(r.polygon)
    big_a, big_b = f.hl + v, f.hw + o
    zq, zr = z0 + et - o * tan, z0 + et + f.hw * tan
    pt = lambda a, b, z: (*f.at(a, b), z)
    faces = [
        np.array([pt(-big_a, -big_b, zq), pt(big_a, -big_b, zq), pt(big_a, 0, zr), pt(-big_a, 0, zr)]),
        np.array([pt(-big_a, 0, zr), pt(big_a, 0, zr), pt(big_a, big_b, zq), pt(-big_a, big_b, zq)]),
    ]
    arcs = [(np.array(pt(-big_a, 0, zr)), np.array(pt(big_a, 0, zr)), 0, 1)]
    walls = []
    gt, face = min(s.roof_gable_wall_mm, f.hl), f.hl + min(s.facade_skin_mm, v)  # flush with the finish of the wall below
    for sign in (1, -1):  # the end walls rise to the ridge: a triangle under the sheet
        vs = [pt(sign * a, b, z) for a in (face, f.hl - gt) for b, z in ((-f.hw, z0), (f.hw, z0), (0, z0 + f.hw * tan))]
        walls.append(_solid(vs, [(0, 1, 2), (3, 4, 5), (0, 1, 4), (0, 4, 3), (1, 2, 5), (1, 5, 4), (0, 2, 5), (0, 5, 3)]))
    return faces, arcs, walls


def _shed(r: Roof, z0: float, tan: float, o: float, v: float, et: float, s: Settings, notes: list):
    f = oriented_frame(r.polygon)
    pts = r.polygon
    if len(pts) > s.roof_skeleton_max_vertices:  # ear clipping is cubic: the same cap and simplify step as a hip roof
        simp = list(Polygon(pts).simplify(s.roof_simplify_mm).exterior.coords)[:-1]
        if len(simp) >= 3:  # the planner sends a collapsing outline to a flat roof; a direct caller keeps its own
            pts = simp
    if pts is not r.polygon:
        notes.append(("roof_shed_simplified", f"the outline has {len(r.polygon)} vertices; the shed roof is built on a simplified outline of {len(pts)} (within {s.roof_simplify_mm:g} mm)"))
    dx, dy = (math.cos(math.radians(r.rise_deg)), math.sin(math.radians(r.rise_deg))) if r.rise_deg is not None \
        else rise_direction(f)
    s_of = lambda x, y: dx * x + dy * y
    s_min = min(s_of(*p) for p in pts)
    under = lambda x, y: z0 + tan * (s_of(x, y) - s_min)
    if rect_like(f, s):  # low edge gets the eave, the other three the verge
        us = [dy * x - dx * y for x, y in pts]  # along the low edge (u' = (dy, -dx))
        lo, hi = min(us), max(us)
        bs = [s_of(*p) for p in pts]
        corners = [(lo - v, s_min - o), (hi + v, s_min - o), (hi + v, max(bs) + v), (lo - v, max(bs) + v)]
        ring = [(dy * a + dx * b, -dx * a + dy * b) for a, b in corners]
    else:
        ring = eave_ring(pts, o, s)
        if ring is None:
            notes.append(("roof_overhang_closed", "the overhang closes a notch of the outline; the shed roof has no overhang"))
            ring = list(pts)
    ring = list(orient(Polygon(ring), 1.0).exterior.coords)[:-1]
    face = np.array([(x, y, under(x, y) + et) for x, y in ring])
    # wall under the sheet: the strips along the edges that stand above the wall tops, one solid per piece
    poly, gt, strips = Polygon(pts), s.roof_gable_wall_mm, []
    for a, b in zip(pts, pts[1:] + pts[:1], strict=True):
        if max(s_of(*a), s_of(*b)) > s_min + s.tolerance_mm:
            strips.append(LineString([a, b]).buffer(gt * (1 if Polygon(pts).exterior.is_ccw else -1),
                                                    cap_style="flat", single_sided=True))
    walls = []
    if strips:
        big = 10 * max(poly.bounds[2] - poly.bounds[0], poly.bounds[3] - poly.bounds[1]) + 1e6
        p0 = (dx * (s_min - s.tolerance_mm), dy * (s_min - s.tolerance_mm))  # not above s_min: a cut there leaves a sliver face that opens the wall
        half = Polygon([(p0[0] - big * dy, p0[1] + big * dx), (p0[0] + big * dy, p0[1] - big * dx),
                        (p0[0] + big * dy + big * dx, p0[1] - big * dx + big * dy),
                        (p0[0] - big * dy + big * dx, p0[1] + big * dx + big * dy)])
        band = unary_union(strips).intersection(poly).intersection(half)
        # shortcut: a band that closes into a ring (holes) is filled solid; only odd outlines do that
        for piece in getattr(band, "geoms", [band]):
            if isinstance(piece, Polygon) and piece.area > s.tolerance_mm ** 2 and (m := _between(Polygon(piece.exterior), z0, under)):
                walls.append(m)
    return [face], [], walls


def build_roof_parts(r: Roof, s: Settings = DEFAULTS, notes: list | None = None) -> dict[str, trimesh.Trimesh]:
    """Part name -> mesh (see module doc); empty without a base elevation (no wall height). Anything that
    had to be repaired or left out is appended to `notes` as (issue code, message); a pitched roof whose
    skeleton cannot be built becomes a flat roof with a parapet, never an error. Built once per roof and
    settings (the reader, GLB and IFC share it); callers get their own copies of the meshes."""
    parts, found = _build_cached(r.model_dump_json(), s)
    if notes is not None:
        notes.extend(found)
    return {k: m.copy() for k, m in parts.items()}


@lru_cache(maxsize=32)
def _build_cached(roof_json: str, s: Settings) -> tuple[dict[str, trimesh.Trimesh], list]:
    r, notes = Roof.model_validate_json(roof_json), []
    return _build(r, s, notes), notes


def _build(r: Roof, s: Settings, notes: list) -> dict[str, trimesh.Trimesh]:
    if r.base_elevation is None:
        return {}
    z0 = r.base_elevation.value
    if r.kind in FLAT_ROOFS:
        parts = _flat(r, z0, s, notes)
        return {**parts, **_railings(r, z0, s, notes)} if r.kind == "terrace" else parts
    tan = math.tan(math.radians(r.pitch.value))
    o = r.overhang.value if r.overhang else 0.0
    v = r.verge_overhang.value if r.verge_overhang else o
    et = r.edge_thickness.value if r.edge_thickness else s.roof_edge_mm
    try:
        faces, arcs, walls = {"hip": _hip, "gable": _gable, "shed": _shed}[r.kind](r, z0, tan, o, v, et, s, notes)
    except SkeletonError as e:
        notes.append((e.code, f"no {r.kind} roof could be built ({e}); built as a flat roof instead"))
        flat = r.model_copy(update={"kind": "flat", "thickness": Measured(value=s.roof_thickness_mm, source="defaulted"),
                                    "parapet_height": Measured(value=s.roof_parapet_mm, source="defaulted")})
        return _flat(flat, z0, s, notes)
    parts, free = _sheet(faces, et)
    if (ridge := _caps(faces, arcs, r.covering, s, notes)) is not None:
        parts["ridge"] = ridge
    if walls:
        parts["gable_wall"] = trimesh.util.concatenate(walls)
    if s.roof_gutter:
        parts["gutter"] = _gutter(free, s)
    return {k: m for k, m in parts.items() if m is not None}


__all__ = ["Frame", "SkeletonError", "build_roof_parts"]
