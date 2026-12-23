"""The drawing check: a model that differs from its drawing is never `checked`. Drawings are made here; a fault is planted
by reading a changed drawing and comparing that model with the unchanged one."""

import math
import time
from dataclasses import replace

import ezdxf
import pytest
from ezdxf.math import Matrix44
from shapely import GEOSException
from shapely.geometry import Polygon, box

from api.engine import check_drawing as cd
from api.engine.adapters.dxf import reader
from api.engine.adapters.dxf.split import FloorScope
from api.engine.canonical.model import Column, Issue, SourceRef
from api.engine.edits import EditsRequest
from api.engine.geometry2d import union
from api.engine.settings import CHECK

W, H, T = 8000, 5000, 200
PLAN = {
    "t": 100,  # the inner wall, on x = 4000 .. 4000 + t
    "inner": True,
    "extra": False,  # a wall over the room line
    "door": (2000, 2900),  # y span in the inner wall
    "window": (1000, 2500),  # x span in the south wall
    "front": (6700, 7600),  # x span of the door that leads outside, in the south wall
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

    def split(lo, hi, *gaps):
        ends = [lo, *sorted(v for g in gaps if g for v in g), hi]
        return zip(ends[::2], ends[1::2], strict=True)

    window, door, front = p["window"], p["door"], p["front"]
    for y, lo, hi in ((0, 0, W), (T, T, W - T)):
        for a, b in split(lo, hi, window, front):
            line((a, y), (b, y))
    for gap, layer in ((window, p["window_layer"]), (front, "A-DOOR-FRNT")):
        if gap:
            for x in gap:
                line((x, 0), (x, T))
            rect(gap[0], 0, gap[1], T, layer)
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


def _inner_door(f):
    return max((o for o in f.openings if o.kind == "door"), key=lambda o: o.span.start[1] + o.span.end[1], default=None)


def _codes(p):
    return {f.code for f in p.check.findings}


def _near(p, code, x, y, reach=1500):
    return any(f.code == code and f.position and math.dist(f.position, (x, y)) < reach for f in p.check.findings)


def test_clean_drawing_with_proven_scale_is_checked(read):
    p = read(_draw())
    assert (len(_floor(p).walls), len(_floor(p).openings), len(_floor(p).rooms)) == (5, 3, 2)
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


@pytest.mark.parametrize("step", ["read", "not_built", "not_drawn", "symbols", "rooms", "ways", "floors", "scale", "left_over", "not_used"])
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
    *((c, "checked") for c in ("cad_tags_ignored", "unmapped_layer", "roof_type_unknown", "units_user_provided",
                                    "units_corrected", "facade_canopy_skipped", "facade_entrance_no_room")),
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
    ("9000 TYP", True), ("9000 mm TYP", True), ("29'-6\" TYP.", True), ("8000 TYP", False), ("8000 (MIN)", False), ("3 STEPS", False), ("1/2 TYP", False),
    ("CLEAR 9000", True), ("APPROX. 9000", True), ("L=9000", True), ("= 9000", True), ("9000 TYP 2", True), ("9000 (3 BAYS)", True),
    ("3 x 3000", True), ("<> TYP", False), ("CLEAR 8000", False), ("4 x 2000", False), ("8.0", False), ("CLEAR 8.0", False),
    ("SEE NOTE", False), ("EQ", False)])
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
    """The floor with every opening of a kind changed; the door that leads outside stays."""
    front = lambda o: "A-DOOR-FRNT" in {s.layer for s in o.sources}
    return lambda f: {"openings": [o.model_copy(update=change(o)) if o.kind == kind and not front(o) else o for o in f.openings]}


def _swing(**change):
    return _with(lambda o: {"swing": o.swing.model_copy(update=change)})


def _unopened(f):
    """The floor without the openings of its inner wall."""
    return {"openings": [o for o in f.openings if o.span.start[1] < T]}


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
    door = _inner_door(_floor(p))
    assert (door.swing.hinge, door.swing.opens_toward) == ("start", "+x")
    assert p.check.findings == [] and p.check.status == "checked"
    assert _near(read(doc, alter=alter), code, 4050, 2450)


@pytest.mark.parametrize("mirrored", [False, True])
@pytest.mark.parametrize("layer", ["A-DOOR", "0"])
@pytest.mark.parametrize("turn", [120, 180])
def test_a_door_that_stands_open_past_a_right_angle_is_read(read, turn, layer, mirrored):
    doc = _hung(_draw(), turn=turn, layer=layer)
    doc.modelspace().delete_entity(doc.modelspace().query("LWPOLYLINE[layer=='A-DOOR']").first)  # only its arc and leaf
    if mirrored:
        for e in doc.modelspace().query("LINE LWPOLYLINE ARC TEXT"):
            e.transform(Matrix44.scale(-1, 1, 1))
    p = read(doc)
    door = _inner_door(_floor(p))
    assert door.swing and p.check.findings == [] and p.check.status == "checked"
    way = "-x" if door.swing.opens_toward == "+x" else "+x"
    assert "door_swing_differs" in _codes(read(doc, alter=_swing(opens_toward=way)))
    assert "door_swing_differs" in _codes(read(doc, alter=_swing(hinge="end" if door.swing.hinge == "start" else "start")))


@pytest.mark.parametrize("wide, checks", [(900, True), (600, False)])
def test_the_hinge_of_a_double_door_is_at_its_wider_leaf(read, wide, checks):
    doc = _hung(_draw(door=(2000, 3200)), leaf=wide)
    less, at = 1200 - wide, {"layer": "A-DOOR"}
    doc.modelspace().add_line((4100, 3200), (4100 + less, 3200), dxfattribs=at)
    doc.modelspace().add_arc((4100, 3200), less, 270, 0, dxfattribs=at)
    p = read(doc)
    door = _inner_door(_floor(p))
    assert door.swing.hinge == "start" and p.check.findings == [] and p.check.status == "checked"
    assert ("door_swing_differs" in _codes(read(doc, alter=_swing(hinge="end")))) == checks  # equal leaves: either end is right
    assert read(doc, alter=_with(lambda o: {"swing": None})).check.findings == []


@pytest.mark.parametrize("arc", [
    {"turn": 45, "layer": "0"}, {"turn": 60, "layer": "DR"}, {"turn": 110, "layer": "0"}, {"ellipse": True, "layer": "0"},
    {"leaf": 390, "layer": "XYZ"}])
def test_an_unusual_door_arc_in_a_closed_wall_is_found(read, arc):
    p = read(_hung(_draw(door=None), **arc), alter=_unopened)  # the reader makes a door of it: without that door it is found
    assert _near(p, "symbol_without_opening", 4050, 2450)


def test_arcs_without_a_leaf_at_a_wall_are_no_doors(read):
    doc = _draw()
    doc.modelspace().add_arc((4100, 3500), 500, 45, 90, dxfattribs={"layer": "FURNITURE"})  # no leaf
    _hung(doc, turn=60, layer="FURNITURE", leaf=500, x=5000, y0=3000)  # no wall
    p = read(doc)
    assert p.check.findings == [] and p.check.status == "checked"
    doc = _hung(_draw(), turn=60, leaf=500, x=5000, y0=3000)  # it says it is a door
    assert read(doc).check.status == "to_check"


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
    door = _inner_door(f)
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


# ---- the user's own changes ------------------------------------------------------------------------------------------------
def test_a_door_moved_by_the_user_is_no_finding_and_must_be_built(read):
    doc = _draw()
    f = _floor(read(doc))
    door = _inner_door(f).span
    ops = _ops(read(doc), "set_opening", start=(door.start[0], door.start[1] + 100), end=(door.end[0], door.end[1] + 100))
    assert read(doc, edits=ops).check.findings == []
    assert _near(read(doc, edits=ops, alter=_span(-400, -400)), "edit_not_built", 4050, 2550)


def test_a_door_the_user_made_a_window_must_be_one_in_the_model(read):
    doc = _draw()
    ops = _ops(read(doc), "set_opening", kind="window")
    ok = read(doc, edits=ops)
    assert _inner_door(_floor(ok)).span.start[1] < T and ok.check.findings == []
    back = _openings(lambda x: [o.model_copy(update={"kind": "door"}) if o.span.start[0] == o.span.end[0] else o for o in x])
    assert _near(read(doc, edits=ops, alter=back), "edit_not_built", 4050, 2450)


def _inner(change):
    return lambda f: {"walls": [w.model_copy(update=change(w)) if w.centreline.start[0] == w.centreline.end[0] and
                                1000 < w.centreline.start[0] < 7000 else w for w in f.walls]}


@pytest.mark.parametrize("t", [100, 250])
def test_a_wall_must_get_the_thickness_the_user_gave_it(read, t):
    doc = _draw()
    ops = _ops(read(doc), "set_wall", thickness=400)
    assert read(doc, edits=ops).check.findings == []
    assert "edit_not_built" in _codes(read(doc, edits=ops, alter=_inner(lambda w: {"thickness": w.thickness.model_copy(update={"value": float(t)})})))


def test_a_wall_the_user_moved_must_stand_at_its_new_place(read):
    doc = _draw(door=None)
    wall = next(w for w in _floor(read(doc)).walls if w.centreline.start[0] == w.centreline.end[0] == 4050).centreline
    ops = _ops(read(doc), "set_wall", start=(4650, wall.start[1]), end=(4650, wall.end[1]))
    assert "edit_not_built" not in _codes(read(doc, edits=ops))
    back = _inner(lambda w: {"centreline": wall})
    assert _near(read(doc, edits=ops, alter=back), "edit_not_built", 4650, 2500)
    gone = lambda f: {"walls": [w for w in f.walls if w.centreline.start[0] != 4650]}
    assert _near(read(doc, edits=ops, alter=gone), "edit_not_built", 4650, 2500)


