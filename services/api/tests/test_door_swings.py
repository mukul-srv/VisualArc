"""How a door hangs, read from its symbol: the hinge end, the side it opens to and the second leaf of a double door.
Each symbol is drawn on a layer that says nothing, at a 900 mm (double: 1600 mm) gap in a 200 mm wall along x whose
inner face is y = 200, hinged at x = 0 and opening to +y; then mirrored, turned and moved as a whole."""

import math

import ezdxf
import pytest
from ezdxf.math import Matrix44
from ezdxf.transform import inplace

from api import pipeline
from api.engine.adapters.dxf.reader import read_dxf
from api.engine.check import _load
from api.engine.edits import EditsRequest
from api.engine.exporters.glb import build_scene, export_glb

X = {"layer": "X-1"}


def _arc(b):
    b.add_arc((0, 200), 900, 0, 90, dxfattribs=X)
    b.add_line((0, 200), (0, 1100), dxfattribs=X)


def _ellipse(b):
    b.add_ellipse((0, 200), (900, 0), 1.0, 0, math.pi / 2, dxfattribs=X)
    b.add_line((0, 200), (0, 1100), dxfattribs=X)


def _bulge(b):
    b.add_lwpolyline([(900, 200, math.tan(math.pi / 8)), (0, 1100, 0), (0, 200, 0)], format="xyb", dxfattribs=X)


def _leaf(b):
    b.add_lwpolyline([(0, 200), (40, 200), (40, 1100), (0, 1100)], close=True, dxfattribs=X)


def _nested(b):
    inner = b.doc.blocks.new("INNER")
    _arc(inner)
    b.add_blockref("INNER", (0, 0), dxfattribs=X)


def _stretched(b):
    inner = b.doc.blocks.new("UNIT")
    inner.add_arc((0, 0), 1, 0, 90)
    inner.add_line((0, 0), (0, 1))
    b.add_blockref("UNIT", (0, 200), dxfattribs=X | {"xscale": 900, "yscale": 750})


def _pair(first, second):
    def draw(b):
        b.add_arc((0, 200), first, 0, 90, dxfattribs=X)
        b.add_line((0, 200), (0, 200 + first), dxfattribs=X)
        b.add_arc((1600, 200), second, 90, 180, dxfattribs=X)
        b.add_line((1600, 200), (1600, 200 + second), dxfattribs=X)
    return draw


KINDS = {"arc": (_arc, 900, None), "ellipse": (_ellipse, 900, None), "bulge": (_bulge, 900, None), "open leaf": (_leaf, 900, None),
         "nested block": (_nested, 900, None), "stretched block": (_stretched, 900, None),
         "double": (_pair(800, 800), 1600, 0.5), "unequal double": (_pair(1200, 400), 1600, 0.25)}


def _place(angle, end, side):
    """Hinge at the far end (`end`) and opening through the other face (`side`): the symbol mirrored in the wall."""
    return Matrix44.chain(Matrix44.scale(-1 if end else 1, 1, 1), Matrix44.translate(0, -100, 0),
                          Matrix44.scale(1, -1 if side else 1, 1), Matrix44.z_rotate(math.radians(angle)), Matrix44.translate(7000, 4000, 0))


def _draw(tmp_path, kind, m, how="loose", walls=True, more=()):
    symbol, gap, _ = KINDS[kind] if kind else (lambda b: None, 900, None)
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for x0, x1 in ((-3000, 0), (gap, gap + 3000)) if walls else ():
        c = [m.transform((x, y, 0)).vec2 for x, y in ((x0, 0), (x1, 0), (x1, 200), (x0, 200))]
        for a, b in zip(c, c[1:] + c[:1], strict=True):
            msp.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    before = {e.dxf.handle for e in msp}
    if how == "block":
        symbol(doc.blocks.new("XQ"))
        msp.add_blockref("XQ", (0, 0), dxfattribs=X)
    else:
        symbol(msp)
    for f in more:
        f(msp)
    inplace([e for e in msp if e.dxf.handle not in before], m)
    doc.saveas(tmp_path / "d.dxf")
    return tmp_path / "d.dxf"


def _read(path, edits=()):
    ops = EditsRequest.model_validate({"edits": list(edits)}).edits
    return read_dxf(path, 2700, ceiling_height=2700, **({"edits": ops} if edits else {}))


def _doors(p):
    return [o for o in p.buildings[0].floors[0].openings if o.kind == "door"]


