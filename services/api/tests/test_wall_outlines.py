"""Walls drawn as closed outlines: each outline is one exact wall footprint, never re-paired with its neighbours."""

import math
import random
from dataclasses import replace
from itertools import pairwise

import pytest
from shapely.geometry import Polygon
from shapely.ops import unary_union

from api.engine.geometry2d.rooms import find_rooms
from api.engine.geometry2d.walls import (
    Segment,
    _loose_boxes,
    drawn_outlines,
    find_junctions,
    pair_walls,
)
from api.engine.settings import DEFAULTS


def _outline(handle, *points, layer="A-WALL"):
    return [Segment(handle, layer, a, b) for a, b in pairwise([*points, points[0]])]


def _box(handle, x0, y0, x1, y1):
    return _outline(handle, (x0, y0), (x1, y0), (x1, y1), (x0, y1))


def _walls(segments):
    walls, issues = pair_walls(segments, replace(DEFAULTS, drawn_outlines=drawn_outlines(segments)))
    assert not [i for i in issues if i.severity == "blocking"]
    return sorted((w.start, w.end, round(w.thickness, 6)) for w in walls)


def test_two_outlines_side_by_side_stay_two_walls():
    # the 200 mm space between them is a wall thickness too: it is a gap all the same
    got = _walls([*_box("A", 0, 0, 3000, 200), *_box("B", 0, 400, 3000, 600)])
    assert got == [((0, 100), (3000, 100), 200), ((0, 500), (3000, 500), 200)]


def test_the_space_a_bent_outline_bounds_is_no_wall():
    # legs and the space between them all 200 mm wide: only the legs and the base are wall
    got = _walls(_outline("A", (0, 0), (600, 0), (600, 2000), (400, 2000), (400, 200), (200, 200), (200, 2000), (0, 2000)))
    assert not [w for w in got if w[0][0] == w[1][0] == 300]


def test_an_outline_round_the_building_is_no_wall():
    assert not drawn_outlines(_box("A", 0, 0, 9000, 7000))


@pytest.mark.parametrize("points, count", [
    ([(0, 0), (3000, 0), (3000, 200), (200, 200), (200, 2000), (0, 2000)], 2),  # L
    ([(0, 0), (3000, 0), (3000, 200), (1600, 200), (1600, 2000), (1400, 2000), (1400, 200), (0, 200)], 3),  # T
    ([(0, 0), (600, 0), (600, 2000), (400, 2000), (400, 200), (200, 200), (200, 2000), (0, 2000)], 3),  # U
])
def test_a_bent_outline_keeps_its_thickness(points, count):
    segments = _outline("A", *points)
    assert dict(drawn_outlines(segments)) == {"A": "A"}
    got = _walls(segments)
    assert {t for *_, t in got} == {200} and len(got) == count


def test_four_loose_lines_that_make_a_thin_rectangle_are_one_outline():
    lines = [replace(s, handle=f"L{n}") for n, s in enumerate(_box("", 0, 0, 3000, 200))]
    assert len({o for _, o in drawn_outlines(lines)}) == 1
    assert _walls([*lines, *_box("B", 0, 400, 3000, 600)]) == [((0, 100), (3000, 100), 200), ((0, 500), (3000, 500), 200)]
    assert not drawn_outlines(lines[:3])  # one side missing


def test_duplicates_and_entity_order_change_nothing():
    segments = [*_box("A", 0, 0, 3000, 200), *_box("B", 0, 400, 3000, 600), *_box("C", 3000, 0, 3200, 600)]
    twice = [*segments, *(replace(s, handle=f"{s.handle}2") for s in segments)]
    random.Random(1).shuffle(twice)
    assert _walls(twice) == _walls(segments)


def test_a_turned_outline_reads_as_the_unturned_one():
    a = math.radians(30)
    turn = lambda p: (p[0] * math.cos(a) - p[1] * math.sin(a), p[0] * math.sin(a) + p[1] * math.cos(a))
    flat = [*_box("A", 0, 0, 3000, 200), *_box("B", 0, 400, 3000, 600)]
    got = _walls([replace(s, start=turn(s.start), end=turn(s.end)) for s in flat])
    assert sorted((round(math.dist(p, q), 3), round(t, 3)) for p, q, t in got) == [(3000, 200), (3000, 200)]


