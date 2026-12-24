"""Curved walls: ARC, CIRCLE and bulged LWPOLYLINE wall lines are cut into chords that behave as one smooth wall
(adapters/dxf/arcs.py). Plans are built here with ezdxf; expected values come from the circle formulas."""

import math
from dataclasses import replace

import ezdxf
import ifcopenshell
import numpy as np
import pytest
from roofkit import sheet, volume_of_overlap, z_at
from shapely.geometry import LineString, Polygon

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.canonical.model import SourceRef
from api.engine.edits import RemoveOpening, SetOpening
from api.engine.exporters.glb import build_scene, export_glb
from api.engine.exporters.ifc import build_ifc
from api.engine.geometry2d.openings import Marker, Segment, cut_walls_at_turned_markers
from api.engine.geometry3d.roof_parts import build_roof_parts
from api.engine.settings import DEFAULTS

T = 200.0  # wall thickness
QUARTER = math.tan(math.pi / 8)  # bulge of a 90 degree segment


def _doc(*layers):
    doc = ezdxf.new("R2018", setup=False)
    doc.units = ezdxf.units.MM
    for name in ("A-WALL", "A-DOOR", "A-GLAZ", *layers):
        doc.layers.add(name)
    return doc


def _ring(msp, r, centre=(0.0, 0.0), layer="A-WALL"):
    """A circle of radius r as a closed LWPOLYLINE of four 90 degree bulged segments."""
    pts = [(centre[0] + r * math.cos(a), centre[1] + r * math.sin(a), QUARTER) for a in (0, math.pi / 2, math.pi, 1.5 * math.pi)]
    msp.add_lwpolyline(pts, format="xyb", close=True, dxfattribs={"layer": layer})


def _read(tmp_path, doc, settings=DEFAULTS, **kw):
    path = tmp_path / "c.dxf"
    doc.saveas(path)
    return read_dxf(path, 2700, ceiling_height=2700, settings=settings, **kw)


def _floor(p):
    return p.buildings[0].floors[0]


def _codes(p):
    return [i.code for i in p.issues]


def _round_room(tmp_path, r=2400.0, settings=DEFAULTS):
    doc = _doc()
    msp = doc.modelspace()
    _ring(msp, r + T / 2)
    _ring(msp, r - T / 2)
    return _read(tmp_path, doc, settings)


def _d_room(tmp_path, length=6000.0, r=2000.0):
    """A rectangle `length` long whose right end is a semicircle (centre on its end line), faces +-T/2."""
    doc = _doc()
    for off in (T / 2, -T / 2):
        doc.modelspace().add_lwpolyline(
            [(-off, -(r + off), 0), (length, -(r + off), 1), (length, r + off, 0), (-off, r + off, 0)],
            format="xyb", close=True, dxfattribs={"layer": "A-WALL"})
    return _read(tmp_path, doc)


def _sagitta_polygon_area(r, chords):  # area of the regular polygon the chords make
    return 0.5 * chords * r * r * math.sin(2 * math.pi / chords)


def test_round_room_closes_with_the_circle_area_and_no_joint_issues(tmp_path):
    p = _round_room(tmp_path)
    f = _floor(p)
    (room,) = f.rooms
    chords = len(f.walls)
    assert chords == len(f.junctions) and 8 <= chords <= DEFAULTS.arc_max_chords
    r_in = 2400 - T / 2  # the clear room is bounded by the inner ring
    assert room.area.value == pytest.approx(math.pi * r_in**2, rel=0.01)
    assert room.area.value == pytest.approx(_sagitta_polygon_area(r_in, chords), rel=0.002)
    bad = {"corner_square_inferred", "unexplained_region", "room_outline_open", "unsupported_arc",
           "unpaired_segment", "non_orthogonal_segment", "unsupported_entity"}
    assert not bad & set(_codes(p))


