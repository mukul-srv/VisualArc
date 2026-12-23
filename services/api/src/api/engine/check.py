"""Model against 3D file (check 3.2): read the exported GLB bytes again and compare with the canonical model.

Every expected shape is derived here from the canonical model with shapely. The exporter's mesh builders are
not used for shape, or the check would repeat their bugs; `build_facade` and `build_roof_parts` are asked
only which decoration node names exist. A missing, unsliceable or holed mesh is a mismatch.
"""

import io
import itertools
import json
import math
import struct

import numpy as np
import shapely
import trimesh
from shapely.affinity import rotate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polygonize, unary_union

from api.engine.canonical.model import FLAT_ROOFS, Floor, Project
from api.engine.geometry3d.facade import build_facade
from api.engine.geometry3d.roof_parts import build_roof_parts
from api.engine.settings import DEFAULTS, Settings


class ModelMismatch(Exception):
    """The 3D file could not be shown to match the model. Our fault, never the drawing's."""

    message = ("The 3D model did not match the plan it was built from, so it was not saved. "
               "This is a fault on our side, not in your drawing.")

    def __init__(self, problems: list[str]):
        super().__init__(f"{self.message} First difference: {problems[0]}")
        self.problems = problems


def _union(geoms) -> shapely.Geometry:
    return unary_union(list(geoms))