def _seen(o):
    """(the hinge's place, the direction the leaf opens to) in the plan."""
    (sx, sy), (ex, ey) = o.span.start, o.span.end
    w, s = math.dist((sx, sy), (ex, ey)), o.swing
    left = (-(ey - sy) / w, (ex - sx) / w)
    way = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1), "left": left, "right": (-left[0], -left[1])}
    return (o.span.start if s.hinge == "start" else o.span.end), way[s.opens_toward or s.side]


@pytest.mark.parametrize("how", ["loose", "block"])
@pytest.mark.parametrize("side", [False, True])
@pytest.mark.parametrize("end", [False, True])
@pytest.mark.parametrize("angle", [0, 90, 215])
@pytest.mark.parametrize("kind", KINDS)
def test_a_drawn_swing_is_read(tmp_path, kind, angle, end, side, how):
    m = _place(angle, end, side)
    (o,) = _doors(_read(_draw(tmp_path, kind, m, how)))
    hinge, way = _seen(o)
    at, out = m.transform((0, 100, 0)).vec2, m.transform_direction((0, 1, 0)).vec2
    if o.swing.second_leaf != 0.5:  # two equal leaves hang at both ends alike
        assert math.dist(hinge, at) < 2
    assert way[0] * out.x + way[1] * out.y > 0.99
    assert o.swing.second_leaf == (pytest.approx(KINDS[kind][2], abs=1e-3) if KINDS[kind][2] else None)


def _arc_only(cx, a0, a1):
    return lambda b: b.add_arc((cx, 200), 900, a0, a1, dxfattribs=X)


@pytest.mark.parametrize("more, code", [
    ((), "door_swing_not_found"),
    ((_arc_only(0, 0, 90), _arc_only(900, 90, 180)), "door_swing_ambiguous"),
    ((_arc_only(0, 0, 90), lambda b: b.add_arc((0, 0), 900, 270, 360, dxfattribs=X)), "door_swing_ambiguous"),
])
def test_no_swing_or_two_that_differ_is_not_guessed(tmp_path, more, code):
    marker = lambda b: b.add_lwpolyline([(0, 0), (900, 0), (900, 200), (0, 200)], close=True, dxfattribs={"layer": "A-DOOR"})
    p = _read(_draw(tmp_path, None, _place(0, False, False), more=(marker, *more)))
    assert [o.swing for o in _doors(p)] == [None] and code in {i.code for i in p.issues}


@pytest.mark.parametrize("hinged", [False, True])
def test_the_leaves_of_a_double_door_hang_at_their_hinges_in_the_glb(tmp_path, hinged):
    p = _read(_draw(tmp_path, "unequal double", _place(0, hinged, False)))
    (o,) = _doors(p)
    parts = _load(export_glb(build_scene(p)))
    fw, (lo, hi) = o.detail.frame_width.value, (o.span.start[0], o.span.end[0])
    x = {n: next(m for k, m in parts.items() if k.endswith(f"{o.id}-{n}")).bounds[:, 0] for n in ("leaf", "leaf-2")}
    clear = hi - lo - 2 * fw
    at_lo, at_hi = (lo + fw, lo + fw + clear * (0.25 if hinged else 0.75)), (hi - fw - clear * (0.75 if hinged else 0.25), hi - fw)
    assert x["leaf"] == pytest.approx(at_hi if hinged else at_lo, abs=0.1)
    assert x["leaf-2"] == pytest.approx(at_lo if hinged else at_hi, abs=0.1)
    assert o.swing.hinge == ("end" if hinged else "start")
    pipeline.write_artifacts(p, tmp_path / "out", "model")  # refuses a GLB that is not the model


@pytest.mark.parametrize("angle", [0, 30])
def test_a_moved_door_keeps_its_drawn_swing_and_a_set_one_stands(tmp_path, angle):
    m = _place(angle, False, False)
    path = _draw(tmp_path, "unequal double", m)
    (o,) = _doors(_read(path))
    at = lambda x: tuple(m.transform((x, 100, 0)).vec2)
    ref = lambda d: {"kind": "door", "start": d.span.start, "end": d.span.end, "handles": [s.entity_handle for s in d.sources]}
    move = {"op": "set_opening", "id": "e1", "target": ref(o), "kind": "door", "start": at(-1500), "end": at(100)}
    (moved,) = _doors(_read(path, [move]))
    assert moved.swing == o.swing and moved.span != o.span
    again = {**move, "id": "e2", "target": ref(moved), "start": at(-1400), "end": at(400)}
    assert _doors(_read(path, [move, again]))[0].swing == o.swing
    (user,) = _doors(_read(path, [{**move, "swing": {"hinge": "end", "side": "right"}}, again]))
    assert (user.swing.provenance, user.swing.hinge, user.swing.second_leaf) == ("user_provided", "end", None)
    assert _seen(user)[1] != _seen(o)[1]
