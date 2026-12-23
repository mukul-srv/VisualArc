"""What counts as part of the drawing: hidden content, missing files, paper-only plans, copies (content.py)."""
from itertools import pairwise

import ezdxf
import pytest
from shapely.geometry import LineString, Polygon

from api.engine.adapters.dxf.inspect import build_inventory
from api.engine.adapters.dxf.reader import load_doc, read_dxf, read_scale, resolve_scale
from api.engine.adapters.dxf.split import detect_floors
from api.engine.check import check_glb
from api.engine.exporters.glb import build_scene, export_glb
from api.plan_overlay import segments_of

T = 200


def _faces(x=0, y=0, w=4000, h=3000):
    out = []
    for d in (0, T):
        c = [(x + d, y + d), (x + w - d, y + d), (x + w - d, y + h - d), (x + d, y + h - d)]
        out += list(zip(c, c[1:] + c[:1], strict=True))
    return out


def _new(**layers):
    """An empty mm drawing; layers: name=None | "off" | "frozen"."""
    d = ezdxf.new("R2018", setup=False)
    d.header["$INSUNITS"] = 4
    for name, state in {"A_WALL": None, **layers}.items():
        layer = d.layers.add(name.replace("_", "-"))
        if state:
            getattr(layer, {"off": "off", "frozen": "freeze"}[state])()
    return d


def _room(space, layer="A-WALL", **kw):
    for a, b in _faces(**kw):
        space.add_line(a, b, dxfattribs={"layer": layer})


def _read(d, tmp_path, name="d.dxf"):
    path = tmp_path / name
    d.saveas(path)
    return read_dxf(path, building_type="residential"), path


def _walls(p):
    return [w for b in p.buildings for f in b.floors for w in f.walls]


def _issues(p, code):
    return [i for i in p.issues if i.code == code]


def _same_as_drawn(p, tmp_path):
    """The walls equal, in mm, those of the plain drawing of the same room, and the 3D file passes its check."""
    d = _new()
    _room(d.modelspace())
    clean, _ = _read(d, tmp_path, "clean.dxf")  # the drawing under test may be read again

    def rects(q):
        return sorted(tuple(round(v, 1) for v in LineString([w.centreline.start, w.centreline.end]).buffer(
            w.thickness.value / 2, cap_style="flat").bounds) for w in _walls(q))

    assert len(_walls(clean)) == 4 and rects(p) == rects(clean)
    assert not [i for i in p.issues if i.severity == "blocking"]
    assert check_glb(p, export_glb(build_scene(p))) == []


@pytest.mark.parametrize("state", ["off", "frozen"])
def test_hidden_layers_are_left_out_everywhere_and_listed(tmp_path, state):
    d = _new()
    old = d.layers.add("OLD")
    old.freeze() if state == "frozen" else old.off()
    msp = d.modelspace()
    _room(msp)
    _room(msp, "old", x=50000)  # names match in any case; far away, it would be a second floor
    ghost = msp.add_line((0, 1500), (4000, 1500), dxfattribs={"layer": "A-WALL", "invisible": 1})
    p, path = _read(d, tmp_path)
    assert len(_walls(p)) == 4
    (note,) = _issues(p, "hidden_content_not_built")
    assert f"layer old ({state}): 8 LINE" in note.message and "layer A-WALL (marked invisible): 1 LINE" in note.message
    assert ghost.dxf.handle in {r.entity_handle for r in note.sources}
    doc = load_doc(path)
    assert build_inventory(path)["entity_counts"] == {"LINE": 8}
    assert len(detect_floors(doc, 1.0).candidates) == 1
    assert len(segments_of(doc, None, 1.0, (0, 0))) == 8


@pytest.mark.parametrize("insert_state,inner,built", [
    (None, "0", True),
    (None, "HID", False),
    ("off", "0", False),  # layer 0 takes the layer of the INSERT
    ("off", "A-WALL", True),  # off hides only what is itself on an off layer
    ("frozen", "A-WALL", False),  # frozen hides all of it
])
@pytest.mark.parametrize("nested", [False, True])
def test_block_content_follows_the_layer_rules(tmp_path, insert_state, inner, built, nested):
    d = _new(HID="off", INS=insert_state)
    layer = "INS" if insert_state else "A-WALL"
    _room(d.blocks.new("ROOM"), inner)
    if nested:
        d.blocks.new("OUTER").add_blockref("ROOM", (0, 0))
    ins = d.modelspace().add_blockref("OUTER" if nested else "ROOM", (0, 0), dxfattribs={"layer": layer})
    _room(d.modelspace(), x=9000)  # visible walls: hidden ones are then left out
    path = tmp_path / "b.dxf"
    d.saveas(path)
    doc = load_doc(path)
    # a plan block on a layer without a role is opened: its pieces are "INSERT handle/n"
    seen = [e for e in doc.modelspace() if e.dxf.handle.split("/")[0] == ins.dxf.handle]

    def lines(e):
        return [e] if e.dxftype() == "LINE" else [x for v in e.virtual_entities() for x in lines(v)]
    assert sum(len(lines(e)) for e in seen) == (8 if built else 0)
    assert bool(doc.set_aside.hidden or doc.set_aside.hidden_in_blocks) is not built


