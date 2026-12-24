"""Facade parts (plinth, skin, reveals, sills, lintels, entrance) on synthetic plans, DB-free.
Expectations come from the Settings values and the plan geometry, not from output."""

import math
from dataclasses import replace
from itertools import pairwise

import ezdxf
import numpy as np
import pytest
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.canonical.model import Measured, Param, Roof
from api.engine.exporters.glb import build_meta, build_scene
from api.engine.geometry3d.extrude import build_meshes, build_opening_parts
from api.engine.geometry3d.facade import build_facade
from api.engine.settings import DEFAULTS as S

T = 200.0


def _dxf(tmp_path, outer, gaps=(), markers=()):
    """Closed wall ring `outer` paired with its inward offset; `gaps`: (x0, x1, y outer face, y inner face) cut
    out of the horizontal wall lines there; `markers`: (layer, x0, x1, y) door/window rectangles."""
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    poly = Polygon(outer)
    for ring in (poly.exterior.coords, poly.buffer(-T, join_style="mitre").exterior.coords):
        ring = list(ring)
        for a, b in pairwise(ring):
            cut = [g for g in gaps if a[1] == b[1] and a[1] in g[2:] and min(a[0], b[0]) <= g[0] and g[1] <= max(a[0], b[0])]
            xs = sorted([a[0], b[0], *[x for g in cut for x in g[:2]]])
            for x0, x1 in zip(xs[::2], xs[1::2]):
                msp.add_line((x0, a[1]), (x1, a[1]), dxfattribs={"layer": "A-WALL"}) if cut else msp.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    for layer, x0, x1, y in markers:
        msp.add_lwpolyline([(x0, y), (x1, y), (x1, y + T), (x0, y + T)], close=True, dxfattribs={"layer": layer})
    doc.saveas(tmp_path / "p.dxf")
    return read_dxf(tmp_path / "p.dxf", 3000, ceiling_height=3000)


def _house(tmp_path):
    """8 x 6 m box: a door in the south wall at x 3000..3900, windows in the north wall at x 1500..2700 and 5000..6200."""
    W, H = 8000, 6000
    gaps = [(3000, 3900, 0, T), (1500, 2700, H, H - T), (5000, 6200, H, H - T)]
    markers = [("A-DOOR", 3000, 3900, 0), ("A-GLAZ", 1500, 2700, H - T), ("A-GLAZ", 5000, 6200, H - T)]
    return _dxf(tmp_path, [(0, 0), (W, 0), (W, H), (0, H)], gaps, markers)


def _floor(p):
    return p.buildings[0].floors[0]


def _footprint(f):
    from shapely.geometry import LineString as L
    parts = [L([w.centreline.start, w.centreline.end]).buffer(w.thickness.value / 2, cap_style="flat") for w in f.walls]
    return unary_union(parts + [Polygon(j.polygon) for j in f.junctions])


def test_house_has_the_expected_parts(tmp_path):
    p = _house(tmp_path)
    f = _floor(p)
    (door,) = [o for o in f.openings if o.kind == "door"]
    fa = build_facade(f, True)
    kinds = {v.part for v in fa.parts.values()}
    assert {"skin", "plinth", "reveal", "lintel", "step", "canopy"} <= kinds
    assert {f"{w.id}-skin" for w in f.walls} <= set(fa.parts)
    assert f"{door.id}-lintel" in fa.parts and f"{door.id}-step" in fa.parts and "plinth-001" in fa.parts
    assert "facade_entrance_inferred" in {i.code for i in fa.issues}
    assert all(v.mesh.is_watertight for v in fa.parts.values())


