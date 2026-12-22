"""Terrace roofs: a flat deck, kerb, railing on every open edge, and a stair that reaches it (CI, no database).

Plans are synthetic and built from a few numbers; nothing here depends on a committed fixture's coordinates.
"""

import itertools
from dataclasses import replace
from pathlib import Path

import ezdxf
import pytest
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.canonical.model import Project
from api.engine.exporters.glb import build_scene
from api.engine.exporters.ifc import build_ifc
from api.engine.exporters.obj import build_obj
from api.engine.geometry3d.extrude import build_meshes
from api.engine.geometry3d.railing import layout
from api.engine.geometry3d.roof_parts import build_roof_parts
from api.engine.settings import DEFAULTS

S = DEFAULTS
PRESET = S.preset("residential")
RECT = [(0, 0), (8000, 0), (8000, 5000), (0, 5000)]
L_PLAN = [(0, 0), (9000, 0), (9000, 4000), (5000, 4000), (5000, 8000), (0, 8000)]
WALL = 200


def make(tmp_path: Path, pts, doors=(), stairs=(), name="p") -> Path:
    """Double-line walls round `pts` (200 thick); `doors`: (x0, x1) markers on the y = 0 wall; `stairs`: (rect, arrow)."""
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    outer = Polygon(pts)
    for g in (outer, outer.buffer(-WALL, join_style="mitre")):
        c = list(g.exterior.coords)
        for a, b in itertools.pairwise(c):
            msp.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    for x0, x1 in doors:
        msp.add_lwpolyline([(x0, 0), (x1, 0), (x1, WALL), (x0, WALL)], close=True, dxfattribs={"layer": "A-DOOR"})
    for (x0, y0, x1, y1), (a, b) in stairs:
        msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": "A-FLOR-STRS"})
        msp.add_line(a, b, dxfattribs={"layer": "A-FLOR-STRS"})
    path = tmp_path / f"{name}.dxf"
    doc.saveas(path)
    return path


def read(path, roof="terrace", **kw) -> Project:
    return read_dxf(path, 3000, ceiling_height=3000, building_type="residential", params={"roof_type": roof}, **kw)


def _rail_area(handrail) -> Polygon:
    """Plan footprint of the handrail: each bar is 12 consecutive triangles."""
    bars = handrail.triangles.reshape(-1, 12, 3, 3)
    return unary_union([Polygon(b.reshape(-1, 3)[:, :2]).convex_hull for b in bars])


def floor(p):
    return p.buildings[0].floors[0]


def codes(p):
    return [i.code for i in p.issues]


@pytest.fixture(params=["rect", "L"])
def plan(request, tmp_path):
    return make(tmp_path, RECT if request.param == "rect" else L_PLAN)


def test_terrace_is_a_flat_deck_with_a_kerb_and_inferred_stair(plan):
    p = read(plan)
    f = floor(p)
    (r,) = f.roofs
    assert (r.kind, r.requested, r.type_param.value) == ("terrace", "terrace", "terrace")
    assert r.parapet_height.value == S.terrace_parapet_mm and r.railing_height.value == S.terrace_railing_mm
    assert (r.railing_height.source, r.access_kind) == ("defaulted", "inferred")
    (st,) = f.stairs
    assert st.roof_id == r.id and r.access == st and st.total_rise.source == "inferred"
    issue = next(i for i in p.issues if i.code == "terrace_stair_inferred")
    assert issue.severity == "warning" and issue.suggestions[0].kind == "confirm_inferred"
    assert "roof_pitch_defaulted" not in codes(p)  # a terrace has no pitch


def test_read_is_deterministic(plan):
    first, second = read(plan), read(plan)
    assert first == second


def test_stair_reaches_the_deck_with_the_stair_rules(plan):
    f = floor(read(plan))
    (r,), (st,) = f.roofs, f.stairs
    top = r.base_elevation.value + r.thickness.value
    assert f.finished_level_mm + st.riser_count * st.riser_height.value == pytest.approx(top)
    assert st.riser_count == round((top - f.finished_level_mm) / PRESET.stair_rise)
    assert st.tread_depth.value == PRESET.stair_run
    xs, ys = zip(*st.polygon, strict=True)
    long_side = max(max(xs) - min(xs), max(ys) - min(ys))
    assert long_side == pytest.approx((st.riser_count - 1) * PRESET.stair_run)
    assert min(max(xs) - min(xs), max(ys) - min(ys)) == pytest.approx(S.terrace_stair_width_mm)


