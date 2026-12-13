"""Single-line walls (read only when the double-line walls leave rooms open) and the unit suggestion."""

import sys
from pathlib import Path

import ezdxf

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.edits import EditsRequest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from scorecard import score

H = {"wall_height": 3000, "ceiling_height": 3000}


def _plan(tmp_path, top_double: bool, interior: bool = True, units: int = 4, scale: float = 1.0):
    """An 8 x 6 m building of 200 walls; the north wall is a double line or only its outer face; an interior
    wall (one line) splits it in two rooms named by their labels."""
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = units
    msp = doc.modelspace()

    def line(a, b):
        msp.add_line((a[0] * scale, a[1] * scale), (b[0] * scale, b[1] * scale), dxfattribs={"layer": "A-WALL"})

    for x0, x1 in ((0, 8000), (200, 7800)):
        y = 0 if x0 == 0 else 200
        line((x0, y), (x1, y))
    for x in (0, 200, 7800, 8000):
        line((x, 200 if x in (200, 7800) else 0), (x, 5800 if top_double and x in (200, 7800) else 6000))
    if top_double:
        line((0, 6000), (8000, 6000))
        line((200, 5800), (7800, 5800))
    else:
        line((0, 6000), (8000, 6000))
    if interior:
        line((4000, 200), (4000, 6000 if not top_double else 5800))
    msp.add_text("BEDROOM", dxfattribs={"insert": (1500 * scale, 3000 * scale), "height": 200 * scale})
    msp.add_text("KITCHEN", dxfattribs={"insert": (5500 * scale, 3000 * scale), "height": 200 * scale})
    path = tmp_path / f"p{top_double}{interior}{units}.dxf"
    doc.saveas(path)
    return path


def _floor(p):
    return p.buildings[0].floors[0]


def test_single_lines_close_the_rooms_double_lines_leave_open(tmp_path):
    p = read_dxf(_plan(tmp_path, top_double=False), **H)
    f = _floor(p)
    used = [i for i in p.issues if i.code == "single_line_walls_used"]
    assert used and len(f.rooms) == 2
    assert [w for w in f.walls if w.thickness.source == "defaulted"]
    assert all(w.thickness.source != "defaulted" for w in f.walls if len(w.sources) > 1)


def test_a_plan_that_already_closes_its_rooms_is_read_as_before(tmp_path):
    p = read_dxf(_plan(tmp_path, top_double=True, interior=True), **H)
    assert "single_line_walls_used" not in {i.code for i in p.issues}
    assert all(w.thickness.source != "defaulted" for w in _floor(p).walls)


def test_short_or_unattached_lines_are_not_walls(tmp_path):
    path = _plan(tmp_path, top_double=False, interior=False)
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    msp.add_line((2000, 2000), (2000, 3500), dxfattribs={"layer": "A-WALL"})  # floating line: nothing meets it
    msp.add_line((1000, 500), (1400, 500), dxfattribs={"layer": "A-WALL"})  # short
    doc.saveas(path)
    p = read_dxf(path, **H)
    assert not any(w.thickness.source == "defaulted" and w.centreline.start[0] in (2000, 1000) for w in _floor(p).walls)


def test_unit_suggestion_is_asked_not_applied(tmp_path):
    # 8 x 6 "mm" header, really metres: 8 x 6 units across
    path = _plan(tmp_path, top_double=True, units=4, scale=0.001)
    p = read_dxf(path, **H)
    asked = next(i for i in p.issues if i.code == "scale_unconfirmed")
    assert asked.severity == "blocking" and not p.buildings
    assert [(s.kind, s.value) for s in asked.suggestions if s.kind == "units"] in ([("units", "m")],)
    ratio = float(next(s.value for s in asked.suggestions if s.kind == "scale"))
    assert ratio == 1000


def test_scorecard_reads_a_suggested_unit_like_a_suggested_scale(tmp_path):
    row = score(_plan(tmp_path, top_double=True, units=4, scale=0.001))
    assert row["scale"] == "units m suggested" and row["walls"] and row["rooms"]


def test_an_edit_that_closes_the_rooms_keeps_the_single_lines_read_before_it(tmp_path):
    path = _plan(tmp_path, top_double=False, interior=True)
    # the drawn north wall closes the outline in double lines; the one-line interior wall must stay a wall
    closing = {"op": "add_wall", "id": "e1", "start": [0, 5900], "end": [8000, 5900], "thickness": 200}
    free = read_dxf(path, edits=EditsRequest.model_validate({"edits": [closing]}).edits, **H)
    assert {"single_line_walls_used"} <= {i.code for i in free.issues}
    assert [w for w in _floor(free).walls if w.thickness.source == "defaulted"]
    assert len(_floor(free).rooms) == 2


def _single_only(tmp_path, layer: str):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for a, b in (((0, 0), (8000, 0)), ((8000, 0), (8000, 6000)), ((8000, 6000), (0, 6000)), ((0, 6000), (0, 0)),
                 ((4000, 0), (4000, 6000))):
        msp.add_line(a, b, dxfattribs={"layer": layer})
    msp.add_line((1000, -1500), (2500, -1500), dxfattribs={"layer": layer})  # a loose line: not the building
    msp.add_text("BEDROOM", dxfattribs={"insert": (1500, 3000), "height": 200})
    msp.add_text("KITCHEN", dxfattribs={"insert": (5500, 3000), "height": 200})
    path = tmp_path / f"single-{layer}.dxf"
    doc.saveas(path)
    return path


def test_a_plan_drawn_only_in_single_lines_is_read_from_them(tmp_path):
    for layer in ("0", "A-WALL"):  # inferred from an unmapped layer, and on the wall layer itself
        p = read_dxf(_single_only(tmp_path, layer), **H)
        f = _floor(p)
        used = next(i for i in p.issues if i.code == "single_line_walls_used")
        assert "no double-line walls" in used.message
        assert len(f.rooms) == 2 and all(w.thickness.source == "defaulted" for w in f.walls)
        assert not [i for i in p.issues if i.severity == "blocking"]
