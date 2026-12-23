"""Door and window symbols read by their shape, on a layer that says nothing, in a 6 x 5 m house with 200 mm walls: in
a gap of the bottom wall, on the wall drawn through, and between a wall's end and the wall across it. Each case is
read as drawn, turned 30 degrees, and with its entities doubled and in the opposite order."""

import itertools
import math
import time
from dataclasses import replace
from itertools import combinations

import ezdxf
import pytest
from shapely.geometry import LineString
from test_openings import _codes, _floor

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.edits import EditsRequest
from api.engine.settings import DEFAULTS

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


def _house(tmp_path, draw, gaps=(), turn=0, odd=False, block=False, joint=()):
    """The house with what `draw` puts on a pen; `odd`: everything twice and last first; `joint`: where the inner face
    of the bottom wall is broken for a wall that joins it."""
    walls, pen = Pen("A-WALL"), Pen()
    walls.line((0, 5000, 6000, 5000), (200, 4800, 5800, 4800), (0, 0, 0, 5000), (200, 200, 200, 4800), (6000, 0, 6000, 5000),
               (5800, 200, 5800, 4800))
    cuts = [v for g in gaps for v in g]
    for y, x0, x1, own in ((0, 0, 6000, ()), (200, 200, 5800, joint)):
        ends = [x0, *sorted([*cuts, *own]), x1]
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
        name = block if isinstance(block, str) else "thing"
        b = doc.blocks.new(name)
        for how in pen.todo:
            how(b, lambda x, y: (x, y), 0)
        msp.add_blockref(name, (0, 0), dxfattribs={"layer": "X-1", "rotation": turn})
    path = tmp_path / "house.dxf"
    doc.saveas(path)
    return path


def _read(path, edits=(), **more):
    ops = EditsRequest.model_validate({"edits": list(edits)}).edits
    return read_dxf(path, 2700, ceiling_height=2700, **({"edits": ops} if edits else {}), **more)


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


def _wide(x, r, turn):
    """A door that opens past a quarter turn, with its leaf where it stands."""
    t = math.radians(turn)
    return lambda pen: (pen.arc(x, 200, r, 0, turn), pen.line((x, 200, x + r * math.cos(t), 200 + r * math.sin(t))))