def test_chords_keep_the_source_handle_and_say_how_they_were_cut(tmp_path):
    p = _round_room(tmp_path)
    f = _floor(p)
    handles = {s.entity_handle for w in f.walls for s in w.sources}
    notes = [i for i in p.issues if i.code == "arc_tessellated"]
    assert {i.sources[0].entity_handle for i in notes} == handles and len(handles) == 2
    assert all("radius" in i.message and "sweep 360.0 deg" in i.message and "straight chords" in i.message for i in notes)
    assert all(w.thickness.source == "source_extracted" for w in f.walls)
    assert max(abs(w.thickness.value - T) for w in f.walls) < 1.0  # a chord pair is slightly closer than the radii


def test_sagitta_stays_within_the_limit_and_chord_count_is_capped(tmp_path):
    p = _round_room(tmp_path)
    assert not [i for i in p.issues if i.code == "arc_chords_coarse"]
    capped = _round_room(tmp_path, settings=replace(DEFAULTS, arc_max_chords=12))
    f = _floor(capped)
    assert len(f.walls) <= 4 * 12  # four 90 degree segments, 12 chords each at most
    coarse = next(i for i in capped.issues if i.code == "arc_chords_coarse" and "limit of 12" in i.message)
    assert "sagitta limit" in coarse.message  # reported, never silent
    assert _floor(capped).rooms  # still a closed room


def test_deterministic(tmp_path):
    a, b = _round_room(tmp_path), _round_room(tmp_path)
    assert _floor(a).model_dump() == _floor(b).model_dump()
    assert [i.model_dump() for i in a.issues] == [i.model_dump() for i in b.issues]


def test_d_room_one_arc_wall(tmp_path):
    p = _d_room(tmp_path)
    f = _floor(p)
    (room,) = f.rooms
    r, length = 2000 - T / 2, 6000.0
    # clear room: x from T/2 to the arc centre line, +-r high, plus the half disc
    assert room.area.value == pytest.approx((length - T / 2) * 2 * r + math.pi * r * r / 2, rel=0.005)
    assert len(f.junctions) == len(f.walls) and len(f.walls) > 4
    assert not {"corner_square_inferred", "unexplained_region", "room_outline_open", "unsupported_arc"} & set(_codes(p))
    # the straight walls kept their own handle, the arc chords are sourced to the polylines
    assert {s.entity_handle for w in f.walls for s in w.sources} == {i.sources[0].entity_handle for i in p.issues if i.code == "arc_tessellated"}


def test_arc_and_circle_entities_pair_like_polyline_arcs(tmp_path):
    doc = _doc()
    msp = doc.modelspace()
    for r in (2500, 2300):
        msp.add_circle((0, 0), r, dxfattribs={"layer": "A-WALL"})
    p = _read(tmp_path, doc)
    (room,) = _floor(p).rooms
    assert room.area.value == pytest.approx(math.pi * 2300**2, rel=0.01)
    doc = _doc()
    for r in (2500, 2300):  # a half ring from 0 to 180 degrees closed by two straight end caps
        doc.modelspace().add_arc((0, 0), r, 0, 180, dxfattribs={"layer": "A-WALL"})
    doc.modelspace().add_line((2300, 0), (2500, 0), dxfattribs={"layer": "A-WALL"})
    doc.modelspace().add_line((-2300, 0), (-2500, 0), dxfattribs={"layer": "A-WALL"})
    p = _read(tmp_path, doc)
    assert len(_floor(p).walls) > 8
    assert "unsupported_entity" not in _codes(p)


def _quarter_arc_with_door(tmp_path, door_len=900.0, at_deg=45.0, **kw):
    """A free-standing quarter arc wall (radius 3000 centreline, 0 to 90 degrees) and a door marker on it."""
    doc = _doc()
    msp = doc.modelspace()
    for r in (3000 + T / 2, 3000 - T / 2):
        msp.add_arc((0, 0), r, 0, 90, dxfattribs={"layer": "A-WALL"})
    a = math.radians(at_deg)
    c, u = (3000 * math.cos(a), 3000 * math.sin(a)), (-math.sin(a), math.cos(a))
    n = (u[1] * -1, u[0])  # outward
    w, h = door_len / 2, T / 2
    corners = [(c[0] + u[0] * s + n[0] * t, c[1] + u[1] * s + n[1] * t) for s, t in ((-w, -h), (w, -h), (w, h), (-w, h))]
    msp.add_lwpolyline(corners, close=True, dxfattribs={"layer": "A-DOOR"})
    return _read(tmp_path, doc, **kw)


