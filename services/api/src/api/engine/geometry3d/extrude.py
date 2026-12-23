"""Canonical floor -> triangle meshes, one per element.

Output stays in plan space: millimetres, X/Y = plan, Z up, Z=0 at datum.
The swap to glTF Y-up (ADR-001) belongs to the exporter, not here.
"""

import math

import numpy as np
import trimesh
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from api.engine.canonical.model import Balcony, Floor, Opening, Roof, Wall, _axis
from api.engine.geometry2d.stairs import turned
from api.engine.geometry3d.roof_parts import build_roof_parts


def _height(w: Wall) -> float:
    if w.height is None:  # reader already raised a blocking issue for this
        raise ValueError(f"{w.id} has no height; cannot extrude")
    return w.height.value


def _prism(footprint: Polygon, z0: float, height: float) -> trimesh.Trimesh:
    mesh = trimesh.creation.extrude_polygon(footprint, height)
    mesh.apply_translation((0, 0, z0))
    return mesh


def _flat(polygon: Polygon, z: float, up: bool = True) -> trimesh.Trimesh:
    # no slab thickness in the canonical model -> zero-thickness surface
    v2, faces = trimesh.creation.triangulate_polygon(orient(polygon, 1.0))
    v3 = np.column_stack([v2, np.full(len(v2), z)])
    return trimesh.Trimesh(v3, faces if up else faces[:, ::-1], process=True)


def _wall_with_openings(
    w: Wall, openings: list[Opening], z0: float, height: float, lift: float = 0.0
) -> trimesh.Trimesh:
    """Elevation profile (u along centreline, v up) minus apertures, extruded
    through the full thickness, then placed on the centreline: one closed mesh. The wall starts at
    the structural base `z0`; apertures are measured from the finished floor, `lift` higher."""
    start, end = np.array(w.centreline.start), np.array(w.centreline.end)
    length = float(np.linalg.norm(end - start))
    d = (end - start) / length
    holes = []
    for o in openings:  # u from the span itself, so exact even if start > end
        us = sorted(
            float(np.dot(np.array(p) - start, d)) for p in (o.span.start, o.span.end)
        )
        top = lift + o.sill_height.value + o.height.value
        holes.append(box(us[0], lift + o.sill_height.value, us[1], top))
    profile = box(0, 0, length, height).difference(unary_union(holes))
    # a full-height aperture splits the wall into separate closed pieces
    parts = getattr(profile, "geoms", [profile])
    t = w.thickness.value
    mesh = trimesh.util.concatenate(
        [trimesh.creation.extrude_polygon(p, t) for p in parts]
    )
    # local (u, v, w) -> plan; n = (dy, -dx) makes det = +1, so winding survives
    nx, ny = d[1], -d[0]
    sx, sy = start - np.array([nx, ny]) * t / 2
    mesh.apply_transform(
        [[d[0], 0, nx, sx], [d[1], 0, ny, sy], [0, 1, 0, z0], [0, 0, 0, 1]]
    )
    return mesh


def _slab_box(axis: int, a0, a1, n0, n1, z0, z1) -> trimesh.Trimesh:
    """Box from along-wall range [a0, a1], across-wall range [n0, n1] and height range [z0, z1]."""
    lo = (a0, n0, z0) if axis == 0 else (n0, a0, z0)
    hi = (a1, n1, z1) if axis == 0 else (n1, a1, z1)
    return trimesh.creation.box(bounds=[lo, hi])


def panels(o: Opening) -> dict[str, tuple[float, float]]:
    """The panel(s) of an opening with a detail: name -> its two ends in mm from the span's lower end. A double door has
    its `leaf` at the hinge and a `leaf-2` at the other end."""
    fw, (s, e) = o.detail.frame_width.value, (o.span.start, o.span.end)
    lo, hi = fw, math.dist(s, e) - fw
    if not (o.swing and o.swing.second_leaf):
        return {o.detail.panel: (lo, hi)}
    axis = _axis(o.span)
    low = (o.swing.hinge == "start") == (axis is None or s[axis] <= e[axis])  # the hinge is at the lower end
    cut = lo + (hi - lo) * (1 - o.swing.second_leaf if low else o.swing.second_leaf)
    return {"leaf": (lo, cut) if low else (cut, hi), "leaf-2": (cut, hi) if low else (lo, cut)}


