"""The drawing check: a model that differs from its drawing is never `checked`. Drawings are made here; a fault is planted
by reading a changed drawing and comparing that model with the unchanged one."""

import math
from dataclasses import replace

import ezdxf
import pytest

from api.engine import check_drawing as cd
from api.engine.adapters.dxf import reader
from api.engine.adapters.dxf.split import FloorScope
from api.engine.canonical.model import Column, Issue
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
    """The model of `built`, changed by `alter`, compared with `drawn` (the same drawing if not given)."""
    def run(built, drawn=None, alter=None, **kw):
        if drawn is not None or alter is not None:
            monkeypatch.setattr(reader, "check_drawing", lambda doc, floor, **k: cd.check_drawing(
                drawn or doc, floor.model_copy(update=alter(floor)) if alter else floor, **k))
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


@pytest.mark.parametrize("step", ["read", "not_built", "not_drawn", "symbols", "rooms", "floors", "scale", "left_over"])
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


# ---- the model holds something the drawing does not, or lacks something the walls prove ---------------------------------
def _wall(f, a, b, t=100, id="ghost"):
    w = f.walls[0]
    return w.model_copy(update={"id": id, "centreline": w.centreline.model_copy(update={"start": a, "end": b}),
                                "thickness": w.thickness.model_copy(update={"value": t})})