def test_a_square_block_left_with_two_sides_keeps_its_size():
    # openings on both sides took the other two sides as their jambs
    bottom, right, _, _ = _box("A", 0, 0, 300, 300)
    settings = replace(DEFAULTS, drawn_outlines=frozenset({("A", "A")}))
    walls, _ = pair_walls([bottom, right], settings)
    assert [w.rect().bounds for w in walls] == [(0, 0, 300, 300)]
    assert not pair_walls([bottom, right], DEFAULTS)[0]  # two loose lines are no wall


def test_a_wall_redrawn_a_hair_off_is_searched_once():
    # 4 loose lines per copy, 0.04 mm apart: every mix of sides used to be its own rectangle (copies to the 4th power)
    lines = [replace(s, handle=f"L{k}-{n}") for k in range(5) for n, s in enumerate(
        _box("", 100 + k * .04, 100 + k * .04, 3100 + k * .04, 300 + k * .04))]
    assert len(_loose_boxes(lines, DEFAULTS)) == 1
    found = drawn_outlines(lines)
    assert len(found) == 20 and len({o for _, o in found}) == 1  # each copy belongs to the one outline


def _turned(segments, degrees):
    a = math.radians(degrees)
    turn = lambda p: (p[0] * math.cos(a) - p[1] * math.sin(a), p[0] * math.sin(a) + p[1] * math.cos(a))
    return [replace(s, start=turn(s.start), end=turn(s.end)) for s in segments]


def _read(segments):
    return pair_walls(segments, replace(DEFAULTS, drawn_outlines=drawn_outlines(segments)))


# a building outline and the inner face of each room; "B" is a closet 500 deep
CLOSET = [*_box("A", 0, 0, 5000, 6000), *_box("B", 300, 2700, 4700, 3200), *_box("C", 300, 300, 4700, 2500),
          *_box("D", 300, 3400, 4700, 5700)]


@pytest.mark.parametrize("degrees", [0, 37, 90])
def test_a_closet_drawn_by_its_inner_faces_is_a_space_not_a_wall(degrees):
    segments = _turned(CLOSET, degrees)
    walls, issues = _read(segments)
    assert {round(w.thickness, 3) for w in walls} == {200, 300}  # none 500 thick
    assert sum(round(math.dist(w.start, w.end)) for w in walls if round(w.thickness) == 200) == 2 * 4400
    assert [len(i.sources) for i in issues if i.code == "outline_read_as_void"] == [1]
    assert len(_read([*segments, *(replace(s, handle=f"{s.handle}2") for s in segments)])[0]) == len(walls)


def test_a_shaft_keeps_its_walls_and_the_room_round_it():
    segments = [*_box("A", 0, 0, 8000, 6000), *_box("B", 300, 300, 7700, 5700),
                *_box("C", 3000, 3000, 3800, 3800), *_box("D", 3150, 3150, 3650, 3650)]
    walls, _ = _read(segments)
    assert sorted(round(w.thickness) for w in walls) == [150] * 4 + [300] * 4
    rooms, _ = find_rooms(walls, find_junctions(segments, walls)[0], [], DEFAULTS)
    assert sorted(round(r.area / 1e6, 2) for r in rooms) == [0.25, 39.32]


def test_a_wall_between_walls_is_no_void():
    # it touches the walls at its ends; the parallel walls are a wall's thickness away on both sides
    walls, issues = _read([*_box("A", 0, 0, 200, 2000), *_box("B", 4000, 0, 4200, 2000), *_box("C", 200, 0, 4000, 200),
                           *_box("D", 200, 700, 4000, 900), *_box("E", 200, 1400, 4000, 1600)])
    assert len(walls) == 5 and not [i for i in issues if i.code == "outline_read_as_void"]


def _role_box(handle, layer, x0, y0, x1, y1):
    return _outline(handle, (x0, y0), (x1, y0), (x1, y1), (x0, y1), layer=layer)


@pytest.mark.parametrize("degrees", [0, 37])
def test_two_outlines_in_one_place_are_built_once_and_reported(degrees):
    def read(*segments):
        segments = _turned(segments, degrees)
        walls, issues = pair_walls(segments, replace(DEFAULTS, drawn_outlines=drawn_outlines(segments)))
        return walls, {i.code for i in issues}

    thin = _role_box("A", "A-WALL-EXTR", 0, 0, 7000, 100)
    for segments in ([*thin, *_role_box("B", "A-WALL-INTR", 0, 0, 7000, 200)], [*_role_box("B", "A-WALL-INTR", 0, 0, 7000, 200), *thin]):
        (w,), codes = read(*segments)
        assert round(w.thickness, 3) == 200 and "overlapping_walls" in codes
        assert {s.layer for s in w.sources} == {"A-WALL-EXTR", "A-WALL-INTR"}  # both roles are known: a conflict
    walls, codes = read(*thin, *_role_box("B", "A-WALL-INTR", 3000, 50, 9000, 150))  # neither holds the other
    assert len(walls) == 2 and "overlapping_walls" in codes
    for clear in (_role_box("B", "A-WALL-INTR", 3000, 100, 3100, 4000), _role_box("B", "A-WALL-INTR", 3000, 0, 3100, 4000),
                  _role_box("B", "A-WALL-INTR", 0, 100, 7000, 200)):  # a tee, a crossing, a second leaf
        walls, codes = read(*thin, *clear)
        assert len(walls) == 2 and "overlapping_walls" not in codes


