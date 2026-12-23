"""Permanent guard: a model that is wrong in one way never says `checked`, and the right one does. Each fault is planted by
reading a plan drawn wrong and comparing that model with the plan drawn right."""

import math

import ezdxf
import pytest
from ezdxf.math import Matrix44

from api.engine import check_drawing as cd
from api.engine.adapters.dxf import reader

RIGHT = {
    "wall": 6000,  # west face of the wall between hall and kitchen
    "added": None,  # west face of a wall that is not in the right plan
    "door": (1500, 2400),
    "door_layer": "A-DOOR",
    "window": (7000, 8500),
    "study": True,  # the walls that part the study from the hall
    "stair": True,
    "column": True,
    "k": 1.0,  # the drawn size; the written dimensions stay
}


def _plan(turn=0, **change):
    """12 x 7 m: a hall with a stair and a study in its corner, and a kitchen with a column."""
    p = RIGHT | change
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()

    def lines(layer, *ends):
        for a, b in ends:
            msp.add_line(a, b, dxfattribs={"layer": layer})

    def rect(layer, x0, y0, x1, y1):
        msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": layer})

    (w0, w1), (d0, d1) = p["window"], p["door"]
    lines("A-WALL", ((0, 0), (0, 7000)), ((12000, 0), (12000, 7000)), ((0, 7000), (12000, 7000)), ((200, 200), (200, 6800)),
          ((11800, 200), (11800, 6800)), ((200, 6800), (11800, 6800)))
    for y, x0, x1 in ((0, 0, 12000), (200, 200, 11800)):
        lines("A-WALL", ((x0, y), (w0, y)), ((w1, y), (x1, y)))
    lines("A-WALL", ((w0, 0), (w0, 200)), ((w1, 0), (w1, 200)))
    rect("A-GLAZ", w0, 0, w1, 200)
    x = p["wall"]
    if x:
        for face in (x, x + 100):
            lines("A-WALL", *([((face, 200), (face, d0)), ((face, d1), (face, 6800))] if p["door"][1] > d0 else [((face, 200), (face, 6800))]))
        if d1 > d0:
            lines("A-WALL", ((x, d0), (x + 100, d0)), ((x, d1), (x + 100, d1)))
            rect(p["door_layer"], x, d0, x + 100, d1)
    if p["added"]:
        lines("A-WALL", *(((face, 200), (face, 6800)) for face in (p["added"], p["added"] + 100)))
    if p["study"]:
        lines("A-WALL", ((200, 4200), (1200, 4200)), ((2100, 4200), (3100, 4200)), ((200, 4300), (1200, 4300)), ((2100, 4300), (3000, 4300)),
              ((1200, 4200), (1200, 4300)), ((2100, 4200), (2100, 4300)), ((3100, 4200), (3100, 6800)), ((3000, 4300), (3000, 6800)))
        rect("A-DOOR", 1200, 4200, 2100, 4300)
    if p["stair"]:
        rect("A-FLOR-STRS", 600, 500, 1600, 3580)
        lines("A-FLOR-STRS", *(((600, 500 + n * 280), (1600, 500 + n * 280)) for n in range(1, 11)))
    if p["column"]:
        rect("A-COLS", 9000, 3000, 9400, 3400)
    for text, at in (("HALL", (4000, 3000)), ("KITCHEN", (7500, 4500)), ("STUDY", (1200, 5500))):
        msp.add_text(text, height=150, dxfattribs={"layer": "A-ANNO-TEXT"}).set_placement(at)
    for a, b, base, angle, n in (((0, 7000), (12000, 7000), (0, 7800), 0, 12000), ((12000, 0), (12000, 7000), (12800, 0), 90, 7000)):
        msp.add_linear_dim(base=base, p1=a, p2=b, angle=angle, text=str(n), dxfattribs={"layer": "A-ANNO-DIMS"}).render()
    for e in msp:
        e.transform(Matrix44.scale(p["k"]) @ Matrix44.z_rotate(math.radians(turn)))
    return doc


@pytest.fixture
def check(tmp_path, monkeypatch):
    def run(built, drawn):
        monkeypatch.setattr(reader, "check_drawing", lambda doc, floor, **k: cd.check_drawing(drawn, floor, **k))
        built.saveas(tmp_path / "p.dxf")
        p = reader.read_dxf(tmp_path / "p.dxf", 2700, ceiling_height=2700, building_type="residential")
        return p.buildings[0].floors[0], p.check
    return run


FAULTS = {  # what is wrong in the model: (how it was read, what the check must say)
    "wall missing": ({"study": False, "wall": None}, "drawn_not_built"),
    "wall moved": ({"wall": 6300}, "drawn_not_built"),
    "wall added": ({"added": 10000}, "built_not_drawn"),
    "door missing": ({"door": (1500, 1500)}, "symbol_without_opening"),
    "door as window": ({"door_layer": "A-GLAZ"}, "opening_type_differs"),
    "door too wide": ({"door": (1500, 2700)}, "opening_size_differs"),
    "window moved": ({"window": (9500, 11000)}, "symbol_without_opening"),
    "room lost": ({"study": False}, "drawn_not_built"),
    "stair missing": ({"stair": False}, "drawn_not_used"),
    "column missing": ({"column": False}, "drawn_not_built"),
}


@pytest.mark.parametrize("turn", [0, 30])
def test_the_right_model_is_checked(check, turn):
    plan = _plan(turn)
    floor, found = check(plan, plan)
    assert (len(floor.openings), len(floor.rooms), len(floor.stairs), len(floor.columns)) == (3, 3, 1, 1)
    assert found.findings == [] and found.status == "checked"


@pytest.mark.parametrize("turn", [0, 30])
@pytest.mark.parametrize("fault", FAULTS)
def test_a_wrong_model_is_never_checked(check, fault, turn):
    change, code = FAULTS[fault]
    _, found = check(_plan(turn, **change), _plan(turn))
    assert found.status == "to_check" and code in {f.code for f in found.findings}, [(f.code, f.message) for f in found.findings]


@pytest.mark.parametrize("k", [0.8, 1.25])
def test_a_model_at_a_wrong_scale_is_never_checked(check, k):
    _, found = check(_plan(k=k), _plan(k=k))
    assert found.status == "to_check" and "dimension_differs" in {f.code for f in found.findings}