def _oval(x, wide, deep):
    """A door swing in a block scaled `wide` along the wall and `deep` into the room."""
    def draw(pen):
        def how(msp, at, turn, a):
            b = msp.doc.blocks.new("LEAF")
            b.add_arc((0, 0), 1, 0, 90)
            b.add_line((0, 0), (0, 1))
            msp.add_blockref("LEAF", at(x, 200), dxfattribs=a | {"xscale": wide, "yscale": deep, "rotation": turn})
        pen._add(lambda msp, at, turn, a: how(msp, at, turn, a) if "LEAF" not in msp.doc.blocks else msp.add_blockref(
            "LEAF", at(x, 200), dxfattribs=a | {"xscale": wide, "yscale": deep, "rotation": turn}))
    return draw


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
    "door folded back on the wall, in a gap": ([GAP], _wide(2000, 900, 180), _low("door", *GAP)),
    "door folded back on a wall drawn through": ([], _wide(2000, 900, 180), _low("door", *GAP)),
    "door open 120 degrees, in a gap": ([GAP], _wide(2000, 900, 120), _low("door", *GAP)),
    "door open 120 degrees on a wall drawn through": ([], _wide(2000, 900, 120), _low("door", *GAP)),
    "leaf of 1400 on a wall drawn through": ([], _swing(2000, 1400), _low("door", 2000, 3400)),
    "small second leaf in a gap": ([(2000, 3200)], _both(_swing(2000, 900), _swing(3200, 300, -1)), _low("door", 2000, 3200)),
    "small second leaf on a wall drawn through": ([], _both(_swing(2000, 900), _swing(3200, 300, -1)), _low("door", 2000, 3200)),
    "door beside the small door of a cupboard": ([GAP], _both(_swing(2000, 900), _swing(3200, 300, -1)), _low("door", *GAP)),
    "window with jambs that run past the wall": (
        [], lambda pen: pen.line((2000, -100, 2000, 300), (3200, -100, 3200, 300), (2000, 70, 3200, 70), (2000, 130, 3200, 130)),
        _low("window", 2000, 3200)),
    "wide sliding door on a wall drawn through": (
        [], _both(_sashes(2000, 4400), lambda pen: pen.line((2000, 0, 2000, 200), (4400, 0, 4400, 200))), _low("door", 2000, 4400)),
    "door in its frame on a wall drawn through": (
        [], _both(_swing(2050, 800), lambda pen: (pen.rect(2000, 0, 2050, 200), pen.rect(2850, 0, 2900, 200))), _low("door", *GAP)),
    "door in a frame thinner than the wall drawn through": (
        [], _both(_swing(2050, 800), lambda pen: (pen.rect(2000, 50, 2050, 150), pen.rect(2850, 50, 2900, 150))), _low("door", 2050, 2850)),
    "door with its opening drawn as a rectangle": ([], _both(_swing(2000, 900), lambda pen: pen.rect(2000, 0, 2900, 200)), _low("door", *GAP)),
    "door block scaled unequally": ([], _oval(2000, 900, 800), _low("door", *GAP)),
    "narrow door block scaled unequally": ([], _oval(2000, 600, 900), _low("door", 2000, 2600)),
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
    "column in the wall": lambda pen: pen.rect(3000, 40, 3500, 160),
    "text box in the wall": lambda pen: pen.rect(3000, 20, 4200, 180),
    "dimension in the wall": lambda pen: pen.line((3000, 100, 4200, 100), (3000, 60, 3000, 140), (4200, 60, 4200, 140)),
    "brickwork in the wall": lambda pen: pen.line((2000, 100, 4150, 100), *((x, 0, x, 200) for x in range(2000, 4151, 215))),
    "large swing on a wall drawn through": _swing(2000, 2500),
    "small swing alone": _swing(2000, 300),
    "half round table at the wall": lambda pen: (pen.arc(3000, 200, 600, 0, 180), pen.line((2400, 200, 3600, 200))),
    "half round table with its middle drawn": lambda pen: (pen.arc(3000, 200, 600, 0, 180), pen.line((3000, 200, 3000, 800))),
    "half round table of two halves": lambda pen: (
        pen.arc(3000, 200, 600, 0, 180), pen.line((3000, 200, 2400, 200), (3000, 200, 3600, 200))),
    "round table of three quarters": lambda pen: (pen.arc(3000, 200, 600, 90, 360), pen.line((3000, 200, 3000, 800))),
    "desk with a wide arc": lambda pen: (pen.arc(3000, 200, 700, 0, 120), pen.line((3000, 200, 3700, 200), (3000, 200, 2650, 806))),
    "shower tray away from the corner": lambda pen: (
        pen.arc(3000, 200, 900, 0, 90), pen.line((3000, 200, 3900, 200), (3000, 200, 3000, 1100))),
    "wardrobe with sliding doors": lambda pen: (pen.rect(2000, 200, 4400, 800), pen.rect(2000, 700, 3225, 740), pen.rect(3175, 740, 4400, 780)),
    "radiator at the wall": lambda pen: (pen.rect(2000, 210, 4000, 250), pen.rect(2000, 250, 4000, 290)),
    "lines across the wall that end unlike": lambda pen: pen.line((2000, -100, 2000, 300), (3200, -60, 3200, 260), (2000, 100, 3200, 100)),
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
def test_a_window_on_a_wall_drawn_through_stays_a_window(tmp_path, turn):
    ends = lambda pen: pen.line((2000, 0, 2000, 200), (4400, 0, 4400, 200))
    level = _both(ends, lambda pen: (pen.rect(2000, 80, 3200, 120), pen.rect(3200, 80, 4400, 120)))  # sashes at one depth
    shower = _both(_glazing(3000, 3900), lambda pen: (pen.rect(3000, 0, 3900, 200), pen.arc(3000, 200, 900, 0, 90), pen.line((3000, 200, 3000, 1100))))
    for draw, want in ((_on("A-GLAZ", _both(ends, _sashes(2000, 4400))), (2000, 4400)), (level, (2000, 4400)), (shower, (3000, 3900))):
        assert _plan(_read(_house(tmp_path, draw, turn=turn)), turn) == _low("window", *want)


@turned
def test_two_sashes_on_an_opening_layer_make_one_opening_in_a_wall_drawn_through(tmp_path, turn):
    for layer, kind in (("A-GLAZ", "window"), ("A-DOOR", "door")):
        p = _read(_house(tmp_path, _on(layer, _sashes(2000, 4400)), turn=turn))
        assert _plan(p, turn) == _low(kind, 2000, 4400) and _codes(p)["opening_marker_without_gap"]
    # one outline over the other is no slider: only one of them can be, and the other is reported
    over = _on("A-GLAZ", lambda pen: (pen.rect(2000, 50, 3200, 100), pen.rect(2300, 100, 3500, 150)))
    p = _read(_house(tmp_path, over, turn=turn))
    assert len(_plan(p, turn)) == 1 and _codes(p)["multiple_opening_markers"]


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


@turned
@pytest.mark.parametrize("slip", [0.001, 0.5, 1.0])
def test_two_symbols_that_overlap_by_a_drawing_slip_both_stay(tmp_path, slip, turn):
    p = _read(_house(tmp_path, _both(_swing(2000, 900), _glazing(2900 - slip, 4000)), turn=turn))
    assert _plan(p, turn) == _low("door", *GAP) + _low("window", 2900, 4000)