def _box(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _twice(f):
    return {"walls": [*f.walls, f.walls[0].model_copy(update={"id": "again"})]}


def _ghost_with_corner(f):  # a corner of its own must not vouch for a wall
    corner = f.junctions[0].model_copy(update={"id": "own", "polygon": _box(4100, 1150, 4300, 1250), "wall_ids": ["ghost"]})
    return {"walls": [*f.walls, _wall(f, (4100, 1200), (W - T, 1200))], "junctions": [*f.junctions, corner]}


def _ghost_on_a_face(f):  # nor a real wall it leans on
    return {"walls": [*f.walls, _wall(f, (4500, T + 50), (7000, T + 50))]}


def _ghost_column(f):
    return {"columns": [Column(id="ghost", shape="rect", polygon=_box(5000, 1500, 5400, 3500), height=f.walls[0].height,
                               sources=f.walls[0].sources)]}


def _grown_corner(f):
    n = next(n for n, j in enumerate(f.junctions) if (0, 0) in {(round(x), round(y)) for x, y in j.polygon})
    grown = f.junctions[n].model_copy(update={"polygon": _box(0, 0, 1500, 1500)})
    return {"junctions": [*f.junctions[:n], grown, *f.junctions[n + 1:]]}


def _crossed_corner(f):
    j = f.junctions[0]
    a, b, c, d = j.polygon[:4]
    return {"junctions": [j.model_copy(update={"polygon": [a, c, b, d]}), *f.junctions[1:]]}


def _point_wall(f):
    return {"walls": [*f.walls, _wall(f, (2000, 2000), (2000, 2000))]}


def _lost_wall_id(f):
    return {"openings": [f.openings[0].model_copy(update={"wall_id": "nope"}), *f.openings[1:]]}


def _one_room(f):
    return {"rooms": [f.rooms[0].model_copy(update={"polygon": _box(T, T, W - T, H - T)})]}


def _half_a_floor(f):
    return {"boundaries": [f.boundaries[0].model_copy(update={"polygon": _box(0, 0, W / 2, H)})]}


def _wide_floor(f):
    return {"boundaries": [f.boundaries[0].model_copy(update={"polygon": _box(0, 0, W + 1000, H)})]}


@pytest.mark.parametrize(("alter", "code", "at"), [
    (_twice, "wall_twice", None),
    (_ghost_with_corner, "built_not_drawn", (6000, 1200)),
    (_ghost_on_a_face, "built_not_drawn", (5750, 250)),
    (_ghost_column, "built_not_drawn", (5200, 2500)),
    (_grown_corner, "built_not_drawn", (800, 800)),
    (_crossed_corner, "solid_not_valid", None),
    (_point_wall, "wall_without_length", (2000, 2000)),
    (_lost_wall_id, "opening_without_wall", None),
    (_one_room, "rooms_joined", (4050, 2500)),
    (lambda f: {"rooms": f.rooms[:1]}, "space_without_room", None),
    (lambda f: {"boundaries": []}, "floor_missing", None),
    (_half_a_floor, "floor_missing", (6000, 2500)),
    (_wide_floor, "floor_beyond_walls", (8500, 2500)),
    (lambda f: {"slabs": []}, "slab_differs", None),
])
def test_altered_model_is_never_checked(read, alter, code, at):
    doc = _draw()
    for e in doc.modelspace().query("TEXT"):  # no label may be needed to find it
        doc.modelspace().delete_entity(e)
    assert read(doc).check.status == "checked"
    p = read(doc, alter=alter)
    assert p.check.status == "to_check" and code in _codes(p)
    assert at is None or _near(p, code, *at), [(f.code, f.position) for f in p.check.findings]


@pytest.mark.parametrize("radius", [150, 200, 260, 400])
def test_a_column_must_stand_where_it_is_drawn(read, radius):
    doc = _draw()
    doc.modelspace().add_circle((5500, 2500), radius, dxfattribs={"layer": "A-COLS"})
    p = read(doc)
    assert len(_floor(p).columns) == 1 and p.check.status == "checked"
    p = read(doc, alter=lambda f: {"columns": []})
    assert _near(p, "drawn_not_built", 5500, 2500)
    p = read(doc, alter=lambda f: {"columns": [f.columns[0].model_copy(update={"centre": (5500, 1500)})]})
    assert _near(p, "drawn_not_built", 5500, 2500) and _near(p, "built_not_drawn", 5500, 1500)


# ---- walls on a layer nobody read as walls ------------------------------------------------------------------------------
def _with_partition(layer, t=100, x1=W - T):
    doc = _draw()
    for y in (1000, 1000 + t):
        doc.modelspace().add_line((4100, y), (x1, y), dxfattribs={"layer": layer})
    return doc


def _thick_line(doc):
    doc.modelspace().add_lwpolyline([(4100, 1050), (W - T, 1050)], dxfattribs={"layer": "NEW-PART", "const_width": 100})


def _curve(doc):
    for r in (2000, 2100):
        doc.modelspace().add_arc((W - T, T), r, 95, 178, dxfattribs={"layer": "NEW-PART"})
        doc.modelspace().add_arc((W - T, T), r, 178, 179.5, dxfattribs={"layer": "NEW-PART"})


def _one_line(doc):
    doc.modelspace().add_line((4100, 1050), (W - T, 1050), dxfattribs={"layer": "INNER PARTITION"})


@pytest.mark.parametrize("doc", [
    *(pytest.param(_with_partition(layer), id=layer) for layer in (
        "GRID-WALLS", "TEXTURED WALLS", "HATCHED WALLS", "A-ANNO-WALL", "DIMMED", "FURNITURE", "DEFPOINTS", "A-FLOR",
        "A-COLS", "A-ROOF", "A-FLOR-STRS", "A-BALC", "PARTITIONS", "NEW-PART")),
    pytest.param(_with_partition("NEW-PART", x1=5250), id="short"),
    pytest.param(_with_partition("NEW-PART", t=450), id="thick"),
])
def test_partition_on_any_layer_is_reported(read, doc):
    p = read(doc)
    if p.check is not None:  # some of these layers mean something else to the reader, which may refuse the plan
        assert p.check.status == "to_check"
        assert any(_near(p, c, 5900, 1100, 2000) for c in ("wall_like_lines_unread", "drawn_not_built")), p.check.findings


@pytest.mark.parametrize("add", [_thick_line, _curve, _one_line])
def test_wall_drawn_another_way_is_reported(read, add):
    doc = _draw()
    add(doc)
    p = read(doc)
    assert p.check.status == "to_check" and _near(p, "wall_like_lines_unread", 6000, 1300, 2000), p.check.findings


def _bed(msp):
    msp.add_lwpolyline(_box(4600, 600, 6600, 2100), close=True, dxfattribs={"layer": "FURNITURE"})
    msp.add_lwpolyline(_box(4700, 700, 5100, 1900), close=True, dxfattribs={"layer": "FURNITURE"})


def _boards(msp):  # evenly spaced lines are a floor finish or treads
    for n in range(12):
        msp.add_line((4300, 500 + 150 * n), (7600, 500 + 150 * n), dxfattribs={"layer": "FINISH"})


@pytest.mark.parametrize("add", [_bed, _boards])
def test_what_is_no_wall_does_not_spoil_a_right_model(read, add):
    doc = _draw()
    add(doc.modelspace())
    p = read(doc)
    assert p.check.findings == [] and p.check.status == "checked"


def test_walls_outside_the_chosen_floor_are_reported(read):
    doc = _draw()
    msp = doc.modelspace()
    scope = FloorScope(frozenset(e.dxf.handle for e in msp), (0, 0), ())
    msp.add_lwpolyline(_box(20000, 0, 22000, 1500), close=True, dxfattribs={"layer": "FURNITURE"})
    p = read(doc, scope=scope)
    assert p.check.findings == [] and p.check.status == "checked"
    for r in (0, 200):
        msp.add_lwpolyline(_box(30000 + r, r, 36000 - r, 5000 - r), close=True, dxfattribs={"layer": "A-WALL"})
    p = read(doc, scope=scope)
    assert p.check.status == "to_check" and "outside_floors" in _codes(p)


# ---- doubts of the reader ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("code", "status"), [
    *((c, "to_check") for c in (
        "opening_marker_mismatch", "opening_marker_without_gap", "opening_spans_multiple_gaps", "multiple_opening_markers",
        "opening_host_mismatch", "partial_wall_gap", "gap_closed_by_jamb_pair", "opening_marker_outside_wall",
        "opening_exceeds_wall_height", "invalid_opening_marker", "wall_layers_hidden", "plan_only_in_paper_space", "units_conflict",
        "units_implausible", "invalid_floor_boundary", "hidden_walls_built", "plan_read_from_paper", "units_inferred",
        "floor_boundary_repaired", "layer_states_separated", "a_code_of_tomorrow")),
    *((c, "checked") for c in ("cad_tags_ignored", "unmapped_layer", "roof_type_unknown", "units_user_provided")),
])
def test_a_doubt_of_the_reader_keeps_the_model_from_checked(read, monkeypatch, code, status):
    real = cd.check_drawing
    note = Issue(code=code, severity="warning", message="planted", sources=[])
    monkeypatch.setattr(reader, "check_drawing", lambda *a, issues, **k: real(*a, issues=[*issues, note], **k))
    p = read(_draw())
    assert p.check.status == status and [f.message for f in p.check.findings] == ["planted"] * (status == "to_check")


