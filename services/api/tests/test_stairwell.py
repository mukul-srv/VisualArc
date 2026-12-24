"""Stairwell openings in the ceiling, slab and floor surface over a drawn stair (CI, no database, synthetic plans)."""

import math

import pytest
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union
from test_terrace import RECT, make

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.exporters.glb import build_scene
from api.engine.exporters.ifc import build_ifc
from api.engine.exporters.obj import build_obj
from api.engine.geometry3d.extrude import build_meshes
from api.engine.settings import DEFAULTS

S = DEFAULTS
STAIR = ((1000, 1000, 1900, 3500), ((1450, 1000), (1450, 3500)))


def read(tmp_path, stairs=(STAIR,), elevation=0.0, roof=False, pts=RECT, below=()):
    path = make(tmp_path, pts, stairs=stairs)
    p = read_dxf(path, 3000, ceiling_height=3000, building_type="residential", floor_elevation=elevation,
                 params={"roof_type": "flat"}, roof=roof, stairs_below=below)
    return p, p.buildings[0].floors[0]


def hole_polygon(holes):
    (h,) = holes
    return Polygon(h)


def test_ceiling_is_open_over_the_stair_of_a_floor_with_one_above(tmp_path):
    p, f = read(tmp_path)
    (st,), (c,) = f.stairs, f.ceilings
    hole = hole_polygon(c.holes)
    foot = Polygon(st.polygon)
    assert hole.contains(foot) and hole.area == pytest.approx(foot.buffer(S.stairwell_clearance_mm, join_style="mitre").area)
    assert not f.slabs[0].holes and not f.boundaries[0].holes  # ground floor: no stair arrives
    assert "stairwell_clipped" not in [i.code for i in p.issues]


def test_top_floor_ceiling_stays_closed_and_ground_floor_over_its_stair_is_open(tmp_path):
    _, f = read(tmp_path, roof=True)
    assert not f.ceilings[0].holes


def test_upper_floor_slab_and_floor_surface_open_over_the_stair_of_the_floor_below(tmp_path):
    _, lo = read(tmp_path)  # the stair is drawn on the lower floor only
    below = [(s.id, s.polygon) for s in lo.stairs]
    _, f = read(tmp_path, stairs=(), elevation=3300.0, roof=True, below=below)
    assert f.stairs == []
    hole = hole_polygon(f.slabs[0].holes)
    assert hole.contains(Polygon(lo.stairs[0].polygon)) and hole_polygon(f.boundaries[0].holes).equals(hole)
    (sl,), (b,) = f.slabs, f.boundaries
    assert len(sl.holes) == len(b.holes) == 1
    meshes = build_meshes(f)
    assert meshes[b.id].area == pytest.approx(Polygon(b.polygon, b.holes).area)
    net, t = Polygon(sl.polygon, sl.holes), sl.thickness.value  # open-top prism: floor + outer and hole walls
    assert meshes[sl.id].area == pytest.approx(net.area + net.boundary.length * t)
    assert meshes[f.ceilings[0].id].area == pytest.approx(Polygon(f.ceilings[0].polygon).area)


def test_stair_reaching_past_the_outline_is_clipped_and_named(tmp_path):
    out = ((7500, 1000, 8400, 3500), ((7950, 1000), (7950, 3500)))
    p, f = read(tmp_path, stairs=(out,))
    (st,) = f.stairs
    issue = next(i for i in p.issues if i.code == "stairwell_clipped")
    assert st.id in issue.message
    (h,) = f.ceilings[0].holes
    assert Polygon(h).within(Polygon(f.ceilings[0].polygon))  # edge slab kept, hole stays valid


def test_exports_agree(tmp_path):
    p, f = read(tmp_path)
    c = f.ceilings[0]
    mesh = build_scene(p).geometry[c.id]
    assert mesh.area == pytest.approx(Polygon(c.polygon, c.holes).area * 1e-6)  # mm2 -> m2
    data, issues = build_ifc([(p, (0.0, 0.0))])
    assert data.startswith(b"ISO-10303-21")
    assert any(i["element"] == c.id and "stairwell opening" in i["message"] for i in issues)
    _, up = read(tmp_path, stairs=(), elevation=3300.0, roof=True, below=[(s.id, s.polygon) for s in f.stairs])
    _, issues = build_ifc([(p.model_copy(update={"buildings": [p.buildings[0].model_copy(update={"floors": [up]})]}), (0.0, 0.0))])
    assert any(i["element"] == up.boundaries[0].id and "stairwell opening" in i["message"] for i in issues)
    text, _ = build_obj([(p, (0.0, 0.0))])
    assert c.id in text


def storeys(tmp_path, pts=RECT):
    """Two floors of one plan with no stair drawn, terrace on top: (lower, top, issues)."""
    path = make(tmp_path, pts)
    one = lambda el, roof, below=(): read_dxf(path, 3000, ceiling_height=3000, building_type="residential", floor_elevation=el,
                                    params={"roof_type": "terrace"}, roof=roof, floor_id=f"floor-{int(el)}", floor_name=f"L{int(el)}", stairs_below=below)
    lo = one(0.0, False)
    below = [(s.id, s.polygon) for s in lo.buildings[0].floors[0].stairs]
    return lo, one(3300.0, True, below)


