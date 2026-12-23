"""A door or window marker that does not fit its wall is built at its best reading and named in a warning; it never
stops the drawing. Each case is a house whose bottom wall has the fault, compared with the same house drawn right:
the opening's exact place, every other wall and opening unchanged, and a GLB that matches the model."""

import itertools
import math
import random

import ezdxf
import pytest
from test_openings import Drawing, _codes, _floor

from api.engine import check
from api.engine.adapters.dxf.reader import read_dxf
from api.engine.edits import EditsRequest
from api.engine.exporters.glb import build_scene, export_glb

DOOR = [("A-DOOR", (2000, 0, 2900, 200))]
GAP = [(2000, 2900)]


def _house(tmp_path, gaps, markers, *, name, outer=None, inner=None, extra=(), turn=0.0, flip=False):
    """A 6 x 5 m house, 200 mm walls, a window in the top wall and a door in the left one. `gaps` break both faces of
    the bottom wall unless `outer`/`inner` give the pieces of one; `turn` (degrees) turns the whole drawing;
    `flip` draws the same entities in the opposite order."""
    todo = []
    d, (c, s) = Drawing(), (math.cos(math.radians(turn)), math.sin(math.radians(turn)))
    at = lambda x, y: (x * c - y * s, x * s + y * c)
    line = lambda x0, y0, x1, y1: todo.append(
        lambda: d.msp.add_line(at(x0, y0), at(x1, y1), dxfattribs={"layer": "A-WALL"}))

    def marker(layer, rect):
        if len(rect) == 4:
            x0, y0, x1, y1 = rect
            rect = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
        todo.append(lambda: d.msp.add_lwpolyline([at(*p) for p in rect], close=True, dxfattribs={"layer": layer}))

    for y, x0, x1 in ((5000, 0, 6000), (4800, 200, 5800)):  # top, with a window gap
        line(x0, y, 2000, y)
        line(3000, y, x1, y)
    for x, y0, y1 in ((0, 0, 5000), (200, 200, 4800)):  # left, with a door gap
        line(x, y0, x, 2000)
        line(x, 2900, x, y1)
    line(6000, 0, 6000, 5000)
    line(5800, 200, 5800, 4800)
    marker("A-GLAZ", (2000, 4800, 3000, 5000))
    marker("A-DOOR", (0, 2000, 200, 2900))
    cuts = [v for g in gaps for v in g]
    for y, x0, x1, own in ((0, 0, 6000, outer), (200, 200, 5800, inner)):
        ends = [x0, *cuts, x1]
        for piece in own or [(a, y, b, y) for a, b in zip(ends[::2], ends[1::2], strict=True)]:
            line(*piece)
    for piece in extra:
        line(*piece)
    for layer, rect in markers:
        marker(layer, rect)
    for draw in todo[::-1] if flip else todo:
        draw()
    return d.save(tmp_path, f"{name}.dxf")


def _read(path, edits=(), **kw):
    ops = EditsRequest.model_validate({"edits": list(edits)}).edits
    return read_dxf(path, 2700, ceiling_height=2700, **({"edits": ops} if edits else {}), **kw)


def _flat(o):
    return (o.kind, *(round(v, 3) for p in (o.span.start, o.span.end) for v in p))


def _bottom(p):
    return sorted(_flat(o) for o in _floor(p).openings if o.span.start[1] < 300 and o.span.end[1] < 300)


def _rest(p):
    """Everything about the walls and openings but the bottom wall's openings, and without ids and source lists."""
    f = _floor(p)
    walls = sorted((w.centreline.start, w.centreline.end, w.thickness.value, w.thickness.source, w.height.value) for w in f.walls)
    others = sorted((*_flat(o), o.width.value, o.width.source, o.height.value, o.sill_height.value,
                     o.sources[0].entity_handle) for o in f.openings if not _flat(o) in _bottom(p))
    return walls, others, sorted(sorted(r.polygon) for r in f.rooms)


def _no_difference(p):
    assert check.check_glb(p, export_glb(build_scene(p))) == []


