"""Canonical project -> GLB scene + verification report.

The one place where ADR-001's conversion happens: mm -> m and
plan (x, y, z_up) -> glTF (x, z_up, -y). Each element is one node named by
its canonical id; its non-geometry fields (type, provenance, sources) ride
along as glTF mesh `extras` so the viewer can show them.
"""

import logging
import struct

import numpy as np
import trimesh

from api.engine.canonical.model import Project
from api.engine.geometry3d.extrude import (
    build_balcony_railings,
    build_meshes,
    build_opening_parts,
    build_roof_extras,
)
from api.engine.geometry3d.facade import build_facade
from api.engine.settings import DEFAULTS

# trimesh logs a traceback each time scipy is missing for vertex normals and uses its (valid, slower)
# fallback. We do not depend on scipy, so drop exactly that record.
logging.getLogger("trimesh.util").addFilter(lambda r: not str(r.msg).startswith("unable to use sparse matrix"))

# rotation part has det +1, so triangle winding (and normals) survive the swap
PLAN_MM_TO_GLTF_M = np.diag([0.001, 0.001, 0.001, 1.0]) @ np.array(
    [[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float
)


def _elements(floor):
    return [*floor.walls, *floor.junctions, *floor.boundaries, *floor.slabs, *floor.columns, *floor.balconies, *floor.stairs, *floor.ramps, *floor.roofs, *floor.ceilings]


MIN_SLOPE = 0.005  # sine: a face flatter than this has no "up the slope"


def material_key(el) -> str:
    if el.type == "wall":
        return f"wall_{el.role}" if el.role else "wall_neutral"
    if el.type == "roof" and el.kind in ("flat", "terrace"):
        return "roof_flat"
    return "wall_neutral" if el.type == "junction" else el.type


def _slope_axes(mesh: trimesh.Trimesh) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per face of a sloped sheet: along the eaves, down the slope, and whether the face slopes at all."""
    n = mesh.face_normals
    along = np.cross((0.0, 1.0, 0.0), n)  # level; seen from outside it points right
    size = np.linalg.norm(along, axis=1)
    sloped = size > MIN_SLOPE
    size = np.where(sloped, size, 1.0)[:, None]
    along = along / size
    # height over the pitch's sine is the distance down the slope, counted from one level for every face
    return along, np.array([[0.0, -1.0, 0.0]]) / size, sloped


def _ridge_axes(mesh: trimesh.Trimesh) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per face of a ridge or hip cap: along the cap (its longest edge, a cap being long and thin) and across it."""
    t = mesh.triangles
    edges = np.roll(t, -1, axis=1) - t
    size = np.linalg.norm(edges, axis=2)
    k = size.argmax(axis=1)
    rows = np.arange(len(t))
    along = edges[rows, k] / size[rows, k][:, None]
    along *= np.where(along @ (1.0, 0.01, 0.1) < 0, -1.0, 1.0)[:, None]  # one sense for both triangles of a face
    return along, np.cross(along, mesh.face_normals), np.ones(len(t), bool)


def box_uv(mesh: trimesh.Trimesh, material, axes=None) -> None:
    """Box-projected world UVs in metres (call after the mm -> m transform) and the mesh's
    material: each face projects on the axis its normal points along most, so a texture tiles at real scale. Unmerges vertices (UVs
    differ per face), so watertightness (index topology) is recorded in `metadata` first.
    `axes` (`_slope_axes`, `_ridge_axes`) lays the texture in the plane of the faces instead: tile courses run level along
    the eaves, start at the lowest one and climb the slope at their true size."""
    mesh.metadata["watertight"] = bool(mesh.is_watertight)
    if axes:
        u, v, use = axes(mesh)
    mesh.unmerge_vertices()
    axis = np.abs(mesh.face_normals).argmax(axis=1)
    p = mesh.vertices.reshape(-1, 3, 3)  # faces are now consecutive vertex triples
    pairs = np.array([[2, 1], [0, 2], [0, 1]])  # glTF (x, y up, z): X-facing -> (z, y), Y -> (x, z), Z -> (x, y)
    uv = np.take_along_axis(p, pairs[axis][:, None, :].repeat(3, 1), axis=2)
    if axes:
        low = p[:, :, 1].min() * np.array([0.0, 1.0, 0.0])
        flat = np.stack([(p * u[:, None]).sum(2), ((p - low) * v[:, None]).sum(2)], axis=2)
        uv = np.where(use[:, None, None], flat, uv)
    mesh.visual = trimesh.visual.TextureVisuals(uv=uv.reshape(-1, 2), material=material)
    mesh.vertex_normals = np.repeat(mesh.face_normals, 3, axis=0)  # = the face normal (vertices are unmerged); the exporter writes NORMAL


def build_scene(project: Project) -> trimesh.Scene:
    # Exporters (GLB, IFC, geometry3d) use DEFAULTS, not the reader's per-request settings, by design: the model carries every value they need.
    scene = trimesh.Scene()
    scene.metadata.update(
        schema_version=project.schema_version,
        project_id=project.id,
        source_file=project.source_file,
    )
    # one shared material per kind, not per mesh
    materials = {
        k: trimesh.visual.material.PBRMaterial(
            name=k,
            baseColorFactor=[*(int(h[i : i + 2], 16) for i in (1, 3, 5)), 110 if k == "opening_glass" else 255],
            roughnessFactor=r,
            metallicFactor=0.0,
            **({"alphaMode": "BLEND"} if k == "opening_glass" else {}),
        )
        for k, (h, r) in DEFAULTS.material_palette
    }
    facade_issues = []
    multi = sum(len(b.floors) for b in project.buildings) > 1
    names: set[str] = set()

    def add(mesh, el_id: str) -> None:
        """One node per element; with several floors the floor id prefixes the name (ids repeat per floor).
        The element's own id stays in its metadata (`userData.id` in the viewer)."""
        name = f"{floor.id}/{el_id}" if multi else el_id
        if name in names:  # a programming error, not user input: the second mesh would replace the first
            raise ValueError(f"duplicate GLB node name {name!r}")
        names.add(name)
        scene.add_geometry(mesh, node_name=name, geom_name=name)

    def place(mesh, material: str, meta: dict, el_id: str, axes=None) -> None:
        """mm -> m, metadata, box-projected UVs with the shared material, then the node."""
        if not len(mesh.faces):  # nothing to draw (e.g. a coordinate too large to keep): no empty node
            return
        mesh.apply_transform(PLAN_MM_TO_GLTF_M)  # baked: viewer gets metres
        mesh.metadata = meta
        box_uv(mesh, materials[material], axes)
        add(mesh, el_id)

    for building in project.buildings:
        ground = min(f.elevation.value for f in building.floors)
        for floor in building.floors:
            meshes = build_meshes(floor)
            facade = build_facade(floor, floor.elevation.value <= ground, above=tuple(
                u for u in building.floors if u.elevation.value > floor.elevation.value))
            facade_issues += facade.issues
            hosted: dict[str, list[dict]] = {}
            for o in floor.openings:  # openings have no node; they ride on the host
                hosted.setdefault(o.wall_id, []).append(
                    o.model_dump(
                        mode="json"
                    )  # span (plan mm) lets the viewer map a click to it
                )
            for el in _elements(floor):
                if el.id not in meshes:  # a column without a height (reported): nothing to extrude
                    continue
                meta = {
                    "floor_id": floor.id,
                    # openings are measured from the finished floor, which is this far above the
                    # wall's base (the viewer places aperture boxes with it)
                    **({"floor_offset_mm": floor.finished_level_mm - floor.elevation.value}
                       if el.type == "wall" else {}),
                    **el.model_dump(mode="json", exclude={"centreline", "polygon"}),
                }
                if el.id in hosted:  # key absent otherwise: pre-T12 GLBs unchanged
                    meta["openings"] = hosted[el.id]
                place(meshes[el.id], material_key(el), meta, el.id, _slope_axes if material_key(el) == "roof" else None)
            for pid, (bal, mesh) in build_balcony_railings(floor).items():
                place(mesh, "balcony_railing", {
                    "floor_id": floor.id, "id": pid, "type": "balcony_railing",
                    "balcony_id": bal.id, "height": bal.railing_height.model_dump(mode="json"),
                    "thickness": bal.railing_thickness.model_dump(mode="json"),
                    "sources": [s.model_dump(mode="json") for s in bal.sources]}, pid)
            for pid, (part, roof, mesh) in build_roof_extras(floor).items():
                place(mesh, f"roof_{part}", {
                    "floor_id": floor.id, "id": pid, "type": "roof_part", "part": part,
                    "roof_id": roof.id, "kind": roof.kind,
                    "sources": [x.model_dump(mode="json") for x in roof.sources]}, pid, _ridge_axes if part == "ridge" else None)
            for pid, fp in facade.parts.items():
                place(fp.mesh, f"facade_{fp.part}", {
                    "floor_id": floor.id, "id": pid, "type": "facade_part", "part": fp.part,
                    "host_id": fp.host, "source": "inferred", **fp.extra}, pid, _slope_axes if fp.part == "veranda_roof" else None)
            for pid, (part, o, mesh) in build_opening_parts(floor, facade.insets).items():
                # `opening` (the whole record, swing and detail included) is what the inspector shows
                place(mesh, f"opening_{part}", {
                    "floor_id": floor.id, "id": pid, "type": "opening_part",
                    "part": part, "opening": o.model_dump(mode="json")}, pid)
    scene.metadata["facade_issues"] = [i.model_dump(mode="json") for i in facade_issues]
    return scene


def export_glb(scene: trimesh.Scene) -> bytes:
    """GLB bytes; a scene without geometry (a floor not traced yet) is a valid empty glTF, which trimesh refuses to write."""
    if scene.geometry:
        return scene.export(file_type="glb")
    body = b'{"asset":{"version":"2.0"},"scene":0,"scenes":[{"nodes":[]}]}'
    body += b" " * (-len(body) % 4)
    return b"glTF" + struct.pack("<III", 2, 12 + 8 + len(body), len(body)) + b"JSON" + body


def _merged(project: Project, scene: trimesh.Scene) -> list[dict]:
    """Project issues, plus facade ones the reader did not already record (a floor read alone cannot know it is the ground floor)."""
    out = [i.model_dump(mode="json") for i in project.issues]
    seen = {(i["code"], i["message"]) for i in out}
    return out + [i for i in scene.metadata.get("facade_issues", []) if (i["code"], i["message"]) not in seen]


def build_meta(project: Project, scene: trimesh.Scene) -> dict:
    """Sidecar report keyed by node name; independent of GLB extras surviving."""
    elements = {}
    for name in scene.graph.nodes_geometry:
        mesh = scene.geometry[scene.graph[name][1]]
        elements[name] = {
            **mesh.metadata,
            "bounds_m": mesh.bounds.round(9).tolist(),
            "triangles": len(mesh.faces),
        }
    return {
        "schema_version": project.schema_version,
        "project_id": project.id,
        "source_file": project.source_file,
        "units": {"canonical": "mm", "glb": "m"},
        "axes": "plan (x, y, z_up) -> glTF (x, z_up, -y)",
        "scene_bounds_m": scene.bounds.round(9).tolist() if elements else None,
        "issues": _merged(project, scene),
        "elements": elements,
    }