@pytest.mark.parametrize("turn", [*range(8, 360, 45), 49, 63, 139, 147])
@pytest.mark.parametrize("draw, gaps", [(_swing(200, 900), ()), (lambda pen: None, [GAP])], ids=["corner door", "gap"])
def test_a_house_turned_by_any_angle_is_built(tmp_path, draw, gaps, turn):
    p = _read(_house(tmp_path, draw, gaps, turn))
    assert len(_plan(p, turn)) == 1 and not _codes(p, "blocking")


@turned
def test_the_cavity_between_two_gaps_is_no_window(tmp_path, turn):
    gaps = [(1500, 2500), (4000, 5000)]
    cavity = lambda pen: pen.line(*((a, y, b, y) for a, b in ((200, 1500), (2500, 4000), (5000, 5800)) for y in (70, 130)),
                                  *((x, 0, x, 200) for g in gaps for x in g))
    assert [x[1:] for x in _plan(_read(_house(tmp_path, cavity, gaps, turn)), turn)] == [(a, 100, b, 100) for a, b in gaps]


@turned
def test_a_wall_centre_line_does_not_hide_the_window_on_it(tmp_path, turn):
    draw = _both(_glazing(2000, 3200), lambda pen: pen.line((-300, 100, 6300, 100)))
    assert _plan(_read(_house(tmp_path, draw, turn=turn)), turn) == _low("window", 2000, 3200)


def _on(layer, draw):
    def on(pen):
        old, pen.layer = pen.layer, layer
        draw(pen)
        pen.layer = old
    return on


WIDE = (2000, 3200)
CASEMENT = _both(_glazing(*WIDE), _swing(2000, 600, y=130), _swing(3200, 600, -1, y=130))


@turned
@pytest.mark.parametrize("draw", [
    _both(_glazing(*WIDE), lambda pen: pen.rect(2050, 210, 3150, 250)),
    _both(_glazing(*WIDE), lambda pen: pen.rect(2000, -50, 3200, 0)),
    lambda pen: (pen.rect(2000, 80, 2600, 120), pen.rect(2600, 80, 3200, 120)),
    _sashes(*WIDE),
], ids=["radiator", "sill", "two casements", "sliding window"])
def test_glass_in_a_gap_is_a_window_whatever_lies_beside_it(tmp_path, draw, turn):
    assert _plan(_read(_house(tmp_path, draw, [WIDE], turn)), turn) == _low("window", *WIDE)


@turned
@pytest.mark.parametrize("gaps", [[WIDE], []], ids=["gap", "through"])
@pytest.mark.parametrize("layer, block", [("A-GLAZ", False), ("X-1", "WINDOW1200")], ids=["layer", "block"])
def test_a_window_with_its_sashes_drawn_open_is_a_window(tmp_path, layer, block, gaps, turn):
    p = _read(_house(tmp_path, _on(layer, CASEMENT), gaps, turn, block=block))
    assert _plan(p, turn) == _low("window", *WIDE) and not _codes(p)["opening_symbol_unplaced"]


@turned
@pytest.mark.parametrize("gaps", [[WIDE], []], ids=["gap", "through"])
def test_glass_and_swings_with_no_name_are_marked(tmp_path, gaps, turn):
    p = _read(_house(tmp_path, CASEMENT, gaps, turn))
    assert _plan(p, turn) == _low("door", *WIDE) and _codes(p, "warning")["opening_symbol_unplaced"] == 1


@turned
@pytest.mark.parametrize("gaps", [[GAP], []], ids=["gap", "through"])
def test_a_door_beside_its_glazed_sidelight_stays_a_door(tmp_path, gaps, turn):
    p = _read(_house(tmp_path, _both(_swing(2000, 900), _on("A-GLAZ", _glazing(2900, 3600))), gaps, turn))
    assert _plan(p, turn) == _low("door", *GAP) + _low("window", 2900, 3600)


@turned
def test_one_swing_shuts_one_gap(tmp_path, turn):
    # the leaf stands open along the bottom wall, over the window beside the door
    door = lambda pen: (pen.arc(3100, 200, 1000, 0, 90), pen.line((3100, 200, 4100, 200)))
    p = _read(_house(tmp_path, _both(_stub, door, _glazing(3200, 4100)), [(3200, 4100)], turn))
    assert _plan(p, turn) == [("door", 3050, 200, 3050, 1200), *_low("window", 3200, 4100)]


