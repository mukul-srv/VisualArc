"""Named outdoor areas: built from their name and the lines round them, and never from the name alone."""

import math
from itertools import pairwise

import ezdxf
import pytest
from shapely.geometry import Polygon
from test_check_drawing import H, W, _codes, _draw, _floor, read  # noqa: F401 - `read` is a fixture

from api.engine.adapters.dxf.split import detect_floors
from api.engine.canonical.model import Balcony, SourceRef
from api.engine.exporters.glb import build_scene
from api.engine.geometry3d.extrude import build_meshes
from api.engine.settings import DEFAULTS

DEPTH = 2400
OPEN = [(0, 0), (0, -DEPTH), (5000, -DEPTH), (5000, 0)]  # the south wall is the fourth side


def _named(doc, text="VERANDA", at=(1500, -1200)):
    doc.modelspace().add_text(text, height=150, dxfattribs={"layer": "A-ANNO-TEXT"}).set_placement(at)
    return doc


def _lines(doc, pts, layer="A-DECK"):
    space = doc.modelspace() if hasattr(doc, "modelspace") else doc
    for a, b in pairwise(pts):
        space.add_line(a, b, dxfattribs={"layer": layer})
    return doc


def _square(doc, x, y, side=200, layer="A-DECK"):
    return _lines(doc, [(x, y), (x + side, y), (x + side, y + side), (x, y + side), (x, y)], layer)


def _area(b):
    return Polygon(b.polygon).area / 1e6


def _asks(p):
    return any(i.code == "room_label_unplaced" for i in p.issues)


def test_lines_and_the_wall_close_an_area(read):  # noqa: F811
    p = read(_named(_lines(_draw(), OPEN)))
    (b,) = _floor(p).balconies
    assert (b.name, b.covered, b.railings) == ("VERANDA", True, [])
    assert _area(b) == pytest.approx(5 * DEPTH / 1000, rel=0.01)
    assert "outdoor_area_inferred" in {i.code for i in p.issues} and not _asks(p)
    assert p.check.status == "checked"
    assert build_meshes(_floor(p))[b.id].is_watertight
    assert any(g.metadata.get("name") == "VERANDA" for g in build_scene(p).geometry.values())


def test_a_closed_outline_is_the_source(read):  # noqa: F811
    doc = _named(_draw(), "OPEN TERRACE")
    line = doc.modelspace().add_lwpolyline(OPEN, close=True, dxfattribs={"layer": "A-DECK"})
    (b,) = _floor(read(doc)).balconies
    assert (b.name, b.covered) == ("OPEN TERRACE", False)
    assert line.dxf.handle in {s.entity_handle for s in b.sources}


@pytest.mark.parametrize("gap", [100, -100])  # short of the wall, or run on over it
def test_an_outline_may_miss_the_wall_a_little(read, gap):  # noqa: F811
    pts = [(0, -gap), *OPEN[1:3], (5000, -gap)]
    (b,) = _floor(read(_named(_lines(_draw(), pts)))).balconies
    assert _area(b) == pytest.approx(5 * DEPTH / 1000, rel=0.01)


@pytest.mark.parametrize("pts", [[], OPEN[:3], [(0, -400), *OPEN[1:3], (5000, -400)]])
def test_an_area_that_nothing_closes_is_asked_about(read, pts):  # noqa: F811
    p = read(_named(_lines(_draw(), pts)))
    assert _floor(p).balconies == [] and _asks(p)


def test_deck_boards_do_not_cut_the_area(read):  # noqa: F811
    doc = _lines(_draw(), OPEN)
    for n in range(1, 24):
        _lines(doc, [(0, -100 * n), (5000, -100 * n)])
    (b,) = _floor(read(_named(doc))).balconies
    assert _area(b) == pytest.approx(5 * DEPTH / 1000, rel=0.01)


def test_free_squares_are_posts_and_furniture_is_not(read):  # noqa: F811
    doc = _named(_lines(_draw(), OPEN))
    _square(doc, 100, -2300)
    _square(doc.blocks.new("POST"), 0, 0, layer="A-WALL")
    doc.modelspace().add_blockref("POST", (4700, -2300), dxfattribs={"layer": "A-DECK"})
    _square(doc, 2500, -1500, layer="A-FURN")
    p = read(doc)
    assert sorted(tuple(min(c.polygon)) for c in _floor(p).columns) == [(100, -2300), (4700, -2300)]
    assert all(c.sources[0].entity_handle for c in _floor(p).columns)
    assert not _codes(p) & {"drawn_not_built", "built_not_drawn"}


def test_a_room_name_outside_is_not_an_outdoor_area(read):  # noqa: F811
    assert _floor(read(_named(_lines(_draw(), OPEN), "BEDROOM 3"))).balconies == []


def test_the_check_finds_a_wrong_area(read):  # noqa: F811
    doc = _named(_lines(_draw(), OPEN))

    def bigger(floor):
        (b,) = floor.balconies
        return {"balconies": [b.model_copy(update={"polygon": [(0, 0), (0, -4000), (5000, -4000), (5000, 0)]})]}

    def renamed(floor):
        return {"balconies": [b.model_copy(update={"name": "PORCH"}) for b in floor.balconies]}

    assert "built_not_drawn" in _codes(read(doc, alter=bigger))
    assert "built_not_drawn" in _codes(read(doc, alter=renamed))


def test_a_far_deck_edge_belongs_to_the_nearest_floor():
    """Two floors side by side; the deck of the first has its edge further from its walls than half the gap."""
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    step = W + DEFAULTS.floor_gap_mm * 1.6
    for x in (0, step):
        for inset in (0, 200):
            msp.add_lwpolyline([(x + inset, inset), (x + W - inset, inset), (x + W - inset, H - inset), (x + inset, H - inset)],
                               close=True, dxfattribs={"layer": "A-WALL"})
    out = W + DEFAULTS.floor_gap_mm * 0.6
    edge = msp.add_line((out, 0), (out, H), dxfattribs={"layer": "A-DECK"})
    split = detect_floors(doc, 1.0)
    homes = [c for c in split.candidates if edge.dxf.handle in c.handles]
    assert len(split.candidates) == 2 and len(homes) == 1
    assert math.isclose(homes[0].bbox[0], 0, abs_tol=1)


def test_an_old_model_without_the_names_still_loads():
    b = Balcony(id="b", polygon=[(0, 0), (1, 0), (1, 1)], sources=[SourceRef(layer="A-DECK", entity_handle="1")])
    assert b.name is None and b.covered is False
