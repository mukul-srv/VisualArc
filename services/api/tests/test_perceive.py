"""Layer-agnostic walls (engine/perceive/): a synthetic plan on a layer whose name says nothing."""

from pathlib import Path
from types import SimpleNamespace

import ezdxf
import pytest

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.check_drawing import _Run
from api.engine.conventions import resolve
from api.engine.settings import DEFAULTS

H = {"wall_height": 2700, "ceiling_height": 2700}
LAYER = "SCAN_PAGE_1"


def _plan(tmp_path: Path, scale: float = 1.0, layer: str = LAYER) -> Path:
    """A 6 x 4 m room with 200 mm walls (two closed polylines), traced lettering, a stair and a sheet frame."""
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()

    def poly(pts, close=True):
        msp.add_lwpolyline([(x * scale, y * scale) for x, y in pts], close=close, dxfattribs={"layer": layer})

    def rect(x0, y0, x1, y1):
        poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])

    rect(0, 0, 6000, 4000)
    rect(200, 200, 5800, 3800)
    rect(-3000, -3000, 9000, 7000)  # sheet frame
    for i in range(10):  # lettering
        poly([(1000 + 90 * i, 2000), (1030 + 90 * i, 2100), (1060 + 90 * i, 2000)], close=False)
    for i in range(7):  # stair treads
        poly([(3000 + 280 * i, 800), (3000 + 280 * i, 1900)], close=False)
    path = tmp_path / "scan.dxf"
    doc.saveas(path)
    return path


def _issue(p, code):
    (i,) = [i for i in p.issues if i.code == code]
    return i


def test_walls_are_inferred_from_an_unknown_layer_and_the_noise_is_reported(tmp_path):
    p = read_dxf(_plan(tmp_path), **H)
    floor = p.buildings[0].floors[0]
    assert not [i for i in p.issues if i.severity == "blocking"]
    assert sorted(w.thickness.value for w in floor.walls) == [200] * 4
    assert {w.thickness.source for w in floor.walls} == {"inferred"}
    assert len(floor.rooms) == 1
    assert LAYER in _issue(p, "layers_auto_mapped").message
    noise = _issue(p, "noise_segments_skipped")
    for part in ("4 sheet frame", "20 text-like strokes", "7 stair treads"):
        assert part in noise.message
    assert noise.sources and "unmapped_layer" not in {i.code for i in p.issues}


def test_the_users_mapping_wins(tmp_path):
    p = read_dxf(_plan(tmp_path), **H, settings=resolve("custom", {LAYER: "ignore"}))
    codes = {i.code for i in p.issues}
    assert "layers_auto_mapped" not in codes and {"layer_ignored_by_user", "no_walls"} <= codes
    mapped = read_dxf(_plan(tmp_path), **H, settings=resolve("custom", {LAYER: "wall"}))
    assert "layers_auto_mapped" not in {i.code for i in mapped.issues}


def test_a_sheet_scale_drawing_is_not_guessed_at(tmp_path):
    p = read_dxf(_plan(tmp_path, scale=0.01), **H)
    asked = _issue(p, "scale_unconfirmed")  # one cue (the stair) is not enough: asked, nothing is built
    assert asked.severity == "blocking" and asked.suggestions[0].kind == "scale" and not p.buildings


def test_a_floor_prefixed_wall_layer_is_plan_geometry(tmp_path):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    doc.modelspace().add_line((0, 0), (3000, 0), dxfattribs={"layer": "L1|A-WALL"})
    path = tmp_path / "prefixed.dxf"
    doc.saveas(path)
    codes = {i.code for i in read_dxf(path, **H).issues}
    assert "no_walls" in codes and not codes & {"no_plan_geometry", "layers_auto_mapped"}