def test_a_door_does_not_get_lost_when_the_user_moves_its_wall(read):
    doc = _draw()
    wall = next(w for w in _floor(read(doc)).walls if w.centreline.start[0] == w.centreline.end[0] == 4050).centreline
    ops = _ops(read(doc), "set_wall", start=(4650, wall.start[1]), end=(4650, wall.end[1]))
    shut = read(doc, edits=ops, alter=lambda f: {"openings": [o for o in f.openings if o.kind != "door"]})
    assert "symbol_without_opening" in _codes(shut)


def test_a_wall_taken_away_does_not_excuse_the_wall_that_crossed_it(read):
    doc, built = _draw(), _draw()
    for y in (1000, 1100):
        for x0, x1 in ((3000, 4000), (4100, 5000)):
            _line(doc, (x0, y), (x1, y), "A-WALL")
    ops = _ops(read(built), "remove_wall")
    p = read(built, drawn=doc, edits=ops)
    lines = {s.dxf.handle for s in doc.modelspace().query("LINE") if {s.dxf.start.y, s.dxf.end.y} in ({1000}, {1100})}
    named = {r.entity_handle for f in p.check.findings if f.code == "drawn_not_built" for r in f.sources}
    assert len(lines) == 4 and lines <= named  # the wall on both sides of the one taken away


# ---- rooms, corners, notes -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "at"), [("ATELIER", (9500, 2500)), ("SAUNA", (1500, 1500))])
def test_a_room_name_without_its_own_room_is_a_finding(read, text, at):
    doc = _draw()
    doc.modelspace().add_text(text, height=150, dxfattribs={"layer": "A-ANNO-TEXT"}).set_placement(at)
    assert read(doc).check.status == "to_check"


@pytest.mark.parametrize("turn", [0, 30])
def test_a_corner_door_stands_in_the_wall_its_open_leaf_is_not_drawn_along(read, turn):
    def draw(marker):
        doc = _draw(door=None)
        if marker:
            _pline(doc, _box(*marker), "A-DOOR", close=True)
        doc.modelspace().add_arc((4100, 200), 900, 0, 90, dxfattribs={"layer": "A-DOOR"})
        _line(doc, (4100, 200), (5000, 200), "A-DOOR")
        return _turned(doc, turn)
    inner, outer = (4000, 200, 4100, 1100), (4100, 0, 5000, 200)
    assert read(draw(inner)).check.findings == []
    assert {"symbol_without_opening"} <= _codes(read(draw(outer), drawn=draw(None)))


def test_a_double_door_that_opens_the_other_way_is_found(read):
    doc = _draw(door=(1700, 3500))
    _double_door(doc)
    p = read(doc, alter=_with(lambda o: {"swing": None}))
    assert p.check.findings == []  # the model says nothing about how it opens
    single = _floor(read(_hung(_draw()))).openings
    swing = next(o.swing for o in single if o.swing)
    way = "-x" if swing.opens_toward == "+x" else "+x"
    wrong = read(doc, alter=_with(lambda o: {"swing": swing.model_copy(update={"opens_toward": way})}))
    assert "door_swing_differs" in _codes(wrong)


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
    assert _near(read(doc, alter=_unopened), "symbol_without_opening", 4050, 2500)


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


# ---- the guardrail: whatever is planted, the model is never `checked` ---------------------------------------------------
def _line(doc, a, b, layer, **more):
    doc.modelspace().add_line(a, b, dxfattribs={"layer": layer} | more)


def _pline(doc, pts, layer, close=False, **more):
    doc.modelspace().add_lwpolyline(pts, close=close, dxfattribs={"layer": layer} | more)


def _plant_wall(doc, layer):
    for x in (5500, 5600):
        _line(doc, (x, T), (x, H - T), layer)


def _plant_one_line_wall(doc, layer):
    _line(doc, (5500, T), (5500, H - T), layer)


def _plant_round_column(doc, layer):
    doc.modelspace().add_circle((5200, 1500), 200, dxfattribs={"layer": layer})


def _plant_square_column(doc, layer):
    _pline(doc, _box(5000, 1000, 5400, 1400), layer, close=True)


def _plant_hatched_column(doc, layer):
    doc.modelspace().add_hatch(dxfattribs={"layer": layer}).paths.add_polyline_path(_box(5000, 1000, 5400, 1400), is_closed=True)


def _plant_pier(doc, layer):
    for x in (6200, 6500):
        _line(doc, (x, 2000), (x, 2300), layer)


def _plant_two_walls(doc, layer):  # one line each, at the step of a stair
    for y in (2000, 2280):
        _line(doc, (4100, y), (6000, y), layer)


def _plant_dimension(doc, layer):
    _dimension(doc, (0, H + 900), (W, H + 900), "CLEAR 9000", layer)


def _plant_treads(doc, layer):
    for n in range(12):
        _line(doc, (4500, 700 + n * 280), (5500, 700 + n * 280), layer)
    for x in (4500, 5500):
        _line(doc, (x, 700), (x, 700 + 11 * 280), layer)


def _plant_glass(doc, layer):  # the middle line of a whole wall, between its ends
    _line(doc, (T, H - 100), (W - T, H - 100), layer)


def _plant_jambs(doc, layer):
    for x in (5000, 5900):
        _line(doc, (x, H - T), (x, H), layer)


def _plant_triangle_door(doc, layer):
    _pline(doc, [(5000, H - T), (5000, H - T - 900), (5900, H - T)], layer)


def _plant_open_leaf(doc, layer):
    _line(doc, (5000, H - T), (5636, H - T - 636), layer)


def _plant_swing(doc, layer):
    _pline(doc, [(5000, H - T), (5000, H - T - 900)], layer)
    doc.modelspace().add_arc((5000, H - T), 900, 270, 0, dxfattribs={"layer": layer})


def _plant_door_block(doc, layer):
    if "TUER_90" not in doc.blocks:
        b = doc.blocks.new("TUER_90")
        b.add_line((0, 0), (0, -900))
        b.add_arc((0, 0), 900, 270, 0)
    doc.modelspace().add_blockref("TUER_90", (5000, H - T), dxfattribs={"layer": layer})


def _plant_annex(doc, layer):  # 2 m beside the plan, with a door gap
    for r in (0, 150):
        a, b, c, d = 10000 + r, r, 13000 - r, 3000 - r
        _pline(doc, [(a, 1900), (a, d), (c, d), (c, b), (a, b), (a, 1000)], layer)


def _plant_narrow_annex(doc, layer):
    for r in (0, 150):
        _pline(doc, _box(10000 + r, r, 12100 - r, 3000 - r), layer, close=True)


def _plant_one_line_annex(doc, layer):
    _pline(doc, _box(10000, 0, 13000, 3000), layer, close=True)


PLANTED = [f for name, f in sorted(globals().items()) if name.startswith("_plant_")]


def _turned(doc, deg):
    for e in doc.modelspace() if deg else ():
        e.transform(Matrix44.z_rotate(math.radians(deg)))
    return doc


@pytest.mark.parametrize("turn", [0, 30])
@pytest.mark.parametrize("layer", ["A-WALL", "0", "GLASS", "STRUCT", "TREPPE", "XYZ"])
@pytest.mark.parametrize("plant", PLANTED)
def test_whatever_is_planted_in_the_drawing_is_never_checked(read, plant, layer, turn):
    drawn = _draw()
    plant(drawn, layer)
    p = read(_turned(_draw(), turn), drawn=_turned(drawn, turn))
    assert p.check.status == "to_check"
    assert sum(f.code == "drawn_not_used" for f in p.check.findings) <= 1


def _openings(change):
    return lambda f: {"openings": change(f.openings)}


def _rooms(change):
    return lambda f: {"rooms": [change(f.rooms[0]), *f.rooms[1:]]}


def _half(r):
    (x0, y0, x1, y1) = Polygon(r.polygon).bounds
    left = Polygon(r.polygon).intersection(box(x0, y0, (x0 + x1) / 2, y1))
    return r.model_copy(update={"polygon": list(left.exterior.coords)[:-1]})


@pytest.mark.parametrize("turn", [0, 30])
@pytest.mark.parametrize("alter", [
    _rooms(_half), _rooms(lambda r: r.model_copy(update={"name": "Bath"})), lambda f: {"rooms": f.rooms[1:]}, lambda f: {"rooms": f.rooms[:1]},
    _openings(lambda x: x[1:]), _openings(lambda x: x[:1]), lambda f: {"walls": f.walls[1:]}, lambda f: {"boundaries": []},
    _with(lambda o: {"kind": "window", "swing": None}), _with(lambda o: {"kind": "door"}, "window")])
def test_whatever_is_damaged_in_the_model_is_never_checked(read, alter, turn):
    assert read(_turned(_draw(), turn), alter=alter).check.status == "to_check"


@pytest.mark.parametrize("turn", [0, 30])
@pytest.mark.parametrize("change", [
    {"inner": False, "door": None}, {"extra": True}, {"door": None}, {"window": None}, {"door": (3300, 4200)}, {"door": (2000, 3200)},
    {"door_layer": "A-GLAZ", "window_layer": "A-DOOR"}, {"t": 150}, {"labels": ("BATH", "BEDROOM")}, {"k": 1.25}], ids=str)
def test_whatever_is_wrong_in_the_model_is_never_checked(read, change, turn):
    assert read(_turned(_draw(**change), turn), drawn=_turned(_draw(), turn)).check.status == "to_check"


def _swing_door(doc, leaf, layer="A-DOOR"):
    doc.modelspace().add_arc((4100, 2000), 900, 0, 90, dxfattribs={"layer": layer})
    leaf(doc, layer)