PENTAGON = ((2000, 0), (2450, 0), (2900, 0), (2900, 200), (2000, 200))
SPAN = [("door", 2000, 100, 2900, 100)]
CASES = {
    # code: (the faulty drawing, the same drawing done right, the opening(s) of the bottom wall)
    "opening_marker_mismatch": (
        {"gaps": GAP, "markers": [("A-DOOR", (2050, 20, 2850, 180))]}, {"gaps": GAP, "markers": DOOR}, SPAN),
    "opening_marker_without_gap": (
        {"gaps": [], "markers": [("A-DOOR", (2000, 50, 2900, 250))]}, {"gaps": GAP, "markers": DOOR}, SPAN),
    "opening_spans_multiple_gaps": (
        {"gaps": [(2000, 2900), (3500, 4100)], "markers": [("A-GLAZ", (2000, 0, 4100, 200))]},
        {"gaps": [(2000, 2900), (3500, 4100)], "markers": [("A-GLAZ", (2000, 0, 2900, 200)), ("A-GLAZ", (3500, 0, 4100, 200))]},
        [("window", 2000, 100, 2900, 100), ("window", 3500, 100, 4100, 100)]),
    "multiple_opening_markers": (
        {"gaps": [(2000, 4400)], "markers": [*DOOR, ("A-GLAZ", (3500, 0, 4400, 200))]},
        {"gaps": [(2000, 2900), (3500, 4400)], "markers": [*DOOR, ("A-GLAZ", (3500, 0, 4400, 200))]},
        [("door", 2000, 100, 2900, 100), ("window", 3500, 100, 4400, 100)]),
    "partial_wall_gap": (
        {"gaps": GAP, "markers": DOOR, "inner": [(200, 200, 5800, 200)]}, {"gaps": GAP, "markers": DOOR}, SPAN),
    "gap_closed_by_jamb_pair": (
        {"gaps": [(2000, 2500)], "markers": [], "extra": [(2000, 0, 2000, 200), (2500, 0, 2500, 200)]},
        {"gaps": [(2000, 2500)], "markers": [("A-GLAZ", (2000, 0, 2500, 200))]},
        [("opening", 2000, 100, 2500, 100)]),  # nothing says it is a window
    "opening_marker_outside_wall": (
        {"gaps": GAP, "markers": [("A-DOOR", (2000, -250, 2900, -50))]}, {"gaps": GAP, "markers": DOOR}, SPAN),
    "invalid_opening_marker": (
        {"gaps": GAP, "markers": [("A-DOOR", PENTAGON)]}, {"gaps": GAP, "markers": DOOR}, SPAN),
}


@pytest.mark.parametrize("code", CASES)
def test_the_faulty_marker_is_built_and_the_rest_is_unchanged(tmp_path, code):
    bad, good, spans = CASES[code]
    p, clean = _read(_house(tmp_path, name="bad", **bad)), _read(_house(tmp_path, name="good", **good))
    assert _codes(p, "warning")[code] >= 1 and not _codes(p, "blocking") and code not in _codes(clean)
    assert _bottom(p) == spans
    # an unmarked gap is a passage; its marker says window
    assert _bottom(clean) == [("window" if k == "opening" else k, *at) for k, *at in spans]
    assert _rest(p) == _rest(clean)
    assert {o.width.source for o in _floor(p).openings if _flat(o) in spans} <= {"inferred", "source_extracted"}
    if code not in ("partial_wall_gap", "multiple_opening_markers"):  # there the marker fits the opening exactly
        assert {o.width.source for o in _floor(p).openings if _flat(o) in spans} == {"inferred"}
    _no_difference(p)


@pytest.mark.parametrize("code", CASES)
def test_the_same_on_a_turned_house(tmp_path, code):
    bad, _, spans = CASES[code]
    p = _read(_house(tmp_path, name="bad", turn=30, **bad))
    assert code in _codes(p, "warning") and not _codes(p, "blocking")
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    back = lambda q: (q[0] * c + q[1] * s, -q[0] * s + q[1] * c)
    got = sorted((o.kind, *sorted(back(q)[0] for q in (o.span.start, o.span.end)))
                 for o in _floor(p).openings if max(back(o.span.start)[1], back(o.span.end)[1]) < 300)
    assert [g[0] for g in got] == [x[0] for x in spans]
    for g, x in zip(got, spans, strict=True):
        assert g[1:] == pytest.approx((x[1], x[3]), abs=0.5)
    assert len(_floor(p).walls) == 4 and len(_floor(p).openings) == 2 + len(spans)
    _no_difference(p)


