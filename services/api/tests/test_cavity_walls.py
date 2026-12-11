"""Walls drawn as 3-4 parallel lines (R4 S3): read as one wall only when every line has the same run and nothing sits between."""

import ezdxf
import pytest

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.geometry2d.walls import Segment, pair_walls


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
