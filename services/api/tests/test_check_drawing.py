"""The drawing check: a model that differs from its drawing is never `checked`. Drawings are made here; a fault is planted
by reading a changed drawing and comparing that model with the unchanged one."""

import math
from dataclasses import replace

import ezdxf
import pytest

from api.engine import check_drawing as cd
from api.engine.adapters.dxf import reader
from api.engine.edits import EditsRequest
from api.engine.settings import CHECK

W, H, T = 8000, 5000, 200
PLAN = {
    "t": 100,  # the inner wall, on x = 4000 .. 4000 + t
    "inner": True,
    "extra": False,  # a wall over the room line
    "door": (2000, 2900),  # y span in the inner wall
    "window": (1000, 2500),  # x span in the south wall
    "door_layer": "A-DOOR",
    "window_layer": "A-GLAZ",
    "labels": ("KITCHEN", "BEDROOM"),
    "k": 1.0,  # the drawn size; the written dimensions stay
    "dims": True,
}


def _draw(**change):
    p = PLAN | change
    k, t = p["k"], p["t"]
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()

    def line(a, b, layer="A-WALL"):
        msp.add_line((a[0] * k, a[1] * k), (b[0] * k, b[1] * k), dxfattribs={"layer": layer})

    def rect(x0, y0, x1, y1, layer):
        msp.add_lwpolyline([(x * k, y * k) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], close=True,
                           dxfattribs={"layer": layer})

    def split(lo, hi, gap):
        return [(lo, gap[0]), (gap[1], hi)] if gap else [(lo, hi)]

    window, door = p["window"], p["door"]
    for y, lo, hi in ((0, 0, W), (T, T, W - T)):
        for a, b in split(lo, hi, window):
            line((a, y), (b, y))
    if window:
        for x in window:
            line((x, 0), (x, T))
        rect(window[0], 0, window[1], T, p["window_layer"])
    line((0, 0), (0, H))
    line((T, T), (T, H - T))
    line((W, 0), (W, H))
    line((W - T, T), (W - T, H - T))
    line((0, H), (W, H))
    line((T, H - T), (W - T, H - T))
    if p["inner"]:
        for x in (4000, 4000 + t):
            for a, b in split(T, H - T, door):
                line((x, a), (x, b))
        if door:
            for y in door:
                line((4000, y), (4000 + t, y))
            rect(4000, door[0], 4000 + t, door[1], p["door_layer"])
    line((6000, T), (6000, H - T), "A-AREA")  # a room line: not a wall
    if p["extra"]:
        for x in (5950, 6050):
            line((x, T), (x, H - T))
    for x, text in zip((2000, 4500), p["labels"], strict=True):
        msp.add_text(text, height=150 * k, dxfattribs={"layer": "A-ANNO-TEXT"}).set_placement((x * k, 3500 * k))
    if p["dims"]:
        for a, b, base, angle, n in (((0, H), (W, H), (0, H + 800), 0, W), ((W, 0), (W, H), (W + 800, 0), 90, H)):
            msp.add_linear_dim(base=[c * k for c in base], p1=[c * k for c in a], p2=[c * k for c in b], angle=angle,
                               text=str(n), dxfattribs={"layer": "A-ANNO-DIMS"}).render()
    return doc


@pytest.fixture
def read(tmp_path, monkeypatch):
    """The model of `built`, compared with `drawn` (the same drawing if not given)."""
    def run(built, drawn=None, **kw):
        if drawn is not None:
            monkeypatch.setattr(reader, "check_drawing", lambda _, floor, **k: cd.check_drawing(drawn, floor, **k))
        built.saveas(tmp_path / "p.dxf")
        return reader.read_dxf(tmp_path / "p.dxf", 2700, ceiling_height=2700, building_type="residential", **kw)
    return run


def _floor(p):
    return p.buildings[0].floors[0]


def _codes(p):
    return {f.code for f in p.check.findings}


def _near(p, code, x, y, reach=1500):
    return any(f.code == code and f.position and math.dist(f.position, (x, y)) < reach for f in p.check.findings)


def test_clean_drawing_with_proven_scale_is_checked(read):
    p = read(_draw())
    assert (len(_floor(p).walls), len(_floor(p).openings), len(_floor(p).rooms)) == (5, 2, 2)
    assert p.check.findings == [] and p.check.status == "checked"
    (floor,) = p.check.floors
    assert floor.floor_id == _floor(p).id and floor.scale == 1