@pytest.mark.parametrize("turn", [0, 30])
def test_jambs_of_a_marked_gap_are_no_wall_on_a_turned_house_either(tmp_path, turn):
    drawn = {**CASES["gap_closed_by_jamb_pair"][0], "markers": [("A-GLAZ", (2000, 0, 2500, 200))]}
    p = _read(_house(tmp_path, name="jambs", turn=turn, **drawn))
    assert len(_floor(p).walls) == 4 and len(_floor(p).openings) == 3
    assert not {"gap_closed_by_jamb_pair", "short_cross_pair_unexplained"} & set(_codes(p)) and not _codes(p, "blocking")
    assert {o.width.source for o in _floor(p).openings} == {"source_extracted"}


@pytest.mark.parametrize("turn", [0, 30])
def test_a_line_drawn_between_the_jambs_of_a_gap_leaves_the_opening(tmp_path, turn):
    drawn = {**CASES["gap_closed_by_jamb_pair"][0], "markers": [("A-GLAZ", (2000, 0, 2500, 200))]}
    drawn["extra"] = [*drawn["extra"], (2100, 100, 2400, 100)]
    p = _read(_house(tmp_path, name="jambs", turn=turn, **drawn))
    assert len(_floor(p).walls) == 4 and sorted(o.kind for o in _floor(p).openings) == ["door", "window", "window"]


def test_walls_of_two_thicknesses_beside_a_gap(tmp_path):
    # right of the gap the wall is 150 mm; the marker is drawn 150 mm deep, so that piece carries the door
    step = [(200, 200, 2000, 200), (2900, 150, 5800, 150), (5800, 150, 5800, 200)]
    p = _read(_house(tmp_path, GAP, [("A-DOOR", (2000, 0, 2900, 150))], name="bad", inner=step))
    clean = _read(_house(tmp_path, GAP, [], name="good", inner=step))
    assert "opening_host_mismatch" in _codes(p, "warning") and not _codes(p, "blocking")
    assert _bottom(p) == [("door", 2000, 75, 2900, 75)]
    (door,) = [o for o in _floor(p).openings if _flat(o) in _bottom(p)]
    assert next(w for w in _floor(p).walls if w.id == door.wall_id).thickness.value == 150
    assert _rest(p)[1] == _rest(clean)[1]
    far = lambda q: [w for w in _rest(q)[0] if w[1][1] > 300]
    assert far(p) == far(clean) and len(far(p)) == 3
    _no_difference(p)


def test_a_door_taller_than_the_wall_is_built_to_its_top(tmp_path):
    path = _house(tmp_path, GAP, DOOR, name="tall")
    p, clean = _read(path, door_height=3000), _read(path)
    assert "opening_exceeds_wall_height" in _codes(p, "warning") and not _codes(p, "blocking")
    assert _bottom(p) == SPAN and _rest(p)[0] == _rest(clean)[0]
    assert {(o.height.value, o.height.source, o.sill_height.value) for o in _floor(p).openings if o.kind == "door"} == {
        (2700, "inferred", 0)}
    _no_difference(p)


def test_a_marker_over_a_corner_makes_no_opening_and_says_so(tmp_path):
    p = _read(_house(tmp_path, [], [("A-GLAZ", (0, 0, 200, 200))], name="corner"))
    clean = _read(_house(tmp_path, [], [], name="none"))
    assert "opening_marker_without_gap" in _codes(p, "warning") and not _codes(p, "blocking")
    assert _bottom(p) == [] and _rest(p) == _rest(clean)


@pytest.mark.parametrize("code", ["opening_marker_mismatch", "opening_marker_without_gap", "opening_marker_outside_wall",
                                  "opening_spans_multiple_gaps", "partial_wall_gap"])