def test_one_block_shown_through_a_visible_and_an_off_insert(tmp_path):
    d = _new(GONE="off")
    b = d.blocks.new("MIX")
    b.add_line((0, 0), (1, 0), dxfattribs={"layer": "0"})
    b.add_line((0, 1), (1, 1), dxfattribs={"layer": "A-WALL"})
    msp = d.modelspace()
    msp.add_blockref("MIX", (0, 0), dxfattribs={"layer": "A-WALL"})
    msp.add_blockref("MIX", (9, 0), dxfattribs={"layer": "GONE"})
    d.saveas(tmp_path / "m.dxf")
    assert [len(list(e.virtual_entities())) for e in load_doc(tmp_path / "m.dxf").modelspace()] == [2, 1]


@pytest.mark.parametrize("visible", [False, True])
def test_a_plan_with_every_wall_layer_hidden_is_built_from_them(tmp_path, visible):
    d = _new()
    d.layers.get("A-WALL").off()
    _room(d.modelspace())
    if visible:  # something else is shown, but no wall layer is
        d.modelspace().add_line((0, 0), (4000, 0), dxfattribs={"layer": "FURNITURE"})
    p, _ = _read(d, tmp_path)
    (why,) = _issues(p, "hidden_walls_built")
    assert why.severity == "warning" and "A-WALL (off)" in why.message and not _issues(p, "hidden_content_not_built")
    _same_as_drawn(p, tmp_path)


def test_the_fullest_of_several_hidden_versions_is_built(tmp_path):
    d = _new(WALL_NEW="frozen")
    d.layers.get("A-WALL").freeze()
    _room(d.modelspace())
    for a, b in _faces()[:3] + _faces()[4:7]:  # the same plan with a side missing
        d.modelspace().add_line(a, b, dxfattribs={"layer": "WALL-NEW"})
    p, _ = _read(d, tmp_path)
    (why,) = _issues(p, "hidden_walls_built")
    assert "read: A-WALL (frozen)" in why.message and "not read: WALL-NEW" in why.message
    (left,) = _issues(p, "hidden_content_not_built")
    assert "WALL-NEW" in left.message
    _same_as_drawn(p, tmp_path)


def test_a_drawing_with_every_line_marked_invisible_is_blocked(tmp_path):
    d = _new()
    for a, b in _faces():
        d.modelspace().add_line(a, b, dxfattribs={"layer": "A-WALL", "invisible": 1})
    p, _ = _read(d, tmp_path)
    (why,) = _issues(p, "wall_layers_hidden")
    assert why.severity == "blocking" and "A-WALL" in why.message and not _walls(p)


def test_a_missing_external_file_is_named(tmp_path):
    d = _new()
    _room(d.modelspace())
    d.add_xref_def("C:\\jobs\\someone\\grid plan.dwg", "GRID")
    ins = d.modelspace().add_blockref("GRID", (0, 0))
    p, _ = _read(d, tmp_path)
    (note,) = _issues(p, "external_reference_missing")
    assert "grid plan.dwg" in note.message and "someone" not in note.message
    assert [r.entity_handle for r in note.sources] == [ins.dxf.handle] and len(_walls(p)) == 4


def test_a_plan_drawn_at_real_size_on_paper_is_built(tmp_path):
    d = _new()
    _room(d.paperspace())
    d.layouts.new("Notes").add_line((0, 0), (100, 0))
    p, path = _read(d, tmp_path)
    (why,) = _issues(p, "plan_read_from_paper")
    assert why.severity == "warning" and "Layout1" in why.message and "not read: Notes" in why.message
    assert len(segments_of(load_doc(path), None, 1.0, (0, 0))) == 8  # the plan editor shows the same lines
    _same_as_drawn(p, tmp_path)