def test_door_on_a_curved_wall_lands_on_one_chord(tmp_path):
    p = _quarter_arc_with_door(tmp_path)
    f = _floor(p)
    (door,) = [o for o in f.openings if o.kind == "door"]
    assert door.width.value == pytest.approx(900.0, abs=1.0)
    assert "opening_snapped_to_chord" in _codes(p) and "opening_straddles_chords" not in _codes(p)
    wall = next(w for w in f.walls if w.id == door.wall_id)
    assert any(s.entity_handle for s in wall.sources)
    assert not {"unsupported_arc", "unsupported_entity", "invalid_opening_marker"} & set(_codes(p))
    # the wall and the opening export: GLB scene and IFC walls (one per chord piece) build without error
    scene = build_scene(p)
    assert len(export_glb(scene)) > 1000
    assert all(np.isfinite(g.vertex_normals).all() for g in scene.geometry.values())  # no degenerate sliver faces
    data, ifc_issues = build_ifc([(p, (0.0, 0.0))])
    names = {w.Name for w in ifcopenshell.file.from_string(data.decode()).by_type("IfcWall")}
    assert {w.id for w in f.walls} <= names  # every chord wall is an IfcWall
    assert not [i for i in ifc_issues if i["code"] != "ifc_facade_proxy"]  # facade parts are proxies by design


def test_several_openings_on_one_ring_each_get_a_chord(tmp_path):
    doc = _doc()
    msp = doc.modelspace()
    _ring(msp, 3100)
    _ring(msp, 2900)
    for deg, layer in ((270, "A-DOOR"), (330, "A-GLAZ"), (30, "A-GLAZ"), (90, "A-GLAZ"), (150, "A-GLAZ"), (210, "A-GLAZ")):
        a = math.radians(deg)
        c, u, n = (3000 * math.cos(a), 3000 * math.sin(a)), (-math.sin(a), math.cos(a)), (math.cos(a), math.sin(a))
        msp.add_lwpolyline([(c[0] + u[0] * s + n[0] * t, c[1] + u[1] * s + n[1] * t)
                            for s, t in ((-500, -T / 2), (500, -T / 2), (500, T / 2), (-500, T / 2))],
                           close=True, dxfattribs={"layer": layer})
    p = _read(tmp_path, doc)
    openings = _floor(p).openings
    assert len({o.sources[0].entity_handle for o in openings}) == 6
    assert len(openings) == 1 + 5 * 3  # the door keeps one leaf; each 1000 mm window is three panes
    assert not [i for i in p.issues if i.severity == "blocking"]
    assert "opening_straddles_chords" not in _codes(p)


def test_opening_chord_is_the_opening_plus_the_margin_and_the_gap_is_reported(tmp_path):
    p = _quarter_arc_with_door(tmp_path)
    m = DEFAULTS.arc_opening_margin_mm
    half = (900 / 2 + m) / (3000 - T / 2)  # sin of the half angle on the inner face
    expected = (3000 + T / 2) * (1 - math.cos(math.asin(half)))  # outer face, the larger gap
    note = next(i for i in p.issues if i.code == "arc_tessellated" and "radius 3100.0" in i.message)
    got = float(note.message.split("largest sagitta ")[1].split(" mm")[0])
    assert got == pytest.approx(expected, rel=0.05) and got < DEFAULTS.arc_chord_sagitta_mm * 20
    assert not [i for i in p.issues if i.code.startswith("short_cross_pair")]