def test_parts_sit_on_the_wall_faces(tmp_path):
    f = _floor(_house(tmp_path))
    fa = build_facade(f, True)
    fp = _footprint(f)
    tol = 1e-3
    skin = fa.parts["wall-001-skin"].mesh if "wall-001-skin" in fa.parts else None
    for v in fa.parts.values():
        if v.part == "skin":
            xy = v.mesh.vertices[:, :2]
            d = [fp.exterior.distance(Point(q)) for q in xy] if fp.geom_type == "Polygon" else None
            assert max(d) <= S.facade_skin_mm + tol  # between the wall face and skin thickness out
            assert v.mesh.bounds[0][2] == pytest.approx(f.elevation.value)
    pl = fa.parts["plinth-001"].mesh
    zlo, zhi = pl.bounds[0][2], pl.bounds[1][2]
    assert (zlo, zhi) == pytest.approx((f.elevation.value, f.elevation.value + S.facade_plinth_height_mm))
    xy = pl.vertices[:, :2]
    assert max(fp.exterior.distance(Point(q)) for q in xy) <= S.facade_plinth_proud_mm * 2**0.5 + tol  # square corner of the mitred band
    assert not any(fp.buffer(-tol).contains(Point(q)) for q in xy)
    assert skin is not None


def test_nothing_in_a_room_or_in_an_opening(tmp_path):
    f = _floor(_house(tmp_path))
    fa = build_facade(f, True)
    rooms = [Polygon(r.polygon).buffer(-1.0) for r in f.rooms]
    finished = f.finished_level_mm
    for k, v in fa.parts.items():
        for q in v.mesh.vertices:
            assert not any(r.contains(Point(q[:2])) for r in rooms), k
    for o in f.openings:
        zb, zt = finished + o.sill_height.value, finished + o.sill_height.value + o.height.value
        for suffix, lo, hi in (("sill", None, zb), ("lintel", zt, None)):
            if (m := fa.parts.get(f"{o.id}-{suffix}")) is not None:
                if hi is not None:
                    assert m.mesh.bounds[1][2] <= hi + 1e-6
                if lo is not None:
                    assert m.mesh.bounds[0][2] >= lo - 1e-6
    # the plinth is open across the door and the step fills the gap
    (door,) = [o for o in f.openings if o.kind == "door"]
    a, b = sorted(p[0] for p in (door.span.start, door.span.end))
    pl = fa.parts["plinth-001"].mesh.vertices
    assert not any(a + 1 < q[0] < b - 1 and q[1] < 0 for q in pl)
    step = fa.parts[f"{door.id}-step"].mesh
    assert step.bounds[0][0] <= a and step.bounds[1][0] >= b and step.bounds[1][2] == pytest.approx(f.finished_level_mm)


def test_windows_get_sills_and_every_exterior_opening_a_lintel_and_reveal(tmp_path):
    f = _floor(_house(tmp_path))
    fa = build_facade(f, True)
    for o in f.openings:
        assert f"{o.id}-lintel" in fa.parts and f"{o.id}-reveal" in fa.parts
        assert (f"{o.id}-sill" in fa.parts) == (o.kind == "window")
        if o.kind == "window":
            a, b = sorted(p[0] for p in (o.span.start, o.span.end))
            sill = fa.parts[f"{o.id}-sill"].mesh
            assert sill.bounds[0][0] == pytest.approx(a - S.facade_sill_overhang_mm)
            assert sill.bounds[1][0] == pytest.approx(b + S.facade_sill_overhang_mm)
    assert fa.insets.keys() == {o.id for o in f.openings}


def test_frame_is_set_back_by_the_reveal(tmp_path):
    f = _floor(_house(tmp_path))
    fa = build_facade(f, True)
    (door,) = [o for o in f.openings if o.kind == "door"]
    plain = build_opening_parts(f)[f"{door.id}-frame"][2]
    inset = build_opening_parts(f, fa.insets)[f"{door.id}-frame"][2]
    r = S.facade_reveal_mm
    assert plain.bounds[0][1] == 0 and inset.bounds[0][1] == pytest.approx(r)  # south face is y = 0
    assert inset.bounds[1][1] == pytest.approx(plain.bounds[1][1])  # interior face unchanged