def _paper_plan(dims, scale=0.01, block=False):
    """The room at 1:100 on a paper layout; the header speaks of the (empty) modelspace."""
    d = _new()
    d.header["$INSUNITS"] = 6
    space = d.blocks.new("PLAN") if block else d.paperspace()
    for a, b in _faces():
        space.add_line([v * scale for v in a], [v * scale for v in b], dxfattribs={"layer": "A-WALL"})
    if block:
        d.paperspace().add_blockref("PLAN", (0, 0), dxfattribs={"layer": "A-WALL"})
    if dims:
        _dims(d.paperspace(), scale)
    return d


def _dims(space, scale):
    for a, b, angle, text in [((0, 0), (4000, 0), 0, "4000"), ((0, 0), (0, 3000), 90, "3000"), ((0, 0), (T, 0), 0, "200")]:
        space.add_linear_dim(base=(-500 * scale, -500 * scale), p1=[v * scale for v in a], p2=[v * scale for v in b],
                             angle=angle, text=text, dimstyle="Standard", dxfattribs={"layer": "DIM"}).render()


@pytest.mark.parametrize("block", [False, True])
def test_a_scaled_plan_on_paper_is_built_at_the_size_its_dimensions_state(tmp_path, block):
    p, _ = _read(_paper_plan(dims=True, block=block), tmp_path)
    assert _issues(p, "plan_read_from_paper") and _issues(p, "scale_inferred")
    assert p.parameters["scale_ratio"].value == pytest.approx(100)
    _same_as_drawn(p, tmp_path)


@pytest.mark.parametrize("block", [False, True])
def test_a_scaled_plan_on_paper_without_proof_asks_for_the_scale(tmp_path, block):
    d = _paper_plan(dims=False, block=block)
    p, path = _read(d, tmp_path)
    assert _issues(p, "scale_unconfirmed")[0].severity == "blocking" and not _walls(p)
    _same_as_drawn(read_dxf(path, building_type="residential", scale_ratio=100), tmp_path)


def _unitless(code=0, unit_mm=1000, dims=True, block=False):
    d = _new()
    d.header["$INSUNITS"] = code
    space = d.blocks.new("PLAN") if block else d.modelspace()
    if block:
        d.modelspace().add_blockref("PLAN", (0, 0), dxfattribs={"layer": "A-WALL"})
    for a, b in _faces():
        space.add_line([v / unit_mm for v in a], [v / unit_mm for v in b], dxfattribs={"layer": "A-WALL"})
    if dims:
        _dims(d.modelspace(), 1 / unit_mm)
    return d


@pytest.mark.parametrize("code", [0, 21, 99])
@pytest.mark.parametrize("unit_mm", [1000, 10, 25.4, 1])
def test_a_unit_the_dimensions_prove_is_used(tmp_path, code, unit_mm):
    p, path = _read(_unitless(code, unit_mm), tmp_path)
    (why,) = _issues(p, "units_inferred")
    assert why.severity == "warning" and (not code or str(code) in why.message)
    assert resolve_scale(load_doc(path)) == unit_mm  # the plan editor and the floor list agree
    assert {w.thickness.source for w in _walls(p)} == {"inferred"}
    _same_as_drawn(p, tmp_path)


@pytest.mark.parametrize("block", [False, True])
def test_a_unit_that_only_fits_is_proposed_not_used(tmp_path, block):
    p, _ = _read(_unitless(dims=False, block=block), tmp_path)
    (why,) = _issues(p, "units_missing")
    assert why.severity == "blocking" and [(s.kind, s.value) for s in why.suggestions] == [("units", "m")] and not _walls(p)


def test_a_header_unit_the_dimensions_disprove_is_corrected(tmp_path):
    p, path = _read(_unitless(code=4), tmp_path)  # metres in a file that says mm
    assert _issues(p, "units_corrected")
    _same_as_drawn(p, tmp_path)
    confirmed = read_dxf(path, building_type="residential", user_units="m")  # the user and the dimensions agree
    assert not _issues(confirmed, "units_conflict")
    _same_as_drawn(confirmed, tmp_path)
    wrong = read_dxf(path, building_type="residential", user_units="ft")
    assert [s.value for s in _issues(wrong, "units_conflict")[0].suggestions] == ["m"]


def test_walls_on_another_layer_are_read_when_the_wall_layer_has_none(tmp_path):
    d = _new()
    d.modelspace().add_line((9000, 0), (9000, 3000), dxfattribs={"layer": "A-WALL"})
    empty, _ = _read(d, tmp_path)
    assert _issues(empty, "no_walls")[0].severity == "blocking" and "other layers" in _issues(empty, "no_walls")[0].message
    _room(d.modelspace(), "PLAN")
    p, _ = _read(d, tmp_path)
    (why,) = _issues(p, "layers_auto_mapped")
    assert "A-WALL" in why.message and "PLAN" in why.message
    _same_as_drawn(p, tmp_path)