def _double_door(doc):
    for y, a, b in ((1700, 0, 90), (3500, 270, 0)):
        doc.modelspace().add_arc((4100, y), 900, a, b, dxfattribs={"layer": "A-DOOR"})
        _line(doc, (4100, y), (5000, y), "A-DOOR")


def _sill(doc):
    _pline(doc, [(950, 0), (950, -50), (2550, -50), (2550, 0)], "A-GLAZ")


def _wall_hatch(doc):
    h = doc.modelspace().add_hatch(dxfattribs={"layer": "A-WALL-PATT"})
    h.paths.add_polyline_path(_box(4000, 200, 4100, 2000), is_closed=True)


def _axes(doc):
    for x in (100, 4050, 7900):
        _line(doc, (x, -1500), (x, 6500), "0", linetype="CENTER")
        _line(doc, (x, -1500), (x, 6500), "GRID")


def _tiles(doc):
    for i in range(1, 14):
        _line(doc, (T, T + i * 300), (3900, T + i * 300), "TILES")


CLEAN = {
    "plain": (lambda d: None, {}),
    "leaf as a line": (lambda d: _swing_door(d, lambda d, l: _line(d, (4100, 2000), (5000, 2000), l)), {}),
    "leaf as a rectangle": (lambda d: _swing_door(d, lambda d, l: _pline(d, _box(4100, 1960, 5000, 2000), l, close=True)), {}),
    "double door": (_double_door, {"door": (1700, 3500)}),
    "sheet frame": (lambda d: [_pline(d, _box(-r, -r, 14000 + r, 9000 + r), "FRAME", close=True) for r in (3000, 3200)], {}),
    "kerbs": (lambda d: [_line(d, (x, 0), (x, H), "SITE") for x in (9000, 9200)], {}),
    "outer sill": (_sill, {}),
    "glass lines": (lambda d: [_line(d, (1000, y), (2500, y), "A-GLAZ") for y in (70, 130)], {}),
    "sofa": (lambda d: _pline(d, _box(4500, 500, 6500, 1400), "A-FURN", close=True), {}),
    "kitchen": (lambda d: _pline(d, _box(200, 200, 800, 3000), "KITCHEN", close=True), {}),
    "shower": (lambda d: [_pline(d, _box(200 + r, 3900 + r, 1100 - r, 4800 - r), "SANITARY", close=True) for r in (0, 80)], {}),
    "wall hatch": (_wall_hatch, {}),
    "axes": (_axes, {}),
    "tiles": (_tiles, {}),
}


@pytest.mark.parametrize("turn", [0, 30, 45])
@pytest.mark.parametrize("name", CLEAN)
def test_an_ordinary_drawing_is_checked(read, name, turn):
    add, change = CLEAN[name]
    doc = _draw(**change)
    add(doc)
    p = read(_turned(doc, turn))
    assert len(_floor(p).openings) == 3
    assert p.check.findings == [] and p.check.status == "checked"


def _written(doc, text):
    doc.modelspace().add_linear_dim(base=(0, -900), p1=(0, 0), p2=(W, 0), angle=0, text=text, dxfattribs={"layer": "A-ANNO-DIMS"}).render()
    return doc


@pytest.mark.parametrize("gap", [" ", "\u00a0", "\u202f", "'", "’"])
def test_a_separator_of_thousands_is_read(read, gap):
    assert "dimension_differs" in _codes(read(_written(_draw(), f"9{gap}000")))
    assert read(_written(_draw(), f"8{gap}000")).check.status == "checked"


@pytest.mark.parametrize(("text", "value"), [
    ("8'100\"", (196, 25.4)), ("26' 3\"", (315, 25.4)), ("26'-3 1/2\"", (315.5, 25.4)), ("100'", (1200, 25.4)), ("9 000 mm", (9000, 1)),
    ("1 234 567", (1234567, None)), ("12 34", None), ("9 0000", None)])
def test_feet_and_inches_are_not_thousands(text, value):
    assert cd._stated(text) == value


@pytest.mark.parametrize("text", [" " * 5000 + "x", "1" + " " * 5000 + "x", "1" * 5000 + "/", "1" * 5000 + "/2\"", "1" * 5000 + " x 3 m", "1 " * 2500])
def test_a_text_of_endless_spaces_or_digits_is_read_at_once(text):
    start = time.perf_counter()
    cd._stated(text), cd._numbers(text)
    assert time.perf_counter() - start < 1  # 400 spaces took 38 s; 5000 digits are more than int() takes


@pytest.mark.parametrize("layer", ["A-CASEMENT", "LIGHTWELL", "SITE-HOUSE", "A-GRID-BLOCK", "PISOTON", "LIGHT-PARTN", "SHEETROCK", "TILED-BLOCKWORK"])
def test_a_short_harmless_word_is_a_whole_word(read, layer):
    doc = _draw()
    _line(doc, (6500, 200), (6500, 4800), layer)
    assert read(doc).check.status == "to_check"


@pytest.mark.parametrize("layer", ["TITLEBLOCK", "TITLE-BLOCK", "A-FURNITURE", "NOTES", "CAR", "COUNTER", "SECTION", "A-OVHD", "GRID-LINES"])
def test_a_line_on_a_harmless_layer_is_excused(read, layer):
    doc = _draw()
    _line(doc, (4500, 2600), (7000, 2600), layer)
    assert read(doc).check.status == "checked"


@pytest.mark.parametrize(("linetype", "close", "status"), [
    ("CENTER", True, "to_check"), ("DASHDOT", True, "to_check"), ("CENTER", False, "checked"), ("DASHDOT", False, "checked")])
def test_a_linetype_excuses_open_lines_only(read, linetype, close, status):
    doc = _draw()
    if close:
        _pline(doc, _box(6000, 2000, 6400, 2400), "0", close=True, linetype=linetype)
    else:
        _line(doc, (4500, 2600), (7000, 2600), "0", linetype=linetype)
        _line(doc, (4100, 4000), (7800, 4000), "0", linetype=linetype)  # from wall to wall
    assert read(doc).check.status == status


@pytest.mark.parametrize(("text", "status"), [
    ("LEVEL 2 LOUNGE", "to_check"), ("STREET SHOP", "to_check"), ("EQUIPMENT ROOM", "to_check"), ("EQUIPMENT", "to_check"), ("DINING", "checked"), ("KITCHEN", "to_check"),
    ("STREET LEVEL", "checked"), ("FLOOR DRAIN", "checked"), ("COFFEE TABLE", "checked")])
def test_a_second_name_in_a_room(read, text, status):
    doc = _draw()
    doc.modelspace().add_text(text, height=150, dxfattribs={"layer": "A-ANNO-TEXT"}).set_placement((1500, 1500))
    assert read(doc).check.status == status


@pytest.mark.parametrize("plan_clear", [True, False])
def test_a_title_table_in_the_sheet_frame(read, plan_clear):
    doc = _draw()
    r = 3000 if plan_clear else 1000  # closer than a sheet is drawn, it may be a building
    _pline(doc, _box(-r, -4000, 15000, 9000), "0", close=True)
    _pline(doc, _box(11000, -4000, 15000, -2000), "0", close=True)
    _line(doc, (11000, -3000), (15000, -3000), "0")
    assert read(doc).check.status == ("checked" if plan_clear else "to_check")


_BUILDING = {  # each looks like a building, whatever its layer says
    "column": lambda d, l: _pline(d, _box(6500, 2000, 6900, 2400), l, close=True),
    "free wall": lambda d, l: _pline(d, _box(6500, 1500, 6600, 3500), l, close=True),
    "short wall": lambda d, l: [_line(d, (x, 3600), (x, 4800), l) for x in (6500, 6600)],
    "single wall": lambda d, l: _line(d, (6500, 200), (6500, 4800), l),
    "annex": lambda d, l: _pline(d, _box(8000, 1000, 11000, 4000), l, close=True),
    "annex 6 m away": lambda d, l: _pline(d, _box(14000, 1000, 17000, 4000), l, close=True),
    "annex with a door": lambda d, l: [
        _pline(d, [(10000, 1000), (10000, 0), (13000, 0), (13000, 3000), (10000, 3000), (10000, 1900)], l),
        _pline(d, [(10200, 1000), (10200, 200), (12800, 200), (12800, 2800), (10200, 2800), (10200, 1900)], l)],
    "ring": lambda d, l: [_pline(d, _box(-r, -r, W + r, H + r), l, close=True) for r in (1000, 1200)],
}
_LIKE_FURNITURE = ("column", "short wall")  # a table and a shelf look the same


@pytest.mark.parametrize(("shape", "layer"), [
    (s, y) for s in _BUILDING for y in ("SITE", "GRID", "NOTES", "A-ANNO-NOTE", "FURNITURE") if y != "FURNITURE" or s not in _LIKE_FURNITURE])
def test_a_harmless_layer_does_not_excuse_a_building(read, shape, layer):
    doc = _draw()
    _BUILDING[shape](doc, layer)
    assert read(doc).check.status == "to_check"


@pytest.mark.parametrize("turn", [0, 30])
@pytest.mark.parametrize(("layer", "pts"), [
    ("FURNITURE", _box(5000, 1000, 6600, 3000)),  # a bed
    ("FURNITURE", _box(6500, 2000, 6900, 2400)),  # a side table
    ("FURNITURE", _box(5000, 200, 7000, 400)),  # a shelf along a wall
    ("SITE", _box(9000, 0, 11500, 5000)),  # a parking bay
    ("SITE", _box(-6000, -5000, 14000, 10000)),  # the plot
    ("CAR", _box(9000, 0, 10800, 4500)),
    ("A-AREA", _box(4100, 200, 7800, 4800)),
])
def test_a_harmless_shape_stays_excused(read, layer, pts, turn):
    doc = _draw()
    _pline(doc, pts, layer, close=True)
    assert read(_turned(doc, turn)).check.status == "checked"


