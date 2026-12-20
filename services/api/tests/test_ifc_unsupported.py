"""IFC reader: unsupported, unreadable and degenerate inputs become recorded issues or InputErrors, never silence.

Elements are small fakes with computed box meshes (no file needed); whole-file cases use synthetic IFC files."""

from types import SimpleNamespace

import ifcopenshell
import ifcopenshell.api.root
import ifcopenshell.api.unit
import numpy as np
import pytest

from api.engine.adapters.dxf.reader import InputError
from api.engine.adapters.ifc import reader
from api.engine.settings import DEFAULTS

S = DEFAULTS
_N = [0]


def _box(x0, y0, z0, x1, y1, z1):
    v = np.array([(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)], dtype=float)
    f = np.array([(0, 1, 3), (0, 3, 2), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4),
                  (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 3, 7), (1, 7, 5)])
    return v, f


def _join(*meshes):
    v, f, off = [], [], 0
    for mv, mf in meshes:
        v.append(mv)
        f.append(mf + off)
        off += len(mv)
    return np.vstack(v), np.vstack(f)


def _el(cls="IfcWall", mesh=None, rep=True, **attrs):
    _N[0] += 1
    n = _N[0]
    e = SimpleNamespace(GlobalId=f"g{n}", Representation=object() if rep else None, _cls=cls,
                        id=lambda: n, is_a=lambda c=None: cls if c is None else c == cls, **attrs)
    e._mesh = mesh
    return e


def _ctx(*els):
    ctx = reader._Ctx(None, S)
    for e in els:
        ctx.cache[e.id()] = e._mesh
    return ctx


def _codes(ctx):
    return [i.code for i in ctx.issues]


# --- whole files -------------------------------------------------------------------------------------------


def _file(tmp_path, units=True, storeys=1):
    f = ifcopenshell.file(schema="IFC4")
    ifcopenshell.api.root.create_entity(f, ifc_class="IfcProject", name="p")
    if units:
        ifcopenshell.api.unit.assign_unit(f)
    for i in range(storeys):
        ifcopenshell.api.root.create_entity(f, ifc_class="IfcBuildingStorey", name=f"s{i}").Elevation = 0.0
    p = tmp_path / "f.ifc"
    f.write(str(p))
    return p


def test_garbage_is_not_a_readable_ifc(tmp_path):
    p = tmp_path / "x.ifc"
    p.write_text("ISO-10303-21;\nnot a model", "utf-8")
    with pytest.raises(InputError, match="not a readable IFC"):
        reader.open_ifc(p)


def test_an_unsupported_schema_is_refused(tmp_path):
    with pytest.raises(InputError, match="IFC9 is not supported"):
        reader.read_ifc(_file(tmp_path), model=SimpleNamespace(schema="IFC9"))


def test_an_unknown_storey_is_refused(tmp_path):
    with pytest.raises(InputError, match="unknown storey nope"):
        reader.read_ifc(_file(tmp_path), storey="nope")


def test_storeys_come_with_the_read_and_a_blocked_read_has_none(tmp_path):
    project, floors = reader.read_with_storeys(_file(tmp_path, storeys=2))
    assert len(project.buildings[0].floors) == 2 and sorted(f["name"] for f in floors) == ["s0", "s1"]  # equal elevations: ordered by GlobalId
    assert floors[0]["elevation"] == 0.0
    project, floors = reader.read_with_storeys(_file(tmp_path, units=False))
    assert floors == [] and project.issues[0].severity == "blocking"


# --- geometry that cannot be read ------------------------------------------------------------------------------


def test_an_element_without_a_shape_is_an_issue():
    e = _el(rep=False)
    ctx = reader._Ctx(None, S)
    assert ctx.mesh(e) is None and ctx.mesh(e) is None and _codes(ctx) == ["ifc_no_geometry"]  # second call: cached