def _with_floor(ring, tmp_path):
    d = _new()
    _room(d.modelspace())
    if ring:
        d.modelspace().add_lwpolyline(ring, close=True, dxfattribs={"layer": "A-FLOR"})
    p, _ = _read(d, tmp_path)
    return p, [Polygon(b.polygon) for b in p.buildings[0].floors[0].boundaries]


def test_a_floor_outline_with_a_small_crossing_is_repaired(tmp_path):
    p, (floor,) = _with_floor([(200, 200), (3800, 200), (3800, 2800), (190, 2800), (200, 2810)], tmp_path)
    assert _issues(p, "floor_boundary_repaired")[0].severity == "warning"
    assert floor.is_valid and floor.symmetric_difference(Polygon([(200, 200), (3800, 200), (3800, 2800), (200, 2800)])).area < 1
    _same_as_drawn(p, tmp_path)


def test_a_floor_outline_without_a_shape_gives_way_to_the_walls(tmp_path):
    _, (clean,) = _with_floor(None, tmp_path)
    p, (floor,) = _with_floor([(0, 0), (4000, 3000), (4000, 0), (0, 3000)], tmp_path)
    assert _issues(p, "invalid_floor_boundary")[0].severity == "warning" and _issues(p, "floor_boundary_inferred")
    assert floor.equals(clean)


def test_cad_data_in_a_text_is_no_room_name(tmp_path):
    d = _new()
    msp = d.modelspace()
    _room(msp)
    _room(msp, x=4000 - T)
    msp.add_text("@KEY=value", dxfattribs={"insert": (1500, 1500), "height": 100})
    msp.add_mtext("BEDROOM\\P@ID=12", dxfattribs={"insert": (5500, 1500), "char_height": 100})
    p, _ = _read(d, tmp_path)
    names = [r.name for r in p.buildings[0].floors[0].rooms]
    assert "BEDROOM" in names and not any("@" in (n or "") for n in names)
    assert _issues(p, "cad_tags_ignored")[0].message.startswith("2 text")


def test_exact_copies_count_once_and_are_recorded(tmp_path):
    d = _new()
    msp = d.modelspace()
    _room(msp)
    clean, _ = _read(d, tmp_path)
    (a, b), *_ = _faces()
    copies = [msp.add_line(b, a, dxfattribs={"layer": "A-WALL", "color": 1})]  # colour and direction do not matter
    msp.add_line(a, b, dxfattribs={"layer": "OTHER"})  # another layer: not a copy
    for _i in range(2):
        block = msp.add_lwpolyline([(900, 900), (1000, 900, 0, 0, 0.5)], dxfattribs={"layer": "OTHER"})
    copies.append(block)
    p, _ = _read(d, tmp_path)
    (note,) = _issues(p, "duplicates_counted_once")
    assert note.message.startswith("2 exact copies") and "A-WALL: 1 LINE" in note.message
    assert {r.entity_handle for r in note.sources} == {e.dxf.handle for e in copies}
    assert [(w.centreline, w.thickness) for w in _walls(p)] == [(w.centreline, w.thickness) for w in _walls(clean)]


def _plan_in_a_block(paper, inner="A-WALL", scale=1.0, nested=False, layer="0"):
    """The room in a block whose INSERT is on layer 0 (or `layer`), which says nothing about the content."""
    d = _new()
    plan = d.blocks.new("PLAN")
    for a, b in _faces():
        plan.add_line([v * scale for v in a], [v * scale for v in b], dxfattribs={"layer": inner})
    if nested:
        d.blocks.new("OUTER").add_blockref("PLAN", (0, 0))
    space = d.paperspace() if paper else d.modelspace()
    space.add_blockref("OUTER" if nested else "PLAN", (0, 0), dxfattribs={"layer": layer})
    if scale != 1:
        _dims(space, scale)
    return d


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("inner", ["A-WALL", "0"])
@pytest.mark.parametrize("paper", [False, True])
def test_a_plan_block_on_layer_0_is_read_through_its_content(tmp_path, paper, inner, nested):
    p, path = _read(_plan_in_a_block(paper, inner, nested=nested), tmp_path)
    assert _issues(p, "block_exploded") and bool(_issues(p, "plan_read_from_paper")) == paper
    assert len(segments_of(load_doc(path), None, 1.0, (0, 0))) == 8  # the plan editor shows the same lines
    assert all("/" in s.entity_handle for w in _walls(p) for s in w.sources)
    _same_as_drawn(p, tmp_path)


