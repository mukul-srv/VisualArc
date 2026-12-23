"""Door and window symbols read by their shape, on a layer that says nothing, in a 6 x 5 m house with 200 mm walls: in
a gap of the bottom wall, on the wall drawn through, and between a wall's end and the wall across it. Each case is
read as drawn, turned 30 degrees, and with its entities doubled and in the opposite order."""

import math

import ezdxf
import pytest
from test_openings import _codes, _floor

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.edits import EditsRequest

GAP = (2000, 2900)
turned = pytest.mark.parametrize("turn", [0, 30])


class Pen:
    """Entities in the frame of the house, on one layer."""

    def __init__(self, layer="X-1"):
        self.layer, self.todo = layer, []

    def _add(self, how):
        layer = self.layer
        self.todo.append(lambda msp, at, turn: how(msp, at, turn, {"layer": layer}))

    def line(self, *spans):
        for x0, y0, x1, y1 in spans:
            self._add(lambda msp, at, _, a, x=(x0, y0, x1, y1): msp.add_line(at(*x[:2]), at(*x[2:]), dxfattribs=a))

    def rect(self, x0, y0, x1, y1):
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        self._add(lambda msp, at, _, a: msp.add_lwpolyline([at(*p) for p in pts], close=True, dxfattribs=a))

    def arc(self, x, y, r, a0, a1, how="arc"):
        def draw(msp, at, turn, a):
            if how == "arc":
                msp.add_arc(at(x, y), r, a0 + turn, a1 + turn, dxfattribs=a)
            elif how == "ellipse":
                t = math.radians(turn)
                msp.add_ellipse(at(x, y), (r * math.cos(t), r * math.sin(t)), 1.0, math.radians(a0), math.radians(a1), dxfattribs=a)
            else:
                ts = [math.radians(a0 + (a1 - a0) * i / 12) for i in range(13)]
                msp.add_lwpolyline([at(x + r * math.cos(t), y + r * math.sin(t)) for t in ts], dxfattribs=a)
        self._add(draw)

    def text(self, x, y, s):
        self._add(lambda msp, at, turn, a: msp.add_text(s, height=150, rotation=turn, dxfattribs=a).set_placement(at(x, y)))


def _house(tmp_path, draw, gaps=(), turn=0, odd=False, block=False):
    """The house with what `draw` puts on a pen; `odd`: everything twice and last first."""
    walls, pen = Pen("A-WALL"), Pen()
    walls.line((0, 5000, 6000, 5000), (200, 4800, 5800, 4800), (0, 0, 0, 5000), (200, 200, 200, 4800), (6000, 0, 6000, 5000),
               (5800, 200, 5800, 4800))
    cuts = [v for g in gaps for v in g]
    for y, x0, x1 in ((0, 0, 6000), (200, 200, 5800)):
        ends = [x0, *cuts, x1]
        walls.line(*((a, y, b, y) for a, b in zip(ends[::2], ends[1::2], strict=True)))
    draw(pen)
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    at = lambda x, y: (x * c - y * s, x * s + y * c)
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for how in (walls.todo + pen.todo)[::-1] * 2 if odd else walls.todo + ([] if block else pen.todo):
        how(msp, at, turn)
    if block:
        b = doc.blocks.new("thing")
        for how in pen.todo:
            how(b, lambda x, y: (x, y), 0)
        msp.add_blockref("thing", (0, 0), dxfattribs={"layer": "X-1", "rotation": turn})
    path = tmp_path / "house.dxf"
    doc.saveas(path)
    return path


def _read(path, edits=()):
    ops = EditsRequest.model_validate({"edits": list(edits)}).edits
    return read_dxf(path, 2700, ceiling_height=2700, **({"edits": ops} if edits else {}))