def test_a_table_on_the_sheet_is_no_annex(read):
    doc = _draw()
    _pline(doc, _box(-3000, -7000, 20000, 9000), "NOTES", close=True)
    _pline(doc, _box(15000, -7000, 20000, -3500), "NOTES", close=True)
    assert read(doc).check.status == "checked"


_IN_THE_WAY = {
    "column": lambda d, l: _pline(d, _box(4400, 2200, 4700, 2500), l, close=True),
    "round column": lambda d, l: d.modelspace().add_circle((4550, 2400), 150, dxfattribs={"layer": l}),
    "stub wall": lambda d, l: [_line(d, (4250, y), (4950, y), l) for y in (2400, 2500)],
    "wall across": lambda d, l: [_line(d, (x, 2000), (x, 2900), l) for x in (4500, 4600)],
    "pier at the window": lambda d, l: _pline(d, _box(1500, 200, 1800, 450), l, close=True),
}


@pytest.mark.parametrize("layer", ["0", "STRUCT", "A-DOOR"])
@pytest.mark.parametrize("shape", _IN_THE_WAY)
def test_a_door_or_window_does_not_excuse_what_blocks_it(read, shape, layer):
    doc = _draw()
    _IN_THE_WAY[shape](doc, layer)
    assert read(doc).check.status == "to_check"


@pytest.mark.parametrize("add", [
    lambda d: _pline(d, _box(4100, 2000, 5000, 2040), "A-DOOR", close=True),
    lambda d: _pline(d, _box(900, 200, 2600, 400), "A-GLAZ", close=True),
    lambda d: _pline(d, _box(4100, 2000, 4400, 2900), "A-DOOR", close=True),
], ids=["leaf", "sill", "step"])
def test_the_parts_of_a_door_or_window_do_not_block_it(read, add):
    doc = _draw()
    add(doc)
    assert "drawn_not_used" not in _codes(read(doc))


def test_the_sweep_of_a_removed_door_does_not_excuse_a_column(read):
    def check(*columns):
        doc = _draw()
        for c in columns:
            _pline(doc, c, "0", close=True)
        return read(doc, edits=_ops(read(doc), "remove_opening")).check
    assert check(_box(4400, 2200, 4700, 2500)).status == "to_check"
    assert check().status == "checked"


@pytest.mark.parametrize(("wider", "found"), [(50, True), (30, True), (5, False)])
def test_an_opening_is_as_wide_as_the_gap_between_exact_jambs(read, wider, found):
    def alter(f):
        door = _inner_door(f)
        y0, (x1, y1) = door.span.start[1], door.span.end
        new = door.model_copy(update={"span": door.span.model_copy(update={"end": (x1, y1 + math.copysign(wider, y1 - y0))})})
        return {"openings": [new if o is door else o for o in f.openings]}
    assert ("opening_edge_differs" in _codes(read(_draw(), alter=alter))) is found


def test_the_steps_of_a_built_stair_are_no_arrows(read):
    doc = _draw()
    _pline(doc, _box(6500, 200, 7500, 3280), "A-FLOR-STRS", close=True)
    for n in range(1, 11):
        _line(doc, (6500, 200 + n * 280), (7500, 200 + n * 280), "A-FLOR-STRS")
    p = read(doc)
    assert _floor(p).stairs
    assert "reader_note" not in _codes(p)


def test_a_door_drawn_in_a_wall_the_user_added_is_not_excused(read):
    ops = EditsRequest.model_validate({"edits": [
        {"op": "add_wall", "id": "e1", "start": [6500, 200], "end": [6500, 4800], "thickness": 100}]}).edits
    doc = _draw()
    _pline(doc, _box(6450, 1000, 6550, 1900), "A-DOOR", close=True)
    p = read(doc, edits=ops)
    assert len(_floor(p).openings) == 4 and p.check.status == "checked"  # the reader builds it in that wall
    shut = read(doc, edits=ops, alter=lambda f: {"openings": [o for o in f.openings if o.span.start[0] != 6500]})
    assert _near(shut, "symbol_without_opening", 6500, 1450, 300)


def test_a_removed_door_does_not_excuse_the_next_one(read):
    doc = _draw()
    ops = _ops(read(doc), "remove_opening")
    _pline(doc, _box(4000, 3200, 4100, 4000), "A-DOOR", close=True)
    p = read(doc, edits=ops)
    assert [o.span.start[1] >= 3200 for o in _floor(p).openings if o.kind == "door" and o.span.start[1] > T] == [True]  # the second is built
    assert p.check.status == "checked"
    p = read(doc, edits=ops, alter=lambda f: {"openings": [o for o in f.openings if o.kind != "door"]})
    assert _near(p, "symbol_without_opening", 4050, 3600, 300)


@pytest.mark.parametrize("layer", ["0", "A-ANNO-TEXT"])
@pytest.mark.parametrize(("texts", "line", "wrong"), [
    ([("9000", 4000)], (0, W), True),
    ([("8000", 4000)], (0, W), False),
    ([("8.0", 4000)], (0, W), False),
    ([("3000", 1500), ("2000", 4000), ("3000", 6500)], (0, W), False),  # a chain of dimensions on one line
    ([("9000", 11000)], (10000, 12000), False),  # a cell of a schedule
])
def test_a_length_written_by_hand_may_speak_against_the_scale(read, layer, texts, line, wrong):
    doc = _draw()
    _line(doc, (line[0], -1000), (line[1], -1000), layer)
    for text, x in texts:
        doc.modelspace().add_text(text, height=150, dxfattribs={"layer": layer}).set_placement((x - 200, -900))
    p = read(doc)
    assert (_codes(p), p.check.status) == (({"dimension_differs"}, "to_check") if wrong else (set(), "checked"))


def _fill(doc, pts, layer):
    doc.modelspace().add_hatch(dxfattribs={"layer": layer}).paths.add_polyline_path(pts, is_closed=True)


def _steps(doc, layer):
    for n in range(12):
        _line(doc, (6000, 300 + n * 280), (7000, 300 + n * 280), layer)


_ON_THE_FLOOR = {
    "line that parts the room": (lambda d, l: _line(d, (6500, 200), (6500, 4800), l), (6500, 2500)),
    "stair": (_steps, (6500, 300)),
    "filled column": (lambda d, l: (_pline(d, _box(6000, 2000, 6400, 2400), l, close=True), _fill(d, _box(6000, 2000, 6400, 2400), l)), (6200, 2200)),
    "hatch of a column": (lambda d, l: _fill(d, _box(6000, 2000, 6400, 2400), l), (6200, 2200)),
    "solid column": (lambda d, l: d.modelspace().add_solid([(6000, 2000), (6400, 2000), (6000, 2400), (6400, 2400)], dxfattribs={"layer": l}), (6200, 2200)),
}


@pytest.mark.parametrize("turn", [0, 30])
@pytest.mark.parametrize("layer", ["FLOR", "PISO-1", "TABLE", "MOB", "CASE", "EQUIPMENT"])
@pytest.mark.parametrize("shape", _ON_THE_FLOOR)
def test_a_finish_or_furniture_layer_does_not_excuse_a_building(read, shape, layer, turn):
    add, (x, y) = _ON_THE_FLOOR[shape]
    doc = _draw()
    add(doc, layer)
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    p = read(_turned(doc, turn))
    assert p.check.status == "to_check" and _near(p, "wall_like_lines_unread", x * c - y * s, x * s + y * c), p.check.findings