def test_an_edit_that_was_not_applied_excuses_nothing(read):
    doc = _draw()
    for y in (2500, 2600):
        doc.modelspace().add_line((T, y), (4000, y), dxfattribs={"layer": "A-WALL"})
    ops = EditsRequest.model_validate({"edits": [{"op": "remove_wall", "id": "e1", "target": {
        "start": [T, 2550], "end": [4000, 2550], "thickness": 100, "handles": ["FFFF1"]}}]}).edits
    p = read(_draw(), drawn=doc, edits=ops)
    assert {"drawn_not_built", "reader_note"} <= _codes(p)


# ---- scale ---------------------------------------------------------------------------------------------------------------
def _dimension(doc, a, b, text, layer="A-ANNO-DIMS"):
    doc.modelspace().add_linear_dim(base=(a[0], a[1] + 800), p1=a, p2=b, angle=0, text=text, dxfattribs={"layer": layer}).render()


def test_one_length_written_twice_does_not_prove_the_scale(read):
    doc = _draw(dims=False)
    for y in (H, H + 300):
        _dimension(doc, (0, y), (W, y), "8000")
    assert "scale_not_proven" in _codes(read(doc))
    _dimension(doc, (0, H), (4000, H), "4000")
    assert read(doc).check.status == "checked"