def test_door_running_past_the_wall_end_is_reported_not_moved(tmp_path):
    p = _quarter_arc_with_door(tmp_path, at_deg=3.0)  # 157 mm from the arc end, 450 mm half length
    assert "opening_straddles_chords" in _codes(p) and "opening_snapped_to_chord" not in _codes(p)


def test_arcs_off_the_wall_layers_and_unsupported_curves_stay_as_before(tmp_path):
    doc = _doc("A-FLOR")
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0, 0), (4000, 0, 0.5), (4000, 3000, 0), (0, 3000, 0)], format="xyb", close=True,
                       dxfattribs={"layer": "A-FLOR"})  # a bulge on the floor layer: unsupported as before
    msp.add_ellipse((0, 0), (2000, 0), 0.5, dxfattribs={"layer": "A-WALL"})
    msp.add_spline([(0, 0), (500, 800), (1000, 0)], dxfattribs={"layer": "A-WALL"})
    p = _read(tmp_path, doc)
    codes = _codes(p)
    assert codes.count("unsupported_arc") == 1  # the floor-layer polyline only
    assert codes.count("unsupported_entity") == 2  # ELLIPSE and SPLINE walls
    assert "arc_tessellated" not in codes


def test_a_bulge_of_nearly_a_full_turn_is_reported_not_read(tmp_path):
    doc = _doc()
    doc.modelspace().add_lwpolyline([(0, 0, 1e6), (1000, 0, 0), (1000, 800, 0)], format="xyb",
                                    dxfattribs={"layer": "A-WALL"})
    p = _read(tmp_path, doc)
    assert "unsupported_arc" in _codes(p) and "arc_tessellated" not in _codes(p)


def test_a_lone_arc_face_is_reported_unpaired(tmp_path):
    doc = _doc()
    doc.modelspace().add_arc((0, 0), 2000, 0, 90, dxfattribs={"layer": "A-WALL"})
    assert "arc_unpaired" in _codes(_read(tmp_path, doc))


def test_extruded_arc_matches_its_mirror(tmp_path):
    doc = _doc()
    for r in (2100, 1900):
        arc = doc.modelspace().add_arc((0, 0), r, 0, 90, dxfattribs={"layer": "A-WALL"})
        arc.dxf.extrusion = (0, 0, -1)
    p = _read(tmp_path, doc)
    xs = [x for w in _floor(p).walls for x in (w.centreline.start[0], w.centreline.end[0])]
    assert max(xs) < 0 + 1e-6 and min(xs) < -1900  # drawn mirrored about the y axis: the quarter lies at x < 0


def _room_with_openings(tmp_path, kind, roof_type):
    doc = _doc()
    msp = doc.modelspace()
    if kind == "round":
        _ring(msp, 3100)
        _ring(msp, 2900)
        spots = ((270, "A-DOOR"), (30, "A-GLAZ"), (150, "A-GLAZ"))
        for deg, layer in spots:
            a = math.radians(deg)
            c, u, n = (3000 * math.cos(a), 3000 * math.sin(a)), (-math.sin(a), math.cos(a)), (math.cos(a), math.sin(a))
            msp.add_lwpolyline([(c[0] + u[0] * s + n[0] * t, c[1] + u[1] * s + n[1] * t)
                                for s, t in ((-450, -T / 2), (450, -T / 2), (450, T / 2), (-450, T / 2))],
                               close=True, dxfattribs={"layer": layer})
    else:
        for off in (T / 2, -T / 2):
            msp.add_lwpolyline([(-off, -(2500 + off), 0), (6000, -(2500 + off), 1), (6000, 2500 + off, 0), (-off, 2500 + off, 0)],
                               format="xyb", close=True, dxfattribs={"layer": "A-WALL"})
        msp.add_lwpolyline([(1000, -2600), (1900, -2600), (1900, -2400), (1000, -2400)], close=True, dxfattribs={"layer": "A-DOOR"})
        msp.add_lwpolyline([(3000, 2400), (4200, 2400), (4200, 2600), (3000, 2600)], close=True, dxfattribs={"layer": "A-GLAZ"})
    path = tmp_path / "r.dxf"
    doc.saveas(path)
    return read_dxf(path, 2700, ceiling_height=2700, params={"roof_type": roof_type, "roof_pitch": 30})