def test_upper_floor_has_no_plinth_and_no_entrance(tmp_path):
    fa = build_facade(_floor(_house(tmp_path)), False)
    assert not [k for k, v in fa.parts.items() if v.part in ("plinth", "step", "canopy")]


def test_canopy_skipped_and_said_when_it_does_not_fit(tmp_path):
    f = _floor(_house(tmp_path))
    fa = build_facade(f, True, replace(S, facade_canopy_thickness_mm=5000.0))
    assert not [k for k in fa.parts if k.endswith("-canopy")]
    assert "facade_canopy_skipped" in {i.code for i in fa.issues}


@pytest.mark.parametrize("low, there", [(150, True), (320, False)])
def test_entrance_canopy_stays_under_the_eaves(tmp_path, low, there):
    f = _floor(_house(tmp_path))
    (free,) = [v.mesh for v in build_facade(f, True).parts.values() if v.part == "canopy"]
    top = free.bounds[1][2]
    eave = top + 100 - low  # the underside of the eaves cuts into the canopy, or leaves no room above the door
    r = Roof(id="roof-001", kind="hip", requested="hip", polygon=[(0, 0), (8000, 0), (8000, 6000), (0, 6000)], outline_source="walls",
             overhang=Measured(value=600, source="defaulted"), pitch=Param(value=30, unit="deg", source="defaulted"),
             base_elevation=Measured(value=eave + 600 * math.tan(math.radians(30)), source="inferred"))
    fa = build_facade(f.model_copy(update={"roofs": [r]}), True)
    canopies = [v.mesh for v in fa.parts.values() if v.part == "canopy"]
    assert bool(canopies) == there
    if there:
        assert canopies[0].bounds[1][2] == pytest.approx(eave - S.canopy_gap_mm)
    else:
        assert any(i.code == "facade_canopy_skipped" and "eaves" in i.message for i in fa.issues)


def test_posts_when_asked(tmp_path):
    f = _floor(_house(tmp_path))
    fa = build_facade(f, True, replace(S, facade_canopy_posts=True))
    (post,) = [v for v in fa.parts.values() if v.part == "post"]
    assert post.mesh.bounds[0][2] == pytest.approx(f.elevation.value)


def test_deterministic(tmp_path):
    f = _floor(_house(tmp_path))
    a, b = build_facade(f, True), build_facade(f, True)
    assert list(a.parts) == list(b.parts)
    assert all(np.array_equal(a.parts[k].mesh.vertices, b.parts[k].mesh.vertices) for k in a.parts)


def _outline_ok(f):
    fa = build_facade(f, True)
    fp = _footprint(f)
    pl = fa.parts["plinth-001"].mesh
    xy = [Point(q[:2]) for q in pl.vertices]
    assert max(fp.exterior.distance(q) for q in xy) <= S.facade_plinth_proud_mm * 2**0.5 + 1e-3  # mitred corner
    assert not any(fp.buffer(-1e-3).contains(q) for q in xy)
    skins = [v for v in fa.parts.values() if v.part == "skin"]
    assert skins and all(v.mesh.is_watertight for v in skins)
    return fa


def test_l_plan(tmp_path):
    f = _floor(_dxf(tmp_path, [(0, 0), (8000, 0), (8000, 3000), (4000, 3000), (4000, 6000), (0, 6000)]))
    fa = _outline_ok(f)
    assert len([k for k in fa.parts if k.endswith("-skin")]) >= 6
    # the reflex corner is outline too: some skin vertex sits near it
    assert any(abs(q[0] - 4000) < 300 and abs(q[1] - 3000) < 300 for v in fa.parts.values() if v.part == "skin" for q in v.mesh.vertices)