def test_stair_stands_outside_and_touches_only_its_wall(plan):
    f = floor(read(plan))
    (r,), (st,) = f.roofs, f.stairs
    flight, deck = Polygon(st.polygon), Polygon(r.polygon)
    assert flight.intersection(deck).area == pytest.approx(0, abs=1e-3)
    assert flight.distance(deck) < 1e-3  # the head meets the deck edge
    solids = unary_union([Polygon(b.polygon) for b in f.boundaries] + [Polygon(j.polygon) for j in f.junctions])
    assert flight.intersection(solids).area == pytest.approx(0, abs=1e-3)
    clearance = Polygon(st.polygon).buffer(S.terrace_stair_clearance_mm).difference(deck)
    assert clearance.intersection(unary_union([Polygon(j.polygon) for j in f.junctions])).area == 0


def test_stair_keeps_clear_of_doors_and_picks_a_free_spot(tmp_path):
    p = read(make(tmp_path, RECT, doors=[(3000, 4000)]))
    f = floor(p)
    (door,), (st,) = f.openings, f.stairs
    line = LineString([door.span.start, door.span.end])
    assert Polygon(st.polygon).distance(line) >= S.terrace_opening_clearance_mm - 1e-6
    assert len(f.stairs) == 1 and "terrace_no_stair" not in codes(p)
    assert Polygon(st.polygon).bounds[3] > 1  # not on the wall the door pierces: a wall without openings comes first


def test_gap_is_the_stair_width_and_the_kerb_is_open_there(plan):
    f = floor(read(plan))
    (r,), (st,) = f.roofs, f.stairs
    gap = Polygon(r.gap)
    assert gap.bounds[2] - gap.bounds[0] == pytest.approx(S.terrace_stair_width_mm) or \
        gap.bounds[3] - gap.bounds[1] == pytest.approx(S.terrace_stair_width_mm)
    assert Polygon(st.polygon).distance(gap) < 1e-3  # the doorway sits at the stair head
    parts = build_roof_parts(r)
    for name in ("parapet", "coping"):
        inside = [Point(c[:2]).within(gap) for c in parts[name].triangles_center]
        assert not any(inside), f"{name} closes the doorway"
    top = r.base_elevation.value + r.thickness.value
    deck = parts["surface"]
    assert deck.is_watertight and deck.bounds[1][2] == pytest.approx(top)


def test_deck_over_the_stair_is_clear(plan):
    """Headroom: nothing of the roof's deck, kerb or railing stands over the stair's flight."""
    f = floor(read(plan))
    (r,), (st,) = f.roofs, f.stairs
    flight = Polygon(st.polygon).buffer(-1)
    parts = build_roof_parts(r)
    for name in ("surface", "parapet", "coping"):
        assert not any(Point(c[:2]).within(flight) for c in parts[name].triangles_center)
    top = r.base_elevation.value + r.thickness.value
    # the head step is one riser under the deck; the flight rises to it and the deck begins at the wall line
    assert top - (f.finished_level_mm + (st.riser_count - 1) * st.riser_height.value) == pytest.approx(st.riser_height.value)


def test_railing_is_continuous_round_the_deck_but_the_doorway(plan):
    f = floor(read(plan))
    (r,) = f.roofs
    parts = build_roof_parts(r)
    rail = _rail_area(parts["handrail"])
    pt = S.roof_parapet_thickness_mm
    centre = Polygon(r.polygon).buffer(-pt / 2, join_style="mitre").exterior.difference(Polygon(r.gap).buffer(1))
    assert centre.length > 0 and centre.difference(rail.buffer(5)).length == pytest.approx(0, abs=1e-3)
    for name in ("post", "handrail", "baluster"):
        assert parts[name].volume > 0 and parts[name].is_winding_consistent
    top = r.base_elevation.value + r.thickness.value
    # the railing ends in a post on each side of the doorway
    posts = [Point(c[:2]) for c in parts["post"].triangles_center]
    assert any(p.distance(Polygon(r.gap)) < S.terrace_post_mm for p in posts)
    assert parts["handrail"].bounds[1][2] == pytest.approx(top + S.terrace_railing_mm)


def test_a_railing_over_the_bay_cap_is_an_issue_not_a_crash(plan):
    (r,) = floor(read(plan)).roofs
    notes: list = []
    parts = build_roof_parts(r, replace(S, terrace_max_bays=3), notes)
    assert "post" not in parts and [n[0] for n in notes] == ["terrace_railing_too_long"]