@turned
def test_an_arc_with_no_leaf_does_not_make_a_window_a_door(tmp_path, turn):
    p = _read(_house(tmp_path, _both(_glazing(*GAP), lambda pen: pen.arc(2000, 200, 900, 0, 90)), [GAP], turn))
    assert _plan(p, turn) == _low("window", *GAP)


@turned
def test_two_doors_in_one_block_are_both_read(tmp_path, turn):
    p = _read(_house(tmp_path, _both(_swing(1500, 900), _swing(4000, 900)), turn=turn, block=True))
    assert _plan(p, turn) == _low("door", 1500, 2400) + _low("door", 4000, 4900)


@turned
@pytest.mark.parametrize("gaps", [[GAP], []], ids=["gap", "through"])
def test_a_door_with_no_glass_on_a_window_layer_stays_a_door(tmp_path, gaps, turn):
    assert _plan(_read(_house(tmp_path, _on("A-GLAZ", _swing(2000, 900)), gaps, turn)), turn) == _low("door", *GAP)


@turned
@pytest.mark.parametrize("joint", [(), (3000, 3100)], ids=["face unbroken", "face broken at the joint"])
@pytest.mark.parametrize("change, want", [
    ({"height": 2000}, ("door", 200, 1200)), ({"kind": "window"}, ("window", 200, 1200)), ({"by": 200}, ("door", 400, 1400)),
], ids=["height", "kind", "move"])
def test_an_edit_keeps_the_width_of_a_door_beside_a_crossing_wall(tmp_path, change, want, joint, turn):
    cap = _on("A-WALL", lambda pen: pen.line((3000, 200, 3100, 200))) if joint else (lambda pen: None)
    path = _house(tmp_path, _both(_stub, cap, lambda pen: (pen.arc(3000, 200, 1000, 90, 180), pen.line((3000, 200, 2000, 200)))),
                  turn=turn, joint=joint)
    p = _read(path)
    assert _plan(p, turn) == [("door", 3050, 200, 3050, 1200)]
    o, by = _floor(p).openings[0], change.get("by", 0)
    a = math.radians(turn)
    move = lambda q: (q[0] - by * math.sin(a), q[1] + by * math.cos(a))
    op = {"op": "set_opening", "id": "e1", "kind": change.get("kind", "door"), "start": move(o.span.start), "end": move(o.span.end),
          "target": {"kind": o.kind, "start": o.span.start, "end": o.span.end, "handles": [x.entity_handle for x in o.sources]}}
    q = _read(path, [op | {k: v for k, v in change.items() if k == "height"}])
    kind, lo, hi = want
    assert _plan(q, turn) == [(kind, 3050, lo, 3050, hi)]
    bars = [LineString([w.centreline.start, w.centreline.end]) for w in _floor(q).walls]
    assert all(x.buffer(10).intersection(y).length < 50 for x, y in combinations(bars, 2))  # no wall lies on another
    assert not _codes(q, "blocking")


@pytest.mark.parametrize("turn", [0, 37, 90, 143, 180, 270])
def test_a_panel_beside_a_gap_reads_the_same_however_the_plan_is_turned(tmp_path, turn):
    p = _read(_house(tmp_path, lambda pen: pen.rect(2050, 210, 2850, 250), [GAP], turn))
    assert _plan(p, turn) == _low("door", *GAP) and _codes(p, "warning")["opening_from_symbol"] == 1


def test_many_panels_in_one_gap_are_read_in_time(tmp_path):
    path = _house(tmp_path, lambda pen: [pen.rect(2050, 20 + k * 0.1, 2500 + k % 7 * 50, 50 + k * 0.1) for k in range(1000)], [GAP])
    start = time.perf_counter()
    assert _plan(_read(path)) == _low("door", *GAP)
    assert time.perf_counter() - start < 15  # looking at every pair took 38 s


@pytest.mark.parametrize("turn", [0, 37, 90, 180, 270])
@pytest.mark.parametrize("x, y, across, up, flat", [
    (200, 200, 1, 1, True), (5800, 200, -1, 1, True), (200, 4800, 1, -1, True), (5800, 4800, -1, -1, True),
    (200, 200, 1, 1, False), (5800, 4800, -1, -1, False)])
def test_a_door_in_the_corner_is_in_the_wall_its_leaf_stands_away_from(tmp_path, x, y, across, up, flat, turn):
    start = {(1, 1): 0, (-1, 1): 90, (-1, -1): 180, (1, -1): 270}[across, up]
    leaf = (x, y, x, y + 900 * up) if flat else (x, y, x + 900 * across, y)  # flat: it shuts along the wall below or above
    p = _read(_house(tmp_path, lambda pen: (pen.arc(x, y, 900, start, start + 90), pen.line(leaf)), turn=turn))
    (x0, x1), (y0, y1) = sorted((x, x + 900 * across)), sorted((y, y + 900 * up))
    want = ("door", x0, y - 100 * up, x1, y - 100 * up) if flat else ("door", x - 100 * across, y0, x - 100 * across, y1)
    assert _plan(p, turn) == [want] and not _codes(p, "warning")["opening_symbol_unplaced"]