def test_a_shape_the_kernel_rejects_is_an_issue(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no kernel for this")

    monkeypatch.setattr(reader.ifcopenshell.geom, "create_shape", boom)
    ctx = reader._Ctx(None, S)
    assert ctx.mesh(_el()) is None and _codes(ctx) == ["ifc_geometry_unreadable"]


def test_a_shape_the_kernel_returns_is_scaled_to_mm(monkeypatch):
    g = SimpleNamespace(verts=[0, 0, 0, 1, 0, 0, 0, 1, 0], faces=[0, 1, 2])
    monkeypatch.setattr(reader.ifcopenshell.geom, "create_shape", lambda s, e: SimpleNamespace(geometry=g))
    v, f = reader._Ctx(None, S).mesh(_el())
    assert v.max() == reader._MM and f.shape == (1, 3)
    g.verts, g.faces = [], []
    assert reader._Ctx(None, S).mesh(_el()) is None  # an empty mesh is no shape


def test_a_flat_or_split_footprint_is_reported():
    flat = _el(mesh=_box(0, 0, 0, 1000, 0, 500))  # no area seen from above
    ctx = _ctx(flat)
    assert ctx.footprint(flat) is None and _codes(ctx) == ["ifc_geometry_unreadable"]
    split = _el(mesh=_join(_box(0, 0, 0, 1000, 1000, 500), _box(5000, 0, 0, 5400, 400, 500)))
    ctx = _ctx(split)
    poly, z0, z1 = ctx.footprint(split)
    assert _codes(ctx) == ["ifc_footprint_parts"] and poly.area == pytest.approx(1000 * 1000) and (z0, z1) == (0, 500)


def test_a_wall_that_is_not_a_rectangle_is_approximated_along_its_long_side():
    l_shape = _join(_box(0, 0, 0, 4000, 200, 2800), _box(0, 0, 0, 200, 1500, 2800))
    wall = _el(mesh=l_shape)
    ctx = _ctx(wall)
    s, e, t, z0, z1 = reader._wall(ctx, wall)
    assert _codes(ctx) == ["ifc_wall_approximated"] and (z0, z1) == (0, 2800)
    assert e[0] - s[0] == pytest.approx(4000) and t == pytest.approx(1500)
    tall = _el(mesh=_box(0, 0, 0, 200, 3000, 2800))  # long in y: the other branch, and start sorted before end
    s, e, t, *_ = reader._wall(_ctx(tall), tall)
    assert (e[1] - s[1], t) == (pytest.approx(3000), pytest.approx(200))
    assert reader._wall(_ctx(_el(mesh=None)), _el(mesh=None)) is None


# --- floor outline -----------------------------------------------------------------------------------------


def _room(poly):
    return SimpleNamespace(polygon=poly, holes=[], label_sources=[])


def _wall_model(a, b):
    return SimpleNamespace(centreline=SimpleNamespace(start=a, end=b), sources=[])


def test_the_floor_outline_falls_back_from_slabs_to_spaces_to_walls_to_nothing():
    st = SimpleNamespace(Name=None, GlobalId="st", is_a=lambda c=None: "IfcBuildingStorey")
    ctx = reader._Ctx(None, S)
    # no slab, no wall: nothing to outline
    assert reader._boundaries(ctx, st, [], [], []) == [] and _codes(ctx) == ["floor_boundary_not_inferred"]
    # walls on one line: a hull with no area is not an outline
    line = [_wall_model((0, 0), (1000, 0)), _wall_model((2000, 0), (3000, 0))]
    assert reader._boundaries(reader._Ctx(None, S), st, [], [], line) == []
    ctx = reader._Ctx(None, S)
    walls = [_wall_model((0, 0), (3000, 0)), _wall_model((3000, 0), (3000, 2000))]
    (b,) = reader._boundaries(ctx, st, [], [], walls)
    assert b.source == "inferred" and _codes(ctx) == ["floor_boundary_inferred"]
    ctx = reader._Ctx(None, S)
    rooms = [_room([(0, 0), (1000, 0), (1000, 1000)]), _room([(2000, 0), (3000, 0), (3000, 1000)])]
    assert [b.id for b in reader._boundaries(ctx, st, [], rooms, [])] == ["fb-001", "fb-002"]
    assert _codes(ctx) == ["floor_boundary_inferred"]


# --- columns, stairs, roofs ----------------------------------------------------------------------------------


def test_columns_circle_rectangle_and_the_two_unreadable_cases():
    thin = _el("IfcColumn", mesh=_box(0, 0, 0, 0, 0, 100))
    ctx = _ctx(thin)
    assert reader._column(ctx, thin) is None and _codes(ctx) == ["ifc_geometry_unreadable"]  # no area in plan
    flat = _el("IfcColumn", mesh=_box(0, 0, 100, 400, 400, 100))
    ctx = _ctx(flat)
    assert reader._column(ctx, flat) is None and _codes(ctx) == ["ifc_column_no_height"]
    rect = _el("IfcColumn", mesh=_box(0, 0, 0, 400, 300, 2500))
    c = reader._column(_ctx(rect), rect)
    assert c.shape == "rect" and c.height.value == pytest.approx(2500)
    ang = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    v = np.array([(200 * np.cos(a), 200 * np.sin(a), z) for z in (0, 2500) for a in ang])
    f = np.array([(0, i, i + 1) for i in range(1, 47)])  # the bottom cap is enough for the plan footprint
    f = np.vstack([f, f + 48])
    round_ = _el("IfcColumn", mesh=(v, f))
    c = reader._column(_ctx(round_), round_)
    assert c.shape == "circle" and c.radius.value == pytest.approx(200, rel=0.01)
    ell = _el("IfcColumn", mesh=_join(_box(0, 0, 0, 600, 200, 2500), _box(0, 0, 0, 200, 600, 2500)))
    ctx = _ctx(ell)
    assert reader._column(ctx, ell).shape == "rect" and _codes(ctx) == ["ifc_column_approximated"]


def _steps(rise, n, x1=3000, y1=1000, mirror=False):
    boxes = [_box(0, 0, 0, x1, y1, rise)]
    for i in range(1, n):
        a, b = (i * x1 / n, x1) if not mirror else (0, x1 - i * x1 / n)
        boxes.append(_box(a, 0, 0, b, y1, rise * (i + 1)))
    return _join(*boxes)


def test_stairs_read_steps_or_fall_back_to_the_footprint():
    s = _el("IfcStair", mesh=_steps(170, 6))
    ctx = _ctx(s)
    st = reader._stair(ctx, s)  # six tread levels plus the riser up to the next floor
    assert st.riser_count == 7 and st.riser_height.value == pytest.approx(170) and st.direction == "+x" and not ctx.issues
    m = _el("IfcStair", mesh=_steps(170, 6, mirror=True))
    assert reader._stair(_ctx(m), m).direction == "-x"
    along_y = _el("IfcStair", mesh=_box(0, 0, 0, 1000, 3000, 0))  # a flat sheet: no step above the base
    ctx = _ctx(along_y)
    assert reader._stair(ctx, along_y).riser_count is None and _codes(ctx) == ["ifc_stair_steps_unreadable"]
    uneven = _el("IfcStair", mesh=_join(_box(0, 0, 0, 3000, 1000, 170), _box(1000, 0, 0, 3000, 1000, 600)))
    ctx = _ctx(uneven)
    assert reader._stair(ctx, uneven).riser_count is None and "uneven" in ctx.issues[0].message
    gone = _el("IfcStair", mesh=None)
    assert reader._stair(_ctx(gone), gone) is None


def test_roofs_gable_hip_flat_and_the_unclassified():
    def roof(kind, h=1500, cls="IfcRoof"):
        return _el(cls, mesh=_box(0, 0, 3000, 8000, 5000, 3000 + h), PredefinedType=kind)

    for kind in ("GABLE_ROOF", "HIP_ROOF"):
        r = roof(kind)
        out = reader._roof(_ctx(r), r)
        assert out.kind == out.requested == kind.split("_")[0].lower() and out.ridge_axis == "x" and out.pitch.value > 0

    r = _el("IfcRoof", mesh=_box(0, 0, 3000, 5000, 8000, 4500), PredefinedType="GABLE_ROOF")
    assert reader._roof(_ctx(r), r).ridge_axis == "y"
    slab = roof("ROOF", 300, "IfcSlab")
    assert reader._roof(_ctx(slab), slab).kind == "flat"  # an IfcSlab ROOF
    odd = roof("DOME_ROOF")
    ctx = _ctx(odd)
    assert reader._roof(ctx, odd) is None and _codes(ctx) == ["ifc_roof_unclassified"]
    thin = roof("GABLE_ROOF", 100)
    ctx = _ctx(thin)
    assert reader._roof(ctx, thin) is None and "not taller" in ctx.issues[0].message
    none = _el("IfcRoof", mesh=None, PredefinedType="FLAT_ROOF")
    assert reader._roof(_ctx(none), none) is None


# --- openings --------------------------------------------------------------------------------------------------


def test_an_opening_without_a_wall_or_a_shape_is_not_imported():
    orphan = _el("IfcDoor", mesh=_box(0, 0, 0, 900, 100, 2100), FillsVoids=[])
    ctx = _ctx(orphan)
    assert reader._openings(ctx, [orphan], {}, 0.0, []) == [] and _codes(ctx) == ["ifc_opening_no_host"]
    host = _el("IfcWall", mesh=None)
    hole = SimpleNamespace(VoidsElements=[SimpleNamespace(RelatingBuildingElement=host)])
    door = _el("IfcDoor", mesh=None, FillsVoids=[SimpleNamespace(RelatingOpeningElement=hole)])
    ctx = _ctx(door)
    assert reader._openings(ctx, [door], {host.id(): SimpleNamespace()}, 0.0, []) == [] and _codes(ctx) == []
    assert reader._openings(ctx, [_el("IfcWall")], {}, 0.0, []) == []  # not a door or a window


def test_a_diagonal_wall_gets_no_opening():
    host = _el("IfcWall")
    wall = SimpleNamespace(id="w1", centreline=SimpleNamespace(start=(0.0, 0.0), end=(3000.0, 2000.0)))
    hole = SimpleNamespace(VoidsElements=[SimpleNamespace(RelatingBuildingElement=host)])
    win = _el("IfcWindow", mesh=_box(500, 0, 900, 1500, 100, 2100), FillsVoids=[SimpleNamespace(RelatingOpeningElement=hole)])
    ctx = _ctx(win)
    assert reader._openings(ctx, [win], {host.id(): wall}, 0.0, []) == [] and _codes(ctx) == ["ifc_opening_not_axis_aligned"]


def test_a_thin_opening_has_no_frame_detail():
    assert reader._detail(S.opening_frame_width_mm, 2000, True, S) is None
    assert reader._detail(1000, 2000, True, S).panel == "leaf" and reader._detail(1000, 1500, False, S).panel == "glass"
    assert reader._detail(1000, S.opening_frame_width_mm, True, S) is None


def test_unsupported_types_are_one_issue_each_with_a_count():
    ctx = reader._Ctx(None, S)
    beams = [_el("IfcBeam"), _el("IfcBeam"), _el("IfcOpeningElement"), _el("IfcWall")]
    reader._unsupported(ctx, beams, "storey G")
    (i,) = ctx.issues
    assert i.code == "ifc_unsupported_entity" and "2 IfcBeam" in i.message and len(i.sources) == 2