def test_an_outline_over_a_pair_of_lines_keeps_both_layers():
    pair = [Segment(f"P{y}", "A-WALL-INTR", (0, y), (7000, y)) for y in (0, 200)]
    segments = [*_role_box("A", "A-WALL-EXTR", 0, 0, 7000, 200), *pair]
    (w,), _ = pair_walls(segments, replace(DEFAULTS, drawn_outlines=drawn_outlines(segments)))
    assert {s.layer for s in w.sources} == {"A-WALL-EXTR", "A-WALL-INTR"}


def test_an_outline_flat_against_a_wall_is_reported():
    wall = _box("A", 0, 0, 300, 6000)
    for beside, said in ((_box("B", 300, 1000, 900, 3000), ["B"]), (_box("B", 300, 1000, 3000, 1200), []),
                         (_box("B", 400, 1000, 1000, 3000), [])):  # a cupboard; a wall that meets it; one apart
        walls, issues = _read([*wall, *beside])
        assert len(walls) == 2
        assert [s.entity_handle for i in issues if i.code == "outline_beside_wall" for s in i.sources] == said


def test_a_short_stub_in_a_t_is_one_wall_with_its_corner():
    points = [(0, 250), (475, 250), (475, 150), (625, 150), (625, 250), (1500, 250), (1500, 350), (625, 350), (475, 350), (0, 350)]
    walls = _walls(_outline("T", *points))
    assert [w for w in walls if min(w[0][1], w[1][1]) < 250] == [((550, 150), (550, 250), 150)]  # along its own axis
    assert not [w for w in walls if w[0][1] == w[1][1] and w[2] > 150]  # and no second wall across it


@pytest.mark.parametrize("lean", [0, 0.03])
@pytest.mark.parametrize("degrees", [0, 37])
def test_a_closet_drawn_inside_the_outline_of_its_walls_is_a_space(degrees, lean):
    # the outline runs on past the closet as a wall 240 thick, up and to the right
    walls_drawn = _outline("A", (0, 0), (6000, 0), (6000, 240), (2280, 240), (2280, 914), (240, 914), (240, 4000), (0, 4000))
    drawn = [*walls_drawn, *_box("B", 240, 240, 2040, 674)]
    drawn = [replace(s, start=(s.start[0] + lean * s.start[1], s.start[1]), end=(s.end[0] + lean * s.end[1], s.end[1])) for s in drawn]
    segments = _turned(drawn, degrees)
    walls, _ = _read(segments)
    assert walls and all(abs(w.thickness - 240) < 1 for w in walls)
    rooms, _ = find_rooms(walls, find_junctions(segments, walls)[0], [], DEFAULTS)
    assert [round(r.area / 1e6, 2) for r in rooms] == [0.78]


def test_a_closet_that_its_walls_only_graze_leaves_their_corners_filled():
    # one face of the closet leans by a mm, so the wall along it, read straight, reaches a hair into the closet
    drawn = [*_outline("A", (0, 0), (6000, 0), (6000, 240), (2280, 240), (2280, 914), (240, 914), (240, 4000), (0, 4000)),
             *_outline("B", (240, 240), (2040, 241), (2040, 673), (240, 674))]
    segments = _turned(drawn, 37)
    walls, _ = _read(segments)
    solid = unary_union([*(w.rect() for w in walls), *(Polygon(j.polygon) for j in find_junctions(segments, walls)[0])])
    outline, closet = (Polygon([s.start for s in segments if s.handle == h]) for h in "AB")
    assert outline.difference(closet).difference(solid).area < 1000 and solid.intersection(closet).area < 1000


def test_a_core_drawn_inside_one_thick_wall_is_no_space():
    walls = _walls([*_box("A", 0, 0, 5000, 400), *_box("B", 100, 100, 4900, 300)])
    assert ((0, 200), (5000, 200), 400) in walls and not [w for w in walls if w[2] == 100]
