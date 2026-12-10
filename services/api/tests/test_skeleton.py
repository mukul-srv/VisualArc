"""Straight skeleton: engine-only, no database."""

import math
import random

import pytest
from shapely import affinity
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from api.engine.geometry2d.skeleton import SkeletonError, straight_skeleton

SHAPES = {
    "rect": [(0, 0), (7000, 0), (7000, 5000), (0, 5000)],
    "square": [(0, 0), (5000, 0), (5000, 5000), (0, 5000)],
    "triangle": [(0, 0), (5000, 0), (1000, 4000)],
    "L": [(0, 0), (8000, 0), (8000, 4000), (4000, 4000), (4000, 8000), (0, 8000)],
    "T": [(0, 0), (9000, 0), (9000, 3000), (6000, 3000), (6000, 8000), (3000, 8000), (3000, 3000), (0, 3000)],
    "U": [(0, 0), (9000, 0), (9000, 8000), (6000, 8000), (6000, 3000), (3000, 3000), (3000, 8000), (0, 8000)],
    "plus": [(3000, 0), (6000, 0), (6000, 3000), (9000, 3000), (9000, 6000), (6000, 6000), (6000, 9000),
             (3000, 9000), (3000, 6000), (0, 6000), (0, 3000), (3000, 3000)],
    "slanted quad": [(0, 0), (8000, 0), (9000, 5000), (500, 4000)],
    "trapezoid": [(0, 0), (8000, 0), (6000, 5000), (2000, 5000)],
    "concave": [(0, 0), (8000, 0), (8000, 6000), (4000, 2000), (0, 6000)],
    "arc polyline": [(5000 * math.cos(a / 12 * math.pi), 3000 * math.sin(a / 12 * math.pi)) for a in range(12)],
}


def _height_at(sk, x, y):
    for e, cyc in enumerate(sk.faces):
        if Polygon([sk.nodes[i][:2] for i in cyc]).buffer(1e-6).contains(Point(x, y)):
            a, b = sk.ring[e], sk.ring[(e + 1) % len(sk.ring)]
            ln = math.dist(a, b)
            return ((x - a[0]) * -(b[1] - a[1]) + (y - a[1]) * (b[0] - a[0])) / ln
    raise AssertionError("point on no face")


@pytest.mark.parametrize("name", SHAPES)
def test_height_is_the_mitred_offset_time(name):
    # independent check: the wavefront at time t is the polygon shrunk by t with mitred corners
    pts = SHAPES[name]
    sk = straight_skeleton(pts)
    poly = Polygon(pts)
    rng = random.Random(1)
    n = 0
    while n < 25:
        p = Point(rng.uniform(*poly.bounds[0::2]), rng.uniform(*poly.bounds[1::2]))
        if not poly.contains(p):
            continue
        n += 1
        t = _height_at(sk, p.x, p.y)
        assert not poly.buffer(-(t - 2.0), join_style="mitre", mitre_limit=1e4).is_empty
        assert poly.buffer(-(t - 2.0), join_style="mitre", mitre_limit=1e4).buffer(1e-6).contains(p)
        assert not poly.buffer(-(t + 2.0), join_style="mitre", mitre_limit=1e4).buffer(1e-6).contains(p)


def test_rectangle_has_one_ridge_and_four_hips():
    sk = straight_skeleton(SHAPES["rect"])
    assert len(sk.arcs) == 5 and len(sk.nodes) == 6
    assert sorted(round(n[2]) for n in sk.nodes) == [0, 0, 0, 0, 2500, 2500]  # ridge ends at half the span
    ridge = [(sk.nodes[a], sk.nodes[b]) for a, b, _, _ in sk.arcs if sk.nodes[a][2] > 0 and sk.nodes[b][2] > 0]
    assert len(ridge) == 1 and math.dist(ridge[0][0][:2], ridge[0][1][:2]) == pytest.approx(2000)  # 7000 - 5000


def test_square_is_a_pyramid_with_one_apex():
    sk = straight_skeleton(SHAPES["square"])
    assert len(sk.nodes) == 5 and sk.nodes[4] == pytest.approx((2500, 2500, 2500))
    assert all(len(c) == 3 for c in sk.faces)


@pytest.mark.parametrize("name", ["L", "T", "U", "plus"])
def test_wings_give_hips_and_valleys(name):
    sk = straight_skeleton(SHAPES[name])
    assert len(sk.faces) == len(SHAPES[name])  # every wall edge has its own roof face
    # a valley starts at each reflex corner and runs up: arcs from ring nodes that are not convex hips
    assert sum(1 for a, b, _, _ in sk.arcs if min(a, b) < len(sk.ring)) >= len(sk.ring)


def test_orthogonal_and_rotated_unions_always_build():
    rng = random.Random(7)
    built = 0
    while built < 60:
        u = unary_union([
            box(x * 500, y * 500, (x + w) * 500, (y + h) * 500)
            for x, y, w, h in ((rng.randint(0, 9), rng.randint(0, 9), rng.randint(1, 5), rng.randint(1, 5))
                               for _ in range(rng.randint(2, 5)))
        ])
        if u.geom_type != "Polygon" or u.interiors:
            continue
        built += 1
        for g in (u, affinity.rotate(u, rng.uniform(0, 90), origin=(0, 0))):
            straight_skeleton(list(g.exterior.coords)[:-1])  # raises if the roof faces do not tile the polygon


def test_collinear_and_duplicate_points_are_ignored():
    sk = straight_skeleton([(0, 0), (3500, 0), (3500, 0), (7000, 0), (7000, 5000), (0, 5000)])
    assert len(sk.ring) == 4 and len(sk.nodes) == 6


def test_clockwise_input_is_turned_around():
    sk = straight_skeleton(SHAPES["L"][::-1])
    assert len(sk.faces) == 6 and sum(1 for n in sk.nodes if n[2] > 0) == 3


@pytest.mark.parametrize("pts", [[(0, 0), (5000, 0), (2500, 0)], [(0, 0), (4000, 0), (4000, 3000), (8000, 3000), (4000, 3000), (0, 3000)]])
def test_degenerate_polygons_are_refused(pts):
    with pytest.raises(SkeletonError):
        straight_skeleton(pts)


def test_seeded_fuzz_gives_a_valid_skeleton_or_skeleton_error_only():
    rng = random.Random(2024)
    seen = 0
    while seen < 300:
        u = unary_union([
            box(x * 500, y * 500, (x + w) * 500, (y + h) * 500)
            for x, y, w, h in ((rng.randint(0, 9), rng.randint(0, 9), rng.randint(1, 5), rng.randint(1, 5))
                               for _ in range(rng.randint(1, 6)))
        ])
        if u.geom_type != "Polygon" or u.interiors:
            continue
        seen += 1
        g = affinity.rotate(u, rng.choice([0, rng.uniform(0, 90)]), origin=(0, 0))
        try:
            sk = straight_skeleton(list(g.exterior.coords)[:-1])
        except SkeletonError:
            continue  # refusing is allowed; any other exception fails the test
        assert len(sk.faces) == len(sk.ring)


def test_bow_tie_is_refused():
    with pytest.raises(SkeletonError):
        straight_skeleton([(0, 0), (4000, 4000), (4000, 0), (0, 4000)])


def test_tiny_event_budget_is_an_error_with_a_code():
    with pytest.raises(SkeletonError) as e:
        straight_skeleton(SHAPES["plus"], max_events=1)
    assert e.value.code == "roof_skeleton_failed"