def _plan(p, turn=0):
    """Every opening as (kind, x0, y0, x1, y1) in the frame of the house, whole mm."""
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    back = lambda q: (round(q[0] * c + q[1] * s), round(-q[0] * s + q[1] * c))
    return sorted((o.kind, *(v for q in sorted((back(o.span.start), back(o.span.end))) for v in q)) for o in _floor(p).openings)


def _low(kind, lo, hi):
    return [(kind, lo, 100, hi, 100)]


def _swing(x, r, way=1, y=200, how="arc"):
    """A door swing into the house, hinge at x, closing towards +x (way 1) or -x, with its leaf open."""
    def draw(pen):
        pen.arc(x, y, r, *((0, 90) if way > 0 else (90, 180)), how)
        pen.line((x, y, x, y + r))
    return draw


def _glazing(lo, hi):
    return lambda pen: pen.line((lo, 0, lo, 200), (hi, 0, hi, 200), (lo, 70, hi, 70), (lo, 130, hi, 130))


def _both(*draws):
    return lambda pen: [d(pen) for d in draws]


def _sashes(lo, hi):
    mid = (lo + hi) / 2
    return lambda pen: (pen.rect(lo, 60, mid + 25, 100), pen.rect(mid - 25, 100, hi, 140))


def _stub(pen):
    """An inner wall from the top wall down to y = 1200, whose end stands across from the bottom wall."""
    pen.layer = "A-WALL"
    pen.line((3000, 4800, 3000, 1200), (3100, 4800, 3100, 1200), (3000, 1200, 3100, 1200))
    pen.layer = "X-1"


def _beside_stub(*spans):
    return _both(_stub, lambda pen: pen.line(*spans))


def _dashes(lo, hi, dash=100, step=150):
    return lambda pen: pen.line(*((x, y, x + dash, y) for y in (0, 200) for x in range(lo, hi, step)))


def _on(layer, draw):
    """`draw` on another layer than the symbols."""
    def on(pen):
        pen.layer, was = layer, pen.layer
        draw(pen)
        pen.layer = was
    return on


def _wall_on_the_gap(pen):
    """An inner wall that comes down against the right end of the gap."""
    _on("A-WALL", lambda q: q.line((2800, 4800, 2800, 200), (2900, 4800, 2900, 200)))(pen)


def _facing(overlap):
    """Two inner walls 900 mm apart, one from the left and one from the right, that pass each other by `overlap`, and a
    door swing that closes from one to the other."""
    lo = 3100 - overlap
    walls = lambda q: q.line((200, 2200, 3100, 2200), (200, 2300, 3100, 2300), (3100, 2200, 3100, 2300),
                             (lo, 1200, 5800, 1200), (lo, 1300, 5800, 1300), (lo, 1200, lo, 1300))
    return _both(_on("A-WALL", walls), lambda pen: (pen.arc(3100, 2200, 900, 270, 360), pen.line((3100, 2200, 4000, 2200))))


def _hung_off(pen):
    """A door hung 110 mm off the wall's face, its arc drawn only as far as the wall."""
    pen.arc(2785, 310, math.hypot(785, 110), 90, 180 + math.degrees(math.atan2(110, 785)))
    pen.line((2785, 310, 2785, 310 + math.hypot(785, 110)))