@pytest.mark.parametrize("kind", ["round", "d"])
def test_hip_on_a_curved_plan_caps_every_visible_hip_and_the_caps_sit_on_the_roof(tmp_path, kind):
    (roof,) = _room_with_openings(tmp_path, kind, "hip").buildings[0].floors[0].roofs
    notes = []
    parts = build_roof_parts(roof, notes=notes)
    assert roof.kind == "hip" and "roof_ridge_cap_omitted" not in [c for c, _ in notes]
    cap, surf, low, h = parts["ridge"], parts["surface"], DEFAULTS.roof_ridge_cap_edge_mm, DEFAULTS.roof_ridge_cap_h_mm
    assert cap.is_watertight and cap.volume > 0
    lifts = []
    for x, y, z in {tuple(np.round(v, 6)) for v in cap.vertices}:
        lift = z - z_at(surf, x, y, up=True)
        lifts.append(lift)
        assert abs(lift) < 1e-3 or low - 1e-3 < lift < h + 1e-3, (x, y, lift)  # on the roof plane, or on the band between its edge and its crest
    assert max(lifts) == pytest.approx(h, abs=1e-3) and min(map(abs, lifts)) < 1e-3  # it does reach its crest, and it does rest on the roof
    assert volume_of_overlap(cap, sheet(parts), n=1500) == 0.0


@pytest.mark.parametrize("kind", ["round", "d"])
@pytest.mark.parametrize("roof_type", ["flat", "gable", "hip", "shed"])
def test_curved_plans_build_with_every_roof_type_and_the_facade(tmp_path, kind, roof_type):
    p = _room_with_openings(tmp_path, kind, roof_type)
    scene = build_scene(p)
    assert len(export_glb(scene)) > 1000
    nan = [n for n, g in scene.geometry.items() if not np.isfinite(g.vertex_normals).all()]
    assert not nan, nan
    names = " ".join(scene.geometry)
    assert "plinth" in names and "lintel" in names  # facade parts follow the chords
    # never silent: the roof is built, or what stopped it is recorded
    assert "roof-001" in scene.geometry or any(i.code.startswith("roof") for i in p.issues)
    assert len(p.buildings[0].floors[0].roofs) == 1  # one outline on every platform: no seams between the chords' walls
    assert not [i for i in p.issues if i.severity == "blocking"]


def _pline(msp, pts, layer="A-WALL", **kw):
    return msp.add_polyline2d(pts, dxfattribs={"layer": layer}, **kw)


def _poly_room(tmp_path, closed=True, extrusion=None, widths=False):
    doc = _doc()
    for off in (T / 2, -T / 2):  # a 5 x 4 m room, faces +-T/2 off the centre line
        pts = [(-off, -off), (5000 + off, -off), (5000 + off, 4000 + off), (-off, 4000 + off)]
        if extrusion:
            pts = [(-x, y) for x, y in pts]
        e = _pline(doc.modelspace(), pts, close=closed)
        if extrusion:
            e.dxf.extrusion = (0, 0, -1)
        if widths:
            e.dxf.default_start_width = e.dxf.default_end_width = 50
    return _read(tmp_path, doc)


def test_polyline_rectangle_room_reads_like_lwpolyline(tmp_path):
    p = _poly_room(tmp_path)
    f = _floor(p)
    (room,) = f.rooms
    assert len(f.walls) == 4 and room.area.value == pytest.approx((5000 - T) * (4000 - T))
    assert not {"unsupported_entity", "unpaired_segment", "polyline_width_ignored"} & set(_codes(p))


def test_polyline_open_has_no_closing_wall_and_closed_has(tmp_path):
    assert len(_floor(_poly_room(tmp_path, closed=False)).walls) == 3
    assert len(_floor(_poly_room(tmp_path, closed=True)).walls) == 4


