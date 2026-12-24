"""The light roof over a covered veranda: under the eaves, over the heads, closed, and never over an open terrace."""

import pytest
import trimesh
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union
from test_check_drawing import H, W, _draw, _floor, read  # noqa: F401 - `read` is a fixture
from test_outdoor import OPEN, _lines, _named, _square

from api.engine.check import check_glb
from api.engine.exporters.glb import build_scene, export_glb
from api.engine.geometry2d.canopy import _own_side, canopy_top
from api.engine.geometry3d.facade import build_facade
from api.engine.settings import DEFAULTS

STYLES = [name for name, _ in DEFAULTS.house_styles]


def _veranda(text="VERANDA", pts=OPEN):
    return _named(_lines(_draw(), pts), text)


@pytest.mark.parametrize("style", STYLES)
def test_every_house_style_gets_a_closed_roof_with_head_room(read, style):  # noqa: F811
    p = read(_veranda(), params={"house_style": style})
    f = _floor(p)
    (b,), (roof,) = f.balconies, f.roofs
    c = b.canopy
    assert Polygon(c.polygon).buffer(1).covers(Polygon(b.polygon).buffer(-3))
    assert c.fall_deg == 270  # away from the south wall
    heights = [canopy_top(c, q) for q in c.polygon]
    assert max(heights) <= f.ceiling_height.value
    assert min(heights) - c.thickness.value >= DEFAULTS.canopy_clear_mm - 1e-6
    assert (c.pitch.value > 0) == (roof.kind in ("gable", "hip"))
    assert "canopy_assumed" in {i.code for i in p.issues} and p.check.status == "checked"
    parts = build_facade(f, True).parts
    roof_mesh, posts = parts[f"{b.id}-canopy"].mesh, parts[f"{b.id}-posts"].mesh
    assert roof_mesh.is_watertight and roof_mesh.volume == pytest.approx(Polygon(c.polygon).area * c.thickness.value)
    assert posts.is_watertight and len(c.posts) == 3  # two corners and one between: 5 m is a long span
    assert all(Polygon(b.polygon).covers(Polygon(q)) for q in c.posts)
    assert posts.bounds[1][2] <= roof_mesh.bounds[1][2]
    check_glb(p, export_glb(build_scene(p)))


def test_beams_join_the_posts_above_head_height(read):  # noqa: F811
    f = _floor(read(_veranda(), params={"house_style": "indian"}))
    (b,) = f.balconies
    whole = build_facade(f, True).parts[f"{b.id}-posts"].mesh
    bare = build_facade(f, True, DEFAULTS.__class__(canopy_beam_min_mm=1e6)).parts[f"{b.id}-posts"].mesh
    assert whole.volume > bare.volume * 1.2 and whole.bounds[1][2] == pytest.approx(bare.bounds[1][2], abs=1)
    beams = whole.vertices[len(bare.vertices):]
    assert beams[:, 2].min() - f.finished_level_mm >= DEFAULTS.canopy_clear_mm - 1e-6


def test_a_flashing_closes_the_joint_with_a_wall_that_goes_on_above(read):  # noqa: F811
    f = _floor(read(_veranda(), params={"house_style": "indian"}))
    (b,) = f.balconies
    low = b.model_copy(update={"canopy": b.canopy.model_copy(update={"top": b.canopy.top.model_copy(update={"value": b.canopy.top.value - 200})})})
    strip = build_facade(f.model_copy(update={"balconies": [low]}), True).parts[f"{b.id}-flashing"].mesh
    lo, hi = strip.bounds
    assert strip.is_watertight and [lo[0], hi[0]] == pytest.approx([0, Polygon(low.canopy.polygon).bounds[2]], abs=2)  # from the corner of the house to the end of the canopy
    assert hi[2] == pytest.approx(f.finished_level_mm + low.canopy.top.value + DEFAULTS.canopy_flashing_mm)
    kerala = _floor(read(_veranda(), params={"house_style": "kerala"}))
    high = build_facade(kerala, True).parts.get(f"{b.id}-flashing")
    assert high is None or high.mesh.bounds[1][2] < kerala.roofs[0].base_elevation.value  # never through the eaves


def test_it_stays_under_the_eaves(read):  # noqa: F811
    f = _floor(read(_veranda(), params={"house_style": "kerala"}))
    (b,), (r,) = f.balconies, f.roofs
    under = r.base_elevation.value - f.finished_level_mm - r.overhang.value * 0.57735
    assert canopy_top(b.canopy, (2500, -r.overhang.value)) < under


def test_drawn_posts_carry_it_and_are_cut_to_its_height(read):  # noqa: F811
    doc = _square(_square(_veranda(), 100, -2300), 4700, -2300)
    f = _floor(read(doc))
    c = f.balconies[0].canopy
    assert c.posts == [] and len(f.columns) == 2
    for x in f.columns:
        middle = Polygon(x.polygon).centroid.coords[0]
        assert x.height.source == "inferred"
        assert canopy_top(c, middle) - c.thickness.value <= x.height.value < canopy_top(c, middle)


