import io
import json
from pathlib import Path

import numpy as np
import pytest
import trimesh

from api.cli import main
from api.engine.adapters.dxf.reader import read_dxf
from api.engine.canonical.model import (
    Building,
    Floor,
    LineGeometry,
    Measured,
    Project,
    SourceRef,
    Wall,
)
from api.engine.exporters.glb import build_meta, build_scene
from api.engine.geometry3d.facade import build_facade
from api.engine.settings import DEFAULTS

FIXTURE_A = Path(__file__).resolve().parents[3] / "fixtures" / "input" / "fixture_a.dxf"


def _roundtrip(scene: trimesh.Scene) -> trimesh.Scene:
    return trimesh.load(io.BytesIO(scene.export(file_type="glb")), file_type="glb")


def _one_wall_project() -> Project:
    wall = Wall(
        id="w-1",
        centreline=LineGeometry(start=(0, 100), end=(4000, 100)),
        thickness=Measured(value=200, source="source_extracted"),
        height=Measured(value=3000, source="user_provided"),
        sources=[SourceRef(layer="A-WALL", entity_handle="1F")],
    )
    floor = Floor(
        id="f", name="L0", elevation=Measured(value=0, source="defaulted"), walls=[wall]
    )
    return Project(
        id="p", source_file="x.dxf", buildings=[Building(id="b", floors=[floor])]
    )


def test_axis_swap_and_metres():
    # plan x 0..4000, y 0..200, z_up 0..3000 mm -> glTF x 0..4, y 0..3, z -0.2..0 m
    loaded = _roundtrip(build_scene(_one_wall_project()))
    mesh = loaded.geometry["w-1"]
    np.testing.assert_allclose(mesh.bounds, [[0, 0, -0.2], [4, 3, 0]], atol=1e-9)  # the wall itself (the plinth adds the rest)
    solid = trimesh.Trimesh(mesh.vertices, mesh.faces, process=True)  # UVs unmerge vertices: re-merge to test
    assert solid.is_watertight and mesh.volume > 0  # winding not flipped by swap
    assert mesh.volume == pytest.approx(4 * 0.2 * 3)


def test_fixture_a_metadata_roundtrip():
    project = read_dxf(FIXTURE_A, wall_height=3000, ceiling_height=3000)
    floor = project.buildings[0].floors[0]
    ids = {e.id for e in [*floor.walls, *floor.junctions, *floor.boundaries, *floor.ceilings]}
    ids |= set(build_facade(floor, True).parts)  # facade parts are nodes of their own
    loaded = _roundtrip(build_scene(project))

    assert set(loaded.graph.nodes_geometry) == ids
    own = trimesh.util.concatenate([g for n, g in loaded.geometry.items() if n in {e.id for e in floor.walls}])
    np.testing.assert_allclose(own.extents, [8.2, 3.0, 5.2], atol=1e-9)  # the walls; facade parts stand proud of them
    assert loaded.metadata["schema_version"] == project.schema_version
    for w in floor.walls:
        extras = loaded.geometry[w.id].metadata
        assert extras["type"] == "wall"
        assert extras["thickness"] == {
            "value": w.thickness.value,
            "unit": "mm",
            "source": "source_extracted",
        }
        assert extras["height"]["source"] == "user_provided"
        assert {s["entity_handle"] for s in extras["sources"]} == {
            s.entity_handle for s in w.sources
        }
    for j in floor.junctions:
        assert loaded.geometry[j.id].metadata["source"] == "inferred"
    for b in floor.boundaries:  # floor faces point up (+Y) after the swap
        f = loaded.geometry[b.id]
        np.testing.assert_allclose(
            f.face_normals, [[0, 1, 0]] * len(f.faces), atol=1e-9
        )


def test_materials_per_kind_from_settings():
    project = read_dxf(FIXTURE_A, wall_height=3000, ceiling_height=3000)
    floor = project.buildings[0].floors[0]
    loaded = _roundtrip(build_scene(project))
    palette = dict(DEFAULTS.material_palette)

    def expect(el):
        if el.type == "wall":
            return f"wall_{el.role}" if el.role else "wall_neutral"
        return "wall_neutral" if el.type == "junction" else el.type

    seen = set()
    for el in [*floor.walls, *floor.junctions, *floor.boundaries, *floor.ceilings]:
        mat = loaded.geometry[el.id].visual.material
        hex_, rough = palette[expect(el)]
        assert list(mat.baseColorFactor[:3]) == [int(hex_[i : i + 2], 16) for i in (1, 3, 5)]
        assert mat.roughnessFactor == pytest.approx(rough)
        assert mat.metallicFactor == 0
        seen.add(expect(el))
    assert len(seen) > 1  # fixture exercises several kinds
    assert len({id(g.visual.material) for g in loaded.geometry.values()}) <= len(palette)


def test_meta_report_fixture_a():
    project = read_dxf(FIXTURE_A, wall_height=3000, ceiling_height=3000)
    scene = build_scene(project)
    meta = build_meta(project, scene)
    P = DEFAULTS.facade_plinth_proud_mm / 1000
    assert set(meta["elements"]) == set(scene.graph.nodes_geometry)
    np.testing.assert_allclose(
        meta["scene_bounds_m"], [[-P, 0, -5.2 - P], [8.2 + P, 3, P]], atol=1e-9  # the plinth stands P proud
    )
    solids = [e for e in meta["elements"].values() if e["type"] not in ("floor_boundary", "ceiling")]
    assert all(e["watertight"] for e in solids)
    json.dumps(meta)  # must be serialisable as-is