def test_tiny_edges_do_not_stop_wall_inference_over_the_edge_limit(tmp_path):
    from dataclasses import replace

    from api.engine.settings import DEFAULTS

    path = _plan(tmp_path)
    doc = ezdxf.readfile(path)
    doc.modelspace().add_lwpolyline([(1000 + 10 * i, 3000 + 10 * (i % 2)) for i in range(300)],
                                    dxfattribs={"layer": LAYER})  # 299 edges under the thinnest wall
    doc.saveas(path)
    s = replace(DEFAULTS, perception_max_segments=150, max_wall_segments=10)  # inferred walls use their own limit
    p = read_dxf(path, **H, settings=s)
    assert "layers_auto_map_skipped" not in {i.code for i in p.issues}
    assert sorted(w.thickness.value for w in p.buildings[0].floors[0].walls) == [200] * 4
    assert "299 shorter than the thinnest wall" in _issue(p, "noise_segments_skipped").message


def test_wall_layers_of_two_states_are_read_one_at_a_time(tmp_path):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for layer, t in (("OLD_WALLS", 200), ("NEW_WALLS", 300)):  # the same room drawn twice, walls of two thicknesses
        for d in (0, t):
            msp.add_lwpolyline([(d, d), (6000 - d, d), (6000 - d, 4000 - d), (d, 4000 - d)], close=True,
                               dxfattribs={"layer": layer})
    path = tmp_path / "states.dxf"
    doc.saveas(path)
    p = read_dxf(path, **H)
    floor = p.buildings[0].floors[0]
    assert len({w.thickness.value for w in floor.walls}) == 1 and len(floor.rooms) == 1
    note = _issue(p, "layer_states_separated")
    assert "OLD_WALLS" in note.message and "NEW_WALLS" in note.message  # the one left out is named too
    assert ("the NEW state was used" in note.message) != ("the OLD state was used" in note.message)


def test_cut_wall_hatching_infers_the_face_the_drawing_leaves_out():
    from api.engine.geometry2d.walls import Segment
    from api.engine.perceive.classify import separate
    from api.engine.settings import DEFAULTS

    # a 150 mm wall drawn open on one side: one face line at x=0, hatching drawn twice, ending on x=0 and x=150
    face = Segment("F", "L", (0, 0), (0, 2000))
    hatch = [Segment(f"H{n}{k}", "L", (0, 100 * n), (150, 100 * n + 150)) for n in range(12) for k in "ab"]
    kept, noise = separate([face, *hatch], DEFAULTS)
    assert any("wall hatching" in reason for reason in noise) and len([s for s in kept if s.handle[0] == "H"]) == 1
    (inferred,) = [s for s in kept if s.handle[0] == "H"]
    assert inferred.start[0] == inferred.end[0] == 150 and face in kept
    # a drawn face is not repeated
    kept, _ = separate([face, Segment("G", "L", (150, 0), (150, 2000)), *hatch], DEFAULTS)
    assert [s.handle for s in kept if s.handle[0] == "H"] == []


def test_short_cross_hatch_and_ladder_hatch_are_hatching_not_text():
    from api.engine.geometry2d.walls import Segment
    from api.engine.perceive.classify import separate
    from api.engine.settings import DEFAULTS

    def seg(n, a, b):
        return Segment(n, "L", a, b)

    # a 100 mm wall cross-hatched with strokes shorter than lettering, one face drawn
    face = seg("F", (0, 0), (0, 2000))
    cross = [seg(f"H{n}{k}", (0, 100 * n + y0), (100, 100 * n + 100 - y0))
             for n in range(12) for k, y0 in (("a", 0), ("b", 100))]
    kept, noise = separate([face, *cross], DEFAULTS)
    assert [reason for reason in noise if "wall hatching" in reason] and "text-like strokes" not in noise
    assert [s.start[0] for s in kept if s.handle != "F"] == [100]  # the other face, inferred once
    # rungs between two drawn faces
    faces = [face, seg("G", (100, 0), (100, 2000))]
    rungs = [seg(f"R{n}", (0, 30 * n), (100, 30 * n)) for n in range(40)]
    kept, noise = separate([*faces, *rungs], DEFAULTS)
    assert kept == faces and len(noise["wall hatching"]) == len(rungs)
    # without the faces they are not a wall, and nothing is inferred
    kept, noise = separate(rungs, DEFAULTS)
    assert "wall hatching" not in noise