def test_railing_sizes_and_the_100_mm_rule():
    for length in (80, 400, 1499, 1500, 1501, 3000, 7777, 25000):
        posts, bals = layout(length)
        assert posts[0] == 0 and posts[-1] == pytest.approx(length)
        assert max(b - a for a, b in itertools.pairwise(posts)) <= S.terrace_post_pitch_mm + 1e-6
        edges = sorted([*(p + S.terrace_post_mm / 2 for p in posts[:-1]), *(p - S.terrace_post_mm / 2 for p in posts[1:])]
                       + [b + d * S.terrace_baluster_mm / 2 for b in bals for d in (-1, 1)])
        gaps = [b - a for a, b in zip(edges[1::2], edges[2::2], strict=False)]  # between solids
        assert all(g <= S.terrace_baluster_gap_mm + 1e-6 for g in gaps if g > 0)


def test_mesh_has_the_posts_balusters_and_rail_of_its_layout(tmp_path):
    p = read(make(tmp_path, RECT))
    (r,) = floor(p).roofs
    parts = build_roof_parts(r)
    per_cube = 12
    assert len(parts["baluster"].faces) // per_cube >= 8000 // S.terrace_baluster_gap_mm  # one side at least
    assert parts["post"].bounds[1][2] - parts["post"].bounds[0][2] > 0


def test_no_overlap_with_the_building_or_roofs(tmp_path):
    f = floor(read(make(tmp_path, L_PLAN)))
    meshes = build_meshes(f)
    (st,) = f.stairs
    for el in (*f.walls, *f.junctions):
        a, b = Polygon(st.polygon), Polygon(meshes[el.id].vertices[:, :2]).convex_hull
        assert a.intersection(b).area < 1e-3


def test_drawn_stair_is_used_with_a_stairwell_opening(tmp_path):
    drawn = [((1000, 1000, 5760, 2000), ((1000, 1500), (5760, 1500)))]
    p = read(make(tmp_path, L_PLAN, stairs=drawn))
    f = floor(p)
    (r,) = f.roofs
    assert r.access_kind == "drawn" and len(f.stairs) == 1 and f.stairs[0].roof_id is None
    assert Polygon(r.deck_opening).equals(Polygon(f.stairs[0].polygon))
    assert "terrace_stair_inferred" not in codes(p)
    parts = build_roof_parts(r)
    hole = Polygon(r.deck_opening).buffer(-1)
    assert not any(Point(c[:2]).within(hole) for c in parts["surface"].triangles_center)
    assert parts["surface"].is_watertight
    deck = Polygon(r.polygon)
    assert parts["surface"].area_faces[parts["surface"].face_normals[:, 2] > 0.5].sum() == pytest.approx(
        deck.area - Polygon(r.deck_opening).area)
    rail = _rail_area(parts["handrail"])
    ring = Polygon(r.deck_opening).buffer(S.terrace_post_mm / 2 + S.tolerance_mm, join_style="mitre").exterior
    open_edge = ring.difference(Polygon(r.gap))
    assert open_edge.difference(rail.buffer(5)).length == pytest.approx(0, abs=1e-3)  # guarded all round but the head
    assert Polygon(r.deck_opening).distance(Polygon(r.gap)) < 1e-3
    # the landing beyond the head is deck
    head = Polygon(r.gap).centroid
    assert Polygon(r.polygon).buffer(-S.roof_parapet_thickness_mm).contains(Point(head.x + S.terrace_landing_mm / 2, head.y))


def test_drawn_stair_with_no_landing_or_wrong_level_is_not_used(tmp_path):
    # head against the far wall: no deck beyond it
    bad = [((4000, 1000, 8640, 2000), ((4000, 1500), (8640, 1500)))]
    p = read(make(tmp_path, L_PLAN, stairs=bad))
    r = floor(p).roofs[0]
    assert r.access_kind == "inferred" and ("terrace_stair_no_landing" in codes(p) or "terrace_stair_level" in codes(p))


def test_upper_floor_gets_an_inside_stair_through_the_deck(tmp_path):
    p = read(make(tmp_path, RECT), floor_elevation=3200.0)
    f = floor(p)
    (r,), (st,) = f.roofs, f.stairs
    assert r.access == st and r.access_kind == "inferred" and st.roof_id is None  # inside: it stays with the floor
    assert r.deck_opening == st.polygon and r.gap is not None
    issue = next(i for i in p.issues if i.code == "terrace_stair_inferred")
    assert issue.severity == "warning" and "inside the top floor" in issue.message
    parts = build_roof_parts(r)  # still a deck with a railing all round
    assert {"surface", "parapet", "post", "handrail", "baluster"} <= set(parts)