def test_a_scaled_plan_block_on_paper_is_built_at_the_size_its_dimensions_state(tmp_path):
    p, _ = _read(_plan_in_a_block(True, scale=0.01), tmp_path)
    assert p.parameters["scale_ratio"].value == pytest.approx(100)
    _same_as_drawn(p, tmp_path)


@pytest.mark.parametrize("walls_beside_it", [True, False])
def test_a_block_on_layer_0_that_is_not_the_plan_stays_a_block(tmp_path, walls_beside_it):
    d = _new()
    thing = d.blocks.new("THING")
    corners = [(0, 0), (1500, 0), (1500, 900), (0, 900), (0, 0)]
    for a, b in pairwise(corners):  # a table: no walls in it
        thing.add_line(a, b, dxfattribs={"layer": "A-WALL" if walls_beside_it else "0"})
    d.modelspace().add_blockref("THING", (1000, 1000))
    if walls_beside_it:  # the plan is drawn, so a piece on the wall layer in a symbol is no reason to open it
        _room(d.modelspace())
    p, path = _read(d, tmp_path)
    assert not _issues(p, "block_exploded") and len(_walls(p)) == (4 if walls_beside_it else 0)
    assert "INSERT" in {e.dxftype() for e in load_doc(path).modelspace()}


def _boxes(space, boxes, layer="0"):
    for x0, y0, x1, y1 in boxes:
        space.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": layer})


HOUSE = [(0, 0, 8000, 300), (0, 5700, 8000, 6000), (0, 300, 300, 5700), (7700, 300, 8000, 5700), (4000, 300, 4100, 5700)]


@pytest.mark.parametrize("how", [{"rotation": 90}, {"rotation": 180}, {"rotation": 37}, {"xscale": 2}, {"xscale": -1}])
def test_a_plan_block_turned_or_stretched_is_opened_as_the_straight_one(tmp_path, how):
    d = _new()
    _boxes(d.blocks.new("PLAN"), HOUSE)
    d.modelspace().add_blockref("PLAN", (500, 700), dxfattribs=how)
    p, _ = _read(d, tmp_path)
    assert _issues(p, "block_exploded") and len(_walls(p)) == 5 and len(p.buildings[0].floors[0].rooms) == 2


def _shelves(block):  # six open shelves: more pairs of lines than the house round them
    _boxes(block, [b for n in range(6) for b in ((n * 600, 0, n * 600 + 100, 600), (n * 600 + 100, 0, n * 600 + 600, 100))])


def test_a_furniture_block_beside_a_drawn_plan_stays_a_block(tmp_path):
    d = _new()
    _boxes(d.modelspace(), HOUSE, "PLAN")
    _shelves(d.blocks.new("UNIT"))
    d.modelspace().add_blockref("UNIT", (4200, 4000))
    p, _ = _read(d, tmp_path)
    assert not _issues(p, "block_exploded") and len(_walls(p)) == 5 and len(p.buildings[0].floors[0].rooms) == 2


def test_a_plan_block_inside_a_double_sheet_frame_is_opened(tmp_path):
    d = _new()
    _boxes(d.modelspace(), [(-2000, -2000, 11000, 8000), (-1900, -1900, 10900, 7900)], "FRAME")
    _boxes(d.blocks.new("PLAN"), [*HOUSE[:4], (4000, 300, 4300, 5700)])
    d.modelspace().add_blockref("PLAN", (0, 0))
    p, _ = _read(d, tmp_path)
    assert _issues(p, "block_exploded") and len(p.buildings[0].floors[0].rooms) >= 2


STRAY, GARAGE = [((7000, 0), (7000, 3000))], _faces(x=7000, w=3000)


@pytest.mark.parametrize("code", [4, 0])
@pytest.mark.parametrize("beside", [STRAY, GARAGE])
def test_a_plan_block_is_opened_whatever_is_drawn_outside_it(tmp_path, beside, code):
    d = _plan_in_a_block(False)
    d.header["$INSUNITS"] = code
    for a, b in beside:
        d.modelspace().add_line(a, b, dxfattribs={"layer": "A-WALL"})
    path = tmp_path / "d.dxf"
    d.saveas(path)
    p = read_dxf(path, building_type="residential", user_units=None if code else "mm")
    assert _issues(p, "block_exploded") and len(_walls(p)) == (4 if beside is STRAY else 8)
    assert len(p.buildings[0].floors[0].rooms) == (1 if beside is STRAY else 2)
    if beside is STRAY:
        assert p.check.status != "checked"  # the stray line is no wall