def test_a_hatched_plan_is_read_by_its_hatching_when_other_lines_hide_its_walls(tmp_path):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()

    def line(a, b):
        msp.add_line(a, b, dxfattribs={"layer": "SCAN"})

    for x0, y0, x1, y1 in ((0, 0, 6000, 4000), (150, 150, 5850, 3850), (175, 175, 5825, 3825)):
        for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
            line(a, b)  # outer face, inner face, and a third line 25 mm inside it (fittings)
    for x in range(300, 5600, 100):
        for y in (0, 3850):
            line((x, y), (x + 150, y + 150))
    for y in range(300, 3600, 100):
        for x in (0, 5850):
            line((x, y), (x + 150, y + 150))
    for a, b in (((-4000, 0), (-3450, 0)), ((-4000, 150), (-3450, 150))):  # a legend swatch
        line(a, b)
    for x in range(-4000, -3500, 100):
        line((x, 0), (x + 150, 150))
    path = tmp_path / "hatched.dxf"
    doc.saveas(path)
    p = read_dxf(path, **H)
    floor = p.buildings[0].floors[0]
    assert len(floor.rooms) == 1 and len(floor.walls) == 4
    assert _issue(p, "walls_from_hatching")
    assert "lone hatched strip" in _issue(p, "noise_segments_skipped").message


@pytest.mark.parametrize("layer, says_wall", [("A-DUVAR", True), ("WAENDE", True), ("A-WALL-E-N", True), ("СТЕНЫ", True), (LAYER, False)])
def test_a_layer_named_wall_in_any_language_is_read_alone_and_not_asked_about(tmp_path, layer, says_wall):
    path = _plan(tmp_path, layer=layer)
    doc = ezdxf.readfile(path)
    for y in (6000, 6150):  # a double line of the grid, on a layer whose name says nothing
        doc.modelspace().add_line((-1000, y), (7000, y), dxfattribs={"layer": "PRJ_7"})
    doc.saveas(path)
    p = read_dxf(path, **H)
    codes = {f.code for f in p.check.findings}
    assert (len(p.buildings[0].floors[0].walls) == 4) == says_wall
    assert ("walls_read_by_shape" not in codes) == says_wall
    assert "wall_like_lines_unread" in codes or not says_wall  # what was left out is still named


def _house(tmp_path: Path, extra, layer: str = "WALLS") -> Path:
    """An 8 x 5 m house with 200 mm walls on `layer` and its two dimensions; `extra(msp)` draws the rest."""
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for a, b, c, d in ((0, 0, 8000, 5000), (200, 200, 7800, 4800)):
        msp.add_lwpolyline([(a, b), (c, b), (c, d), (a, d)], close=True, dxfattribs={"layer": layer})
    for a in ({"base": (0, -1000), "p1": (0, 0), "p2": (8000, 0)}, {"base": (-1000, 0), "p1": (0, 0), "p2": (0, 5000), "angle": 90}):
        msp.add_linear_dim(**a, dxfattribs={"layer": "A-ANNO-DIMS"}, override={"dimtxt": 150, "dimdec": 0}).render()
    extra(msp)
    path = tmp_path / "house.dxf"
    doc.saveas(path)
    return path


def _partition(layer):
    def draw(msp):
        for x in (4000, 4100):
            msp.add_line((x, 200), (x, 4800), dxfattribs={"layer": layer})
    return draw


@pytest.mark.parametrize("other, sure", [("WALLS", True), ("WALLS-INT", True), ("EXTERNAL WALLS", True),
                                         ("INNENWÄNDE", True), ("HOUSE$0$WALLS", True), ("PAREDES EXTERNAS", True), ("WALL 200MM", True),
                                         ("СТЕНЫ НАРУЖНЫЕ", True), ("HOUSE$0$WALLS-DEMO", False), ("WALLS-DEMO", False), ("WANDSCHRANK", False),
                                         ("НАСТЕННЫЕ СВЕТИЛЬНИКИ", False)])
