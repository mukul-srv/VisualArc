"""Walls drawn as 3-4 parallel lines (R4 S3): read as one wall only when every line has the same run and nothing sits between."""

from itertools import pairwise

import ezdxf
import pytest

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.geometry2d.walls import Segment, pair_walls
from api.engine.settings import DEFAULTS


def _h(handle, y, x0=0.0, x1=6000.0):
    return Segment(handle, "A-WALL", (x0, y), (x1, y))


def _codes(issues):
    return [i.code for i in issues]


@pytest.mark.parametrize("name, offsets", [
    ("brick cavity 102+50+102", (0, 102, 152, 254)),
    ("lined wall 12.5+90+12.5", (0, 12.5, 102.5, 115)),
    ("three lines, a lining 40 thick", (0, 40, 215)),
])
def test_parallel_lines_over_one_run_are_one_wall(name, offsets):
    walls, issues = pair_walls([_h(f"h{n}", y) for n, y in enumerate(offsets)])
    (w,) = walls
    assert w.cavity and w.thickness == pytest.approx(offsets[-1])
    assert (w.start[1], w.end[1]) == pytest.approx((offsets[-1] / 2,) * 2) and (w.start[0], w.end[0]) == (0, 6000)
    assert [s.handle for s in w.sources[:2]] == ["h0", f"h{len(offsets) - 1}"] and len(w.sources) == len(offsets)
    (note,) = [i for i in issues if i.code == "cavity_wall_read"]
    assert note.severity == "warning" and len(note.sources) == len(offsets)
    assert "ambiguous_pairing" not in _codes(issues)


def test_vertical_cavity_wall():
    walls, _ = pair_walls([Segment(f"v{n}", "A-WALL", (x, 0), (x, 4000)) for n, x in enumerate((0, 102, 152, 254))])
    (w,) = walls
    assert w.cavity and (w.start, w.end) == ((127.0, 0), (127.0, 4000))


def test_leaf_gap_leaf_edge_is_the_thinnest_wall():
    thin = DEFAULTS.wall_thickness_min_mm
    def read(gap):
        a, b = 100.0, 100.0 + gap
        return pair_walls([_h(f"h{n}", y) for n, y in enumerate((0, a, b, b + 100))])[0]
    (w,) = read(thin)  # 100/50/100: a cavity as thin as the thinnest wall is one cavity wall
    assert w.cavity and w.thickness == pytest.approx(200 + thin)
    two = read(thin - 1)  # 100/49/100: thinner than any wall, so two walls close together
    assert len(two) == 2 and not any(w.cavity for w in two)


def test_two_thin_walls_with_a_corridor_stay_two_walls():
    walls, issues = pair_walls([_h("a", 0), _h("b", 100), _h("c", 1100), _h("d", 1200)])
    assert [(w.thickness, w.cavity) for w in walls] == [(100, False), (100, False)]
    assert "cavity_wall_read" not in _codes(issues)


def test_a_cupboard_line_beside_a_wall_is_not_a_cavity():
    short = _h("cup", 300, 1000, 2500)  # beside the wall, not along its whole run
    walls, issues = pair_walls([_h("a", 0), _h("b", 200), short])
    assert not any(w.cavity for w in walls) and "cavity_wall_read" not in _codes(issues)


def test_another_line_between_blocks_the_stack():
    mid = _h("mid", 120, 1000, 2500)  # four lines, but one of them is not over the same run
    walls, issues = pair_walls([_h("a", 0), _h("b", 100), _h("c", 200), mid])
    assert not any(w.cavity for w in walls) and "cavity_wall_read" not in _codes(issues)


def test_too_thick_too_many_or_evenly_spaced_lines_stay_blocked_as_ambiguous():
    for ys in ((0, 300, 700), (0, 100, 200, 300, 400), (0, 200, 400), (0, 200, 320)):  # the last two: no thin gap
        walls, issues = pair_walls([_h(f"h{n}", y) for n, y in enumerate(ys)])
        assert not any(w.cavity for w in walls) and "cavity_wall_read" not in _codes(issues)
        assert "ambiguous_pairing" in _codes(issues)


def test_cavity_wall_in_a_room_has_inferred_thickness_and_keeps_its_layers(tmp_path):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for y in (0, 102, 152, 254):  # the south wall, a brick cavity
        msp.add_line((0, y), (6000, y), dxfattribs={"layer": "A-WALL"})
    for x0, y0, x1, y1 in ((0, 0, 200, 4000), (5800, 0, 6000, 4000)):  # the side walls (two faces each)
        for x in (x0, x1):
            msp.add_line((x, y0), (x, y1), dxfattribs={"layer": "A-WALL"})
    for y in (3800, 4000):
        msp.add_line((0, y), (6000, y), dxfattribs={"layer": "A-WALL"})
    doc.saveas(tmp_path / "c.dxf")
    p = read_dxf(tmp_path / "c.dxf", 2700, ceiling_height=2700)
    f = p.buildings[0].floors[0]
    (south,) = [w for w in f.walls if w.thickness.value > 250]
    assert south.thickness.value == pytest.approx(254) and south.thickness.source == "inferred" and len(south.sources) == 4
    assert "cavity_wall_read" in _codes(p.issues) and "ambiguous_pairing" not in _codes(p.issues)