@turned
def test_two_doors_that_run_into_each_other_make_one_and_the_other_is_named(tmp_path, turn):
    p = _read(_house(tmp_path, _both(_swing(2000, 900), _swing(2400, 900)), turn=turn))
    assert len(_plan(p, turn)) == 1 and _codes(p, "warning")["opening_symbol_unplaced"] == 1


def _framed(lo, hi, way=1, leaf="line"):
    """A door in a frame: a 50 mm post from face to face at each end, the leaf drawn as one line or as a rectangle."""
    x, r = lo + 50 if way > 0 else hi - 50, hi - lo - 100

    def draw(pen):
        pen.rect(lo, 0, lo + 50, 200)
        pen.rect(hi - 50, 0, hi, 200)
        pen.arc(x, 200, r, *((0, 90) if way > 0 else (90, 180)))
        if leaf == "line":
            pen.line((x, 200, x, 200 + r))
        else:
            pen.rect(min(x, x + 40 * way), 200, max(x, x + 40 * way), 200 + r)
    return draw


def _leaf(lo, hi, way=1):
    return _swing(lo if way > 0 else hi, hi - lo, way)


# what each end of the gap may hold: (kind, width, how it is drawn from lo to hi, which way it is hung)
SIDES = {"door": ("door", 900, _leaf), "framed": ("door", 1000, _framed),
         "window": ("window", 1200, lambda lo, hi, way: _on("A-GLAZ", _glazing(lo, hi))),
         "one line": ("window", 1200, lambda lo, hi, way: _on("A-GLAZ", lambda pen: pen.line((lo, 0, lo, 200), (hi, 0, hi, 200), (lo, 100, hi, 100))))}


@turned
@pytest.mark.parametrize("gap", [True, False], ids=["gap", "through"])
@pytest.mark.parametrize("ways", [(1, 1), (1, -1), (-1, 1), (-1, -1)])
@pytest.mark.parametrize("pair", [("door", "door"), ("framed", "framed"), ("window", "window"), ("door", "window"),
                                  ("window", "door"), ("door", "one line"), ("framed", "window")], ids="+".join)
def test_two_symbols_side_by_side_are_two_openings(tmp_path, pair, ways, gap, turn):
    if pair == ("door", "door") and ways == (1, -1):
        pytest.skip("hinges at the outer ends: one double door, tested below")
    (kind, wide, draw), (kind2, wide2, draw2) = (SIDES[x] for x in pair)
    mid = 1500 + wide
    p = _read(_house(tmp_path, _both(draw(1500, mid, ways[0]), draw2(mid, mid + wide2, ways[1])), [(1500, mid + wide2)] if gap else [], turn))
    assert _plan(p, turn) == sorted(_low(kind, 1500, mid) + _low(kind2, mid, mid + wide2))


@turned
@pytest.mark.parametrize("gaps", [[(2000, 3800)], []], ids=["gap", "through"])
@pytest.mark.parametrize("mid", [2900, 3000, 3400])
def test_two_leaves_that_meet_are_one_double_door(tmp_path, mid, gaps, turn):
    p = _read(_house(tmp_path, _both(_leaf(2000, mid), _leaf(mid, 3800, -1)), gaps, turn))
    assert _plan(p, turn) == _low("door", 2000, 3800)


@turned
@pytest.mark.parametrize("gaps", [[(2000, 3250)], []], ids=["gap", "through"])
def test_a_second_leaf_of_just_the_least_width_counts(tmp_path, gaps, turn):
    p = _read(_house(tmp_path, _both(_leaf(2000, 3000), _leaf(3000, 3250, -1)), gaps, turn))
    assert _plan(p, turn) == _low("door", 2000, 3250)


@turned
@pytest.mark.parametrize("gaps", [[(2000, 3000)], []], ids=["gap", "through"])
@pytest.mark.parametrize("way", [1, -1])
@pytest.mark.parametrize("leaf", ["line", "rect"])
@pytest.mark.parametrize("layer", ["X-1", "A-DOOR"])
def test_the_posts_of_a_frame_are_part_of_its_door(tmp_path, layer, leaf, way, gaps, turn):
    p = _read(_house(tmp_path, _on(layer, _framed(2000, 3000, way, leaf)), gaps, turn))
    assert _plan(p, turn) == _low("door", 2000, 3000)


@turned
def test_an_outline_as_narrow_as_a_post_makes_no_opening(tmp_path, turn):
    p = _read(_house(tmp_path, _on("A-DOOR", lambda pen: pen.rect(2000, 0, 2050, 200)), turn=turn))
    assert _plan(p, turn) == []