class _Floor:
    """One floor's comparisons against the loaded nodes (plan mm, Z up)."""

    def __init__(self, floor: Floor, meshes: dict, prefix: str, tol: float, s: Settings, problems: list):
        self.floor, self.meshes, self.prefix, self.tol, self.s, self.problems = floor, meshes, prefix, tol, s, problems
        self.z0 = floor.finished_level_mm
        self.lift = self.z0 - floor.elevation.value

    def fail(self, el_id: str, what: str) -> None:
        self.problems.append(f"{self.prefix}{el_id}: {what}")

    def mesh(self, el_id: str) -> trimesh.Trimesh | None:
        return self.meshes.get(self.prefix + el_id)  # absence is reported by the name comparison

    def solid(self, el_id: str, m: trimesh.Trimesh) -> None:
        """No holes: every edge of a closed mesh (or of several touching ones) is used an even number of times."""
        m = m.copy()
        m.merge_vertices(merge_tex=True, merge_norm=True)
        f = m.faces
        f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
        edges = np.sort(f[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
        if (np.unique(edges, axis=0, return_counts=True)[1] % 2).any():
            self.fail(el_id, "the mesh has a hole")

    def same(self, el_id: str, want, got, what: str) -> None:
        """Two plan shapes are the same when nothing of their difference is thicker than the tolerance."""
        if not shapely.make_valid(want).symmetric_difference(shapely.make_valid(got)).buffer(-self.tol).is_empty:
            self.fail(el_id, f"{what} differs from the model")

    def span(self, el_id: str, got, want, what: str) -> None:
        if np.abs(np.subtract(got, want)).max() > self.tol:
            self.fail(el_id, f"{what} is {np.round(got, 1).tolist()}, the model says {np.round(want, 1).tolist()}")

    def footprint(self, m: trimesh.Trimesh):
        """The mesh seen from above."""
        tris = shapely.polygons(m.triangles[:, :, :2])
        return _union(tris[shapely.area(tris) > 1e-3])

    def section(self, m: trimesh.Trimesh, z: float):
        seg = trimesh.intersections.mesh_plane(m, [0, 0, 1], [0, 0, z])
        if len(seg) == 0:
            return Polygon()
        lines = shapely.linestrings(np.round(seg[:, :, :2], 2))
        return _union(polygonize(_union(lines[shapely.length(lines) > 0])))

    def flat_shape(self, el_id: str, want, z0: float, z1: float) -> None:
        """Surfaces and slabs: plan footprint and levels."""
        if (m := self.mesh(el_id)) is None:
            return
        self.same(el_id, want, self.footprint(m), "outline")
        self.span(el_id, m.bounds[:, 2], (z0, z1), "level")

    def walls(self) -> None:
        """Wall and junction sections, one inside every height band between two sills, heads or tops
        (so below, through and above every opening)."""
        fl, base = self.floor, self.floor.elevation.value
        shapes = []  # (id, footprint, top, holes as (z0, z1, shape))
        tops = {}
        for w in fl.walls:
            if w.height is None:
                continue
            a, b, t = np.array(w.centreline.start), np.array(w.centreline.end), w.thickness.value
            d = (b - a) / np.linalg.norm(b - a)
            tops[w.id] = base + w.height.value + self.lift
            holes = []
            for o in fl.openings:
                if o.wall_id == w.id:
                    u = sorted(float(np.dot(np.array(p) - a, d)) for p in (o.span.start, o.span.end))
                    cut = LineString([a + d * u[0], a + d * u[1]]).buffer(t, cap_style="flat")
                    low = self.z0 + o.sill_height.value
                    holes.append((low, low + o.height.value, cut))
            shapes.append((w.id, LineString([a, b]).buffer(t / 2, cap_style="flat"), tops[w.id], holes))
        for j in fl.junctions:
            joined = [tops[i] for i in j.wall_ids if i in tops]
            if joined:
                shapes.append((j.id, Polygon(j.polygon), max(joined), []))
        for el_id, shape, top, holes in shapes:
            if (m := self.mesh(el_id)) is None:
                continue
            self.solid(el_id, m)
            self.span(el_id, m.bounds[:, 2], (base, top), "height range")
            x0, y0, x1, y1 = shape.bounds
            self.span(el_id, m.bounds[:, :2].ravel(), (x0, y0, x1, y1), "plan extent")
            cuts = sorted({base, top, *(z for h in holes for z in h[:2] if base < z < top)})
            for lo, hi in itertools.pairwise(cuts):
                if hi - lo <= 2 * self.tol:
                    continue
                z = (lo + hi) / 2 + self.tol / 7  # off any vertex that happens to sit mid-band
                want = shape.difference(_union(c for s0, s1, c in holes if s0 < z < s1))
                got = self.section(m, z)
                if got.is_empty and not want.is_empty:  # even a sliver must slice
                    self.fail(el_id, f"cannot be sliced at {z:.0f} mm")
                self.same(el_id, want, got, f"section at {z:.0f} mm")

    def surfaces(self) -> None:
        fl, z0 = self.floor, self.z0
        for b in fl.boundaries:
            self.flat_shape(b.id, Polygon(b.polygon, b.holes), z0, z0)
        for c in fl.ceilings:
            self.flat_shape(c.id, Polygon(c.polygon, c.holes), c.elevation.value, c.elevation.value)
        for sl in fl.slabs:
            self.flat_shape(sl.id, Polygon(sl.polygon, sl.holes), z0 - sl.thickness.value, z0)
        for bal in fl.balconies:
            t = bal.thickness.value if bal.thickness else 0.0
            self.flat_shape(bal.id, Polygon(bal.polygon), z0 - t, z0)
            if t and (m := self.mesh(bal.id)) is not None:
                self.solid(bal.id, m)
            rid = f"{bal.id}-railing"
            if bal.railings and bal.railing_height and bal.railing_thickness and (m := self.mesh(rid)) is not None:
                half = bal.railing_thickness.value / 2
                self.solid(rid, m)
                self.flat_shape(rid, _union(LineString([r.start, r.end]).buffer(half, cap_style="flat")
                                            for r in bal.railings), z0, z0 + bal.railing_height.value)
        for col in fl.columns:
            if col.height is not None and (m := self.mesh(col.id)) is not None:
                shape = (Polygon(col.polygon) if col.polygon
                         else Point(col.centre).buffer(col.radius.value, quad_segs=16))
                self.solid(col.id, m)
                self.flat_shape(col.id, shape, z0, z0 + col.height.value)

    def flights(self) -> None:
        fl, z0 = self.floor, self.z0
        for st in fl.stairs:
            if st.riser_count is None or (m := self.mesh(st.id)) is None:
                continue
            axis, sign = 0 if st.direction[1] == "x" else 1, 1 if st.direction[0] == "+" else -1
            bx = rotate(Polygon(st.polygon), -st.turn, origin=(0, 0)).bounds  # the flight's own frame
            bottom = bx[axis] if sign > 0 else bx[axis + 2]
            g, r, n = st.tread_depth.value, st.riser_height.value, st.riser_count

            def strip(a, b, axis=axis, sign=sign, bottom=bottom, bx=bx, turn=st.turn):
                lo, hi = sorted((bottom + sign * a, bottom + sign * b))
                own = box(lo, bx[1], hi, bx[3]) if axis == 0 else box(bx[0], lo, bx[2], hi)
                return rotate(own, turn, origin=(0, 0))

            self.solid(st.id, m)
            self.flat_shape(st.id, strip(0, (n - 1) * g), z0, z0 + (n - 1) * r)
            for k in range(1, n):  # halfway up each riser only that step and the higher ones exist
                self.same(st.id, strip((k - 1) * g, (n - 1) * g), self.section(m, z0 + (k - 0.5) * r), f"step {k}")
        for rp in fl.ramps:
            if rp.rise is None or rp.thickness is None or rp.direction is None or (m := self.mesh(rp.id)) is None:
                continue
            axis, sign = 0 if rp.direction[1] == "x" else 1, 1 if rp.direction[0] == "+" else -1
            bx = rotate(Polygon(rp.polygon), -rp.turn, origin=(0, 0)).bounds
            bottom, length = bx[axis] if sign > 0 else bx[axis + 2], bx[axis + 2] - bx[axis]
            self.solid(rp.id, m)
            self.same(rp.id, rotate(box(*bx), rp.turn, origin=(0, 0)), self.footprint(m), "outline")
            v, turn = m.vertices, math.radians(rp.turn)
            along = v[:, axis] * math.cos(turn) + v[:, 1 - axis] * math.sin(turn) * (1 if axis == 0 else -1)
            above = v[:, 2] - (z0 + rp.rise.value * sign * (along - bottom) / length)  # 0 top, -t underside
            if np.minimum(np.abs(above), np.abs(above + rp.thickness.value)).max() > self.tol:
                self.fail(rp.id, "slope differs from the model")
            self.span(rp.id, m.bounds[:, 2], (z0 - rp.thickness.value, z0 + rp.rise.value), "level")

    def roofs(self) -> None:
        for r in self.floor.roofs:
            if r.base_elevation is None or (m := self.mesh(r.id)) is None:
                continue
            z0, outline = r.base_elevation.value, shapely.make_valid(Polygon(r.polygon, r.holes))
            if r.kind in FLAT_ROOFS:
                thick = r.thickness.value if r.thickness else self.s.roof_thickness_mm
                if r.deck_opening:
                    outline = outline.difference(Polygon(r.deck_opening))
                self.flat_shape(r.id, outline, z0, z0 + thick)
                ph = r.parapet_height.value if r.parapet_height else 0.0
                if ph > 0 and (cope := self.mesh(f"{r.id}-coping")) is not None:
                    self.span(r.id, cope.bounds[1, 2], z0 + thick + ph, "parapet top")
                if r.cabin is not None:
                    if (lid := self.mesh(f"{r.id}-cabin_roof")) is not None:
                        self.span(r.id, lid.bounds[:, 2], (z0 + thick + r.cabin.height.value,
                                  z0 + thick + r.cabin.height.value + r.cabin.roof_thickness.value), "stair cabin roof")
                    if (hut := self.mesh(f"{r.id}-cabin")) is not None and self.footprint(hut).intersection(
                            Polygon(r.cabin.inside).buffer(-self.tol)).area > self.tol:
                        self.fail(r.id, "the stair cabin's walls stand in its room")
                continue
            # pitched: the sheet covers the outline, reaches at most the overhang beyond it, and its eave
            # and highest point sit where pitch, overhang and ridge height put them
            tan = math.tan(math.radians(r.pitch.value))
            o = r.overhang.value if r.overhang else 0.0
            v = r.verge_overhang.value if r.verge_overhang else o
            et = r.edge_thickness.value if r.edge_thickness else self.s.roof_edge_mm
            got, reach = self.footprint(m), max(o, v)
            if not outline.difference(got).buffer(-max(self.tol, self.s.roof_simplify_mm)).is_empty:
                self.fail(r.id, "the roof does not cover its outline")
            if not got.difference(outline.buffer(reach + self.tol, join_style="mitre",
                                                 mitre_limit=self.s.roof_mitre_limit)).buffer(-self.tol).is_empty:
                self.fail(r.id, "the roof reaches past its overhang")
            low, high = m.bounds[:, 2]
            if not z0 + et - o * tan - self.tol <= low <= z0 + et + self.tol:
                self.fail(r.id, f"eave level {low:.0f} mm differs from the model")
            if r.ridge_height is not None:
                top = z0 + et + r.ridge_height.value
                if not top - self.tol <= high <= top + (reach * tan if r.kind == "shed" else 0) + self.tol:
                    self.fail(r.id, f"top level {high:.0f} mm differs from the model ({top:.0f} mm)")

    def openings(self) -> None:
        """Frame and panel of every opening with a detail, in the opening's own frame (u along, n across)."""
        walls = {w.id: w for w in self.floor.walls}
        for o in self.floor.openings:
            d = o.detail
            if d is None:
                continue
            start = np.array(o.span.start)
            u = (np.array(o.span.end) - start) / math.dist(o.span.start, o.span.end)
            t, fw, width = walls[o.wall_id].thickness.value, d.frame_width.value, o.width.value
            s0 = self.z0 + o.sill_height.value
            top, door = s0 + o.height.value, d.panel == "leaf"
            level, sw = (s0 if door else s0 + fw, top - fw), o.swing
            panels = [(d.panel, (fw, width - fw), level)]
            if sw and sw.second_leaf:  # a double door: the second leaf at the end away from the hinge
                b = (width - 2 * fw) * sw.second_leaf
                ends = [(fw, width - fw - b), (width - fw - b, width - fw)]
                if sw.hinge == "end":
                    ends = [(width - y, width - x) for x, y in ends]
                panels = [("leaf", ends[0], level), ("leaf-2", ends[1], level)]
            for part, along, zs in (("frame", (0, width), (s0, top)), *panels):
                pid = f"{o.id}-{part}"
                if (m := self.mesh(pid)) is None:
                    continue
                self.solid(pid, m)
                rel = m.vertices[:, :2] - start
                a, n = rel @ u, rel @ np.array([-u[1], u[0]])
                self.span(pid, (a.min(), a.max()), along, "position along the wall")
                self.span(pid, m.bounds[:, 2], zs, "level")
                if max(n.max(), -n.min()) > t / 2 + self.tol:
                    self.fail(pid, "sticks out of its wall")
                if part != "frame":
                    self.span(pid, n.max() - n.min(), d.panel_thickness.value, "panel thickness")


def _expected_names(building, floor: Floor, ground: float, prefix: str, s: Settings) -> set[str]:
    ids = [w.id for w in floor.walls] + [j.id for j in floor.junctions]
    ids += [e.id for e in (*floor.boundaries, *floor.slabs, *floor.ceilings, *floor.balconies)]
    ids += [c.id for c in floor.columns if c.height is not None]
    ids += [t.id for t in floor.stairs if t.riser_count is not None]
    ids += [r.id for r in floor.ramps if r.rise is not None and r.thickness is not None and r.direction is not None]
    ids += [f"{b.id}-railing" for b in floor.balconies
            if b.railings and b.railing_height is not None and b.railing_thickness is not None]
    ids += [f"{o.id}-{p}" for o in floor.openings if o.detail is not None
            for p in ("frame", o.detail.panel, *(["leaf-2"] if o.swing and o.swing.second_leaf else []))]
    for r in floor.roofs:
        parts = build_roof_parts(r)
        ids += [r.id] if r.base_elevation is not None else []
        ids += [f"{r.id}-{name}" for name, m in parts.items() if name != "surface" and len(m.faces)]
    above = tuple(u for u in building.floors if u.elevation.value > floor.elevation.value)
    ids += [pid for pid, part in build_facade(floor, floor.elevation.value <= ground, above=above).parts.items()
            if len(part.mesh.faces)]
    return {prefix + i for i in ids}


def _load(glb: bytes) -> dict[str, trimesh.Trimesh]:
    """Node name -> mesh back in plan millimetres, Z up (the inverse of ADR-001, stated here on its own)."""
    if not json.loads(glb[20:20 + struct.unpack_from("<I", glb, 12)[0]]).get("meshes"):
        return {}
    scene = trimesh.load(io.BytesIO(glb), file_type="glb", process=False)
    out = {}
    for name in scene.graph.nodes_geometry:
        transform, geometry = scene.graph[name]
        m = scene.geometry[geometry]
        v = trimesh.transformations.transform_points(m.vertices, transform)
        out[name] = trimesh.Trimesh(np.column_stack([v[:, 0], -v[:, 2], v[:, 1]]) * 1000, m.faces, process=False)
    return out


def check_glb(project: Project, glb: bytes, s: Settings = DEFAULTS) -> list[str]:
    """Differences between the model and the GLB; empty = they match."""
    meshes = _load(glb)
    # GLB stores float32 metres: far from the origin its step exceeds the tolerance
    far = max((float(np.abs(m.vertices).max()) for m in meshes.values()), default=0.0)
    tol = max(s.check_tolerance_mm, 4 * float(np.spacing(np.float32(far / 1000))) * 1000)
    multi = sum(len(b.floors) for b in project.buildings) > 1
    problems: list[str] = []
    expected: set[str] = set()
    for building in project.buildings:
        ground = min(f.elevation.value for f in building.floors) if building.floors else 0.0
        for floor in building.floors:
            prefix = f"{floor.id}/" if multi else ""
            expected |= _expected_names(building, floor, ground, prefix, s)
            f = _Floor(floor, meshes, prefix, tol, s, problems)
            for step in (f.walls, f.surfaces, f.flights, f.roofs, f.openings):
                step()
    problems += [f"{n}: missing from the 3D file" for n in sorted(expected - set(meshes))]
    problems += [f"{n}: in the 3D file but not in the model" for n in sorted(set(meshes) - expected)]
    return problems


def verify_glb(project: Project, glb: bytes, s: Settings = DEFAULTS) -> None:
    """Raise ModelMismatch unless the check ran to the end and found no difference."""
    try:
        problems = check_glb(project, glb, s)
    except Exception as e:  # a check that cannot run proves nothing
        raise ModelMismatch([f"the check could not run ({type(e).__name__}: {e})"]) from e
    if problems:
        raise ModelMismatch(problems)