def test_a_plan_block_on_no_wall_layer_is_opened_beside_a_stray_wall_line(tmp_path):
    d = _plan_in_a_block(False, "0")
    d.modelspace().add_line(*STRAY[0], dxfattribs={"layer": "A-WALL"})
    p, _ = _read(d, tmp_path)
    assert _issues(p, "block_exploded") and len(_walls(p)) == 4 and p.check.status != "checked"


def test_furniture_beside_walls_in_single_lines_stays_a_block(tmp_path):
    d = _new()
    _boxes(d.modelspace(), [(0, 0, 12000, 9000)], "A-WALL")
    _shelves(d.blocks.new("UNIT"))
    d.modelspace().add_blockref("UNIT", (4200, 4000))
    p, _ = _read(d, tmp_path)
    assert not _issues(p, "block_exploded")


def test_every_unit_of_a_repeated_plan_block_is_opened_and_a_drawn_copy_adds_nothing(tmp_path):
    d = _plan_in_a_block(False)
    d.modelspace().add_blockref("PLAN", (3800, 0))  # the units share a wall
    _room(d.modelspace())  # and the first is also drawn
    p, _ = _read(d, tmp_path)
    assert len(p.buildings[0].floors[0].rooms) == 2 and len(_walls(p)) == 7


def _pieces_of(kind):
    """Lines on the wall layer in a block that is no plan."""
    ring = [((0, 0), (1, 0)), ((1, 0), (1, 1)), ((1, 1), (0, 1)), ((0, 1), (0, 0))]

    def box(x, y, w, h):
        return [((x + a * w, y + b * h), (x + c * w, y + e * h)) for (a, b), (c, e) in ring]

    return {"door": [((0, 0), (0, 200)), ((900, 0), (900, 200))],
            "table": [*box(0, 0, 900, 1500), ((0, 700), (900, 700))],
            "window": box(0, 0, 1200, 200),
            "column": box(0, 0, 400, 400),
            "bath": [*box(0, 0, 1700, 750), *box(60, 60, 1580, 630)],
            "legend": [line for n in range(6) for line in box(0, n * 700, 2500, 200)],
            "corner": [((0, 0), (3000, 0)), ((200, 200), (3000, 200)), ((0, 0), (0, 3000)), ((200, 200), (200, 3000))],
            "key plan": [((a[0] / 10, a[1] / 10), (b[0] / 10, b[1] / 10)) for a, b in _faces(w=30000, h=30000)],
            "title": [*box(0, 0, 9000, 1500), ((0, 700), (9000, 700))]}[kind]


@pytest.mark.parametrize("kind", ["door", "table", "window", "column", "bath", "legend", "corner", "key plan", "title", "DETAIL 3"])
def test_a_block_with_pieces_on_a_wall_layer_does_not_disturb_the_plan(tmp_path, kind):
    d = _new()
    _room(d.modelspace())
    block = d.blocks.new(kind if kind == "DETAIL 3" else "THING")
    for a, b in _faces() if kind == "DETAIL 3" else _pieces_of(kind):
        block.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    d.modelspace().add_blockref(block.name, (6000, 1000))
    p, _ = _read(d, tmp_path)
    assert not _issues(p, "block_exploded")
    _same_as_drawn(p, tmp_path)


def test_a_symbol_beside_a_plan_block_stays_a_block(tmp_path):
    d = _plan_in_a_block(False)
    door = d.blocks.new("DOOR")
    for a, b in _pieces_of("door"):
        door.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    d.modelspace().add_blockref("DOOR", (1000, 0))
    p, path = _read(d, tmp_path)
    assert "DOOR" in {e.dxf.name for e in load_doc(path).modelspace() if e.dxftype() == "INSERT"}
    assert "PLAN" in _issues(p, "block_exploded")[0].message


@pytest.mark.parametrize("layer", ["XREF", "A-PLAN", "ref$0$A-WALL", "0"])
@pytest.mark.parametrize("inner", ["A-WALL", "0", "ref$0$A-WALL"])
def test_a_plan_block_on_a_layer_without_a_role_is_opened(tmp_path, layer, inner):
    p, path = _read(_plan_in_a_block(False, inner, layer=layer), tmp_path)
    assert f"on layer {layer} holds" in _issues(p, "block_exploded")[0].message
    assert {e.dxf.layer for e in load_doc(path).modelspace()} == {layer if inner == "0" else inner}
    _same_as_drawn(p, tmp_path)


