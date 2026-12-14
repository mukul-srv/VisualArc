"""Edit ops on walls and openings off the axes (26c): add/move/resize/remove a diagonal wall, openings on it."""

import importlib.util
import math
from pathlib import Path

import ezdxf
import pytest
from pydantic import ValidationError

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.edits import EditsRequest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("make_fixture_diagonal", ROOT / "scripts/make_fixture_diagonal.py")
_mk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mk)
S2 = math.sqrt(2)


def _run(tmp_path, ops=(), window=True):
    path = _mk.build(tmp_path / "e.dxf", window=window)
    edits = EditsRequest.model_validate({"edits": list(ops)}).edits
    p = read_dxf(path, 2700, ceiling_height=2700, edits=edits)
    return p, p.buildings[0].floors[0]


def _diag(f):
    return next(w for w in f.walls if w.centreline.start[0] != w.centreline.end[0] and w.centreline.start[1] != w.centreline.end[1])


def _ref(w):
    return {"start": w.centreline.start, "end": w.centreline.end, "thickness": w.thickness.value,
            "handles": [s.entity_handle for s in w.sources]}


def _oref(o):
    return {"kind": o.kind, "start": o.span.start, "end": o.span.end, "handles": [s.entity_handle for s in o.sources]}


def _codes(p):
    return [i.code for i in p.issues]


def test_slanted_ops_validate_and_must_follow_their_wall():
    wall = {"start": [0, 0], "end": [1000, 1000], "thickness": 200, "handles": ["1"]}
    add = {"op": "add_opening", "id": "e1", "wall": wall, "kind": "door", "start": [200, 200], "end": [700, 700]}
    EditsRequest.model_validate({"edits": [add]})
    with pytest.raises(ValidationError, match="along its wall"):
        EditsRequest.model_validate({"edits": [{**add, "end": [700, 200]}]})


def test_added_diagonal_wall_is_built_with_user_modified_thickness(tmp_path):
    _, f = _run(tmp_path, [{"op": "add_wall", "id": "e1", "start": [500, 500], "end": [2500, 2500], "thickness": 160}], window=False)
    w = next(w for w in f.walls if any(s.entity_handle == "e1" for s in w.sources))
    (x0, y0), (x1, y1) = w.centreline.start, w.centreline.end
    assert math.degrees(math.atan2(y1 - y0, x1 - x0)) == pytest.approx(45.0, abs=1e-6)
    assert math.dist((x0, y0), (x1, y1)) == pytest.approx(2000 * S2, abs=1e-6)
    assert w.thickness.value == pytest.approx(160, abs=1e-6) and w.thickness.source == "user_modified"
    assert all(s.format == "edit" for s in w.sources)


def test_moving_a_diagonal_wall_takes_its_window_along(tmp_path):
    _, f = _run(tmp_path)
    w, o = _diag(f), f.openings[0]
    (x0, y0), (x1, y1) = w.centreline.start, w.centreline.end
    op = {"op": "set_wall", "id": "e1", "target": _ref(w), "start": [x0 - 300, y0], "end": [x1 - 300, y1], "thickness": 200}
    _, g = _run(tmp_path, [op])
    (o2,) = g.openings
    assert o2.wall_id == _diag(g).id and o2.width.value == pytest.approx(o.width.value, abs=1e-6)
    assert o2.span.start[0] == pytest.approx(o.span.start[0] - 300, abs=1e-6)  # shifted with the wall, same offset
    assert o2.offset.value == pytest.approx(o.offset.value, abs=1e-6)


def test_resizing_a_diagonal_wall_keeps_the_window_where_it_is_or_reports_it(tmp_path):
    _, f = _run(tmp_path)
    w, o = _diag(f), f.openings[0]
    (x0, y0), (x1, y1) = w.centreline.start, w.centreline.end
    longer = {"op": "set_wall", "id": "e1", "target": _ref(w), "start": [x0, y0], "end": [x1 - 100, y1 + 100], "thickness": 200}
    p, g = _run(tmp_path, [longer])
    (o2,) = g.openings
    assert o2.span.start == pytest.approx(o.span.start, abs=1e-6) and "edit_opening_removed" not in _codes(p)
    shorter = {**longer, "end": [x0 - 400, y0 + 400]}  # the wall now ends before the window
    p, g = _run(tmp_path, [shorter])
    assert not g.openings and "edit_opening_removed" in _codes(p)


def test_removing_a_diagonal_wall_reports_its_window(tmp_path):
    _, f = _run(tmp_path)
    p, g = _run(tmp_path, [{"op": "remove_wall", "id": "e1", "target": _ref(_diag(f))}])
    assert len(g.walls) == 4 and not g.openings and "edit_opening_removed" in _codes(p)


