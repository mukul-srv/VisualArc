"""A building drawn at an angle keeps its stairs, ramps and columns, with the sizes they have when it is drawn level."""

import math

import ezdxf
import pytest
from ezdxf.math import Matrix44
from shapely.affinity import rotate
from shapely.geometry import Polygon
from shapely.ops import unary_union

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.adapters.ifc.reader import read_ifc
from api.engine.check import check_glb
from api.engine.exporters.glb import build_scene, export_glb
from api.engine.exporters.ifc import build_ifc
from api.engine.geometry2d.stairs import turn_of, turned
from api.engine.geometry3d.extrude import build_meshes

TURNS = [0, 0.4, 30, 63, 90, 200]


def _house(tmp_path, turn, *, flights=True, arrow_off=0, params=None):
    """12 x 9 m: a stair, a ramp, a block stair without an arrow, a rectangular and an L-shaped column."""
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()

    def ring(layer, pts):
        msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer})

    def rect(layer, x0, y0, x1, y1):
        ring(layer, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)])

    for x0, y0, x1, y1 in ((0, 0, 12000, 9000), (200, 200, 11800, 8800)):
        c = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        for a, b in zip(c, c[1:] + c[:1], strict=True):
            msp.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    if flights:
        rect("A-FLOR-STRS", 600, 600, 5350, 1600)
        msp.add_line((5000, 1100), (900, 1100 + arrow_off), dxfattribs={"layer": "A-FLOR-STRS"})
        rect("A-FLOR-RAMP", 7000, 2600, 8200, 8600)
        msp.add_line((7600, 2700), (7600, 8500), dxfattribs={"layer": "A-FLOR-RAMP"})
        rect("A-COLS", 3000, 5000, 3400, 5600)
        ring("A-COLS", [(5000, 5000), (5600, 5000), (5600, 5200), (5200, 5200), (5200, 5600), (5000, 5600)])
        run = doc.blocks.new("STAIR_RUN")
        for n in range(11):
            run.add_line((0, n * 280), (1000, n * 280))
        msp.add_blockref("STAIR_RUN", (9500, 3000), dxfattribs={"layer": "SYMB"})
    for e in msp:
        e.transform(Matrix44.z_rotate(math.radians(turn)))
    path = tmp_path / f"house_{turn}.dxf"
    doc.saveas(path)
    return read_dxf(path, 3000, ceiling_height=3000, building_type="residential", params=params or {})


def _floor(p):
    return p.buildings[0].floors[0]


def _measured(p):
    """Every size of the flights and columns, none of their places."""
    f = _floor(p)
    value = lambda m: None if m is None else round(m.value, 3)
    sides = lambda poly: sorted(round(math.dist(a, b), 3) for a, b in zip(poly, poly[1:] + poly[:1], strict=True))
    return (
        sorted(((sides(s.polygon), s.riser_count, value(s.riser_height), value(s.tread_depth), value(s.total_rise)) for s in f.stairs), key=str),
        [(sides(r.polygon), round(r.slope, 9), value(r.rise), value(r.thickness)) for r in f.ramps],
        sorted((c.shape, sides(c.polygon), value(c.height)) for c in f.columns),
        sorted(round(sum(Polygon(h).area for h in c.holes)) for c in f.ceilings),
    )


@pytest.mark.parametrize("turn", TURNS[1:])
def test_a_turned_house_has_the_same_flights_and_columns(tmp_path, turn):
    level, p = _house(tmp_path, 0), _house(tmp_path, turn)
    assert (len(_floor(p).stairs), len(_floor(p).ramps), len(_floor(p).columns)) == (2, 1, 2)
    assert _measured(p) == _measured(level)
    assert sorted(i.code for i in p.issues) == sorted(i.code for i in level.issues)
    order = ["not_checked", "to_check", "checked"]
    assert order.index(p.check.status) >= order.index(level.check.status)
    # in the plan each thing stands where the drawing has it, and climbs the way it did
    for kind in ("stairs", "ramps", "columns"):
        drawn = unary_union([rotate(Polygon(x.polygon), turn, origin=(0, 0)) for x in getattr(_floor(level), kind)])
        assert unary_union([Polygon(x.polygon) for x in getattr(_floor(p), kind)]).symmetric_difference(drawn).area < 1
    way = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1)}
    (st,) = [s for s in _floor(p).stairs if s.riser_count]
    (rp,) = _floor(p).ramps
    for flight, was in ((st, (-1, 0)), (rp, (0, 1))):
        assert turned([way[flight.direction]], flight.turn)[0] == pytest.approx(turned([was], turn)[0], abs=1e-6)


@pytest.mark.parametrize("turn", TURNS)
def test_the_3d_file_and_ifc_of_a_turned_house_match_the_model(tmp_path, turn):
    p, level = _house(tmp_path, turn), _house(tmp_path, 0)
    assert check_glb(p, export_glb(build_scene(p))) == []
    solids = lambda f: sorted(m.volume for k, m in build_meshes(f).items() if k.startswith(("stair", "ramp", "col-")))
    assert len(solids(_floor(p))) == 4 and solids(_floor(p)) == pytest.approx(solids(_floor(level)), rel=1e-6)
    path = tmp_path / "rt.ifc"
    path.write_bytes(build_ifc([(p, (0, 0))])[0])
    back = read_ifc(path)
    assert "ifc_stair_approximated" not in {i.code for i in back.issues}
    (a,), (b,) = ([s for s in _floor(q).stairs if s.riser_count] for q in (p, back))
    assert (b.riser_count, b.direction) == (a.riser_count, a.direction) and b.turn == pytest.approx(a.turn, abs=1e-3)
    assert Polygon(a.polygon).symmetric_difference(Polygon(b.polygon)).area < 100


def test_an_arrow_askew_in_a_turned_stair_gives_no_direction(tmp_path):
    p = _house(tmp_path, 30, arrow_off=300)
    assert "stair_direction_unusable" in {i.code for i in p.issues}
    assert not [s for s in _floor(p).stairs if s.direction]


@pytest.mark.parametrize("turn", [0, 0.4, 30, 63])
def test_a_turned_terrace_gets_its_outside_stair(tmp_path, turn):
    p, level = (_house(tmp_path, t, flights=False, params={"roof_type": "terrace"}) for t in (turn, 0))
    (st,), (was,) = _floor(p).stairs, _floor(level).stairs
    assert (st.riser_count, st.tread_depth, st.roof_id) == (was.riser_count, was.tread_depth, was.roof_id)
    assert Polygon(st.polygon).area == pytest.approx(Polygon(was.polygon).area, rel=1e-5)
    (roof,) = _floor(p).roofs
    assert Polygon(st.polygon).distance(Polygon(roof.polygon)) < 0.01
    assert check_glb(p, export_glb(build_scene(p))) == []


def test_turn_of_gives_the_nearest_axis_and_the_rest():
    assert turn_of(-5, 0) == ("-x", 0) and turn_of(0, 2) == ("+y", 0)
    direction, turn = turn_of(math.cos(math.radians(63)), math.sin(math.radians(63)))
    assert direction == "+y" and turn == pytest.approx(-27)