@pytest.mark.parametrize("layer", ["A-DOOR", "A-GLAZ", "A-FURN", "A-COLS", "A-ANNO-TTLB", "MUEBLES"])
def test_a_block_on_a_layer_with_another_meaning_stays_a_block(tmp_path, layer):
    p, path = _read(_plan_in_a_block(False, layer=layer), tmp_path)
    assert [e.dxftype() for e in load_doc(path).modelspace()] == ["INSERT"] and not _walls(p)


def test_a_plan_block_on_a_wall_layer_is_read_as_before(tmp_path):
    p, path = _read(_plan_in_a_block(False, layer="A-WALL"), tmp_path)
    assert [e.dxftype() for e in load_doc(path).modelspace()] == ["INSERT"]
    assert "on a wall or floor layer" in _issues(p, "block_exploded")[0].message
    _same_as_drawn(p, tmp_path)


@pytest.mark.parametrize("piece", [False, True])
@pytest.mark.parametrize("how", ["block", "drawn", "single lines"])
def test_furniture_on_a_layer_of_its_own_stays_a_block(tmp_path, how, piece):
    d = _new()
    space = d.modelspace()
    if how == "block":
        space = d.blocks.new("PLAN")
        d.modelspace().add_blockref("PLAN", (0, 0))
    _boxes(space, HOUSE if how != "single lines" else [(0, 0, 9000, 6000)], "PLAN" if how == "drawn" else "0")
    unit = d.blocks.new("UNIT")
    _shelves(unit)
    if piece:
        unit.add_line((0, 0), (600, 0), dxfattribs={"layer": "A-WALL"})
    d.modelspace().add_blockref("UNIT", (4200, 4000), dxfattribs={"layer": "KITCHEN"})
    _, path = _read(d, tmp_path)
    assert "UNIT" in {e.dxf.name for e in load_doc(path).modelspace() if e.dxftype() == "INSERT"}


def _header_says(code, unit_mm=1.0, texts=(4000, 3000), of=None, block=False, dimlfac=None):
    """HOUSE drawn in `unit_mm`, with a header `code`, a door and one dimension per text (None: the measured value)."""
    d = _new()
    d.header["$INSUNITS"] = code
    space = d.modelspace()
    if block:
        space = d.blocks.new("PLAN")
        d.modelspace().add_blockref("PLAN", (0, 0))
    _boxes(space, [tuple(v / unit_mm for v in box) for box in HOUSE], "A-WALL")
    for n, (text, length) in enumerate(zip(texts, of or (4000, 3000, 2000), strict=False)):
        dim = d.modelspace().add_linear_dim(
            base=(0, -(500 + 400 * n) / unit_mm), p1=(0, 0), p2=(length / unit_mm, 0), text="<>" if text is None else str(text),
            override={"dimlfac": dimlfac} if dimlfac else None, dxfattribs={"layer": "DIM"})
        dim.render()
    return d


@pytest.mark.parametrize("block", [False, True])
@pytest.mark.parametrize("code, unit_mm", [(6, 1), (1, 1), (5, 1), (4, 1000), (1, 10), (4, 25.4)])
def test_a_wrong_header_is_corrected_when_all_dimensions_and_the_walls_say_so(tmp_path, code, unit_mm, block):
    p, path = _read(_header_says(code, unit_mm, block=block), tmp_path)
    assert _issues(p, "units_corrected")[0].severity == "warning"
    assert not _issues(p, "units_implausible") and not _issues(p, "floor_split_unconfirmed")
    assert read_scale(load_doc(path))[0] == pytest.approx(unit_mm)  # the plan editor and the floor list agree
    assert {w.thickness.source for w in _walls(p)} == {"inferred"}
    right, _ = _read(_header_says({1: 4, 10: 5, 25.4: 1, 1000: 6}[unit_mm], unit_mm, block=block), tmp_path)
    assert not _issues(right, "units_corrected")
    assert _spots(p) == _spots(right) and len(_walls(p)) == 5


def _swings(d, unit_mm, radius=850):
    for x, y in ((1000, 300), (5000, 300), (4100, 2000)):
        d.modelspace().add_arc((x / unit_mm, y / unit_mm), radius / unit_mm, 0, 90, dxfattribs={"layer": "A-DOOR"})
    return d


