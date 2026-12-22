"""Mirrored, turned and unevenly scaled blocks read like the same shape drawn directly."""
import math

import ezdxf
import pytest

from api.engine.adapters.dxf.reader import read_dxf

TURNS = {
    "plain": {}, "mirrored x": {"xscale": -1}, "mirrored y": {"yscale": -1}, "both": {"xscale": -1, "yscale": -1},
    "turned 90": {"rotation": 90}, "turned 270 mirrored": {"rotation": 270, "xscale": -1},
    "turned 30": {"rotation": 30}, "stretched": {"xscale": 1.5}, "stretched, mirrored, turned":
    {"xscale": -1.5, "rotation": 90}, "seen from below": {"extrusion": (0, 0, -1)},
}


def _doc():
    d = ezdxf.new("R2018", setup=False)
    d.header["$INSUNITS"] = 4
    return d


def _read(d, tmp_path):
    d.saveas(tmp_path / "t.dxf")
    return read_dxf(tmp_path / "t.dxf", building_type="residential")


def _floor(p):
    return p.buildings[0].floors[0]


def _key(p):
    return sorted((*sorted([tuple(round(v) for v in w.centreline.start), tuple(round(v) for v in w.centreline.end)]),
                   round(w.thickness.value)) for w in _floor(p).walls)


L_SHAPE = [(0, 0), (6000, 0), (6000, 3000), (3500, 3000), (3500, 5000), (0, 5000)]
L_INNER = [(200, 200), (5800, 200), (5800, 2800), (3300, 2800), (3300, 4800), (200, 4800)]


@pytest.mark.parametrize("how", TURNS)
@pytest.mark.parametrize("kind", ["LINE", "LWPOLYLINE"])
def test_wall_block_reads_like_the_same_walls_drawn(tmp_path, how, kind):
    def draw(space, to=lambda p: p):
        for ring in (L_SHAPE, L_INNER):
            pts = [to(p) for p in ring]
            if kind == "LINE":
                for a, b in zip(pts, pts[1:] + pts[:1], strict=True):
                    space.add_line(a, b, dxfattribs={"layer": "A-WALL"})
            else:
                space.add_lwpolyline(pts, close=True, dxfattribs={"layer": "A-WALL"})
    d = _doc()
    draw(d.blocks.new("PLAN"))
    ins = d.modelspace().add_blockref("PLAN", (1000, 2000), dxfattribs={"layer": "A-WALL", **TURNS[how]})
    m = ins.matrix44()
    direct = _doc()
    draw(direct.modelspace(), lambda p: m.transform((*p, 0)).vec2)
    got = _key(_read(d, tmp_path))
    assert len(got) == 6 and got == _key(_read(direct, tmp_path))


@pytest.mark.parametrize("how", [h for h in TURNS if "stretched" not in h])
def test_curved_wall_block_reads_like_the_same_wall_drawn(tmp_path, how):
    d = _doc()
    b = d.blocks.new("BOW")
    for r in (3000, 3200):
        b.add_arc((0, 0), r, 10, 100, dxfattribs={"layer": "A-WALL"})
    ins = d.modelspace().add_blockref("BOW", (0, 0), dxfattribs={"layer": "A-WALL", **TURNS[how]})
    m = ins.matrix44()
    f = _floor(_read(d, tmp_path))
    ends = [p for w in f.walls for p in (w.centreline.start, w.centreline.end)]
    for deg in (10, 100):  # both ends of the bow are where the transform puts them
        a = math.radians(deg)
        want = m.transform((3100 * math.cos(a), 3100 * math.sin(a), 0))
        assert min(math.dist(want.vec2, p) for p in ends) < 25


def _host(msp, m, gap):
    """A wall 200 thick along the block's x axis with a hole of `gap` (block units) at its origin."""
    for x0, x1 in ((-3000, 0), (gap, gap + 3000)):
        c = [m.transform((x, y, 0)).vec2 for x, y in ((x0, 0), (x1, 0), (x1, 200), (x0, 200))]
        for a, b in zip(c, c[1:] + c[:1], strict=True):
            msp.add_line(a, b, dxfattribs={"layer": "A-WALL"})


@pytest.mark.parametrize("layer", ["SYMBOLS", "A-DOOR", "A-GLAZ"])
@pytest.mark.parametrize("how", TURNS)
def test_opening_block_lands_in_its_gap(tmp_path, how, layer):
    d = _doc()
    b = d.blocks.new("XQ")
    kind = "window" if layer == "A-GLAZ" else "door"
    if kind == "door":  # jambs across the wall, the closed leaf and its swing
        for x in (0, 900):
            b.add_line((x, 0), (x, 200))
        b.add_line((0, 0), (900, 0))
        b.add_arc((0, 0), 900, 270, 360)
    else:
        for y in (0, 100, 200):
            b.add_line((0, y), (900, y))
    ins = d.modelspace().add_blockref("XQ", (5000, 5000), dxfattribs={"layer": layer, **TURNS[how]})
    m = ins.matrix44()
    _host(d.modelspace(), m, 900)
    p = _read(d, tmp_path)
    got = _floor(p).openings
    assert [o.kind for o in got] == [kind], [(i.code, i.message) for i in p.issues if "default" not in i.code]
    ends = [m.transform((x, 100, 0)).vec2 for x in (0, 900)]
    (o,) = got
    assert o.width.value == pytest.approx(math.dist(*ends), abs=1)
    assert min(math.dist(o.span.start, e) for e in ends) < 2 and min(math.dist(o.span.end, e) for e in ends) < 2