CASES = {
    "swing in a gap": ([GAP], _swing(2000, 900), _low("door", *GAP)),
    "swing as a polyline": ([GAP], _swing(2000, 900, how="polyline"), _low("door", *GAP)),
    "swing as an ellipse": ([GAP], _swing(2900, 900, -1, how="ellipse"), _low("door", *GAP)),
    "double door": ([(2000, 3600)], _both(_swing(2000, 800), _swing(3600, 800, -1)), _low("door", 2000, 3600)),
    "open leaf with no swing": ([GAP], lambda pen: pen.rect(2000, 200, 2040, 1100), _low("door", *GAP)),
    "panel beside the gap": ([GAP], lambda pen: pen.rect(2050, 210, 2950, 250), _low("door", *GAP)),
    "panel of half the gap": ([(2000, 3800)], lambda pen: pen.rect(2000, 80, 2900, 120), _low("door", 2000, 3800)),
    "sashes of a wide door": ([(2000, 4000)], _sashes(2000, 4000), _low("door", 2000, 4000)),
    "glass in a gap": ([GAP], _glazing(*GAP), _low("window", *GAP)),
    "glass on a wall drawn through": ([], _glazing(2000, 3200), _low("window", 2000, 3200)),
    "swing on a wall drawn through": ([], _swing(2000, 900), _low("door", *GAP)),
    "double door on a wall drawn through": ([], _both(_swing(2000, 800), _swing(3600, 800, -1)), _low("door", 2000, 3600)),
    "swing with its sill drawn in the wall": (
        [], _both(_swing(2000, 900, y=100), lambda pen: pen.line((2000, 100, 2900, 100))), _low("door", *GAP)),
    "passage with its edges dashed": (
        [(2000, 3200)], lambda pen: pen.line(*((x, y, x + 100, y) for y in (0, 200) for x in range(2000, 3200, 150))),
        _low("opening", 2000, 3200)),
    "passage with its edges dashed and the wall's axis": (
        [(2000, 3200)], _both(_dashes(2000, 3200), lambda pen: pen.line((2000, 100, 3200, 100))), _low("opening", 2000, 3200)),
    "glass between the drawn edges of a window": (
        [(2000, 3200)], lambda pen: pen.line(*((2000, y, 3200, y) for y in (0, 100, 200))), _low("window", 2000, 3200)),
    "edges drawn on a window layer": (
        [(2000, 3200)], _on("WINDOW FRAME", lambda pen: pen.line((2000, 0, 3200, 0), (2000, 200, 3200, 200))),
        _low("window", 2000, 3200)),
    "garage door in a gap": ([(2000, 4500)], _swing(2000, 2500), _low("door", 2000, 4500)),
    "swing in a gap with a wall against it": ([GAP], _both(_wall_on_the_gap, _swing(2000, 900)), _low("door", *GAP)),
    "swing up to a wall line across the gap": (
        [(2000, 3000)], _both(_wall_on_the_gap, _on("A-WALL", lambda pen: pen.line((2900, 0, 2900, 200))), _swing(2000, 900)),
        _low("door", *GAP)),
    "swing between two walls that face each other": ([], _facing(100), [("door", 3050, 1300, 3050, 2200)]),
    "panel slid open past the gap": ([(2000, 3500)], lambda pen: pen.rect(3000, 215, 4500, 245), _low("door", 2000, 3500)),
    "swing hung off the wall and cut at its face": ([(2000, 2800)], _hung_off, _low("door", 2000, 2800)),
    "door between a wall's end and the wall across": (
        [], _both(_stub, lambda pen: (pen.arc(3000, 200, 1000, 90, 180), pen.line((3000, 200, 2000, 200)))),
        [("door", 3050, 200, 3050, 1200)]),
    "window between a wall's end and the wall across": (
        [], _beside_stub((3000, 200, 3000, 1200), (3100, 200, 3100, 1200), (3050, 200, 3050, 1200)),
        [("window", 3050, 200, 3050, 1200)]),
}


@pytest.mark.parametrize("turn, odd", [(0, False), (30, False), (0, True), (30, True)])
@pytest.mark.parametrize("name", CASES)
def test_a_symbol_makes_its_opening(tmp_path, name, turn, odd):
    gaps, draw, want = CASES[name]
    p = _read(_house(tmp_path, draw, gaps, turn, odd))
    assert _plan(p, turn) == want
    assert _codes(p, "warning")["opening_from_symbol"] == 1 and not _codes(p, "blocking")
    assert all(o.width.source == "inferred" for o in _floor(p).openings)


