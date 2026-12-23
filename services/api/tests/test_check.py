"""Model against 3D file (engine/check.py): every fixture passes, every planted fault fails."""

from functools import cache
from pathlib import Path

import numpy as np
import pytest
import test_roofs
import test_stairs
import trimesh

from api import pipeline
from api.engine import check
from api.engine.adapters.dxf.reader import read_dxf
from api.engine.canonical.model import Check, CheckFinding, Project, load_project
from api.engine.exporters.glb import build_scene, export_glb
from api.engine.geometry2d.walls import Segment, pair_walls
from api.engine.settings import DEFAULTS

INPUT = Path(__file__).resolve().parents[3] / "fixtures/input"


@cache
def _read(name: str) -> Project:
    return read_dxf(INPUT / name, 3000, ceiling_height=2700)


def _problems(project: Project, damage=None) -> list[str]:
    scene = build_scene(project)
    if damage:
        damage(scene, project)
    return check.check_glb(project, export_glb(scene))


@pytest.mark.parametrize("name", sorted(p.name for p in INPUT.glob("*.dxf")))
def test_every_fixture_model_passes(name):
    project = _read(name)
    if pipeline.has_blocking(project):
        pytest.skip("no model without the floor split or layer choice")
    assert _problems(project) == []
    assert project.check.completed and project.check.floors[0].scale > 0


@pytest.mark.parametrize("name", ["a", "b", "c", "d", "diagonal", "g", "openings", "roofs"])
def test_a_right_fixture_only_lacks_the_proof_of_its_scale(name):
    path = INPUT / f"fixture_{name}.dxf"
    doors = [] if name in ("d", "openings") else ["rooms_without_door"]  # the others are drawn without a door
    assert sorted(f.code for f in _read(path.name).check.findings) == [*doors, "scale_not_proven"]
    assert [f.code for f in read_dxf(path, 3000, ceiling_height=2700, scale_ratio=1.0).check.findings] == doors


def test_status_is_derived():
    assert Check(completed=True).status == "checked"
    finding = CheckFinding(code="x", message="x", floor_id="floor-0")
    assert Check(completed=True, findings=[finding]).status == "to_check"
    assert Check(reason="no", findings=[finding]).status == "not_checked"
    stored = Check(completed=True, findings=[finding]).model_dump()
    assert Check.model_validate({**stored, "status": "checked"}).status == "to_check"
    with pytest.raises(ValueError):
        Check()
    project = _read("fixture_a.dxf")
    assert load_project(project.model_dump_json()) == project


def _wall(project: Project) -> str:
    return project.buildings[0].floors[0].openings[0].wall_id


def _mesh_fault(change):
    """Change the mesh of the wall that hosts the first opening, in place."""
    def damage(scene, project):
        change(scene.geometry[scene.graph[_wall(project)][1]])
    return damage


def _all_meshes(matrix):
    def damage(scene, project):
        for g in scene.geometry.values():
            g.apply_transform(np.array(matrix, dtype=float))
    return damage


def _fill_openings(mesh):
    full = trimesh.creation.box(bounds=mesh.bounds)
    mesh.vertices, mesh.faces = full.vertices, full.faces


def _hole(mesh):
    mesh.update_faces(np.arange(len(mesh.faces)) != 0)


def _thicker(mesh):
    """Scaled across its thinner plan side (glTF x or z) about the centre line."""
    axis = 0 if mesh.extents[0] < mesh.extents[2] else 2
    v = mesh.vertices.copy()
    mid = mesh.bounds.mean(axis=0)[axis]
    v[:, axis] = mid + (v[:, axis] - mid) * 1.2
    mesh.vertices = v


@pytest.mark.parametrize("damage", [
    lambda scene, p: scene.delete_geometry(_wall(p)),
    _mesh_fault(lambda m: m.apply_translation((0.05, 0, 0.05))),
    _mesh_fault(_fill_openings),
    _mesh_fault(_thicker),
    _mesh_fault(_hole),
    _all_meshes(np.diag([10, 10, 10, 1])),
    _all_meshes([[0, 0, 1, 0], [0, 1, 0, 0], [1, 0, 0, 0], [0, 0, 0, 1]]),
], ids=["missing-node", "shifted-wall", "filled-opening", "wrong-thickness", "hole", "unit-scale", "swapped-axes"])
def test_planted_fault_fails(damage):
    assert _problems(_read("fixture_openings.dxf"), damage)


def test_dropped_floor_fails():
    project = _read("fixture_openings.dxf")
    b = project.buildings[0]
    floor = b.floors[0]
    upper = floor.model_copy(update={
        "id": "floor-1", "elevation": floor.elevation.model_copy(update={"value": 3300.0})})
    both = project.model_copy(update={"buildings": [b.model_copy(update={"floors": [floor, upper]})]})
    assert _problems(both) == []
    assert check.check_glb(both, export_glb(build_scene(project)))


def test_an_opening_the_model_does_not_have_fails():
    project = _read("fixture_openings.dxf")
    b = project.buildings[0]
    floor = b.floors[0].model_copy(update={"openings": b.floors[0].openings[1:]})
    other = project.model_copy(update={"buildings": [b.model_copy(update={"floors": [floor]})]})
    assert check.check_glb(other, export_glb(build_scene(project)))


@pytest.mark.parametrize(("module", "field"), [(test_roofs, "roofs"), (test_stairs, "stairs")])
def test_a_moved_roof_or_stair_fails(module, field):
    project = module._read()
    built = {e.id for e in getattr(project.buildings[0].floors[0], field)} & set(build_scene(project).geometry)
    el = min(built)
    assert _problems(project) == []
    assert _problems(project, lambda scene, p: scene.geometry[el].apply_translation((0, 0.05, 0)))


@pytest.mark.parametrize("roof", ["flat", "gable", "hip"])
def test_every_roof_type_passes(roof):
    project = test_roofs._read(params={"roof_type": roof})
    assert project.buildings[0].floors[0].roofs and _problems(project) == []


def test_mismatch_leaves_no_files(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "export_glb",
                        lambda scene: export_glb(trimesh.Scene(list(scene.geometry.values())[:1])))
    with pytest.raises(check.ModelMismatch):
        pipeline.write_artifacts(_read("fixture_openings.dxf"), tmp_path / "out", "model")
    assert not list(tmp_path.rglob("*.*"))


def test_walls_without_height_block_the_export_before_the_check(tmp_path):
    """The exporter never leaves such a wall out: the issue blocks, or build_scene refuses."""
    project = read_dxf(INPUT / "fixture_a.dxf")
    assert all(w.height is None for w in project.buildings[0].floors[0].walls)
    names = pipeline.write_artifacts(project, tmp_path / "out", "model")
    assert sorted(names) == ["model.canonical.json", "model.report.md"]
    with pytest.raises(ValueError, match="no height"):
        build_scene(project)


def test_crash_inside_the_check_is_never_checked(tmp_path, monkeypatch):
    def crash(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(check, "check_glb", crash)
    project = _read("fixture_a.dxf")
    with pytest.raises(check.ModelMismatch, match="could not run"):
        pipeline.write_artifacts(project, tmp_path / "out", "model")
    assert not list(tmp_path.rglob("*.*")) and project.check.status != "checked"


def test_wall_without_length_is_reported_not_built():
    lines = [((0, 0), (1000, 0)), ((999.9999, 150), (2000, 150))]
    walls, issues = pair_walls([Segment(str(n), "0", a, b) for n, (a, b) in enumerate(lines)], DEFAULTS)
    assert walls == [] and "wall_without_length" in [i.code for i in issues]