@pytest.mark.parametrize(("change", "code", "at"), [
    ({"inner": False, "door": None}, "drawn_not_built", (4050, 1000)),  # a wall removed
    ({"extra": True}, "built_not_drawn", (6000, 2500)),  # a wall along a room line
    ({"door": None}, "symbol_without_opening", (4050, 2450)),  # a gap filled
    ({"window": None}, "symbol_without_opening", (1750, 100)),
    ({"door": (3300, 4200)}, "symbol_without_opening", (4050, 2450)),  # a door moved
    ({"door": (3300, 4200)}, "opening_without_symbol", (4050, 3750)),
    ({"door": (2000, 3200)}, "opening_size_differs", (4050, 2600)),  # a door made wider
    ({"door_layer": "A-GLAZ", "window_layer": "A-DOOR"}, "opening_type_differs", (4050, 2450)),  # swapped
    ({"door_layer": "A-GLAZ", "window_layer": "A-DOOR"}, "opening_type_differs", (1750, 100)),
    ({"t": 150}, "built_not_drawn", (4050, 1000)),  # a thickness changed
    ({"labels": ("BATH", "BEDROOM")}, "room_name_differs", (2000, 3500)),
])
def test_planted_fault_is_found_where_it_is(read, change, code, at):
    p = read(_draw(**change), drawn=_draw())
    assert p.check.status == "to_check"
    assert _near(p, code, *at), [(f.code, f.position) for f in p.check.findings]


def test_scaled_drawing_contradicts_its_dimensions(read):
    p = read(_draw(k=1.25))
    assert p.check.status == "to_check" and "dimension_differs" in _codes(p)


def test_no_dimensions_leaves_the_scale_unproven(read):
    p = read(_draw(dims=False))
    assert _codes(p) == {"scale_not_proven"} and p.check.status == "to_check"


@pytest.mark.parametrize("step", ["read", "not_built", "not_drawn", "symbols", "rooms", "scale", "left_over"])
def test_crash_in_any_step_is_not_checked_and_keeps_the_model(read, monkeypatch, step):
    def crash(*_):
        raise RuntimeError("planted")
    monkeypatch.setattr(cd._Run, step, crash)
    p = read(_draw())
    assert p.check.status == "not_checked" and "failed" in p.check.reason and len(_floor(p).walls) == 5


def test_timeout_is_not_checked(read, monkeypatch):
    real = cd.check_drawing
    monkeypatch.setattr(reader, "check_drawing",
                        lambda *a, **k: real(*a, **k, limits=replace(CHECK, max_seconds=-1)))
    p = read(_draw())
    assert p.check.status == "not_checked" and "too long" in p.check.reason and len(_floor(p).walls) == 5


def test_unreadable_object_is_a_finding(read, monkeypatch):
    real = cd._Run.entity

    def entity(self, d, e, *a):
        if e.dxftype() == "LINE" and e.dxf.layer == "A-AREA":
            raise ValueError("planted")
        return real(self, d, e, *a)
    monkeypatch.setattr(cd._Run, "entity", entity)
    p = read(_draw())
    assert p.check.status == "to_check" and "unread_objects" in _codes(p)


def test_walls_on_an_unread_layer_are_reported(read):
    doc = _draw()
    for x in (9500, 9700):
        doc.modelspace().add_line((x, 0), (x, 4000), dxfattribs={"layer": "NEW-PART"})
    p = read(doc)
    assert p.check.status == "to_check" and _near(p, "wall_like_lines_unread", 9600, 2000)


def test_the_users_own_edit_is_not_a_finding_but_other_faults_stay(read):
    ops = EditsRequest.model_validate({"edits": [
        {"op": "add_wall", "id": "e1", "start": [200, 3000], "end": [4000, 3000], "thickness": 100}]}).edits
    p = read(_draw(), edits=ops)
    assert len(_floor(p).walls) > 5
    assert "built_not_drawn" not in _codes(p) and "drawn_not_built" not in _codes(p)
    p = read(_draw(window=None), drawn=_draw(), edits=ops)
    assert _near(p, "symbol_without_opening", 1750, 100)


def test_removing_a_wall_by_edit_is_not_a_finding(read):
    wall = next(w for w in _floor(read(_draw())).walls if w.thickness.value == 100)
    ops = EditsRequest.model_validate({"edits": [{"op": "remove_wall", "id": "e1", "target": {
        "start": wall.centreline.start, "end": wall.centreline.end, "thickness": 100,
        "handles": [s.entity_handle for s in wall.sources]}}]}).edits
    p = read(_draw(), edits=ops)
    assert len(_floor(p).walls) == 4
    assert not _codes(p) & {"drawn_not_built", "symbol_without_opening"}


def test_same_input_gives_the_same_check(read):
    a, b = (read(_draw(door=(3300, 4200)), drawn=_draw()).check for _ in range(2))
    assert a.findings and a.model_dump_json() == b.model_dump_json()


def test_a_scale_typed_for_a_pdf_is_not_a_drawing_check(read):
    p = read(_draw(), scale_from_user=True)
    assert p.check.status == "not_checked" and p.check.reason