def test_opening_added_resized_and_removed_on_a_diagonal_wall(tmp_path):
    _, f = _run(tmp_path, window=False)
    w = _diag(f)
    (x0, y0), (x1, y1) = w.centreline.start, w.centreline.end
    u = ((x1 - x0) / math.dist((x0, y0), (x1, y1)), (y1 - y0) / math.dist((x0, y0), (x1, y1)))
    at = lambda s: [x0 + s * u[0], y0 + s * u[1]]
    add = {"op": "add_opening", "id": "e1", "wall": _ref(w), "kind": "door", "start": at(600), "end": at(1500), "height": 2000, "sill_height": 0}
    _, g = _run(tmp_path, [add], window=False)
    (o,) = g.openings
    assert o.kind == "door" and o.wall_id == _diag(g).id and o.width.value == pytest.approx(900, abs=1e-6)
    assert o.offset.value == pytest.approx(600, abs=1e-6) and o.height.source == "user_modified"
    assert o.offset.source == "user_modified" and o.sources[0].format == "edit"
    resize = {"op": "set_opening", "id": "e2", "target": _oref(o), "kind": "door", "start": at(600), "end": at(1700)}
    _, g2 = _run(tmp_path, [add, resize], window=False)
    (o2,) = g2.openings
    assert o2.width.value == pytest.approx(1100, abs=1e-6) and o2.width.source == "user_modified"
    gone = {"op": "remove_opening", "id": "e3", "target": _oref(o)}
    p3, g3 = _run(tmp_path, [add, gone], window=False)
    assert not g3.openings and len(g3.walls) == 5  # the wall is solid again, one wall
    assert "unmarked_wall_gap" not in _codes(p3) and "edit_target_missing" not in _codes(p3)


def test_stale_diagonal_target_is_reported_not_applied(tmp_path):
    _, f = _run(tmp_path)
    ref = _ref(_diag(f))
    ref["start"] = [ref["start"][0] + 500, ref["start"][1]]  # a wall that is not in the drawing any more
    p, g = _run(tmp_path, [{"op": "remove_wall", "id": "e1", "target": ref}])
    assert "edit_target_missing" in _codes(p) and len(g.walls) == 5


def test_swing_edit_on_a_diagonal_door_carries_a_side(tmp_path):
    _, f = _run(tmp_path, window=False)
    w = _diag(f)
    (x0, y0), (x1, y1) = w.centreline.start, w.centreline.end
    n = math.dist((x0, y0), (x1, y1))
    at = lambda s: [x0 + s * (x1 - x0) / n, y0 + s * (y1 - y0) / n]
    add = {"op": "add_opening", "id": "e1", "wall": _ref(w), "kind": "door", "start": at(600), "end": at(1500),
           "swing": {"hinge": "end", "side": "right"}}
    _, g = _run(tmp_path, [add], window=False)
    s = g.openings[0].swing
    assert (s.hinge, s.side, s.opens_toward, s.provenance) == ("end", "right", None, "user_provided")


def _chamfered(path):
    """A 6000 x 4000 room with its top right corner cut at 45 degrees, 200 mm walls with mitred faces."""
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    k = 200 * (S2 - 1)  # how far a mitred corner of 45 degrees moves along a face, per 200 mm
    for pts in (((0, 0), (6000, 0), (6000, 2500), (4500, 4000), (0, 4000)),
                ((200, 200), (5800, 200), (5800, 2500 - k), (4500 - k, 3800), (200, 3800))):
        for a, b in zip(pts, pts[1:] + pts[:1], strict=True):
            doc.modelspace().add_line(a, b, dxfattribs={"layer": "A-WALL"})
    doc.saveas(path)
    return path


@pytest.mark.parametrize("move, thicker", [(100, 0), (-100, 0), (0, 40), (0, -40)])
def test_walls_meeting_at_diagonal_joints_follow_each_other(tmp_path, move, thicker):
    path = _chamfered(tmp_path / "c.dxf")

    def read(ops=()):
        p = read_dxf(path, 2700, ceiling_height=2700, edits=EditsRequest.model_validate({"edits": list(ops)}).edits)
        return p, p.buildings[0].floors[0]

    _, drawn = read()
    assert len(drawn.rooms) == 1 and len(drawn.walls) == 5
    for w in drawn.walls:  # the diagonal wall and the two it joins, among all five
        (x0, y0), (x1, y1) = w.centreline.start, w.centreline.end
        length = math.dist((x0, y0), (x1, y1))
        dx, dy = -(y1 - y0) / length * move, (x1 - x0) / length * move
        op = {"op": "set_wall", "id": "e1", "target": _ref(w), "start": [x0 + dx, y0 + dy], "end": [x1 + dx, y1 + dy],
              "thickness": w.thickness.value + thicker}
        p, f = read([op])
        assert len(f.rooms) == 1 and len(f.walls) == 5, w.id
        assert not {"room_outline_open", "unpaired_segment", "room_closed_over_gaps"} & set(_codes(p)), w.id


def test_a_partition_meets_a_slightly_turned_wall_face(tmp_path):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    slope = 300 / 7800
    y = lambda x, side: 100 + slope * (x - 200) + side * 100 * math.hypot(1, slope)  # the bottom wall's faces
    lines = [((x, y(x, 1)), (x, 5000)) for x in (4000, 4200)]
    for x0, x1, side, top in ((0, 8200, -1, 5200), (200, 8000, 1, 5000)):
        pts = [(x0, y(x0, side)), (x1, y(x1, side)), (x1, top), (x0, top)]
        lines += zip(pts, pts[1:] + pts[:1], strict=True)
    for a, b in lines:
        doc.modelspace().add_line(a, b, dxfattribs={"layer": "A-WALL"})
    doc.saveas(tmp_path / "t.dxf")
    p = read_dxf(tmp_path / "t.dxf", 2700, ceiling_height=2700)
    assert len(p.buildings[0].floors[0].rooms) == 2
    assert not {"room_outline_open", "unexplained_region"} & set(_codes(p))