@pytest.mark.parametrize("turn", [0, 30])
def test_an_assumed_opening_can_be_removed_and_resized(tmp_path, code, turn):
    bad, _, spans = CASES[code]
    path = _house(tmp_path, name="bad", turn=turn, **bad)
    p = _read(path)
    n, walls = len(_floor(p).openings), len(_floor(p).walls)
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    along = lambda q: q[0] * c + q[1] * s
    o = next(o for o in _floor(p).openings if o.kind == spans[0][0] and -s * o.span.start[0] + c * o.span.start[1] < 300
             and min(along(o.span.start), along(o.span.end)) == pytest.approx(2000, abs=1)
             and max(along(o.span.start), along(o.span.end)) == pytest.approx(2900, abs=1))
    ref = {"kind": o.kind, "start": o.span.start, "end": o.span.end, "handles": [x.entity_handle for x in o.sources]}
    gone = _read(path, [{"op": "remove_opening", "id": "e1", "target": ref}])
    assert (len(_floor(gone).openings), len(_floor(gone).walls)) == (n - 1, walls) and not _codes(gone, "blocking")
    assert not {"unmarked_wall_gap", "unmarked_gap_bridged"} & set(_codes(gone))
    a, b = o.span.start, o.span.end
    new = [[a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t] for t in (0.25, 0.75)]
    q = _read(path, [{"op": "set_opening", "id": "e2", "target": ref, "kind": o.kind, "start": new[0], "end": new[1]}])
    (got,) = [x for x in _floor(q).openings if x.sources[0].entity_handle == "e2"]
    assert got.width.value == pytest.approx(450, abs=0.5) and math.dist(got.span.start, new[0]) < 0.5
    assert (len(_floor(q).openings), len(_floor(q).walls)) == (n, walls) and not _codes(q, "blocking")
    _no_difference(q)


# --- reviewed defects: each one on the house as drawn and turned 30 degrees --------------------


def _jambs(a, b, how="whole"):
    """The two jamb lines of a gap, each drawn in the pieces `how` names."""
    pieces = {"none": (), "whole": ((0, 200),), "split": ((0, 100), (100, 200)), "overlapping": ((0, 120), (80, 200))}[how]
    return [(x, y0, x, y1) for x in (a, b) for y0, y1 in pieces]


def _plan(p, turn):
    """Every opening as (kind, x0, y0, x1, y1) in the frame of the house, whole mm."""
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    back = lambda q: (round(q[0] * c + q[1] * s), round(-q[0] * s + q[1] * c))
    return sorted((o.kind, *(v for q in sorted((back(o.span.start), back(o.span.end))) for v in q)) for o in _floor(p).openings)


def _low(p, turn):
    return [(k, x0, x1) for k, x0, y0, x1, y1 in _plan(p, turn) if y0 == y1 == 100]


def _named(p):
    return {r.entity_handle for i in p.issues for r in i.sources}


def _target(o):
    return {"kind": o.kind, "start": o.span.start, "end": o.span.end, "handles": [x.entity_handle for x in o.sources]}


turned = pytest.mark.parametrize("turn", [0, 30])


@turned
@pytest.mark.parametrize("how", ["split", "overlapping"])
@pytest.mark.parametrize("marked", [False, True])
def test_jambs_drawn_in_pieces_are_the_sides_of_the_opening(tmp_path, turn, how, marked):
    p = _read(_house(tmp_path, [(2000, 2500)], [("A-GLAZ", (2000, 0, 2500, 200))] if marked else [], name="split",
                     extra=_jambs(2000, 2500, how), turn=turn))
    assert _low(p, turn) == [("window" if marked else "opening", 2000, 2500)] and len(_floor(p).walls) == 4
    (o,) = [o for o in _floor(p).openings if o.width.value == pytest.approx(500, abs=0.5)]
    assert o.width.source == ("source_extracted" if marked else "inferred")


@turned
def test_jambs_are_no_wall_faces_to_cut(tmp_path, turn):
    p = _read(_house(tmp_path, [(2000, 2500)], [("A-GLAZ", (2000, 20, 2500, 180))], name="inset",
                     extra=_jambs(2000, 2500), turn=turn))
    assert _low(p, turn) == [("window", 2000, 2500)] and len(_floor(p).walls) == 4
    assert "opening_cut_into_wall" not in _codes(p) and "opening_marker_mismatch" in _codes(p, "warning")


@turned
def test_a_marker_that_is_not_built_is_always_named(tmp_path, turn):
    p = _read(_house(tmp_path, [(400, 700), (1000, 1500)], [
        ("A-DOOR", (440, 0, 700, 200)), ("A-DOOR", (1000, 20, 1500, 180)), ("A-DOOR", (970, -150, 1500, -50))],
        name="lost", extra=[*_jambs(400, 700), *_jambs(1000, 1500), (3300, 200, 3300, 4800), (3400, 200, 3400, 4800)],
        inner=[(200, 200, 400, 200), (700, 200, 1000, 200), (1500, 200, 3300, 200), (3400, 200, 5800, 200)], turn=turn))
    assert _low(p, turn) == [("door", 400, 700), ("door", 1000, 1500)]
    assert "multiple_opening_markers" in _codes(p, "warning")