def _room(tmp_path, south, marker=None, partition=None, layer_marker="A-DOOR"):
    """A 6000 x 4000 room whose south wall is drawn with the lines at `south` (y); a marker rectangle and a
    partition (x of its two faces, from the south wall to the north wall) are optional."""
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    doc.layers.add(layer_marker)
    msp = doc.modelspace()
    top = south[-1]
    for y in south:
        msp.add_line((0, y), (6000, y), dxfattribs={"layer": "A-WALL"})
    for x in (0, 200, 5800, 6000):  # the side walls: from the south wall's top face to the north wall
        msp.add_line((x, top), (x, 3800 if x in (200, 5800) else 4000), dxfattribs={"layer": "A-WALL"})
    for y in (3800, 4000):
        msp.add_line((0, y), (6000, y), dxfattribs={"layer": "A-WALL"})
    if partition:
        for x in partition:
            msp.add_line((x, top), (x, 3800), dxfattribs={"layer": "A-WALL"})
    if marker:
        x0, x1 = marker
        msp.add_lwpolyline([(x0, 0), (x1, 0), (x1, top), (x0, top)], close=True, dxfattribs={"layer": layer_marker})
    doc.saveas(tmp_path / "r.dxf")
    return read_dxf(tmp_path / "r.dxf", 2700, ceiling_height=2700)


@pytest.mark.parametrize("south", [(0, 102, 152, 254), (0, 12.5, 102.5, 115)])
@pytest.mark.parametrize("layer, kind", [("A-DOOR", "door"), ("A-GLAZ", "window")])
def test_a_marker_across_a_cavity_wall_cuts_every_line_and_makes_one_opening(tmp_path, south, layer, kind):
    p = _room(tmp_path, south, marker=(2000, 3000), layer_marker=layer)
    f = p.buildings[0].floors[0]
    codes = _codes(p.issues)
    assert [o.kind for o in f.openings] == [kind] and f.openings[0].width.value == pytest.approx(1000)
    assert "ambiguous_pairing" not in codes and not [i for i in p.issues if i.severity == "blocking"]
    assert len([w for w in f.walls if w.thickness.value == pytest.approx(south[-1])]) == 1  # one wall, the opening cut in it


def test_thin_gap_must_be_thinner_than_a_wall_not_equal_to_the_thinnest():
    walls, issues = pair_walls([_h(f"h{n}", y) for n, y in enumerate((0, 50, 100))])
    assert not any(w.cavity for w in walls) and "cavity_wall_read" not in _codes(issues)


def test_a_partition_meeting_a_cavity_wall_still_closes_two_rooms(tmp_path):
    p = _room(tmp_path, (0, 102, 152, 254), partition=(2900, 3100))
    f = p.buildings[0].floors[0]
    assert len(f.rooms) == 2 and not [i for i in p.issues if i.severity == "blocking"]
    assert "ambiguous_pairing" not in _codes(p.issues)


def _bend(inner_line):
    """A 200 thick wall along x bending 45 degrees into a second 200 wall (mitred offsets of the centreline);
    `inner_line` adds a line 40 mm inside the second wall's lower face."""
    from shapely.geometry import LineString

    from api.engine.geometry2d.walls import find_junctions
    centre = LineString([(0, 0), (2000, 0), (2000 + 1000 * 2 ** 0.5 / 1, 1000 * 2 ** 0.5)])
    segs = []
    for n, side in enumerate((100, -100)):
        pts = list(centre.offset_curve(side, join_style=2).coords)
        segs += [Segment(f"f{n}{k}", "A-WALL", a, b) for k, (a, b) in enumerate(pairwise(pts))]
    if inner_line:
        low = next(s for s in segs if s.handle == "f11")  # the second wall's lower face
        dx, dy = low.end[0] - low.start[0], low.end[1] - low.start[1]
        d = (dx * dx + dy * dy) ** 0.5
        off = (-dy / d * -40, dx / d * -40)  # towards the wall's inside
        segs.append(Segment("inner", "A-WALL", (low.start[0] + off[0], low.start[1] + off[1]), (low.end[0] + off[0], low.end[1] + off[1])))
    walls, _ = pair_walls(segs)
    return walls, find_junctions(segs, walls)[0]  # must not raise


def test_a_mitred_bend_with_a_cavity_leg_is_not_read_as_a_cavity_wall():
    # a mitred face is longer on the outside of the bend, so the lines of the leg no longer share one run: the
    # leg stays unpaired / ambiguous (reported), never a wall with a wrong thickness
    walls, _ = _bend(True)
    assert not any(w.cavity for w in walls) and all(w.thickness == 200 for w in walls)


def test_two_walls_with_a_gap_narrower_than_any_wall_stay_two_walls():
    walls, issues = pair_walls([_h(f"h{n}", y) for n, y in enumerate((0, 100, 140, 240))])
    assert not any(w.cavity for w in walls) and "cavity_wall_read" not in _codes(issues)
    assert [w.thickness for w in walls] == [100, 100]


@pytest.mark.parametrize("flip", [False, True])
@pytest.mark.parametrize("face", [[(100, 3900)], [(0, 2000), (2000, 4000)]])  # the fourth face shorter, or in pieces
def test_two_walls_whose_fourth_face_has_its_own_run_stay_two_walls(flip, face):
    y = (lambda v: 240 - v) if flip else (lambda v: v)
    lines = [_h(f"h{n}", y(v), 0, 4000) for n, v in enumerate((0, 100, 140))]
    lines += [_h(f"f{n}", y(240), a, b) for n, (a, b) in enumerate(face)]
    walls, issues = pair_walls(lines)
    assert walls and all(w.thickness == 100 and not w.cavity for w in walls)
    assert {w.start[1] for w in walls} == {50, 190}
    assert "cavity_wall_read" not in _codes(issues) and "ambiguous_pairing" not in _codes(issues)


def test_three_lines_with_nothing_beyond_the_thin_gap_stay_one_cavity_wall():
    (w,) = pair_walls([_h(f"h{n}", v) for n, v in enumerate((0, 100, 140))])[0]
    assert w.cavity and w.thickness == 140