def test_a_layer_name_that_says_more_than_wall_is_asked_about(tmp_path, other, sure):
    p = read_dxf(_house(tmp_path, _partition(other)), **H)
    assert len(p.buildings[0].floors[0].rooms) == 2
    # the plan has no door
    assert {f.code for f in p.check.findings} == {"rooms_without_door"} | (set() if sure else {"walls_read_by_shape"})


def test_a_cupboard_on_a_layer_named_like_a_wall_does_not_replace_the_walls(tmp_path):
    def cupboard(msp):
        msp.add_lwpolyline([(1000, 200), (3800, 200), (3800, 650), (1000, 650)], close=True, dxfattribs={"layer": "WANDSCHRANK"})
    p = read_dxf(_house(tmp_path, cupboard, layer="PLAN"), **H)
    assert len(p.buildings[0].floors[0].rooms) == 1 and p.check.status == "to_check"


@pytest.mark.parametrize("tick", [0, 40, 120])
def test_a_loose_line_far_from_a_thick_corner_does_not_leave_it_open(tmp_path, tick):
    doc = ezdxf.readfile(_house(tmp_path, lambda msp: None))
    msp = doc.modelspace()
    msp.delete_entity([e for e in msp.query("LWPOLYLINE")][1])
    msp.add_lwpolyline([(1000, 300), (7700, 300), (7700, 4700), (300, 4700), (300, 1000), (1000, 1000)], close=True,
                       dxfattribs={"layer": "WALLS"})
    if tick:
        msp.add_line((3000, 0), (3000, tick), dxfattribs={"layer": "WALLS"})
    doc.saveas(tmp_path / "corner.dxf")
    p = read_dxf(tmp_path / "corner.dxf", **H)
    assert len(p.buildings[0].floors[0].rooms) == 1
    assert [f.code for f in p.check.findings] == ["rooms_without_door"]  # the plan has no door


def test_a_ring_around_the_plot_does_not_join_walls_that_do_not_close(tmp_path):
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 5000), (0, 0), (8000, 0), (8000, 5000), (7800, 5000), (7800, 200), (200, 200), (200, 5000)], close=True,
                       dxfattribs={"layer": "WALLS"})
    for m in (4000, 4200):
        msp.add_lwpolyline([(-m, -m), (8000 + m, -m), (8000 + m, 5000 + m), (-m, 5000 + m)], close=True, dxfattribs={"layer": "PLOT"})
    doc.saveas(tmp_path / "plot.dxf")
    walls = read_dxf(tmp_path / "plot.dxf", **H).buildings[0].floors[0].walls
    assert len(walls) == 3 and all(0 <= x <= 8000 for w in walls for x in (w.centreline.start[0], w.centreline.end[0]))


def test_a_room_name_that_wraps_in_its_column_names_the_room_it_stands_in(tmp_path):
    def draw(msp):
        for x in (1700, 1900):
            msp.add_line((x, 200), (x, 4800), dxfattribs={"layer": "WALLS"})
        msp.add_mtext("MASTER BEDROOM DRESSING", dxfattribs={
            "layer": "A-ANNO-TEXT", "insert": (300, 2500), "char_height": 200, "width": 1300, "attachment_point": 1})
    small, big = sorted(read_dxf(_house(tmp_path, draw), **H).buildings[0].floors[0].rooms, key=lambda r: min(r.polygon))
    assert small.name == "MASTER BEDROOM DRESSING" != big.name


def test_a_layer_named_after_both_doors_and_windows_claims_neither():
    run = SimpleNamespace(layers={}, wall_layers=set(), opening_layers={}, s=DEFAULTS, annotation=lambda _: False)
    assert [_Run.role(run, n) for n in ("KAPI-PENCERE", "PUERTAS-VENTANAS", "KAPI", "PENCERE")] == ["either", "either", "door", "window"]