@turned
@pytest.mark.parametrize("gaps", [True, False], ids=["gap", "through"])
@pytest.mark.parametrize("layer, wide, kind", [("X-1", 1800, "door"), ("X-1", 1700, "door"), ("A-DOOR", 1500, "door"), ("A-DOOR", 2400, "door"), ("A-GLAZ", 2400, "window"), ("X-1", 1200, "window")])
def test_two_sashes_with_no_jambs_are_a_slider(tmp_path, layer, wide, kind, gaps, turn):
    span = (2000, 2000 + wide)
    p = _read(_house(tmp_path, _on(layer, _sashes(*span)), [span] if gaps else [], turn))
    assert _plan(p, turn) == _low(kind, *span)


@turned
def test_a_slider_in_a_block_drawn_in_metres_is_a_door(tmp_path, turn):
    def draw(pen):
        def how(msp, at, turn, a):
            b = msp.doc.blocks.new("SL")
            for x0, y0, x1, y1 in ((0, 0.06, 1.225, 0.1), (1.175, 0.1, 2.4, 0.14)):
                b.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True)
            msp.add_blockref("SL", at(2000, 0), dxfattribs=a | {"xscale": 1000, "yscale": 1000, "rotation": turn})
        pen._add(how)
    assert _plan(_read(_house(tmp_path, draw, [(2000, 4400)], turn)), turn) == _low("door", 2000, 4400)


@turned
@pytest.mark.parametrize("cut", [3800, 3400])
def test_sliding_doors_side_by_side_in_one_gap_are_a_door_each(tmp_path, cut, turn):
    def draw(pen):
        def how(msp, at, turn, a):
            for lo, hi in ((2000, cut), (cut, 5600)):
                b, mid = msp.doc.blocks.new(f"SL{lo}"), (hi - lo) / 2
                for x0, y0, x1, y1 in ((0, 60, mid + 25, 100), (mid - 25, 100, hi - lo, 140)):
                    b.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True)
                msp.add_blockref(b.name, at(lo, 0), dxfattribs=a | {"rotation": turn})
        pen._add(how)
    want = [("door" if hi - lo >= 1700 else "window", lo, 100, hi, 100) for lo, hi in ((2000, cut), (cut, 5600))]
    assert _plan(_read(_house(tmp_path, draw, [(2000, 5600)], turn)), turn) == sorted(want)


@turned
@pytest.mark.parametrize("wide, kind, gaps", [(2400, "door", []), (2400, "door", [(2000, 4400)]), (1200, "window", [])])
def test_a_glass_wall_is_built_and_asked_about(tmp_path, wide, kind, gaps, turn):
    p = _read(_house(tmp_path, _on("A-CURT-WALL", lambda pen: pen.rect(2000, 0, 2000 + wide, 200)), gaps, turn))
    assert _plan(p, turn) == _low(kind, 2000, 2000 + wide)
    assert "opening_type_differs" in {f.code for f in p.check.findings}


@pytest.mark.parametrize("kind, wide", [("window", 2400), ("door", 1200)])
def test_a_glass_wall_layer_is_what_the_user_says(tmp_path, kind, wide):
    path = _house(tmp_path, _on("A-CURT-WALL", lambda pen: pen.rect(2000, 0, 2000 + wide, 200)), [], 0)
    p = _read(path, settings=replace(DEFAULTS, **{f"{kind}_extra": ("A-CURT-WALL",)}))
    assert _plan(p, 0) == _low(kind, 2000, 2000 + wide)
    assert "opening_type_differs" not in {f.code for f in p.check.findings}


def test_a_glass_wall_layer_the_user_maps_as_a_wall_is_no_opening(tmp_path):
    path = _house(tmp_path, _on("A-CURT-WALL", lambda pen: pen.rect(2000, 0, 4400, 200)), [], 0)
    p = _read(path, settings=replace(DEFAULTS, wall_extra=("A-CURT-WALL",)))
    assert _plan(p, 0) == [] and "opening_type_differs" not in {f.code for f in p.check.findings}


def _shutter(pen):
    pen.line((2000, 75, 4500, 75), (2000, 125, 4500, 125))


@turned
@pytest.mark.parametrize("layer, gaps, want", [
    ("X-1", True, _low("window", 2000, 4500)), ("A-DOOR", True, _low("door", 2000, 4500)), ("A-DOOR", False, _low("door", 2000, 4500)),
    ("A-GLAZ", True, _low("window", 2000, 4500)), ("X-1", False, [])])