@pytest.mark.parametrize(("text", "found"), [
    ("9000 TYP", True), ("9000 mm TYP", True), ("29'-6\" TYP.", True), ("8000 TYP", False), ("8000 (MIN)", False), ("3 STEPS", False), ("1/2 TYP", False)])
def test_a_number_among_words_may_contradict_the_scale(read, text, found):
    doc = _draw()
    _dimension(doc, (0, H + 900), (W, H + 900), text)
    assert ("dimension_differs" in _codes(read(doc))) is found


def test_unreadable_dimension_of_the_sheet_is_a_finding(read, monkeypatch):
    doc = _draw()
    scope = FloorScope(frozenset(e.dxf.handle for e in doc.modelspace()), (0, 0), ())
    _dimension(doc, (0, H + 900), (W, H + 900), "8000")
    lost = doc.modelspace().query("DIMENSION")[-1].dxf.handle
    real = cd._Run.dimension

    def dimension(self, d, e, ref):
        if e.dxf.handle == lost:
            raise ValueError("planted")
        real(self, d, e, ref)
    monkeypatch.setattr(cd._Run, "dimension", dimension)
    assert "unread_objects" in _codes(read(doc, scope=scope))


# ---- the way a door opens ------------------------------------------------------------------------------------------------
def _hung(doc, turn=90, layer="A-DOOR", leaf=900, y0=2000, x=4100, ellipse=False):
    """A leaf and its arc on the inner wall's right side, with the hinge at the lower end of the opening."""
    msp, at = doc.modelspace(), {"layer": layer}
    end = math.radians(90 - turn)
    msp.add_line((x, y0), (x + leaf * math.cos(end), y0 + leaf * math.sin(end)), dxfattribs=at)
    if ellipse:
        msp.add_ellipse((x, y0), (leaf, 0), 1.0, end, math.pi / 2, dxfattribs=at)
    else:
        msp.add_arc((x, y0), leaf, 90 - turn, 90, dxfattribs=at)
    return doc


def _with(change, kind="door"):
    return lambda f: {"openings": [o.model_copy(update=change(o)) if o.kind == kind else o for o in f.openings]}


def _swing(**change):
    return _with(lambda o: {"swing": o.swing.model_copy(update=change)})


def _span(lo, hi):
    return _with(lambda o: {"span": o.span.model_copy(update={
        "start": (o.span.start[0], o.span.start[1] + lo), "end": (o.span.end[0], o.span.end[1] + hi)})})


@pytest.mark.parametrize(("alter", "code"), [
    (_swing(hinge="end"), "door_swing_differs"),
    (_swing(opens_toward="-x"), "door_swing_differs"),
    (_with(lambda o: {"swing": None}), "door_swing_missing"),
])
def test_a_door_that_opens_another_way_is_found(read, alter, code):
    doc = _hung(_draw())
    p = read(doc)
    door = next(o for o in _floor(p).openings if o.kind == "door")
    assert (door.swing.hinge, door.swing.opens_toward) == ("start", "+x")
    assert p.check.findings == [] and p.check.status == "checked"
    assert _near(read(doc, alter=alter), code, 4050, 2450)


@pytest.mark.parametrize("arc", [
    {"turn": 45, "layer": "0"}, {"turn": 60, "layer": "DR"}, {"turn": 110, "layer": "0"}, {"ellipse": True, "layer": "0"},
    {"leaf": 390, "layer": "XYZ"}])