def build_opening_parts(
    floor: Floor, insets: dict[str, tuple[float, int]] | None = None
) -> dict[str, tuple[str, Opening, trimesh.Trimesh]]:
    """Medium detail per opening with a `detail`: `<id>-frame` and `<id>-leaf` (+ `-leaf-2`) / `<id>-glass`
    (id -> (part, opening, mesh)). The panel is drawn closed, centred in the wall. `insets` (facade:
    opening id -> (depth, +1/-1 = outward is the +/- across-wall direction)) sets that opening's frame
    and panel back from the exterior face by `depth`, flush with the interior face."""
    walls = {w.id: w for w in floor.walls}
    out = {}
    for o in floor.openings:
        d = o.detail
        if d is None:
            continue
        axis = _axis(o.span)
        if axis is None:  # diagonal host: build in the wall's own frame (u along, n across), then place it
            a0, a1, c = 0.0, math.dist(o.span.start, o.span.end), 0.0
            sx, sy = o.span.start
            ux, uy = (o.span.end[0] - sx) / a1, (o.span.end[1] - sy) / a1
            place = np.array([[ux, -uy, 0, sx], [uy, ux, 0, sy], [0, 0, 1, 0], [0, 0, 0, 1]])
        else:
            a0, a1 = sorted((o.span.start[axis], o.span.end[axis]))
            c = o.span.start[1 - axis]
            place = None
        t, fw, pt = walls[o.wall_id].thickness.value, d.frame_width.value, d.panel_thickness.value
        if insets and o.id in insets:
            depth, sign = insets[o.id]
            t, c = t - depth, c - sign * depth / 2
        s = floor.finished_level_mm + o.sill_height.value
        top = s + o.height.value
        door = d.panel == "leaf"

        def box(x0, x1, z0, z1, depth=t, axis=axis, c=c, place=place):
            if place is None:
                return _slab_box(axis, x0, x1, c - depth / 2, c + depth / 2, z0, z1)
            m = trimesh.creation.box(bounds=[(x0, c - depth / 2, z0), (x1, c + depth / 2, z1)])
            m.apply_transform(place)
            return m

        frame = [box(a0, a0 + fw, s, top), box(a1 - fw, a1, s, top),
                 box(a0 + fw, a1 - fw, top - fw, top)]
        if not door:
            frame.append(box(a0 + fw, a1 - fw, s, s + fw))
        out[f"{o.id}-frame"] = ("frame", o, trimesh.util.concatenate(frame))
        for name, (x0, x1) in panels(o).items():
            out[f"{o.id}-{name}"] = (d.panel, o, box(a0 + x0, a0 + x1, s if door else s + fw, top - fw, pt))
    return out


def build_balcony_railings(floor: Floor) -> dict[str, tuple[Balcony, trimesh.Trimesh]]:
    """`<balcony id>-railing`: one box per free edge, `railing_height` tall from the floor
    elevation, `railing_thickness` wide centred on the edge (flat caps, like walls)."""
    out = {}
    for b in floor.balconies:
        if not b.railings or b.railing_height is None or b.railing_thickness is None:
            continue
        parts = [
            _prism(
                LineString([r.start, r.end]).buffer(b.railing_thickness.value / 2, cap_style="flat"),
                floor.finished_level_mm, b.railing_height.value,
            )
            for r in b.railings
        ]
        out[f"{b.id}-railing"] = (b, trimesh.util.concatenate(parts))
    return out


def _flight_frame(polygon, direction, turn=0.0):
    """(axis, bottom coordinate, sign, n0, n1, length): the flight along its direction, in its own frame."""
    polygon = turned(polygon, -turn)
    xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
    axis, sign = (0 if direction[1] == "x" else 1), (1 if direction[0] == "+" else -1)
    lo, hi = (min(xs), max(xs)) if axis == 0 else (min(ys), max(ys))
    n0, n1 = (min(ys), max(ys)) if axis == 0 else (min(xs), max(xs))
    return axis, (lo if sign > 0 else hi), sign, n0, n1, hi - lo


def _turn_mesh(mesh: trimesh.Trimesh, turn: float) -> trimesh.Trimesh:
    """From the flight's own frame into the plan."""
    if turn:
        mesh.apply_transform(trimesh.transformations.rotation_matrix(math.radians(turn), (0, 0, 1)))
    return mesh


def build_stair(s, z0: float) -> trimesh.Trimesh | None:
    """Solid steps: block k (1..n-1) spans its tread and rises k risers above the floor."""
    if s.riser_count is None:
        return None
    axis, bottom, sign, n0, n1, _ = _flight_frame(s.polygon, s.direction, s.turn)
    g, r = s.tread_depth.value, s.riser_height.value
    blocks = []
    for k in range(1, s.riser_count):
        a, b = sorted((bottom + sign * (k - 1) * g, bottom + sign * k * g))
        blocks.append(_slab_box(axis, a, b, n0, n1, z0, z0 + k * r))
    return _turn_mesh(trimesh.util.concatenate(blocks), s.turn)