def test_one_wide_leaf_in_the_wall_is_a_garage_door(tmp_path, layer, gaps, want, turn):
    p = _read(_house(tmp_path, _on(layer, _shutter), [(2000, 4500)] if gaps else [], turn))
    assert _plan(p, turn) == want
    assert not gaps or layer == "A-GLAZ" or "opening_from_symbol" in _codes(p, "warning")


@turned
@pytest.mark.parametrize("gaps", [[(2000, 4400)], []], ids=["gap", "through"])
def test_a_bay_on_a_window_layer_is_a_window(tmp_path, gaps, turn):
    p = _read(_house(tmp_path, _on("A-GLAZ", lambda pen: pen._add(lambda m, at, t, a: m.add_lwpolyline(
        [at(*q) for q in ((2000, 0), (2360, -600), (4040, -600), (4400, 0))], dxfattribs=a))), gaps, turn))
    assert _plan(p, turn) == _low("window", 2000, 4400)


@turned
@pytest.mark.parametrize("name, kind", [("DOOR900", "door"), ("WINDOW900", "window")])
@pytest.mark.parametrize("gaps", [[GAP], []], ids=["gap", "through"])
def test_the_name_of_its_block_says_what_a_plain_outline_is(tmp_path, name, kind, gaps, turn):
    p = _read(_house(tmp_path, lambda pen: pen.rect(GAP[0], 0, GAP[1], 200), gaps, turn, block=name))
    assert _plan(p, turn) == _low(kind, *GAP)


@turned
def test_a_door_on_a_window_layer_stays_a_door_at_the_edge_of_the_floor(tmp_path, turn):
    floor = _on("FLOOR", lambda pen: pen.line((2000, 0, 2900, 0), (2000, 200, 2900, 200)))
    p = _read(_house(tmp_path, _both(floor, _on("A-GLAZ", _swing(2000, 900))), [GAP], turn))
    assert _plan(p, turn) == _low("door", *GAP)


def _loop(pen, *q):
    pen.line(*((*a, *b) for a, b in itertools.pairwise(q)))


def _rooms(p):
    return sum(len(f.rooms) for b in p.buildings for f in b.floors)


def _near(got, want, by):
    """The same openings, each end within `by` mm; which end comes first does not count."""
    assert [o[0] for o in got] == [o[0] for o in want]
    for g, w in zip(got, want, strict=True):
        assert min(max(math.dist(g[1:3], w[i:i + 2]), math.dist(g[3:], w[4 - i:6 - i])) for i in (1, 3)) <= by, (g, w)


def _two_corner_doors(stub, step, lean):
    """Two doors at a corner post, one in each of the walls that meet there; the upright wall leans by `lean` and stops
    `step` below the face of the other, which ends `stub` past the corner."""
    def draw(pen):
        x, t, top = 3000, 240, 2240
        end, foot, k = x + t + stub, top - step, lambda y: lean * (y - top)
        up = foot + 900
        walls = Pen("A-WALL")
        _loop(walls, (x + k(200), 200), (x + k(foot), foot))
        _loop(walls, (x + t + k(200), 200), (x + t + k(2000), 2000), (end, 2000), (end, top),
              *([(end - 60, top), (end - 60, foot)] if step else []), (x + k(foot), foot))
        _loop(walls, (5800, 2000), (end + 900, 2000), (end + 900, top), (5800, top))
        _loop(walls, (x + k(4800), 4800), (x + k(up), up), (x + t + k(up), up), (x + t + k(4800), 4800))
        pen.todo += walls.todo
        pen.arc(end + 900, top, 900, 90, 180)
        pen.line((end + 900, top, end + 900, top + 900))
        pen.arc(x + k(up) + t / 2, up, 900, 270, 360)
        pen.line((x + k(up) + t / 2, up, x + k(up) + t / 2 + 900, up))
    return draw


@turned
@pytest.mark.parametrize("stub, step, lean", [(0, 0, 0), (60, 0, 0), (200, 35, 0), (0, 0, 0.03), (60, 0, 0.03), (200, 35, 0.03)])
def test_the_two_doors_of_a_corner_post_are_both_read(tmp_path, stub, step, lean, turn):
    doors = _plan(_read(_house(tmp_path, _two_corner_doors(stub, step, lean), turn=turn)), turn)
    foot = 2240 - step
    # a door in a wall that leans stands square to it, so its ends slide along the drawn gap
    _near(doors, [("door", 3120, foot, 3120 + 900 * lean, foot + 900), ("door", 3240 + stub, 2120, 4140 + stub, 2120)], 1 + 300 * lean)