def test_an_unusual_door_arc_in_a_closed_wall_is_found(read, arc):
    p = read(_hung(_draw(door=None), **arc))
    assert _near(p, "symbol_without_opening", 4050, 2450)


def test_arcs_without_a_leaf_at_a_wall_are_no_doors(read):
    doc = _draw()
    doc.modelspace().add_arc((4100, 3500), 500, 45, 90, dxfattribs={"layer": "FURNITURE"})  # no leaf
    _hung(doc, turn=60, layer="FURNITURE", leaf=500, x=5000, y0=3000)  # no wall
    p = read(doc)
    assert p.check.findings == [] and p.check.status == "checked"


@pytest.mark.parametrize("turn", [45, 60, 110, None])
def test_a_door_arc_that_misses_the_wall_or_is_drawn_as_an_ellipse_is_found(read, turn):
    doc = _draw(door=None)
    msp = doc.modelspace()
    if turn:
        msp.add_arc((4100, 2000), 900, 0, turn, dxfattribs={"layer": "0"})
        msp.add_line((4100, 2000), (5000, 2000), dxfattribs={"layer": "0"})
    else:
        msp.add_ellipse((4100, 2000), (900, 0), 1.0, 0, math.pi / 2, dxfattribs={"layer": "0"})
    assert _near(read(doc), "symbol_without_opening", 4100, 2200)


def test_a_door_cut_at_the_wrong_place_of_a_whole_wall_is_found(read):
    door = lambda f: f.openings[0].model_copy(update={
        "id": "cut", "kind": "door", "wall_id": next(w.id for w in f.walls if w.thickness.value == 100),
        "span": f.openings[0].span.model_copy(update={"start": (4050, 2000), "end": (4050, 2900)})})
    doc = _hung(_draw(door=None), layer="0")  # the wall is drawn through: only the arc says where the door is
    cut = lambda f: {"openings": [o for o in f.openings if o.kind == "window"] + [door(f)]}
    assert "opening_size_differs" not in _codes(read(doc, alter=cut))
    for by in ((60, 60), (-60, -60), (0, 100), (0, -100), (-60, 60), (60, -60)):
        moved = lambda f, by=by: _span(*by)(f.model_copy(update=cut(f)))
        assert _near(read(doc, alter=moved), "opening_size_differs", 4050, 2450), by


def test_a_window_drawn_against_a_door_is_not_part_of_the_door(read):
    doc = _hung(_draw())
    doc.modelspace().add_lwpolyline(_box(4000, 2915, 4100, 3900), close=True, dxfattribs={"layer": "A-DOOR"})
    p = read(doc, alter=lambda f: {"openings": [o for o in f.openings if o.kind == "window" or o.span.start[1] < 2500]})
    assert _near(p, "symbol_without_opening", 4050, 3400)


# ---- edits excuse only what they changed ---------------------------------------------------------------------------------
def _ops(p, op, **more):
    """One edit of the inner wall, of its door, or of a room of the model `p`."""
    f = _floor(p)
    if op == "rename_room":
        return EditsRequest.model_validate({"edits": [{"op": op, "id": "e1", "point": [2000, 2500], "name": "Study"}]}).edits
    wall = next(w for w in f.walls if w.centreline.start[0] == w.centreline.end[0] == 4050)
    door = next((o for o in f.openings if o.kind == "door"), None)
    x = {"start": wall.centreline.start, "end": wall.centreline.end, "thickness": wall.thickness.value,
         "handles": [s.entity_handle for s in wall.sources]} if "wall" in op else {
        "kind": "door", "start": door.span.start, "end": door.span.end, "handles": [s.entity_handle for s in door.sources]}
    new = {k: v for k, v in x.items() if k != "handles"} if op.startswith("set") else {}
    return EditsRequest.model_validate({"edits": [{"op": op, "id": "e1", "target": x, **new, **more}]}).edits