def test_no_room_for_a_stair_is_reported(tmp_path):
    p = read(make(tmp_path, [(0, 0), (1500, 0), (1500, 1500), (0, 1500)]))
    f = floor(p)
    assert f.stairs == [] and "terrace_no_stair" in codes(p) and floor(p).roofs[0].kind == "terrace"


def test_neighbouring_part_blocks_the_stair(tmp_path):
    """Two detached parts: the stair of the first never lands on the second."""
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for ox in (0, 9200):
        outer = Polygon([(ox, 0), (ox + 9000, 0), (ox + 9000, 3000), (ox, 3000)])
        for g in (outer, outer.buffer(-WALL, join_style="mitre")):
            c = list(g.exterior.coords)
            for a, b in itertools.pairwise(c):
                msp.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    doc.saveas(tmp_path / "two.dxf")
    f = floor(read(tmp_path / "two.dxf"))
    deck = unary_union([Polygon(r.polygon) for r in f.roofs])
    for st in f.stairs:
        assert Polygon(st.polygon).intersection(deck).area < 1e-3


def test_user_railing_height_wins(tmp_path):
    p = read(make(tmp_path, RECT))
    p2 = read_dxf(make(tmp_path, RECT, name="q"), 3000, ceiling_height=3000, building_type="residential",
                  params={"roof_type": "terrace", "railing_height": 1000})
    (r,) = floor(p2).roofs
    assert (r.railing_height.value, r.railing_height.source) == (1000.0, "user_provided")
    assert build_roof_parts(r)["handrail"].bounds[1][2] == pytest.approx(r.base_elevation.value + r.thickness.value + 1000)
    assert floor(p).roofs[0].railing_height.value == S.terrace_railing_mm


def test_exports_keep_the_parts_separate(tmp_path):
    p = read(make(tmp_path, RECT))
    (r,) = floor(p).roofs
    scene = build_scene(p)
    names = set(scene.geometry)
    for part in ("post", "handrail", "baluster", "parapet", "coping"):
        assert f"{r.id}-{part}" in names
    for part in ("post", "handrail", "baluster"):
        m = scene.geometry[f"{r.id}-{part}"]
        assert m.metadata["type"] == "roof_part" and m.metadata["part"] == part and m.metadata["kind"] == "terrace"
    deck = scene.geometry[r.id]
    assert deck.metadata["type"] == "roof"
    st = scene.geometry[floor(p).stairs[0].id]
    assert st.metadata["roof_id"] == r.id
    data, issues = build_ifc([(p, (0.0, 0.0))])
    assert data.startswith(b"ISO-10303-21")
    assert {i["code"] for i in issues if "roof" in i["element"]} == {"ifc_railing_proxy"}
    assert len([i for i in issues if i["code"] == "ifc_railing_proxy"]) == 3


def test_obj_export_has_the_railing_parts(tmp_path):
    text, _ = build_obj([(read(make(tmp_path, RECT)), (0.0, 0.0))])
    assert all(f"roof-001-{part}" in text for part in ("post", "handrail", "baluster"))


def test_other_roof_types_are_unchanged(tmp_path):
    p = read(make(tmp_path, RECT), roof="flat")
    (r,) = floor(p).roofs
    assert r.kind == "flat" and r.access is None and r.railing_height is None and floor(p).stairs == []
    assert set(build_roof_parts(r)) == {"surface", "parapet", "coping"}


def test_drawn_stair_without_riser_height_is_reported_not_a_crash(tmp_path):
    from api.engine.geometry2d.terrace import plan_terrace

    p = read(make(tmp_path, L_PLAN, stairs=[((1000, 1000, 5760, 2000), ((1000, 1500), (5760, 1500)))]))
    f = floor(p)
    (r,) = f.roofs
    broken = f.stairs[0].model_construct(**{**f.stairs[0].__dict__, "riser_height": None})
    tp = plan_terrace(r.model_copy(update={"access": None, "gap": None, "deck_opening": None}), [broken], [], f.openings,
                      f.walls, f.finished_level_mm, False)
    assert "terrace_stair_level" in [i.code for i in tp.issues] and tp.access is None