@turned
@pytest.mark.parametrize("lean", [-0.02, -0.003, -0.0008, -0.0004, 0.0004, 0.0008, 0.003, 0.02])
def test_a_door_near_a_corner_in_a_wall_that_leans_is_read(tmp_path, lean, turn):
    def draw(pen):
        walls = Pen("A-WALL")
        _loop(walls, (3000, 200), (3000, 224), (3240, 224), (3240, 200))
        _loop(walls, (3000 + lean * 3700, 4800), (3000, 1088), (3240, 1088), (3240 + lean * 3700, 4800))
        pen.todo += walls.todo
        pen.arc(3120, 224, 864, 90, 180)
        pen.line((3120, 224, 2256, 224))
    doors = _plan(_read(_house(tmp_path, draw, turn=turn, joint=(3000, 3240))), turn)
    _near(doors, [("door", 3120, 224, 3120, 1088)], 2 + 864 * abs(lean))


@turned
@pytest.mark.parametrize("stub", [40, 75, 150])
@pytest.mark.parametrize("on", [False, True])
def test_a_door_under_a_stub_too_short_to_be_a_wall_is_read(tmp_path, stub, on, turn):
    # the stub hangs from the cross wall, which has a door of its own right of it; `on`: the upright wall goes on above
    def draw(pen):
        x, y, up = 3000, 2240, 3140
        low, high = up + stub, up + stub + 240
        walls = Pen("A-WALL")
        _loop(walls, (x, 200), (x, y), (x + 240, y), (x + 240, 200))
        bottom = [(200, low - 30), (x - 60, low - 30), (x - 60, low), (x, low), (x, up), (x + 240, up), (x + 240, low), (3840, low), (3840, high)]
        if on:
            _loop(walls, *bottom, (x - 60, high), (x - 60, 4800))
            _loop(walls, (200, high + 30), (x - 360, high + 30), (x - 360, 4800))
        else:
            _loop(walls, *bottom, (x - 60, high), (x - 60, high + 30), (200, high + 30))
        _loop(walls, (5800, low), (4740, low), (4740, high), (5800, high))
        pen.todo += walls.todo
        pen.arc(x + 120, up, 900, 270, 360)
        pen.line((x + 120, up, x + 1020, up))
        pen.arc(3840, high, 900, 0, 90)
        pen.line((3840, high, 3840, high + 900))
    c = 3260 + stub
    assert _plan(_read(_house(tmp_path, draw, turn=turn)), turn) == [("door", 3120, 2240, 3120, 3140), ("door", 3840, c, 4740, c)]


def _bathroom(nib, right, left, step=0):
    """A closed room with its door `nib` from its corner, all one outline; the faces of the wall above the door run off
    by `right` and `left`, and the right one starts `step` beside the face below the door."""
    def draw(pen):
        x, t, y = 3000, 240, 1000
        a = y + t + nib
        b = a + 864
        walls = Pen("A-WALL")
        _loop(walls, (5240, y), (x, y), (x, a), (x + t, a), (x + t, y + t), (5000, y + t), (5000, 3200), (x + t + step + right, 3200),
              (x + t + step, b), (x, b), (x + left, 3200), (2100, 3200), (2100, 3440), (5240, 3440), (5240, y))
        pen.todo += walls.todo
        pen.arc(x + t / 2, a, 864, 90, 180)
        pen.line((x + t / 2, a, x + t / 2 - 864, a))
    return draw


@pytest.mark.parametrize("nib", [0, 24, 60])
@pytest.mark.parametrize("right, left", [(0.4, 0.4), (-0.4, -0.4), (0.4, 0), (0, 0.4), (-0.4, 0.4), (0.01, 0.01)])
def test_a_wall_drawn_a_hair_off_its_axis_keeps_its_door_and_room(tmp_path, nib, right, left):
    p = _read(_house(tmp_path, _bathroom(nib, right, left)))
    assert _plan(p) == [("door", 3120, 1240 + nib, 3120, 2104 + nib)] and _rooms(p) == 2


@turned
@pytest.mark.parametrize("nib", [24, 72])
def test_a_swing_that_fits_no_wall_still_names_the_gap_it_fills(tmp_path, nib, turn):
    p = _read(_house(tmp_path, _bathroom(nib, 0, 0, step=-0.4), turn=turn))
    assert _plan(p, turn) == [("door", 3120, 1240 + nib, 3120, 2104 + nib)]
    assert "opening_from_symbol" in _codes(p) and not {"opening_symbol_unplaced", "unmarked_gap_bridged"} & {*_codes(p)}


def test_a_gap_without_a_swing_is_no_door(tmp_path):
    def draw(pen):  # the swing is far smaller than the gap it stands in
        _bathroom(24, 0, 0, step=-0.4)(pen)
        pen.todo = pen.todo[:-2]
        pen.arc(3120, 1264, 450, 90, 180)
        pen.line((3120, 1264, 2670, 1264))
    assert not [o for o in _plan(_read(_house(tmp_path, draw))) if o[0] == "door" and o[4] - o[2] > 500]