def test_a_new_door_height_does_not_excuse_its_place_or_kind(read):
    doc = _hung(_draw())
    ops = _ops(read(doc), "set_opening", height=2200)
    ok = read(doc, edits=ops)
    assert any(s.format == "edit" for o in _floor(ok).openings for s in o.sources) and ok.check.status == "checked"
    assert _near(read(doc, edits=ops, alter=_span(0, 150)), "opening_size_differs", 4050, 2450)
    assert _near(read(doc, edits=ops, alter=_with(lambda o: {"kind": "window", "swing": None})), "opening_type_differs", 4050, 2450)


@pytest.mark.parametrize("t", [60, 150])
def test_a_new_thickness_does_not_excuse_a_lost_door_or_another_place(read, t):
    doc = _draw()
    ops = _ops(read(doc), "set_wall", thickness=t)
    ok = read(doc, edits=ops)
    assert t in {w.thickness.value for w in _floor(ok).walls} and ok.check.findings == []
    shut = read(doc, edits=ops, alter=lambda f: {"openings": [o for o in f.openings if o.kind != "door"]})
    assert _near(shut, "symbol_without_opening", 4050, 2450)
    aside = lambda f: {"walls": [w.model_copy(update={"centreline": w.centreline.model_copy(update={
        "start": (4350, w.centreline.start[1]), "end": (4350, w.centreline.end[1])})}) if w.centreline.start[0] == 4050 ==
        w.centreline.end[0] else w for w in f.walls]}
    assert {"built_not_drawn", "drawn_not_built"} <= _codes(read(doc, edits=ops, alter=aside))


def test_a_new_room_name_does_not_excuse_two_rooms_in_one(read):
    doc = _draw()
    ops = _ops(read(doc), "rename_room")
    assert read(doc, edits=ops).check.findings == []
    whole = lambda f: {"rooms": [f.rooms[0].model_copy(update={"polygon": [(200, 200), (7800, 200), (7800, 4800), (200, 4800)]})]}
    assert "rooms_joined" in _codes(read(doc, edits=ops, alter=whole))


def test_another_built_floor_of_the_file_is_not_left_out(read):
    doc = _draw()
    msp = doc.modelspace()
    own = frozenset(e.dxf.handle for e in msp)
    for r in (0, 200):
        msp.add_lwpolyline(_box(30000 + r, r, 36000 - r, 5000 - r), close=True, dxfattribs={"layer": "A-WALL"})
    first = frozenset(e.dxf.handle for e in msp) - own
    p = read(doc, scope=FloorScope(own, (0, 0), (), first))
    assert p.check.findings == [] and p.check.status == "checked"
    msp.add_lwpolyline(_box(50000, 0, 50100, 4000), close=True, dxfattribs={"layer": "A-WALL"})  # in no floor
    p = read(doc, scope=FloorScope(own, (0, 0), (), first))
    assert _near(p, "outside_floors", 50000, 2000, 3000)


# ---- what is no fault ----------------------------------------------------------------------------------------------------
def test_the_middle_line_of_a_wall_is_no_window(read):
    doc = _draw(door=None)
    msp = doc.modelspace()
    msp.add_line((4050, T), (4050, H - T), dxfattribs={"layer": "0"})
    assert "symbol_without_opening" not in _codes(read(doc))
    glass = msp.add_line((4030, T), (4030, H - T), dxfattribs={"layer": "0"})  # beside the middle: glass
    assert _near(read(doc), "symbol_without_opening", 4050, 2500)
    msp.delete_entity(glass)
    for y in (T, H - T):  # a window as long as the wall
        msp.add_line((4000, y), (4100, y), dxfattribs={"layer": "0"})
    assert _near(read(doc), "symbol_without_opening", 4050, 2500)