@turned
@pytest.mark.parametrize("name", ["swing in a gap", "glass on a wall drawn through", "swing on a wall drawn through"])
def test_a_symbol_in_a_block_reads_the_same(tmp_path, name, turn):
    gaps, draw, want = CASES[name]
    assert _plan(_read(_house(tmp_path, draw, gaps, turn, block=True)), turn) == want


def _dimension(pen):
    pen.line((2000, -600, 3200, -600), (2000, -700, 2000, 0), (3200, -700, 3200, 0), (1960, -640, 2040, -560))


def _winder(pen):  # a quarter of a winding stair in the corner of the room
    pen.arc(200, 200, 900, 0, 90)
    pen.line(*((200, 200, 200 + 900 * math.cos(t), 200 + 900 * math.sin(t)) for t in map(math.radians, (0, 30, 60, 90))))


def _shower(pen):
    pen.arc(200, 200, 900, 0, 90)
    pen.line((200, 200, 1100, 200), (200, 200, 200, 1100))


NOTHING = {
    "furniture against the wall": lambda pen: (pen.rect(2000, 200, 3600, 1000), pen.rect(2100, 210, 3500, 250)),
    "chair with a round back": lambda pen: (pen.arc(3000, 2000, 700, 0, 90), pen.line((3000, 2000, 3000, 2700))),
    "winding stair": _winder,
    "shower tray": _shower,
    "dimension line": _dimension,
    "text on the wall": lambda pen: pen.text(2000, 20, "WALL 200"),
    "one line along the wall": lambda pen: pen.line((2000, 100, 3200, 100)),
    "large swing on a wall drawn through": _swing(2000, 2500),
    "swing between walls that pass each other": _facing(900),
    "a wall's end with nothing beside it": _stub,
    "a wall's end with one edge drawn on": _beside_stub((3000, 200, 3000, 1200)),
}


@turned
@pytest.mark.parametrize("name", NOTHING)
def test_what_is_no_symbol_makes_no_opening(tmp_path, name, turn):
    p = _read(_house(tmp_path, NOTHING[name], turn=turn))
    assert _plan(p, turn) == [] and not _codes(p)["opening_from_symbol"]


@turned
def test_an_empty_gap_is_no_symbol(tmp_path, turn):
    p = _read(_house(tmp_path, lambda pen: None, [GAP], turn))
    assert _plan(p, turn) == _low("opening", *GAP) and not _codes(p)["opening_from_symbol"]


@turned
@pytest.mark.parametrize("draw", [lambda pen: pen.rect(3550, 215, 5000, 245), _hung_off])
def test_a_panel_beside_or_a_swing_not_from_jamb_to_jamb_makes_no_door(tmp_path, turn, draw):
    p = _read(_house(tmp_path, draw, [(2000, 3500)], turn))
    assert _plan(p, turn) == _low("opening", 2000, 3500)


ONLY_A_GAP = {
    "large swing narrower than the gap": ([(2000, 5000)], _swing(2000, 2500)),
    "wall against the gap": ([GAP], _wall_on_the_gap),
    "wall line across the middle of a gap": ([(2000, 4000)], _both(_wall_on_the_gap, _on("A-WALL", lambda pen: pen.line((3400, 0, 3400, 200))))),
}


@turned
@pytest.mark.parametrize("name", ONLY_A_GAP)
def test_a_gap_that_no_symbol_fills_takes_none(tmp_path, name, turn):
    gaps, draw = ONLY_A_GAP[name]
    assert not _codes(_read(_house(tmp_path, draw, gaps, turn)))["opening_from_symbol"]


@turned
def test_a_wall_added_for_a_door_is_inferred_and_named(tmp_path, turn):
    p, bare = (_read(_house(tmp_path, d, turn=turn)) for d in (_facing(100), _facing(900)))
    (door,) = _floor(p).openings
    wall = next(w for w in _floor(p).walls if w.id == door.wall_id)
    assert wall.thickness.source == "inferred" and len(_floor(p).walls) == len(_floor(bare).walls) + 1
    assert any(i.severity == "warning" and "the wall between them was added" in i.message for i in p.issues)