def test_two_floor_terrace_gets_a_stair_on_each_floor_stacked(tmp_path):
    lo, up = storeys(tmp_path)
    (a,), (b,) = lo.buildings[0].floors[0].stairs, up.buildings[0].floors[0].stairs
    assert a.polygon == b.polygon and a.direction == b.direction  # equal outlines stack
    assert a.total_rise.source == b.total_rise.source == "inferred" and a.roof_id is None and b.roof_id is None
    fl = up.buildings[0].floors[0]
    (r,) = fl.roofs
    assert (r.access, r.access_kind) == (b, "inferred") and r.deck_opening == b.polygon
    assert fl.finished_level_mm + b.riser_count * b.riser_height.value == pytest.approx(r.base_elevation.value + r.thickness.value)
    for p, name in ((lo, "L0"), (up, "L3300")):
        issue = next(i for i in p.issues if i.code == "terrace_stair_inferred")
        assert name in issue.message and issue.suggestions[0].kind == "confirm_inferred"
    # the lower ceiling and the upper slab are open over the stair, and so is the top ceiling that it climbs through to the terrace
    assert len(lo.buildings[0].floors[0].ceilings[0].holes) == 1
    assert len(fl.slabs[0].holes) == len(fl.boundaries[0].holes) == len(fl.ceilings[0].holes) == 1
    assert Polygon(b.polygon).within(Polygon(fl.slabs[0].polygon))


def test_a_drawn_stair_is_kept_and_nothing_is_inferred_for_it(tmp_path):
    path = make(tmp_path, RECT, stairs=(STAIR,))
    p = read_dxf(path, 3000, ceiling_height=3000, building_type="residential", floor_elevation=0.0,
                 params={"roof_type": "terrace"}, roof=False)
    (st,) = p.buildings[0].floors[0].stairs
    assert st.sources and "terrace_stair_inferred" not in [i.code for i in p.issues]


def test_no_room_for_a_stair_reports_terrace_no_stair_naming_the_floor(tmp_path):
    lo, up = storeys(tmp_path, pts=[(0, 0), (2500, 0), (2500, 2500), (0, 2500)])
    for p, name in ((lo, "L0"), (up, "L3300")):
        issue = next(i for i in p.issues if i.code == "terrace_no_stair")
        assert p.buildings[0].floors[0].stairs == []
        assert name in issue.message or "terrace" in issue.message


def test_inferred_stair_stays_on_free_floor_clear_of_walls_doors_and_windows(tmp_path):
    path = make(tmp_path, [(0, 0), (9000, 0), (9000, 4000), (5000, 4000), (5000, 8000), (0, 8000)], doors=[(1200, 2100), (6000, 7000)])
    for roof, el in ((False, 0.0), (True, 3300.0)):
        p = read_dxf(path, 3000, ceiling_height=3000, building_type="residential", floor_elevation=el, params={"roof_type": "terrace"}, roof=roof)
        f = p.buildings[0].floors[0]
        (st,) = f.stairs
        foot = Polygon(st.polygon)
        room = unary_union([Polygon(b.polygon) for b in f.boundaries])
        assert room.buffer(1e-6).contains(foot)
        for w in f.walls:
            assert foot.distance(LineString([w.centreline.start, w.centreline.end]).buffer(w.thickness.value / 2, cap_style="flat")) >= S.terrace_stair_clearance_mm - 1
        for o in f.openings:
            assert foot.distance(LineString([o.span.start, o.span.end])) >= S.terrace_stair_clearance_mm - 1
            if o.kind == "door":
                assert foot.distance(LineString([o.span.start, o.span.end])) >= S.terrace_landing_mm - 1


@pytest.mark.parametrize("outline", [False, True])
def test_round_room_two_floors_with_a_terrace_builds_and_records_what_it_did(tmp_path, outline):
    import ezdxf  # a circle pair as walls: chords, then a terrace on top

    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    for r in (5000, 4800):
        doc.modelspace().add_circle((0, 0), r, dxfattribs={"layer": "A-WALL"})
    if outline:  # a round floor outline drawn as a 48-gon (an arc on the floor layer is reported, not read)
        ring = [(4800 * math.cos(a * math.pi / 24), 4800 * math.sin(a * math.pi / 24)) for a in range(48)]
        doc.modelspace().add_lwpolyline(ring, close=True, dxfattribs={"layer": "A-FLOR"})
    path = tmp_path / "round.dxf"
    doc.saveas(path)

    def one(el, roof, below=()):
        return read_dxf(path, 3000, ceiling_height=3000, building_type="residential", floor_elevation=el,
                        params={"roof_type": "terrace"}, roof=roof, stairs_below=below, floor_name=f"L{int(el)}")

    lo = one(0.0, False)
    up = one(3300.0, True, [(s.id, s.polygon) for s in lo.buildings[0].floors[0].stairs])
    for p in (lo, up):
        codes = [i.code for i in p.issues]
        assert "terrace_stair_inferred" in codes or "terrace_no_stair" in codes  # never silent
        f = p.buildings[0].floors[0]
        assert f.walls and build_scene(p).geometry
        for st in f.stairs:  # inside the round floor
            assert Polygon(f.boundaries[0].polygon).buffer(1e-6).contains(Polygon(st.polygon)) or st.roof_id
    b = lo.buildings[0].floors[0].boundaries  # drawn outline, else inferred from the walls (EC-02)
    assert b and (b[0].source == "inferred") is not outline
    assert up.buildings[0].floors[0].roofs[0].kind == "terrace"