@turned
@pytest.mark.parametrize("gap, window, new, kept", [
    ((2000, 2900), (2000, 2800), (2400, 2900), []),  # the window was not built: it stays out
    ((2000, 4400), (3500, 4400), (2000, 2700), [("window", 3500, 4400)]),
])
def test_an_edit_leaves_the_other_markers_of_a_gap_as_they_were(tmp_path, turn, gap, window, new, kept):
    path = _house(tmp_path, [gap], [("A-DOOR", (2000, 0, 2900, 200)), ("A-GLAZ", (window[0], 0, window[1], 200))],
                  name="edit", turn=turn)
    p = _read(path)
    assert _low(p, turn) == [("door", 2000, 2900), *kept]
    door = next(o for o in _floor(p).openings if o.kind == "door" and o.width.value == pytest.approx(900, abs=0.5)
                and _plan(p, turn).index(("door", 2000, 100, 2900, 100)) >= 0
                and abs(o.span.start[0] * math.sin(math.radians(turn)) - o.span.start[1] * math.cos(math.radians(turn)) + 100) < 1)
    gone = _read(path, [{"op": "remove_opening", "id": "e1", "target": _target(door)}])
    assert _low(gone, turn) == kept and len(_floor(gone).walls) == 4
    at = lambda x: [x * math.cos(math.radians(turn)) - 100 * math.sin(math.radians(turn)),
                    x * math.sin(math.radians(turn)) + 100 * math.cos(math.radians(turn))]
    moved = _read(path, [{"op": "set_opening", "id": "e2", "target": _target(door), "kind": "door",
                          "start": at(new[0]), "end": at(new[1])}])
    assert _low(moved, turn) == [("door", *new), *kept] and len(_floor(moved).walls) == 4
    if not kept:  # the window is still said to be missing
        assert all("multiple_opening_markers" in _codes(q, "warning") for q in (gone, moved))


@turned
def test_a_marker_that_touches_its_jambs_belongs_to_its_wall(tmp_path, turn):
    p = _read(_house(tmp_path, GAP, [("A-DOOR", (2000, 20, 2900, 180))], name="touch", extra=_jambs(2000, 2900), turn=turn))
    assert _low(p, turn) == [("door", 2000, 2900)] and "opening_marker_outside_wall" not in _codes(p)


@turned
def test_an_open_door_leaf_is_no_second_door(tmp_path, turn):
    p = _read(_house(tmp_path, [(300, 1200)], [("A-DOOR", (300, 0, 1200, 200)), ("A-DOOR", (300, 200, 340, 1100))],
                     name="leaf", turn=turn))
    assert _low(p, turn) == [("door", 300, 1200)] and len(_floor(p).openings) == 3
    assert "opening_marker_outside_wall" in _codes(p, "warning")


@turned
def test_one_marker_beside_its_gap_makes_one_opening(tmp_path, turn):
    p = _read(_house(tmp_path, GAP, [("A-DOOR", (2500, 0, 3400, 200))], name="shifted", turn=turn))
    assert _low(p, turn) == [("door", 2000, 2900)] and "opening_marker_mismatch" in _codes(p, "warning")


@turned
def test_no_opening_is_built_inside_a_crossing_wall(tmp_path, turn):
    p = _read(_house(tmp_path, [(3000, 3100)], [("A-DOOR", (2300, 0, 3200, 200))], name="cross",
                     extra=[(3000, -1000, 3000, 4800), (3100, -1000, 3100, 4800)], turn=turn))
    assert _low(p, turn) == [("door", 2300, 3000)]


@turned
def test_the_order_of_the_entities_does_not_choose_the_opening(tmp_path, turn):
    two = [("A-DOOR", (1000, 0, 1900, 200)), ("A-DOOR", (1500, 0, 2400, 200))]
    a, b = (_read(_house(tmp_path, [], ms, name=f"order{n}", turn=turn)) for n, ms in enumerate((two, two[::-1])))
    assert _low(a, turn) == _low(b, turn) == [("door", 1000, 1900)]
    assert not any("better" in i.message for i in a.issues) and "multiple_opening_markers" in _codes(a, "warning")