def test_a_beam_joins_the_drawn_posts(read):  # noqa: F811
    doc = _square(_square(_veranda(pts=[(0, 0), (0, -1600), (5000, -1600), (5000, 0)]), 100, -1500), 4700, -1500)
    f = _floor(read(doc))
    assert f.balconies[0].canopy.posts == [] and len(f.columns) == 2
    beam = build_facade(f, True).parts[f"{f.balconies[0].id}-posts"].mesh
    feet = sorted((Polygon(x.polygon).bounds for x in f.columns), key=lambda q: q[0])
    assert beam.is_watertight
    assert beam.bounds[0][0] == pytest.approx(feet[0][2], abs=1) and beam.bounds[1][0] == pytest.approx(feet[1][0], abs=1)
    assert beam.bounds[0][2] - f.finished_level_mm >= DEFAULTS.canopy_clear_mm - 1e-6


@pytest.mark.parametrize("squares", [((100, 400), (200, 200)), ((100, 300), (400, 300)), ((100, 300), (300, 300))])
def test_drawn_posts_that_touch_or_nest_still_build(read, squares):  # noqa: F811
    doc = _veranda(pts=[(0, 0), (0, -1600), (5000, -1600), (5000, 0)])
    for x, side in squares:
        _square(doc, x, -1500, side, "A-COLS")
    p = read(doc, params={"house_style": "indian"})
    assert not check_glb(p, export_glb(build_scene(p)))


@pytest.mark.parametrize(("text", "covered"), [("VERANDA", True), ("OPEN TERRACE", False)])
def test_one_that_runs_round_the_house_leaves_the_house_out(read, text, covered):  # noqa: F811
    m = 1500
    ring = [(-m, -m), (W + m, -m), (W + m, H + m), (-m, H + m)]
    p = read(_named(_lines(_draw(), [*ring, ring[0]]), text, (1500, -800)))
    f, house = _floor(p), box(0, 0, W, H)
    pieces = [Polygon(b.polygon) for b in f.balconies]
    assert len(pieces) == 4 and {b.name for b in f.balconies} == {text}
    assert unary_union(pieces).area == pytest.approx(Polygon(ring).area - house.area, rel=0.01)
    assert sum(q.area for q in pieces) == pytest.approx(unary_union(pieces).area, rel=1e-3)
    assert p.check.status == "checked"
    sheets = [Polygon(b.canopy.polygon) for b in f.balconies if b.canopy]
    assert len(sheets) == (4 if covered else 0)
    assert all(q.intersection(house).area < 1 for q in sheets)
    assert sum(q.area for q in sheets) == pytest.approx(unary_union(sheets).area, rel=1e-3)
    posts = [Polygon(q) for b in f.balconies if b.canopy for q in b.canopy.posts]
    assert all(a.distance(b) > DEFAULTS.canopy_post_mm for n, a in enumerate(posts) for b in posts[:n])
    if covered:
        assert all(any(q.distance(Point(c)) < DEFAULTS.canopy_post_mm for q in posts) for c in ring)
        assert all(len(q.exterior.coords) == 5 for q in sheets)  # each side is a plain mitred strip
        eaves = Polygon(ring).buffer(DEFAULTS.canopy_eave_mm, join_style="mitre")
        assert unary_union(sheets).symmetric_difference(eaves.difference(house)).area < 0.001 * eaves.area
        beams = trimesh.util.concatenate([x.mesh for k, x in build_facade(f, True).parts.items() if k.endswith("-posts")])
        assert beams.is_watertight
    assert all(f"{text}, {text}" not in i.message for i in p.issues if i.code in ("canopy_assumed", "outdoor_area_inferred"))
    assert not check_glb(p, export_glb(build_scene(p)))


def test_an_open_terrace_gets_no_roof(read):  # noqa: F811
    p = read(_veranda("OPEN TERRACE"))
    assert _floor(p).balconies[0].canopy is None
    assert not {i.code for i in p.issues} & {"canopy_assumed", "canopy_skipped"}


def test_a_shallow_one_hangs_from_the_wall(read):  # noqa: F811
    f = _floor(read(_named(_lines(_draw(), [(0, 0), (0, -1100), (5000, -1100), (5000, 0)]), at=(1500, -600)),
                    params={"house_style": "indian"}))
    assert f.balconies[0].canopy.posts == []


def test_too_little_height_is_said(read):  # noqa: F811
    doc = _veranda()
    p = read(doc, params={"house_style": "kerala"}, settings=DEFAULTS.__class__(canopy_clear_mm=2600))
    assert _floor(p).balconies[0].canopy is None and "canopy_skipped" in {i.code for i in p.issues}


def test_in_a_corner_it_leans_on_the_longer_wall(read):  # noqa: F811
    f = _floor(read(_named(_lines(_draw(), [(0, 0), (-1500, 0), (-1500, 4000), (0, 4000)]), at=(-1200, 2000)),
                    params={"house_style": "european"}))
    c = f.balconies[0].canopy
    assert c.fall_deg == 180
    assert not any(Point(q).distance(Polygon([(0, 0), (8000, 0), (8000, 5000), (0, 5000)])) == 0 for post in c.posts for q in post)


def test_a_sheet_that_shares_no_edge_is_left_as_it_is():
    area = box(0, 0, 3000, 2000)
    assert _own_side(area, area, unary_union([area, box(9000, 0, 9500, 500)]), DEFAULTS).equals(area)