@pytest.mark.parametrize("code, unit_mm", [(1, 1), (5, 1), (4, 25.4), (4, 10), (1, 1000)])
def test_a_wrong_header_is_corrected_when_doors_and_walls_are_impossible_in_it(tmp_path, code, unit_mm):
    p, path = _read(_swings(_header_says(code, unit_mm, texts=()), unit_mm), tmp_path)
    (why,) = _issues(p, "units_corrected")
    assert "doors" in why.message and read_scale(load_doc(path))[0] == pytest.approx(unit_mm)
    assert {w.thickness.source for w in _walls(p)} == {"inferred"}
    right, _ = _read(_swings(_header_says({1: 4, 10: 5, 25.4: 1, 1000: 6}[unit_mm], unit_mm, texts=()), unit_mm), tmp_path)
    assert not _issues(right, "units_corrected") and _spots(p) == _spots(right)


@pytest.mark.parametrize("code, unit_mm, radius, texts", [
    (4, 1, 85, ()),  # small arcs in a right drawing: the walls are possible as they are
    (4, 1, 40, ()),
    (5, 10, 340, ()),
    (1, 25.4, 300, ()),
    (1, 25.4, 2400, ()),
    (6, 1, 850, (8000, 6000)),  # the typed lengths fit no unit: two against one is no proof
])
def test_a_header_is_kept_when_the_objects_do_not_all_rule_it_out(tmp_path, code, unit_mm, radius, texts):
    p, _ = _read(_swings(_header_says(code, unit_mm, texts=texts), unit_mm, radius), tmp_path)
    assert not _issues(p, "units_corrected")


def _spots(p):
    return sorted(tuple(round(v) for v in (*w.centreline.start, *w.centreline.end, w.thickness.value)) for w in _walls(p))


@pytest.mark.parametrize("code, texts", [
    (6, (4000, 2500)),  # they disagree
    (6, (4000, 3000, 2500)),  # one of three disagrees
    (6, (4000,)),  # one alone
    (6, (None, None)),  # measured by the CAD program: they repeat the drawing
    (6, (5555, 4166)),  # they agree on no unit
])
def test_a_header_is_not_corrected_without_proof(tmp_path, code, texts):
    p, _ = _read(_header_says(code, texts=texts), tmp_path)
    assert not _issues(p, "units_corrected") and _issues(p, "units_implausible")


@pytest.mark.parametrize("code, unit_mm, texts, dimlfac", [
    (4, 1, (40000, 30000), None),  # ten times too large
    (4, 1, (400, 300), None),  # typed in cm
    (4, 1, ("4 m", "3 m"), 0.001),
    (4, 1, (None, None), 0.1),
    (4, 1, (101600, 76200), None),
    (1, 25.4, (157, 118), None),  # typed in inches, without a unit
    (6, 1000, (400, 300), None),
])
def test_a_right_header_is_never_changed_by_the_dimensions(tmp_path, code, unit_mm, texts, dimlfac):
    p, path = _read(_header_says(code, unit_mm, texts, dimlfac=dimlfac), tmp_path)
    assert not _issues(p, "units_corrected") and read_scale(load_doc(path))[0] == pytest.approx(unit_mm)
    assert _spots(p) == _spots(_read(_header_says(4, texts=()), tmp_path)[0])


@pytest.mark.parametrize("given", [{"user_units": "m"}, {"scale_ratio": 0.002}, {"user_units": "cm", "units_override": True}])
def test_the_users_unit_or_scale_is_never_corrected(tmp_path, given):
    _, path = _read(_header_says(6), tmp_path)
    p = read_dxf(path, building_type="residential", **given)
    assert not _issues(p, "units_corrected")


@pytest.mark.parametrize(("at", "told"), [((0, 0), True), ((300, 200), True), ((20000, 0), False)])
def test_two_plan_blocks_on_top_of_each_other_may_be_two_versions(tmp_path, at, told):
    d = _new()
    for name, x in (("OPTION A", 4000), ("OPTION B", 7000)):
        _boxes(d.blocks.new(name), [(0, 0, 12000, 9000)], "A-WALL")
        for i in (0, 200):
            d.blocks.get(name).add_line((x + i, 200), (x + i, 8800), dxfattribs={"layer": "A-WALL"})
    d.modelspace().add_blockref("OPTION A", (0, 0))
    d.modelspace().add_blockref("OPTION B", at)
    path = tmp_path / "d.dxf"
    d.saveas(path)
    p = read_dxf(path, building_type="residential")
    assert bool(_issues(p, "plans_overlaid")) == told
    assert not told or p.check is None or p.check.status != "checked"