def test_polyline_extrusion_minus_one_mirrors_into_the_plan(tmp_path):
    f = _floor(_poly_room(tmp_path, extrusion=True))
    (room,) = f.rooms
    assert room.area.value == pytest.approx((5000 - T) * (4000 - T))
    plain = _floor(_poly_room(tmp_path))  # (-x, y) in an extrusion -1 OCS is world (x, y)
    ends = lambda fl: sorted(tuple(round(v) for v in pt) for w in fl.walls for pt in (w.centreline.start, w.centreline.end))
    assert ends(f) == ends(plain)


def test_polyline_widths_are_ignored_and_reported(tmp_path):
    p = _poly_room(tmp_path, widths=True)
    assert "polyline_width_ignored" in _codes(p)
    assert all(abs(w.thickness.value - T) < 1.0 for w in _floor(p).walls)


def test_polyline_bulged_vertex_matches_the_lwpolyline_d_room(tmp_path):
    doc = _doc()
    for off in (T / 2, -T / 2):
        _pline(doc.modelspace(), [(-off, -(2000 + off), 0), (6000, -(2000 + off), 1), (6000, 2000 + off, 0), (-off, 2000 + off, 0)],
               format="xyb", close=True)
    p = _read(tmp_path, doc)
    q = _d_room(tmp_path)
    assert len(_floor(p).walls) == len(_floor(q).walls)
    assert _floor(p).rooms[0].area.value == pytest.approx(_floor(q).rooms[0].area.value, rel=1e-6)
    assert "arc_tessellated" in _codes(p) and "unsupported_entity" not in _codes(p)


def test_3d_polyline_is_reported_not_read(tmp_path):
    doc = _doc()
    doc.modelspace().add_polyline3d([(0, 0, 0), (5000, 0, 0), (5000, 4000, 100)], dxfattribs={"layer": "A-WALL"})
    p = _read(tmp_path, doc)
    issue = next(i for i in p.issues if i.code == "unsupported_entity" and "3D polyline" in i.message)
    assert issue.sources[0].layer == "A-WALL"


def _quarter_arc_with_two(tmp_path, window_len=800.0, window_layer="A-GLAZ", edits=()):
    doc = _doc()
    msp = doc.modelspace()
    for r in (3000 + T / 2, 3000 - T / 2):
        msp.add_arc((0, 0), r, 0, 90, dxfattribs={"layer": "A-WALL"})
    for deg, length, layer in ((25, 900.0, "A-DOOR"), (65, window_len, window_layer)):
        a = math.radians(deg)
        c, u, n = (3000 * math.cos(a), 3000 * math.sin(a)), (-math.sin(a), math.cos(a)), (math.cos(a), math.sin(a))
        msp.add_lwpolyline([(c[0] + u[0] * s + n[0] * t, c[1] + u[1] * s + n[1] * t)
                            for s, t in ((-length / 2, -T / 2), (length / 2, -T / 2), (length / 2, T / 2), (-length / 2, T / 2))],
                           close=True, dxfattribs={"layer": layer})
    return _read(tmp_path, doc, **({"edits": list(edits)} if edits else {}))


def test_opening_chord_deviates_from_the_arc_by_the_sagitta_of_the_opening_width_only(tmp_path):
    p = _quarter_arc_with_two(tmp_path)
    f = _floor(p)
    m, ri = DEFAULTS.arc_opening_margin_mm, 3000 - T / 2
    assert "opening_straddles_chords" not in _codes(p) and "opening_chord_deviates" not in _codes(p)
    assert len(f.openings) == 2
    for o in f.openings:
        w = next(w for w in f.walls if w.id == o.wall_id)
        a, b = w.centreline.start, w.centreline.end
        theta = math.asin((o.width.value / 2 + m) / ri)  # the chord spans the opening plus the margin on the inner face
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        assert 3000 - math.hypot(*mid) == pytest.approx(3000 * (1 - math.cos(theta)), abs=0.05)  # the centre line's sagitta
        assert math.dist(a, b) / 2 == pytest.approx(o.width.value / 2 + m, abs=0.1 * T)  # not the old 100 mm margin
    assert _floor(_quarter_arc_with_two(tmp_path)).model_dump() == f.model_dump()  # deterministic