def _random_house(seed):
    """Gaps, jambs, markers and a partition of the bottom wall, by chance; coordinates in the frame of the house."""
    r = random.Random(seed)
    gaps, x = [], 300
    for _ in range(r.randint(0, 3)):
        a = x + r.choice([0, 100, 300, 700])
        b = a + r.choice([300, 500, 900, 1200])
        if b < 5700:
            gaps.append((a, b))
            x = b + r.choice([200, 300, 800])
    part = r.choice([None, 3300, 4200])
    if part and any(a < part + 300 and b > part - 200 for a, b in gaps):
        part = None
    through = bool(part) and r.random() < 0.5  # it crosses the wall, or stops at its inner face
    marks = []
    for _ in range(r.randint(1, 3)):
        if gaps and r.random() < 0.6:
            a, b = r.choice(gaps)
            step = r.choice([0, 0, 0, 40, 200, 400])
            a, b = a + step, b + step + r.choice([0, 0, -50, 50])
        else:
            a = r.randrange(300, 4500, 50)
            b = a + r.choice([400, 900, 1200])
        y0, y1 = r.choice([(0, 200), (0, 200), (20, 180), (50, 250), (-150, -50)])
        marks.append((r.choice(["A-DOOR", "A-GLAZ"]), (a, y0, b, y1)))
    jambs = [j for g in gaps for j in _jambs(*g, r.choice(["none", "whole", "split", "overlapping"]))]
    wall = [(x, -800 if through else 200, x, 4800) for x in (part, part + 100)] if part else []
    cut = [(part, part + 100)] if part else []

    def pieces(y, x0, x1, holes):
        ends = [x0, *(v for g in sorted(holes) for v in g), x1]
        return [(a, y, b, y) for a, b in zip(ends[::2], ends[1::2], strict=True)]

    return {"gaps": [], "markers": marks, "extra": [*jambs, *wall],
            "outer": pieces(0, 0, 6000, [*gaps, *(cut if through else [])]), "inner": pieces(200, 200, 5800, [*gaps, *cut])}, part


def _faults(tmp_path, seed):
    """What is wrong with the reading of the random house `seed`, by the rules every drawing must keep."""
    house, part = _random_house(seed)
    out, plans = [], {}
    for turn, flip in ((0, False), (30, False), (0, True), (30, True)):
        path = _house(tmp_path, name=f"r{turn}{flip}", turn=turn, flip=flip, **house)
        p = _read(path)
        plan = plans[turn, flip] = _plan(p, turn)
        built = {o.sources[0].entity_handle for o in _floor(p).openings if o.width.source != "inferred"}
        drawn = {i.dxf.handle for i in ezdxf.readfile(path).modelspace().query("LWPOLYLINE")}
        if missing := drawn - built - _named(p):
            out.append(f"lost {turn} {flip}: {missing}")
        low = sorted((x0, x1) for _, x0, x1 in _low(p, turn))
        if any(b[0] < a[1] - 1 for a, b in itertools.pairwise(low)):
            out.append(f"overlap {turn} {flip}: {low}")
        if part and house["extra"][-1][1] < 0 and any(a < part + 99 and b > part + 1 for a, b in low):
            out.append(f"in the crossing wall {turn} {flip}: {low}")
        if flip:
            continue
        for n, o in enumerate(_floor(p).openings):
            after = _read(path, [{"op": "remove_opening", "id": "e1", "target": _target(o)}])
            left, rest = _plan(after, turn), list(plan)
            if "edit_target_missing" in _codes(after):  # an opening of an unmarked gap has no marker to remove: said
                assert left == rest
                continue
            c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
            ends = sorted((round(q[0] * c + q[1] * s), round(-q[0] * s + q[1] * c)) for q in (o.span.start, o.span.end))
            rest.remove((o.kind, *ends[0], *ends[1]))
            if left != rest:
                out.append(f"edit {turn} {n}: {set(rest) ^ set(left)}")
    if plans[0, False] != plans[0, True] or plans[30, False] != plans[30, True]:
        out.append(f"order: {[set(plans[t, False]) ^ set(plans[t, True]) for t in (0, 30)]}")
    if plans[0, False] != plans[30, False]:
        out.append(f"turned: {set(plans[0, False]) - set(plans[30, False])} -> {set(plans[30, False]) - set(plans[0, False])}")
    return out


@pytest.mark.parametrize("seed", range(25))
def test_a_random_house_keeps_the_rules(tmp_path, seed):
    assert _faults(tmp_path, seed) == [], _random_house(seed)[0]