def build_ramp(r, z0: float) -> trimesh.Trimesh | None:
    """Inclined slab: top from the floor (bottom end) up by `rise`, `thickness` thick vertically."""
    if r.rise is None or r.thickness is None or r.direction is None:
        return None
    axis, bottom, sign, n0, n1, length = _flight_frame(r.polygon, r.direction, r.turn)
    t = r.thickness.value
    a0, a1 = sorted((bottom, bottom + sign * length))
    mesh = _slab_box(axis, a0, a1, n0, n1, z0 - t, z0)  # flat slab, then shear z by the slope
    k = sign * r.rise.value / length  # dz per mm along the plan axis; det = 1, winding survives
    row = [0.0, 0.0, 1.0, -k * bottom]
    row[axis] = k
    mesh.apply_transform([[1, 0, 0, 0], [0, 1, 0, 0], row, [0, 0, 0, 1]])
    return _turn_mesh(mesh, r.turn)


def build_roof_extras(floor: Floor) -> dict[str, tuple[str, Roof, trimesh.Trimesh]]:
    """`<roof id>-<part>` -> (part, roof, mesh) for every part but the surface (which is the roof's own node)."""
    return {
        f"{r.id}-{name}": (name, r, mesh)
        for r in floor.roofs
        for name, mesh in build_roof_parts(r).items()
        if name != "surface"
    }


def build_meshes(floor: Floor) -> dict[str, trimesh.Trimesh]:
    """Element id -> mesh for every wall, junction, floor boundary, slab and ceiling."""
    base = floor.elevation.value  # structural base: walls and slab start here (the grid)
    z0 = floor.finished_level_mm  # finished floor: the walked surface; everything else stands on it
    lift = z0 - base  # slab thickness, 0 without a slab
    heights = {w.id: _height(w) for w in floor.walls}
    hosted: dict[str, list[Opening]] = {}
    for o in floor.openings:
        hosted.setdefault(o.wall_id, []).append(o)
    meshes = {}
    for w in floor.walls:
        if w.id in hosted:
            meshes[w.id] = _wall_with_openings(w, hosted[w.id], base, heights[w.id] + lift, lift)
            continue
        # unchanged path: walls without openings stay byte-identical to pre-T12
        line = LineString([w.centreline.start, w.centreline.end])
        rect = line.buffer(w.thickness.value / 2, cap_style="flat")
        meshes[w.id] = _prism(rect, base, heights[w.id] + lift)
    for j in floor.junctions:
        # corner fill must reach the tallest wall it joins, else a notch shows
        meshes[j.id] = _prism(
            Polygon(j.polygon), base, max(heights[i] for i in j.wall_ids) + lift
        )
    for b in floor.boundaries:
        meshes[b.id] = _flat(Polygon(b.polygon, b.holes), z0)
    for st in floor.stairs:  # without direction or heights: reported by the reader, no mesh
        if (m := build_stair(st, z0)) is not None:
            meshes[st.id] = m
    for rp in floor.ramps:
        if (m := build_ramp(rp, z0)) is not None:
            meshes[rp.id] = m
    for rf in floor.roofs:  # no base elevation (no wall height): recorded, not built
        if (m := build_roof_parts(rf).get("surface")) is not None:
            meshes[rf.id] = m
    for col in floor.columns:
        if col.height is None:  # ceiling height missing: blocking, nothing is exported
            continue
        foot = (Polygon(col.polygon) if col.polygon
                else Point(col.centre).buffer(col.radius.value, quad_segs=16))
        meshes[col.id] = _prism(foot, z0, col.height.value)
    for bal in floor.balconies:
        t = bal.thickness.value if bal.thickness else 0.0
        meshes[bal.id] = (_prism(Polygon(bal.polygon), z0 - t, t) if t
                          else _flat(Polygon(bal.polygon), z0))
    for sl in floor.slabs:
        t = sl.thickness.value
        m = _prism(Polygon(sl.polygon, sl.holes), z0 - t, t)
        # the top face is the floor boundary's surface: drop it here (open top) so the two
        # coplanar faces do not z-fight; boundary + slab together are the closed solid
        top = (m.face_normals[:, 2] > 0.5) & (m.triangles_center[:, 2] > z0 - 1e-6)
        m.update_faces(~top)
        m.remove_unreferenced_vertices()
        meshes[sl.id] = m
    for c in floor.ceilings:  # underside faces down so it shows from inside
        meshes[c.id] = _flat(Polygon(c.polygon, c.holes), c.elevation.value, up=False)
    return meshes
