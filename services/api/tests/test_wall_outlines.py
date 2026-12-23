"""Walls drawn as closed outlines: each outline is one exact wall footprint, never re-paired with its neighbours."""

import math
import random
from dataclasses import replace
from itertools import pairwise

import pytest

from api.engine.geometry2d.walls import (
    Segment,
    _loose_boxes,
    drawn_outlines,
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