def test_steps_on_a_wall_layer_are_no_walls_but_a_wall_beside_them_is(read):
    doc = _draw()
    msp = doc.modelspace()
    for n in range(6):
        msp.add_line((900, 800 + 270 * n), (1800, 800 + 270 * n), dxfattribs={"layer": "A-WALL"})
    steps = lambda p: [f for f in p.check.findings if f.code == "drawn_not_built" and math.dist(f.position, (1350, 1500)) < 1200]
    assert steps(read(_draw(), drawn=doc)) == []
    for x in (2500, 2600):
        msp.add_line((x, 800), (x, 2150), dxfattribs={"layer": "A-WALL"})
    assert _near(read(_draw(), drawn=doc), "drawn_not_built", 2550, 1500)


@pytest.mark.parametrize("mtext", [False, True])
def test_a_label_belongs_to_the_room_its_letters_stand_in(read, mtext):
    doc = _draw(labels=("KITCHEN", "STORE"))
    msp = doc.modelspace()
    msp.delete_entity(next(e for e in msp.query("TEXT") if e.dxf.text == "STORE"))
    # it starts in the wall
    if mtext:
        msp.add_mtext("BED\nROOM", dxfattribs={"layer": "A-ANNO-TEXT", "char_height": 200, "insert": (4090, 3500)})
    else:
        msp.add_text("BEDROOM", height=200, dxfattribs={"layer": "A-ANNO-TEXT"}).set_placement((4090, 3500))
    assert "room_missing" not in _codes(read(doc))


def test_a_machine_tag_is_no_label(read):
    doc = _draw()
    doc.modelspace().add_text("@ROOM=BATH", height=100, dxfattribs={"layer": "A-ANNO-TEXT"}).set_placement((1000, 1000))
    p = read(_draw(), drawn=doc)
    assert p.check.findings == []


def test_one_opening_with_several_faults_is_one_finding(read):
    p = read(_draw(), drawn=_draw(door=(1700, 2500), door_layer="A-GLAZ"))
    here = [f for f in p.check.findings if f.position and "wall" not in f.code and math.dist(f.position, (4050, 2450)) < 300]
    assert len(here) <= 1, [f.code for f in here]


# ---- hidden content and rooms on a notes layer ---------------------------------------------------------------------------
def test_double_lines_that_close_a_space_beside_the_plan_are_found(read):
    doc = _draw()
    msp = doc.modelspace()
    notes = {"layer": "A-ANNO-NOTE"}
    for r in (0, 100):
        msp.add_lwpolyline(_box(5000 + r, 1000 + r, 7600 - r, 4000 - r), close=True, dxfattribs=notes)  # a rug
        msp.add_lwpolyline(_box(-3000 - r, -3000 - r, 12000 + r, 9000 + r), close=True, dxfattribs=notes)  # the sheet's frame
    p = read(doc)
    assert p.check.findings == [] and p.check.status == "checked"
    for r in (0, 200):
        msp.add_lwpolyline(_box(8600 + r, 500 + r, 11800 - r, 4500 - r), close=True, dxfattribs=notes)
    assert _near(read(doc), "wall_like_lines_unread", 10200, 2500, 3000)


def test_content_nobody_sees_is_no_finding(read):
    doc = _draw()
    msp = doc.modelspace()
    old = doc.blocks.new("OLDPART")
    for x in (2000, 2100):
        old.add_line((x, 200), (x, 4800), dxfattribs={"layer": "A-WALL"})
    doc.layers.add("OLD").freeze()
    msp.add_blockref("OLDPART", (0, 0), dxfattribs={"layer": "OLD"})
    for e in list(msp.query("LINE")):  # and every line drawn twice
        msp.add_line(e.dxf.start, e.dxf.end, dxfattribs={"layer": e.dxf.layer})
    p = read(doc)
    assert len(_floor(p).walls) == 5 and p.check.findings == [] and p.check.status == "checked"