def _assert_apertures_clear(floor):
    """No junction fill or other wall stands inside an opening (the 3D cut goes through the whole wall)."""
    walls = {w.id: w for w in floor.walls}
    rect = lambda a, b, t: LineString([a, b]).buffer(t / 2, cap_style="flat")
    solid = [Polygon(j.polygon) for j in floor.junctions]
    for o in floor.openings:
        hole = rect(o.span.start, o.span.end, walls[o.wall_id].thickness.value)
        others = solid + [rect(w.centreline.start, w.centreline.end, w.thickness.value)
                          for w in walls.values() if w.id != o.wall_id]
        assert max(hole.intersection(q).area for q in others) < 500.0, o.id  # mm2: under 3 mm along a 200 mm jamb


def test_a_wide_window_on_a_curve_is_split_into_panes(tmp_path):
    p = _quarter_arc_with_two(tmp_path, window_len=2000.0)
    f = _floor(p)
    panes = [o for o in f.openings if o.kind == "window"]
    assert len(panes) > 1 and len({o.sources[0].entity_handle for o in panes}) == 1
    assert len({o.id for o in f.openings}) == len(f.openings)
    for o in panes:
        chord = o.width.value + 2 * DEFAULTS.arc_opening_margin_mm
        assert 3100 - math.sqrt(3100**2 - (chord / 2) ** 2) <= DEFAULTS.arc_chord_sagitta_mm * 1.2
        assert o.width.value >= DEFAULTS.arc_opening_min_pane_mm
    (note,) = [i for i in p.issues if i.code == "opening_faceted"]
    assert note.severity == "warning" and f"{len(panes)} flat panes" in note.message
    assert not {"opening_chord_deviates", "opening_straddles_chords"} & set(_codes(p))
    assert not [i for i in p.issues if i.severity == "blocking"]
    _assert_apertures_clear(f)
    assert len(export_glb(build_scene(p))) > 1000


def test_a_wide_door_on_the_same_curve_keeps_one_leaf_and_warns(tmp_path):
    p = _quarter_arc_with_two(tmp_path, window_len=2000.0, window_layer="A-DOOR")
    assert len(_floor(p).openings) == 2 and "opening_faceted" not in _codes(p)
    (issue,) = [i for i in p.issues if i.code == "opening_chord_deviates"]
    assert "2000 mm wide" in issue.message and "limit 40 mm" in issue.message


def test_a_window_held_back_by_the_pane_minimum_still_warns(tmp_path):
    doc_settings = replace(DEFAULTS, arc_opening_min_pane_mm=5000.0)
    p = _read(tmp_path, _window_on_circle(2000.0), doc_settings)
    assert len(_floor(p).openings) == 1 and "opening_chord_deviates" in _codes(p)
    assert "opening_faceted" not in _codes(p)


def test_a_window_split_into_panes_still_past_the_limit_says_so_once(tmp_path):
    p = _read(tmp_path, _window_on_circle(2000.0), replace(DEFAULTS, arc_opening_min_pane_mm=900.0))
    assert len(_floor(p).openings) == 2 and "opening_chord_deviates" not in _codes(p)
    (note,) = [i for i in p.issues if i.code == "opening_faceted"]
    assert "over the 40 mm limit" in note.message


def test_a_short_turned_marker_that_is_not_a_pane_is_left_alone():
    h = math.sqrt(0.5)

    def at(x, y):
        return (h * (x - y), h * (x + y))

    faces = [Segment(f"F{v}", "A-WALL", at(0, v), at(3000, v)) for v in (-100, 100)]
    quad = tuple(at(x, y) for x, y in ((1000, -100), (1400, -100), (1400, 100), (1000, 100)))  # 400 x 200: both edges fit
    m = Marker("window", SourceRef(layer="A-GLAZ", entity_handle="M"), (0.0, 0.0, 0.0, 0.0), quad=quad)
    assert cut_walls_at_turned_markers(faces, [m]) == (faces, [])
    segs, issues = cut_walls_at_turned_markers(faces, [replace(m, pane=True)])
    assert len(segs) == 4 and [i.code for i in issues] == ["opening_cut_into_wall"]