def test_cli_build(tmp_path):
    main(["build", str(FIXTURE_A), "--wall-height", "3000", "--ceiling-height", "3000", "--out", str(tmp_path)])
    assert {p.name for p in tmp_path.iterdir()} == {
        "fixture_a.canonical.json",
        "fixture_a.glb",
        "fixture_a.meta.json",
        "fixture_a.report.md",
    }


def test_cli_build_blocked_without_height(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["build", str(FIXTURE_A), "--out", str(tmp_path)])
    assert exc.value.code == 1
    # evidence kept, no GLB produced from an incomplete model
    assert {p.name for p in tmp_path.iterdir()} == {
        "fixture_a.canonical.json",
        "fixture_a.report.md",
    }


def test_ceiling_mesh_faces_down_with_type_metadata():
    project = read_dxf(FIXTURE_A, wall_height=3000, ceiling_height=2600)
    floor = project.buildings[0].floors[0]
    loaded = _roundtrip(build_scene(project))
    assert floor.ceilings
    for c in floor.ceilings:
        m = loaded.geometry[c.id]
        assert m.metadata["type"] == "ceiling"
        assert m.metadata["elevation"]["source"] == "inferred"
        np.testing.assert_allclose(m.vertices[:, 1], 2.6, atol=1e-9)  # Y-up, metres
        np.testing.assert_allclose(m.face_normals, [[0, -1, 0]] * len(m.faces), atol=1e-9)


def test_uvs_are_box_projected_metres():
    # wall x 0..4, y 0..0.2, up 0..3 m: X faces map (z, y), Y faces (x, z), Z faces (x, y)
    mesh = _roundtrip(build_scene(_one_wall_project())).geometry["w-1"]
    uv = np.asarray(mesh.visual.uv)
    assert uv.shape == (len(mesh.vertices), 2)
    v, n = mesh.vertices, mesh.face_normals
    for f, normal in zip(mesh.faces, n, strict=True):
        a = int(np.abs(normal).argmax())
        cols = [[2, 1], [0, 2], [0, 1]][a]
        np.testing.assert_allclose(uv[f], v[f][:, cols], atol=1e-6)  # float32 in the GLB
    assert uv.min() >= -0.2 - 1e-6 and uv.max() <= 4 + 1e-6


def _glb_json(data: bytes) -> dict:
    import struct

    length = struct.unpack_from("<I", data, 12)[0]
    return json.loads(data[20 : 20 + length])


def test_every_mesh_exports_flat_normals():
    # without NORMAL, three's normal-pass effects (GTAO) and normal bias see garbage: all meshes carry them
    project = read_dxf(FIXTURE_A, wall_height=3000, ceiling_height=3000)
    gltf = _glb_json(build_scene(project).export(file_type="glb"))
    prims = [p for m in gltf["meshes"] for p in m["primitives"]]
    assert prims and all("NORMAL" in p["attributes"] for p in prims)
    loaded = _roundtrip(build_scene(_one_wall_project())).geometry["w-1"]
    n = np.asarray(loaded.vertex_normals)
    np.testing.assert_allclose(np.linalg.norm(n, axis=1), 1, atol=1e-5)
    # flat: every vertex normal equals its face normal (no smoothing across the box edges)
    for f, fn in zip(loaded.faces, loaded.face_normals, strict=True):
        np.testing.assert_allclose(n[f], np.tile(fn, (3, 1)), atol=1e-5)


def test_trimesh_sparse_fallback_record_is_filtered():
    import logging

    import api.engine.exporters.glb  # noqa: F401  (installs the filter)

    lg = logging.getLogger("trimesh.util")
    rec = lg.makeRecord("trimesh.util", logging.WARNING, __file__, 1, "unable to use sparse matrix, falling back!", (), None)
    other = lg.makeRecord("trimesh.util", logging.WARNING, __file__, 1, "something else", (), None)
    assert not lg.filter(rec) and lg.filter(other)


def test_multi_floor_scene_has_one_node_per_element_and_a_unique_name():
    p = _one_wall_project()
    b = p.buildings[0]
    f2 = b.floors[0].model_copy(update={"id": "g", "elevation": Measured(value=3200, source="user_provided")})
    two = p.model_copy(update={"buildings": [b.model_copy(update={"floors": [b.floors[0], f2]})]})  # same wall id on both
    scene = build_scene(two)
    names = list(scene.graph.nodes_geometry)
    assert {"f/w-1", "g/w-1"} <= set(names) and all(n.startswith(("f/", "g/")) for n in names)
    meta = build_meta(two, scene)
    assert sorted(meta["elements"]) == sorted(names)
    assert {e["id"] for k, e in meta["elements"].items() if k.endswith("/w-1")} == {"w-1"}


def test_single_floor_node_names_stay_the_element_ids():
    assert "w-1" in build_scene(_one_wall_project()).graph.nodes_geometry


def test_every_kind_in_the_fixtures_has_a_palette_material():
    palette = dict(DEFAULTS.material_palette)
    fixtures = Path(__file__).resolve().parents[3] / "fixtures" / "expected"
    for f in sorted(fixtures.glob("*.canonical.json")):
        scene = build_scene(Project.model_validate_json(f.read_text("utf-8")))
        for g in scene.geometry.values():
            assert g.visual.material.name in palette, f"{f.name}: {g.metadata.get('type')}"


def test_a_mesh_without_faces_makes_no_node(monkeypatch):
    from api.engine.exporters import glb

    project = read_dxf(FIXTURE_A, wall_height=3000, ceiling_height=3000)
    full = set(build_scene(project).graph.nodes_geometry)
    real = glb.build_meshes
    wall = project.buildings[0].floors[0].walls[0].id

    def emptied(floor):
        return {**real(floor), wall: trimesh.Trimesh()}

    monkeypatch.setattr(glb, "build_meshes", emptied)
    assert set(build_scene(project).graph.nodes_geometry) == full - {wall}