@turned
@pytest.mark.parametrize("slip, found", [(6, 1), (60, 0)])
def test_a_wall_drawn_with_a_slip_has_one_gap_and_two_walls_have_none(tmp_path, turn, slip, found):
    walls = lambda pen: pen.line((200, 2200, 2500, 2200), (200, 2300, 2500, 2300), (2500, 2200, 2500, 2300), (3400, 2200 + slip, 5800, 2200 + slip),
                                 (3400, 2300 + slip, 5800, 2300 + slip), (3400, 2200 + slip, 3400, 2300 + slip))
    p = _read(_house(tmp_path, _on("A-WALL", walls), turn=turn))
    assert len(_plan(p, turn)) == found and _codes(p)["unmarked_gap_bridged"] == found


@turned
def test_a_door_beside_a_drawn_window_takes_the_rest_of_the_gap(tmp_path, turn):
    window = _on("A-GLAZ", lambda pen: pen.rect(2000, 0, 3100, 200))
    both = [("door", 3100, 100, 4000, 100), ("window", 2000, 100, 3100, 100)]
    assert _plan(_read(_house(tmp_path, _both(window, _swing(3100, 900)), [(2000, 4000)], turn)), turn) == both
    alone = _plan(_read(_house(tmp_path, window, [(2000, 4000)], turn)), turn)  # nothing drawn in the rest: no door
    assert [k for k, *_ in alone] == ["window"]
    small = _both(window, _swing(3100, 600))  # a swing that leaves a third of the rest free is not the door there
    assert [k for k, *_ in _plan(_read(_house(tmp_path, small, [(2000, 4000)], turn)), turn)] == ["window"]


@turned
def test_a_swing_on_no_wall_is_named(tmp_path, turn):
    p = _read(_house(tmp_path, _swing(2500, 900, y=2000), turn=turn))
    assert _plan(p, turn) == [] and _codes(p, "warning")["opening_symbol_unplaced"] == 1


@turned
def test_a_swing_that_fits_two_walls_is_put_on_one_and_named(tmp_path, turn):
    # the hinge in the corner, drawn as the arc and its one leaf: closed along either wall, as far from both
    p = _read(_house(tmp_path, _both(lambda pen: pen.arc(200, 200, 900, 0, 90), lambda pen: pen.line((200, 200, 836, 836))),
                     turn=turn))
    assert len(_plan(p, turn)) == 1 and _codes(p, "warning")["opening_symbol_unplaced"] == 1


@turned
def test_a_window_and_a_swing_on_one_place_make_one_opening(tmp_path, turn):
    p = _read(_house(tmp_path, _both(_swing(2000, 900), _glazing(*GAP)), turn=turn))
    assert _plan(p, turn) == _low("door", *GAP) and _codes(p, "warning")["opening_symbol_unplaced"] == 1


@turned
@pytest.mark.parametrize("name", ["glass on a wall drawn through", "window between a wall's end and the wall across", "swing in a gap"])
def test_an_edit_leaves_the_openings_read_from_symbols_as_they_were(tmp_path, name, turn):
    gaps, draw, want = CASES[name]
    path = _house(tmp_path, _both(draw, _glazing(4000, 5000)), gaps, turn)
    p = _read(path)
    other = ("window", 4000, 100, 5000, 100)
    assert _plan(p, turn) == sorted([*want, other])
    c, sn = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    o = next(o for o in _floor(p).openings if min(q[0] * c + q[1] * sn for q in (o.span.start, o.span.end)) > 3900)
    target = {"kind": o.kind, "start": o.span.start, "end": o.span.end, "handles": [x.entity_handle for x in o.sources]}
    gone = _read(path, [{"op": "remove_opening", "id": "e1", "target": target}])
    assert _plan(gone, turn) == want and len(_floor(gone).walls) == len(_floor(p).walls)