def _window_on_circle(length):  # a window on the seam (angle 0) of a ring of radius 3000
    doc = _doc()
    for r in (3100, 2900):
        doc.modelspace().add_circle((0, 0), r, dxfattribs={"layer": "A-WALL"})
    doc.modelspace().add_lwpolyline([(2900, -length / 2), (3100, -length / 2), (3100, length / 2), (2900, length / 2)],
                                    close=True, dxfattribs={"layer": "A-GLAZ"})
    return doc


def test_a_window_on_the_seam_of_a_circle_is_split_into_panes(tmp_path):
    p = _read(tmp_path, _window_on_circle(1500.0))
    f = _floor(p)
    assert len(f.openings) > 1 and len(f.rooms) == 1
    assert "opening_faceted" in _codes(p) and "opening_chord_deviates" not in _codes(p)
    assert not [i for i in p.issues if i.severity == "blocking"]
    _assert_apertures_clear(f)


@pytest.mark.parametrize("which", [0, 1, -1])
def test_removing_one_pane_leaves_the_others(tmp_path, which):
    before = _floor(_quarter_arc_with_two(tmp_path, window_len=2000.0))
    panes = [o for o in before.openings if o.kind == "window"]
    target = panes[which]
    op = RemoveOpening(op="remove_opening", id="e1", target={
        "kind": "window", "handles": [s.entity_handle for s in target.sources],
        "start": target.span.start, "end": target.span.end})
    p = _quarter_arc_with_two(tmp_path, window_len=2000.0, edits=[op])
    left = [o for o in _floor(p).openings if o.kind == "window"]
    assert sorted(o.span.start for o in left) == sorted(o.span.start for o in panes if o is not target)
    assert not [i for i in p.issues if i.severity == "blocking"]


@pytest.mark.parametrize("which", [0, 1, -1])
def test_editing_one_pane_leaves_the_others(tmp_path, which):
    before = _floor(_quarter_arc_with_two(tmp_path, window_len=2000.0))
    panes = [o for o in before.openings if o.kind == "window"]
    target = panes[which]
    op = SetOpening(op="set_opening", id="e1", kind="window", height=900.0,
                    start=target.span.start, end=target.span.end, target={
                        "kind": "window", "handles": [s.entity_handle for s in target.sources],
                        "start": target.span.start, "end": target.span.end})
    p = _quarter_arc_with_two(tmp_path, window_len=2000.0, edits=[op])
    after = [o for o in _floor(p).openings if o.kind == "window"]
    assert len(after) == len(panes)
    (changed,) = [o for o in after if o.height.value == 900.0]
    assert changed.sources[0].entity_handle == "e1"
    assert math.dist(changed.span.start, target.span.start) < 1.0
    assert not [i for i in p.issues if i.severity == "blocking"]


def test_curved_wall_thickness_is_the_radii_difference(tmp_path):
    f = _floor(_round_room(tmp_path))
    assert f.walls and all(abs(w.thickness.value - T) < 1e-6 for w in f.walls)
    assert all(w.thickness.source == "source_extracted" for w in f.walls)


def test_sloped_wall_line_is_reported_and_still_built(tmp_path):
    doc = _doc()
    msp = doc.modelspace()
    msp.add_line((0, 0, 0), (4000, 0, 0), dxfattribs={"layer": "A-WALL"})
    msp.add_line((0, 200, 0), (4000, 200, 3000), dxfattribs={"layer": "A-WALL"})
    p = _read(tmp_path, doc)
    (i,) = [i for i in p.issues if i.code == "line_not_planar"]
    assert i.severity == "warning" and i.sources and "flattened" in i.message
    assert _floor(p).walls  # the sloped line is still a wall face