def _grid(doc, layer, x1, step=300):
    for n in range(1, (x1 - 4100) // step):
        _line(doc, (4100 + n * step, 200), (4100 + n * step, 4800), layer)
    for n in range(1, 4600 // step):
        _line(doc, (4100, 200 + n * step), (x1, 200 + n * step), layer)


@pytest.mark.parametrize("turn", [0, 30])
@pytest.mark.parametrize(("layer", "add"), [
    ("FLOR", lambda d, l: _grid(d, l, 7800)),
    ("FLOR", lambda d, l: _grid(d, l, 5500)),  # rows as wide as a stair
    ("PISO", lambda d, l: [_line(d, (4100, 200 + n * 600), (7800, 200 + n * 600), l) for n in range(1, 8)]),
    ("CASE", lambda d, l: _line(d, (4100, 800), (7800, 800), l)),  # the front of a worktop from wall to wall
    ("MOB", lambda d, l: [_line(d, (x, 200), (x, 4800), l) for x in (7200, 7220)]),  # a wardrobe with its doors
    ("TABLE", lambda d, l: _pline(d, _box(5000, 1500, 6800, 2400), l, close=True)),
    ("TABLE", lambda d, l: _fill(d, _box(5000, 1500, 6800, 2400), l)),
    ("A-CLNG", lambda d, l: _line(d, (6500, 200), (6500, 4800), l)),
], ids=["tiles", "narrow tiles", "large tiles", "worktop", "wardrobe", "table", "filled table", "ceiling"])
def test_finishes_and_furniture_stay_excused(read, layer, add, turn):
    doc = _draw()
    add(doc, layer)
    p = read(_turned(doc, turn))
    assert p.check.findings == [] and p.check.status == "checked"


@pytest.mark.parametrize("layer", ["SITE", "GRID", "FLOR", "TABLE", "NOTES", "CASE"])
def test_one_line_along_the_middle_of_a_wall_is_reported(read, layer):
    def check(x0, x1, on=layer, **more):
        doc = _draw()
        _line(doc, (x0, 4900), (x1, 4900), on, **more)
        return read(doc).check
    assert [f.code for f in check(200, 7800).findings] == ["drawn_not_used"]
    assert check(-1000, 9000).status == "checked"  # an axis runs on
    assert check(200, 7800, linetype="CENTER").status == "checked"
    assert check(200, 7800, on="A-AREA").status == "checked"  # areas are measured to the middle of the walls


@pytest.mark.parametrize(("apart", "status"), [(100, "to_check"), (200, "to_check"), (400, "checked")])
def test_two_axes_are_no_wall_unless_as_near_as_its_faces(read, apart, status):
    doc = _draw()
    for x in (6000, 6000 + apart):
        _line(doc, (x, 200), (x, 4800), "0", linetype="CENTER")
    assert read(doc).check.status == status


def test_a_union_that_rounding_defeats_is_made_on_a_fine_grid(monkeypatch):
    exact = union.union_all

    def fails(shapes, grid_size=None):
        if grid_size is None:
            raise GEOSException("TopologyException: side location conflict")
        return exact(shapes, grid_size=grid_size)
    monkeypatch.setattr(union, "union_all", fails)
    assert union.unary_union(Polygon([(x, 0), (x + 2, 0), (x + 2, 2), (x, 2)]) for x in (0, 1)).area == pytest.approx(6)


def test_many_lines_on_one_spot_are_checked_in_time(read):
    doc = _draw()
    for k in range(600):  # thin boxes over each other, beside a wall
        _pline(doc, _box(2050, 300 + k * .6, 2900, 330 + k * .6), "0", close=True)
    assert read(doc).check.status != "not_checked"


FOLDED = [(4000 + 150 * (n % 2), n / 8) for n in range(9)]
IN_THE_GAP = {
    "a line on the wall face, wall layer": ("A-WALL", [(4000, 0), (4000, 1)]),
    "a line on the wall face, glass layer": ("GLASS", [(4000, 0), (4000, 1)]),
    "a line on the wall face, other layer": ("PARTITION", [(4000, 0), (4000, 1)]),
    "a folding door": ("MISC", FOLDED),
    "a solid hatch": ("MISC", None),
}


def _open_gap(span, layer=None, points=None, capped=True):
    """The drawing with an empty gap in the inner wall instead of its door, and what is drawn in it (x, share of the gap)."""
    doc = _draw(door=span)
    msp = doc.modelspace()
    at = lambda x, share: (x, span[0] + share * (span[1] - span[0]))
    for e in msp.query('LWPOLYLINE[layer=="A-DOOR"]'):
        msp.delete_entity(e)
    for e in msp.query("LINE"):
        a, b = e.dxf.start, e.dxf.end
        if a == b or not capped and a.y == b.y in span and {a.x, b.x} == {4000, 4100}:
            msp.delete_entity(e)
    if layer and points:
        msp.add_lwpolyline([at(*p) for p in points], dxfattribs={"layer": layer})
    elif layer:
        msp.add_hatch(dxfattribs={"layer": layer}).paths.add_polyline_path(
            [at(4000, 0), at(4100, 0), at(4100, 1), at(4000, 1)], is_closed=True)
    return doc


@pytest.mark.parametrize("span", [(T, 1100), (2000, 2900)], ids=["corner", "middle"])
@pytest.mark.parametrize("name", IN_THE_GAP)
def test_something_drawn_in_an_open_passage_is_doubted_there(read, name, span):
    p = read(_open_gap(span, *IN_THE_GAP[name], capped=False))
    assert [o.kind for o in _floor(p).openings if o.span.start[0] == o.span.end[0]] == ["opening"]  # still built
    assert p.check.status == "to_check" and _near(p, "drawn_in_passage", 4050, sum(span) / 2, 500)


@pytest.mark.parametrize("capped", [True, False])
@pytest.mark.parametrize("span", [(T, 1100), (2000, 2900)], ids=["corner", "middle"])
def test_an_empty_passage_or_a_floor_edge_in_it_is_checked(read, span, capped):
    for drawn in ((), ("A-FLOR-PATT", [(4000, 0), (4000, 1)]), ("THRESHOLD", [(4000, 0), (4000, 1)])):
        p = read(_open_gap(span, *drawn, capped=capped))
        assert (p.check.status, len(_floor(p).openings), len(_floor(p).rooms)) == ("checked", 3, 2), _codes(p)


def test_a_closed_stretch_beside_a_corner_passage_is_still_reported(read):
    doc = _open_gap((T, 1100))
    doc.modelspace().add_solid([(4000, T), (4100, T), (4000, 1100), (4100, 1100)], dxfattribs={"layer": "A-WALL"})
    p = read(doc)
    assert p.check.status == "to_check" and "closed_stretch_in_wall" in _codes(p)


# ---- what the check settles itself, and beside each the model that is wrong at that spot -----------------------------------
def _noted(monkeypatch, code, *lines):
    """The reader gives one more note, about these objects of the drawing."""
    real, refs = cd.check_drawing, [SourceRef(layer=e.dxf.layer, entity_handle=e.dxf.handle) for e in lines]
    note = Issue(code=code, severity="warning", message="planted", sources=refs)
    monkeypatch.setattr(reader, "check_drawing", lambda *a, issues, **k: real(*a, issues=[*issues, note], **k))


def _messages(p):
    return [f.message for f in p.check.findings]


def _doubted(p, *lines):
    """Whether a finding points at one of these objects."""
    return bool({e.dxf.handle for e in lines} & {r.entity_handle for f in p.check.findings for r in f.sources})


def _wrong(monkeypatch, alter):
    """The model of the drawing, changed after it was read; the notes stay."""
    real = reader.check_drawing
    monkeypatch.setattr(reader, "check_drawing", lambda doc, floor, **k: real(doc, floor.model_copy(update=alter(floor)), **k))


def _text(doc, text, at, layer="A-ANNO-TEXT"):
    doc.modelspace().add_text(text, height=150, dxfattribs={"layer": layer}).set_placement(at)


@pytest.mark.parametrize("alter", [_with(lambda o: {"kind": "window"}), _span(0, 400), _span(300, 300)])
def test_a_note_on_a_door_read_from_its_symbol_is_settled_by_the_same_door(read, monkeypatch, alter):
    doc = _draw()
    marks = [e for e in doc.modelspace() if e.dxf.layer == "A-DOOR"]
    _noted(monkeypatch, "opening_from_symbol", *marks)
    assert read(doc).check.status == "checked"
    _wrong(monkeypatch, alter)
    assert _doubted(read(doc), *marks)


def test_a_note_on_an_open_passage_is_settled_by_the_same_gap(read, monkeypatch):
    doc = _draw(door_layer="A-AREA")
    marks = [e for e in doc.modelspace() if e.dxf.layer == "A-WALL" and e.dxf.start.x == 4000]
    _noted(monkeypatch, "opening_from_symbol", *marks)
    passage = _with(lambda o: {"kind": "opening"})
    _wrong(monkeypatch, passage)
    assert not _doubted(read(doc), *marks)
    _wrong(monkeypatch, _with(lambda o: {"span": o.span.model_copy(update={"end": (o.span.end[0], o.span.end[1] + 400)})}, "opening"))
    assert _doubted(read(doc), *marks)


def test_a_note_on_short_lines_is_settled_only_at_the_end_of_a_wall(read, monkeypatch):
    doc = _draw()
    jambs = [e for e in doc.modelspace().query("LINE") if e.dxf.layer == "A-WALL" and (e.dxf.end - e.dxf.start).magnitude < 150]
    _noted(monkeypatch, "short_cross_pair_unexplained", *jambs)
    assert len(jambs) == 2 and read(doc).check.status == "checked"
    alone = [doc.modelspace().add_line((x, 2000), (x, 2100), dxfattribs={"layer": "A-WALL"}) for x in (5000, 5150)]
    _noted(monkeypatch, "short_cross_pair_unexplained", *alone)
    assert _doubted(read(doc), *alone)


@pytest.mark.parametrize(("closed", "x1", "settled"), [(True, 5500, True), (False, 5500, False), (True, 6800, False)])
def test_a_note_on_a_loose_wall_end_is_settled_where_it_is_drawn_closed(read, monkeypatch, closed, x1, settled):
    doc = _with_partition("A-WALL", x1=x1)  # at 6800 the outer wall stands ahead, as far away as a door is wide
    msp = doc.modelspace()
    lines = [msp[-1], msp[-2]]
    if closed:
        msp.add_line((x1, 1000), (x1, 1100), dxfattribs={"layer": "A-WALL"})
    _noted(monkeypatch, "room_outline_open", *lines)
    assert _doubted(read(doc), *lines) is not settled


def test_a_rule_between_two_names_is_no_stated_length(read):
    doc = _draw()
    _dimension(doc, (0, H + 900), (W, H + 900), f"iWALL{W * 3 // 4}=iWALL1")
    assert read(doc).check.status == "checked"
    _dimension(doc, (0, H + 1800), (W, H + 1800), "d1=9000")
    assert "dimension_differs" in _codes(read(doc))


@pytest.mark.parametrize("layer", ["A-ELEV", "A-SECT", "A-DETL"])
def test_another_view_of_the_house_is_quiet_beside_the_plan_only(read, layer):
    def draw(x):
        doc = _draw()
        for dx, dy, w in ((0, 0, 3000), (0, 100, 3000), (400, 300, 700), (400, 400, 700)):
            doc.modelspace().add_line((x + dx, 1200 + dy), (x + dx + w, 1200 + dy), dxfattribs={"layer": layer})
        _text(doc, "LAP SIDING", (x + 400, 1700))
        return doc
    assert read(draw(20000)).check.status == "checked"
    assert _codes(read(draw(4400))) & {"drawn_not_used", "wall_like_lines_unread"}


@pytest.mark.parametrize(("layer", "status"), [("E-TRAY", "checked"), ("TRAY", "to_check"), ("E-WALL", "to_check")])
def test_lines_of_a_service_sheet_are_quiet_but_not_an_unknown_layer(read, layer, status):
    doc = _draw()
    for y in (1000, 1100):
        _line(doc, (4700, y), (7000, y), layer)
    assert read(doc).check.status == status
    from_a_wall = _codes(read(_with_partition(layer, x1=7000)))  # there it may be a wall, whatever its layer says
    assert "wall_like_lines_unread" in from_a_wall


@pytest.mark.parametrize(("text", "layer", "found"), [
    ("ATELIER", "A-ANNO-TEXT", True), ("MESA", "A-ANNO-TEXT", False), ("TRAY A", "E-TRAY", False), ("TRAY A", "A-ANNO-TEXT", True)])
def test_only_a_text_that_can_name_a_room_is_a_second_room(read, text, layer, found):
    doc = _draw()
    _text(doc, text, (1500, 1200), layer)
    assert ("rooms_joined" in _codes(read(doc))) is found


# ---- symbols drawn another way ---------------------------------------------------------------------------------------------
def _framed(doc, x=4050, y=2450, turn=90, leaf=840, frame=980, layer="Openings", name="DOOR"):
    """A door block as CAD programs draw it: a frame in the middle of the wall, longer than the leaf, on a layer without a kind."""
    if name not in doc.blocks:
        b, (f, n), at = doc.blocks.new(name), (frame / 2, leaf / 2), {"layer": layer}
        for v in (-40, -15, 15, 40):
            b.add_line((-f, v), (f, v), dxfattribs=at)
        for u in (-f, f):
            b.add_line((u, -40), (u, 40), dxfattribs=at)
        b.add_line((-n, 0), (-n, -leaf), dxfattribs=at)
        b.add_arc((-n, 0), leaf, 270, 0, dxfattribs=at)
    doc.modelspace().add_blockref(name, (x, y), dxfattribs={"layer": layer, "rotation": turn})
    return doc


def _axes(doc, layer="Lines"):
    """Lines in the middle of the walls, from wall to wall through the doors and windows; the last one stops on its way."""
    for a, b in (((100, 100), (4050, 100)), ((4050, 100), (W - 100, 100)), ((100, H - 100), (4050, H - 100)), ((100, 100), (100, H - 100)),
                 ((W - 100, 100), (W - 100, H - 100)), ((4050, 100), (4050, H - 100)), ((4050, H - 100), (6500, H - 100))):
        _line(doc, a, b, layer)
    return doc


def _faces_drawn_on(doc, y0=1960, y1=2940):
    """The wall lines run on through the door, with a line across at both ends of its frame."""
    for x in (4000, 4100):
        _line(doc, (x, T), (x, H - T), "A-WALL")
    for y in (y0, y1):
        _line(doc, (4000, y), (4100, y), "A-WALL")
    return doc


def test_wall_axes_through_the_openings_are_no_glass(read):
    doc = _axes(_draw())
    assert read(doc).check.findings == []
    assert "symbol_without_opening" in _codes(read(doc, alter=_unopened))
    glass = _draw(door=None)  # on the same layer, and only as long as a window
    for x in (4030, 4070):
        _line(glass, (x, 2000), (x, 2900), "Lines")
    assert "symbol_without_opening" in _codes(read(_axes(glass)))


def test_lines_across_a_wall_at_the_frame_of_its_door_are_no_second_door(read):
    marked = _draw(door=(2030, 2870))
    doc = _framed(_faces_drawn_on(_draw(door=None)))
    p = read(marked, drawn=doc)
    assert not _codes(p) & {"closed_stretch_in_wall", "opening_size_differs", "symbol_without_opening"}, _messages(p)
    assert "symbol_without_opening" in _codes(read(marked, drawn=doc, alter=_unopened))
    bare = _faces_drawn_on(_draw(door=None))  # the same lines without a door in them
    assert "closed_stretch_in_wall" in _codes(read(_draw(door=None), drawn=bare))
    _faces_drawn_on(doc, 3400, 4300)  # and next to a door that is right
    assert _near(read(marked, drawn=doc), "closed_stretch_in_wall", 4050, 3850)


def test_a_corner_door_stands_in_the_wall_its_frame_is_drawn_in(read):
    marked = _draw(door=(270, 1110))
    doc = _framed(_faces_drawn_on(_draw(door=None), 200, 1180), y=690)
    assert not _codes(read(marked, drawn=doc)) & {"symbol_without_opening", "opening_without_symbol", "opening_place_unsure"}
    other = _framed(_draw(door=None), x=4690, y=100, turn=0)  # the frame in the outer wall
    assert "symbol_without_opening" in _codes(read(marked, drawn=other))


def test_two_window_blocks_side_by_side_are_two_windows(read):
    def draw(*spans):
        doc = _draw(window=None)
        for n, (a, b) in enumerate(spans):
            block = doc.blocks.new(f"W{n}")
            for v in (70, 90, 110, 130):
                block.add_line((a, v), (b, v), dxfattribs={"layer": "Openings"})
            doc.modelspace().add_blockref(f"W{n}", (0, 0), dxfattribs={"layer": "Openings"})
        return doc
    one = _floor(read(_draw())).openings
    window = next(o for o in one if o.kind == "window")
    span = lambda a, b: window.model_copy(update={"id": f"w{a}", "span": window.span.model_copy(update={"start": (a, 100), "end": (b, 100)})})
    model = lambda *spans: lambda f: {"openings": [*(o for o in f.openings if o.kind == "door"), *(span(*s) for s in spans)]}
    doc = draw((1000, 2000), (2011, 3000))
    found = {"symbol_without_opening", "opening_without_symbol", "opening_size_differs"}
    assert not _codes(read(doc, alter=model((1000, 2000), (2011, 3000)))) & found
    assert _codes(read(doc, alter=model((1000, 3000)))) & found
    assert _codes(read(doc, alter=model((1000, 2000)))) & found
    assert not _codes(read(draw((1000, 2000), (2000, 3000)), alter=model((1000, 3000)))) & found  # panels that touch are one


def test_glass_from_side_to_side_is_a_window_where_doors_have_a_leaf(read):
    def draw(*panes):
        doc = _hung(_draw(window_layer="A-AREA", door_layer="A-AREA"), layer="Esquadria")
        for y, a, b in panes:
            _line(doc, (a, y), (b, y), "Esquadria")
        return doc
    glass, panels = [(y, 1000, 2500) for y in (60, 90, 110, 140)], [(80, 1000, 1800), (120, 1700, 2500)]
    built = _draw()
    assert not _near(read(built, drawn=draw(*glass)), "opening_type_differs", 1750, 100)
    door = _with(lambda o: {"kind": "door"}, "window")
    assert _near(read(built, drawn=draw(*glass), alter=door), "opening_type_differs", 1750, 100)
    assert _near(read(built, drawn=draw(*panels)), "opening_type_differs", 1750, 100)  # sliding panels: door or window


def test_a_sliding_door_drawn_open_is_at_the_gap_it_fills(read):
    def draw(length):
        doc = _draw(door_layer="A-AREA")
        _pline(doc, _box(4115, 2900, 4145, 2900 + length), "Esquadria", close=True)
        return doc
    built, found = _draw(), {"symbol_without_opening", "opening_without_symbol", "drawn_not_used"}
    assert not _codes(read(built, drawn=draw(900))) & found
    assert "symbol_without_opening" in _codes(read(built, drawn=draw(900), alter=_unopened))
    assert _codes(read(built, drawn=draw(1400))) & found  # a panel that does not fill the gap


def test_overlapping_panels_are_one_sliding_door(read):
    built, doc = _draw(door=(1000, 2900), door_layer="A-AREA"), _draw(door=(1000, 2900), door_layer="A-AREA")
    for x, end, a, b in ((4000, 1000, 1000, 2000), (4100, 2900, 1900, 2900)):  # each panel on its own side, with its own jamb
        _line(doc, (x, a), (x, b), "A-DOOR")
        _line(doc, (x, end), (4050 + (x - 4050) * 0.8, end), "A-DOOR")
    found = {"symbol_without_opening", "opening_without_symbol", "opening_size_differs"}
    door = _with(lambda o: {"kind": "door"}, "opening")
    assert not _codes(read(built, drawn=doc, alter=door)) & found
    assert _codes(read(built, drawn=doc, alter=_unopened)) & found
    assert _codes(read(_draw(door=(1000, 2000)), drawn=doc)) & found  # a door over one panel only


@pytest.mark.parametrize("tag", [True, False])
def test_a_room_named_on_a_window_symbol_is_no_room_name(read, tag):
    built, doc = _draw(), _draw()
    if tag:
        doc.blocks.new("WIN-1500").add_line((0, 0), (1500, 0))
        doc.modelspace().add_blockref("WIN-1500", (1000, 100), dxfattribs={"layer": "A-GLAZ"}).add_attrib("ROOM", "BATH", (1500, -900))
    else:
        doc.modelspace().add_text("BATH", height=150, dxfattribs={"layer": "A-ANNO-TEXT"}).set_placement((1500, -900))
    assert ("room_missing" in _codes(read(built, drawn=doc))) != tag


def test_a_leaf_in_a_frame_is_narrower_than_its_gap(read):
    doc = _hung(_draw(door_layer="A-AREA"), leaf=790, y0=2060)
    assert "opening_size_differs" not in _codes(read(_draw(), drawn=doc))
    assert "opening_size_differs" in _codes(read(_draw(), drawn=doc, alter=_span(0, 60)))  # wider than the gap


def test_the_face_of_the_next_wall_is_no_glass(read):
    """A thin wall goes on where a thick one ends; its face lies in the line of the thick one's middle."""
    thick = _wall(_floor(read(_draw())), (4100, 1050), (5500, 1050), 300, "thick")
    thin = thick.model_copy(update={"id": "thin", "centreline": thick.centreline.model_copy(update={"start": (5500, 1100), "end": (W - T, 1100)}),
                                    "thickness": thick.thickness.model_copy(update={"value": 100})})
    doc = _draw()
    for y, a, b in ((900, 4100, 5500), (1200, 4100, 5500), (1050, 5400, W - T), (1150, 5500, W - T)):
        _line(doc, (a, y), (b, y), "A-WALL")
    walls = lambda f: {"walls": [*f.walls, thick, thin]}
    assert "symbol_without_opening" not in _codes(read(_draw(), drawn=doc, alter=walls))
    _line(doc, (4400, 1050), (5300, 1050), "A-WALL")
    _line(doc, (4400, 1100), (5300, 1100), "A-WALL")
    assert _near(read(_draw(), drawn=doc, alter=walls), "symbol_without_opening", 4850, 1075)


# ---- openings that the drawing shows as another thing, and beside each its right twin ----------------------------------------
@pytest.mark.parametrize("span", [(1000, 1600), (1000, 1900), (1000, 3400)])
@pytest.mark.parametrize("layer", ["A-WALL", "FLOOR FINISH"])
def test_a_passage_invented_in_a_solid_wall_is_found(read, monkeypatch, span, layer):
    solid = _draw(door=None)
    for e in solid.modelspace().query('LINE[layer=="A-WALL"]'):
        e.dxf.layer = layer
    real = cd.check_drawing
    monkeypatch.setattr(cd, "check_drawing", lambda *a, wall_layers, **k: real(*a, wall_layers={layer}, **k))
    p = read(_open_gap(span), drawn=solid)
    assert p.check.status == "to_check" and _near(p, "drawn_in_passage", 4050, sum(span) / 2, 500)


def _windows(*spans, layer="A-GLAZ", mullions=(), once=False):
    """The drawing with these windows in one gap of the south wall: two lines of glass and a line across at each end."""
    doc = _draw(window=(spans[0][0], spans[-1][1]), window_layer="A-AREA")
    for a, b in spans:
        for y in (50, 150):
            _line(doc, (a, y), (b, y), layer)
        for x in (b,) if once and a != spans[0][0] else (a, b):
            _line(doc, (x, 0), (x, T), layer)
    for x in mullions:
        _line(doc, (x, 0), (x, T), layer)
    return doc


def _as_windows(*spans):
    def alter(f):
        w = next(o for o in f.openings if o.kind != "door")
        return {"openings": [*(o for o in f.openings if o.kind == "door"), *(w.model_copy(update={
            "id": f"w{a}", "kind": "window", "width": w.width.model_copy(update={"value": float(b - a)}),
            "span": w.span.model_copy(update={"start": (a, T / 2), "end": (b, T / 2)})}) for a, b in spans)]}
    return alter


FAULTY = {"symbol_without_opening", "opening_without_symbol", "opening_size_differs", "opening_type_differs"}


@pytest.mark.parametrize("once", [False, True], ids=["two ends", "one line left of two"])
@pytest.mark.parametrize("layer", ["A-GLAZ", "0"])
def test_two_windows_in_one_gap_are_not_one(read, layer, once):
    two = (1000, 2200), (2200, 3400)
    built = _draw(window=(1000, 3400))
    assert _codes(read(built, drawn=_windows(*two, layer=layer, once=once), alter=_as_windows((1000, 3400)))) & FAULTY
    assert not _codes(read(built, drawn=_windows(*two, layer=layer, once=once), alter=_as_windows(*two))) & FAULTY
    one = _windows((1000, 3300), layer=layer, mullions=(2150,))  # one line is a bar of one window, not the ends of two
    assert not _codes(read(built, drawn=one, alter=_as_windows((1000, 3300)))) & FAULTY


def test_two_doors_in_one_gap_are_not_one(read):
    def draw():
        doc = _draw(door=(2000, 3800), door_layer="A-AREA")
        return _hung(_hung(doc, layer="0"), layer="0", y0=2900)
    built = _draw(door=(2000, 3800))
    assert _codes(read(built, drawn=draw())) & FAULTY


@pytest.mark.parametrize("glass", [True, False])
@pytest.mark.parametrize("leaves", [1, 2])
def test_a_window_that_swings_is_no_door(read, leaves, glass):
    doc = _draw(door=(2000, 3200), door_layer="A-AREA")
    if glass:
        _line(doc, (4050, 2000), (4050, 3200), "A-GLAZ")
    msp, r = doc.modelspace(), 1200 / leaves
    msp.add_arc((4100, 2000), r, 0, 90, dxfattribs={"layer": "A-GLAZ"})
    _line(doc, (4100, 2000), (4100 + r, 2000), "A-GLAZ")
    if leaves == 2:
        msp.add_arc((4100, 3200), r, 270, 360, dxfattribs={"layer": "A-GLAZ"})
        _line(doc, (4100, 3200), (4100 + r, 3200), "A-GLAZ")
    wrong = read(_draw(door=(2000, 3200)), drawn=doc)
    assert _near(wrong, "opening_type_differs", 4050, 2600) is glass  # without it, a door on the layer of the windows
    if not glass:
        return
    right = read(_draw(door=(2000, 3200)), drawn=doc, alter=_with(lambda o: {"kind": "window", "swing": None}))
    assert not _codes(right) & FAULTY


@pytest.mark.parametrize(("width", "layer", "apart", "found"), [
    (2500, "0", 50, True), (2500, "A-GLAZ", 50, False), (1500, "0", 50, False), (2500, "0", 100, False)])
def test_a_wide_thin_panel_on_a_layer_without_a_name_may_be_a_garage_door(read, width, layer, apart, found):
    doc = _draw(window=(1000, 1000 + width), window_layer="A-AREA")
    for y in (100 - apart / 2, 100 + apart / 2):
        _line(doc, (1000, y), (1000 + width, y), layer)
    p = read(_draw(window=(1000, 1000 + width)), drawn=doc)
    assert _near(p, "opening_type_differs", 1000 + width / 2, 100) is found


@pytest.mark.parametrize(("layer", "parts", "found"), [
    ("ROOMS", ((220, 4000), (4000, 7780)), True),
    ("A-AREA", ((220, 3950), (4050, 7780)), True),  # each a little off the wall that is not there
    ("A-AREA", ((220, 7780),), False),
    ("A-AREA", ((220, 4000), (4000, 6000)), False),  # they do not fill the room
    ("CARPET", ((220, 4000), (4000, 7780)), False),
    ("A-CLNG", ((220, 4000), (4000, 7780)), False),
])
def test_two_outlined_rooms_without_a_wall_between_them_are_doubted(read, layer, parts, found):
    doc = _draw(inner=False, door=None, labels=("LIVING", ""))
    for a, b in parts:
        _pline(doc, _box(a, 220, b, 4780), layer, close=True)
    p = read(doc)
    assert len(_floor(p).rooms) == 1
    assert ("rooms_joined" in _codes(p)) is found and (p.check.status == "to_check") is found


def _in_unit(insunits, k, dims=(), stair=False, **change):
    """The drawing in a unit of 1 / k mm under a header that names `insunits`, with these numbers as its dimensions."""
    doc = _draw(k=k, dims=False, **change)
    doc.header["$INSUNITS"] = insunits
    if stair:
        for i in range(10):
            _line(doc, (500 * k, (500 + 275 * i) * k), (1500 * k, (500 + 275 * i) * k), "STAIRS")
        for x in (500, 1500):
            _line(doc, (x * k, 500 * k), (x * k, 2975 * k), "STAIRS")
    for (a, b, angle), text in zip((((0, H), (W, H), 0), ((W, 0), (W, H), 90)), dims):
        a, b = [(x * k, y * k) for x, y in (a, b)]
        doc.modelspace().add_linear_dim(base=(b[0] + 800 * k, b[1] + 800 * k), p1=a, p2=b, angle=angle, text=text,
                                        dxfattribs={"layer": "A-ANNO-DIMS"}).render()
    return doc


@pytest.mark.parametrize(("dims", "codes"), [
    (("8", "5"), set()),
    ((), {"scale_not_proven"}),
    (("12", "7.5"), {"dimension_differs", "scale_not_proven"}),
])
def test_a_corrected_unit_is_doubted_unless_the_dimensions_agree(read, dims, codes):
    p = read(_in_unit(4, 1 / 1000, dims, stair=True))  # metres under a header that says millimetres
    assert "units_corrected" in {i.code for i in p.issues}
    assert _codes(p) - {"drawn_not_used"} == codes  # the treads that gave the unit are no stair of the model


@pytest.mark.parametrize(("insunits", "k", "dims", "door", "right"), [
    (6, 0.6 / 304.8, ("15.75", "9.84"), (2000, 3500), False),  # feet read as metres: a door of 0.9 m becomes 3 m
    (5, 1.5 / 25.4, ("472.4", "295.3"), (2000, 2600), False),  # inches read as centimetres: it becomes 0.35 m
    (6, 1 / 1000, ("8", "5"), (2000, 2900), True),
    (5, 1 / 10, ("800", "500"), (2000, 2900), True),
])
def test_numbers_that_repeat_a_wrong_unit_do_not_prove_it(read, insunits, k, dims, door, right):
    p = read(_in_unit(insunits, k, dims, door=door))
    assert ("scale_not_proven" in _codes(p)) is not right and (p.check.status == "checked") is right


def _half_turns(doc):
    for i in range(400):
        doc.modelspace().add_arc((2000 + i / 50, T), 900, 0, 180, dxfattribs={"layer": "A-DOOR"})
        _line(doc, (2000, T), (1100, T + i / 50), "A-DOOR")


def _tangle(doc):
    for i in range(600):
        _line(doc, (i * 13 % 7000 + 300, 300), (i * 29 % 7000 + 300, 4700), "FURNITURE")


@pytest.mark.parametrize("draw", [_half_turns, _tangle])
def test_a_crowded_spot_does_not_break_the_time_budget(read, monkeypatch, draw):
    doc, spent, real = _draw(), [], cd.check_drawing

    def timed(*a, **k):
        start = time.perf_counter()
        out = real(*a, **k, limits=replace(CHECK, max_seconds=1.0))
        spent.append(time.perf_counter() - start)
        return out
    draw(doc)
    monkeypatch.setattr(reader, "check_drawing", timed)
    assert read(doc).check.status != "checked"
    assert max(spent) < 5  # one step that nothing can stop may still run on for a moment


# ---- a partition with a doorway on a layer of things or notes --------------------------------------------------------
@pytest.mark.parametrize(("layer", "pieces", "faces"), [
    ("A-FURN", [(200, 2000), (3300, 4800)], 2),
    ("KITCHEN", [(200, 700), (700, 1300), (1300, 2000), (3000, 3600), (3600, 4200), (4200, 4800)], 2),
    ("NOTES", [(200, 700), (700, 1300), (1300, 2000), (3000, 3600), (3600, 4200), (4200, 4800)], 2),
    ("A-FURN", [(200, 2000), (2900, 4800)], 1),
    ("NOTES", [(200, 2000), (2900, 4800)], 1),
])
def test_a_partition_drawn_in_pieces_is_still_a_partition(read, layer, pieces, faces):
    doc = _draw(labels=("", "BEDROOM"))
    for x in (2000, 2100)[:faces]:
        for a, b in pieces:
            _line(doc, (x, a), (x, b), layer)
    p = read(doc)
    assert p.check.status == "to_check" and _near(p, "wall_like_lines_unread", 2050, 2500, 2700), p.check.findings


def test_things_in_line_on_both_sides_of_a_wall_are_no_partition(read):
    doc = _draw()
    for x in (3000, 4300):  # a shelf at each side of the inner wall, their faces in line
        for y in (400, 520):
            _line(doc, (x, y), (x + 800, y), "A-FURN")
    assert read(doc).check.status == "checked"


# ---- stairs ----------------------------------------------------------------------------------------------------------
def _stair(steps=16, tip=None, text=None, turned=False):
    doc = _draw(door=(4000, 4800), window=(500, 1500), labels=("", "BEDROOM"))
    m, (x, y, w, n) = doc.modelspace(), (300, 300, 900, 4480)
    m.add_lwpolyline([(x, y), (x + w, y), (x + w, y + n), (x, y + n)], close=True, dxfattribs={"layer": "A-FLOR-STRS"})
    a, b = (x + w / 2, y + 100), (x + w / 2, y + n - 100)
    m.add_line(*((b, a) if turned else (a, b)), dxfattribs={"layer": "A-FLOR-STRS"})
    for i in range(1, steps):
        _line(doc, (x, y + n / steps * i), (x + w, y + n / steps * i), "A-FLOR-STRS-TRED")
    if tip:
        end, back = (b, -150) if tip == "top" else (a, 150)
        for side in (80, -80):
            _line(doc, end, (end[0] + side, end[1] + back), "A-FLOR-IDEN")
    if text:
        m.add_text(text, height=120, dxfattribs={"layer": "A-FLOR-IDEN"}).set_placement((x + 100, y + n / 2))
    return doc


@pytest.mark.parametrize(("change", "code"), [
    ({}, None), ({"steps": 15}, None), ({"steps": 0}, None), ({"tip": "top"}, None), ({"tip": "top", "text": "UP"}, None),
    ({"tip": "bottom", "text": "DN"}, None),  # drawn from the floor above
    ({"tip": "bottom", "text": "UP / DN"}, None),  # says nothing certain
    ({"steps": 5}, "stair_steps_differ"), ({"steps": 12}, "stair_steps_differ"), ({"steps": 20}, "stair_steps_differ"), ({"steps": 30}, "stair_steps_differ"),
    ({"tip": "bottom"}, "stair_direction_differs"), ({"tip": "top", "turned": True}, "stair_direction_differs"),
    ({"tip": "top", "text": "DOWN"}, "stair_direction_differs"),
])
def test_a_stair_has_the_drawn_steps_and_climbs_the_drawn_way(read, change, code):
    p = read(_stair(**change))
    assert _floor(p).stairs[0].riser_count == 17
    assert {c for c in _codes(p) if c.startswith("stair")} == ({code} if code else set()), p.check.findings
    assert p.check.status == ("to_check" if code else "checked"), p.check.findings


@pytest.mark.parametrize("box", [(300, 300, 2100, 4780), (1300, 300, 2200, 4780), (300, 300, 750, 4780)])
def test_a_stair_stands_where_it_is_drawn(read, box):
    p = read(_stair(), alter=lambda f: {"stairs": [f.stairs[0].model_copy(update={"polygon": _box(*box)})]})
    assert "stair_not_drawn" in _codes(p)


# ---- the ways in and out ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("turn", [0, 30])
@pytest.mark.parametrize(("change", "code", "words"), [
    ({"front": None}, "no_door_outside", "entrance"),
    ({"door": None}, "rooms_without_door", "between Kitchen and"),
    ({"door": None, "front": None}, "rooms_without_door", "No door is drawn in this plan"),
])
def test_a_door_the_drawing_leaves_out_is_asked_about(read, change, code, words, turn):
    p = read(_turned(_draw(**change), turn))
    assert [f.code for f in p.check.findings] == [code] and words.lower() in p.check.findings[0].message.lower()
    assert len(_floor(p).openings) == 3 - len(change)  # and none is made up


def test_a_door_that_leads_nowhere_is_not_called_missing(read):
    doc = _draw(inner=False, front=None)
    msp = doc.modelspace()
    for lo, hi in ((1000, 1700), (2600, 2900)):  # a screen that stands free in the room, with a door in it
        msp.add_lwpolyline(_box(2000, lo, 2100, hi), close=True, dxfattribs={"layer": "A-WALL"})
    msp.add_lwpolyline(_box(2000, 1700, 2100, 2600), close=True, dxfattribs={"layer": "A-DOOR"})
    p = read(doc)
    assert sorted(o.kind for o in _floor(p).openings) == ["door", "window"]
    assert [f.message for f in p.check.findings if f.code == "rooms_without_door"] == ["No door in this plan leads into a room."]


@pytest.mark.parametrize("turn", [0, 30])
@pytest.mark.parametrize(("front", "found"), [((6700, 7600), True), ((5600, 7600), False)])
def test_a_gap_that_leads_outside_is_asked_about_unless_it_is_too_wide_for_a_door(read, front, found, turn):
    doc = _draw(front=front)
    doc.modelspace().delete_entity(doc.modelspace().query('LWPOLYLINE[layer=="A-DOOR-FRNT"]').first)
    p = read(_turned(doc, turn))
    assert sorted(o.kind for o in _floor(p).openings) == ["door", "opening", "window"]
    asked = [f for f in p.check.findings if f.code == "gap_to_outside"]
    assert len(asked) == found and all(f.sources for f in asked)


def test_a_door_the_user_took_away_is_not_a_door_left_out(read):
    doc = _draw()
    p = read(doc, edits=_ops(read(doc), "remove_opening"))
    assert _inner_door(_floor(p)).span.start[1] < T and p.check.findings == []


@pytest.mark.parametrize("kind", ["door", "window"])
def test_a_note_beside_the_end_of_a_wide_opening_belongs_to_it(read, kind):
    doc = _draw(door=(1000, 4000), door_layer="A-GLAZ" if kind == "window" else "A-DOOR")
    doc.modelspace().add_text("SLIDING DOOR", height=100, dxfattribs={"layer": "A-ANNO-TEXT"}).set_placement((4200, 3800))
    assert ("opening_note_differs" in _codes(read(doc))) is (kind == "window")


def _slides(msp, *spans):
    """A sliding door in each stretch of the front wall, every one a block of its own."""
    for lo, hi in spans:
        b = msp.doc.blocks.new(f"SL{lo}")
        for x0, y0, x1, y1 in ((lo, 60, (lo + hi) / 2 + 25, 100), ((lo + hi) / 2 - 25, 100, hi, 140)):
            b.add_lwpolyline(_box(x0, y0, x1, y1), close=True)
        msp.add_blockref(b.name, (0, 0), dxfattribs={"layer": "A-DOOR-FRNT"})


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("turn", [0, 30])
def test_two_sliding_doors_in_one_gap_built_as_one_are_reported(read, turn, nested):
    doc = _draw(front=(4400, 7200))
    doc.modelspace().delete_entity(doc.modelspace().query('LWPOLYLINE[layer=="A-DOOR-FRNT"]').first)
    pair = doc.blocks.new("PAIR") if nested else doc.modelspace()
    _slides(pair, (4400, 5800), (5800, 7200))
    if nested:
        doc.modelspace().add_blockref("PAIR", (0, 0), dxfattribs={"layer": "A-DOOR-FRNT"})
    doc = _turned(doc, turn)
    p = read(doc)
    assert [o.kind for o in _floor(p).openings].count("door") == 3 and p.check.findings == []

    def one(f):
        a, b = [o for o in f.openings if "A-DOOR-FRNT" in {s.layer for s in o.sources}]
        ends = max(((p, q) for p in (a.span.start, a.span.end) for q in (b.span.start, b.span.end)), key=lambda x: math.dist(*x))
        return {"openings": [a.model_copy(update={"span": a.span.model_copy(update={"start": ends[0], "end": ends[1]})}),
                             *(o for o in f.openings if o not in (a, b))]}
    assert read(doc, alter=one).check.status == "to_check"