def test_slanted_quad(tmp_path):
    p = _dxf(tmp_path, [(0, 0), (8000, 0), (8000, 4000), (6000, 6000), (0, 6000)])  # a 45 degree chamfer
    f = _floor(p)
    fa = _outline_ok(f)
    slanted = [w for w in f.walls if w.centreline.start[0] != w.centreline.end[0] and w.centreline.start[1] != w.centreline.end[1]]
    assert slanted
    for w in slanted:  # its skin lies on the wall's outer face, parallel to the centreline
        m = fa.parts[f"{w.id}-skin"].mesh
        line = LineString([w.centreline.start, w.centreline.end])
        far = max(line.distance(Point(q[:2])) for q in m.vertices)
        assert far == pytest.approx(w.thickness.value / 2 + S.facade_skin_mm, abs=1.5)


def test_scene_has_typed_parts_and_inset_frames(tmp_path):
    p = _house(tmp_path)
    meta = build_meta(p, build_scene(p))
    el = meta["elements"]
    parts = {k: v for k, v in el.items() if v["type"] == "facade_part"}
    assert {v["part"] for v in parts.values()} >= {"skin", "plinth", "sill", "lintel", "reveal", "step", "canopy"}
    assert all(v["source"] == "inferred" and v["watertight"] for v in parts.values())
    assert "facade_entrance_inferred" in {i["code"] for i in meta["issues"]}
    assert build_meshes(_floor(p))  # walls unchanged and still built


def test_ifc_exports_facade_parts_as_proxies_with_an_issue(tmp_path):
    from api.engine.exporters.ifc import build_ifc

    p = _house(tmp_path)
    data, issues = build_ifc([(p, (0.0, 0.0))])
    n = len(build_facade(_floor(p), True).parts)
    assert data.count(b"IFCBUILDINGELEMENTPROXY") >= n  # plus the floor surfaces
    assert sum(i["code"] == "ifc_facade_proxy" for i in issues) == n


def _same(a, b):
    assert list(a.parts) == list(b.parts) and a.issues == b.issues
    assert all(np.array_equal(a.parts[k].mesh.vertices, b.parts[k].mesh.vertices) for k in a.parts)


def test_result_does_not_depend_on_input_order(tmp_path):
    f = _floor(_house(tmp_path))
    shuffled = f.model_copy(update={"walls": f.walls[::-1], "junctions": f.junctions[::-1], "openings": f.openings[::-1]})
    _same(build_facade(f, True), build_facade(shuffled, True))


def test_reader_records_the_entrance_choice_in_project_issues(tmp_path):
    codes = {i.code for i in _house(tmp_path).issues}
    assert "facade_entrance_inferred" in codes


def test_canopy_not_built_under_an_upper_floor_that_reaches_over_it(tmp_path):
    f = _floor(_house(tmp_path))
    (door,) = [o for o in f.openings if o.kind == "door"]
    over = f.model_copy(update={"elevation": f.elevation.model_copy(update={"value": 3200.0}),
                                "boundaries": [f.boundaries[0].model_copy(update={"polygon": [(0, -2000), (8000, -2000), (8000, 0), (0, 0)]})]})
    fa = build_facade(f, True, above=(over,))
    assert f"{door.id}-step" in fa.parts and f"{door.id}-canopy" not in fa.parts
    assert "facade_canopy_skipped" in {i.code for i in fa.issues}


def test_canopy_not_built_where_it_would_meet_a_neighbouring_part(tmp_path):
    gaps = [(3000, 3900, 0, T), (1500, 2700, 0, T)]  # a window beside the door on the same wall
    f = _floor(_dxf(tmp_path, [(0, 0), (8000, 0), (8000, 6000), (0, 6000)], gaps,
                    [("A-DOOR", 3000, 3900, 0), ("A-GLAZ", 1500, 2700, 0)]))
    # door x 3000..3900, window x 1500..2700 (lintel to 2850, z 2100..2250); a canopy 400 wider than the door
    # sunk to z 2100..2200 reaches that lintel
    fa = build_facade(f, True, replace(S, facade_canopy_gap_mm=-S.facade_lintel_height_mm))
    assert not [k for k in fa.parts if k.endswith("-canopy")]
    assert [i for i in fa.issues if i.code == "facade_canopy_skipped" and "would meet" in i.message]
