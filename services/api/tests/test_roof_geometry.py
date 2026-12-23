"""Roof forms and parts on synthetic outlines (engine only, no database)."""

import math
from dataclasses import replace
from pathlib import Path

import ifcopenshell
import numpy as np
import pytest
from roofkit import sheet, volume_of_overlap, z_at
from shapely import affinity
from shapely.geometry import MultiPoint, Polygon

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.canonical.model import Measured, Param, Roof
from api.engine.exporters.ifc import build_ifc
from api.engine.geometry2d import roofs as roofs_mod
from api.engine.geometry2d.roofs import (
    Outline,
    eave_ring,
    plan_roofs,
    straight_eaves,
    wall_outlines,
)
from api.engine.geometry2d.skeleton import SkeletonError, straight_skeleton
from api.engine.geometry3d.roof_parts import _is_ridge, build_roof_parts
from api.engine.settings import DEFAULTS

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "input"
BASE, ET = 3000.0, DEFAULTS.roof_edge_mm
TAN30 = math.tan(math.radians(30))
L = [(0, 0), (8000, 0), (8000, 4000), (4000, 4000), (4000, 8000), (0, 8000)]
T = [(0, 0), (9000, 0), (9000, 3000), (6000, 3000), (6000, 8000), (3000, 8000), (3000, 3000), (0, 3000)]
U = [(0, 0), (9000, 0), (9000, 8000), (6000, 8000), (6000, 3000), (3000, 3000), (3000, 8000), (0, 8000)]
SLANTED = [(0, 0), (8000, 0), (9000, 5000), (500, 4000)]
CONCAVE = [(0, 0), (8000, 0), (8000, 6000), (4000, 2000), (0, 6000)]
ARC = [(5000 * math.cos(a / 16 * math.pi), 3000 * math.sin(a / 16 * math.pi)) for a in range(16)]  # a half ellipse, 16 segments
RECT = [(0, 0), (7000, 0), (7000, 4000), (0, 4000)]


def _roof(points, requested="hip", pitch=30.0, settings=DEFAULTS):
    """The Roof the reader would record for a wall outline (planner output, same fields)."""
    (pl,), issues = plan_roofs([Outline(points, "walls", [])], requested, pitch, settings)
    kw = {}
    if pl.kind == "flat":
        kw = {"thickness": Measured(value=200.0, source="defaulted"),
              "parapet_height": Measured(value=settings.roof_parapet_mm, source="defaulted")}
    else:
        kw = {"overhang": Measured(value=pl.eave, source="defaulted"), "verge_overhang": Measured(value=pl.verge, source="defaulted"),
              "edge_thickness": Measured(value=settings.roof_edge_mm, source="defaulted"),
              "pitch": Param(value=pitch, unit="deg", source="defaulted"), "ridge_axis": pl.ridge_axis,
              "ridge_deg": pl.ridge_deg, "rise_deg": pl.rise_deg, "ridge_height": Measured(value=pl.ridge_height, source="inferred")}
    r = Roof(id="roof-001", kind=pl.kind, requested=requested, polygon=points, outline_source="walls",
             base_elevation=Measured(value=BASE, source="inferred"), **kw)
    return r, issues


def _edge_mids(points):
    return [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(points, points[1:] + points[:1], strict=True)]


@pytest.mark.parametrize("name", ["L", "T", "U", "SLANTED", "CONCAVE", "ARC"])
def test_hip_over_any_polygon_is_a_closed_sheet_through_the_wall_tops(name):
    pts = globals()[name]
    r, issues = _roof(pts, "hip")
    assert r.kind == "hip" and not issues
    parts = build_roof_parts(r)
    s = sheet(parts)
    q = Polygon(eave_ring(pts, r.overhang.value))
    assert s.is_watertight and s.is_winding_consistent
    assert s.volume == pytest.approx(q.area * ET)  # a thin sheet of constant thickness, never a wedge
    soffit = parts["soffit"]
    for x, y in _edge_mids(pts):  # eaves plane: the underside passes through every wall top
        assert z_at(soffit, x, y, up=False) == pytest.approx(BASE, abs=1e-6)
    top = z_at(parts["surface"], *Polygon(pts).representative_point().coords[0], up=True)
    assert top > BASE + ET
    assert max(soffit.vertices[:, 2]) - BASE == pytest.approx(r.ridge_height.value, rel=1e-9)
    assert min(s.vertices[:, 2]) == pytest.approx(BASE - r.overhang.value * TAN30)  # eave edge below the wall tops, same plane


@pytest.mark.parametrize("name", ["L", "T", "U", "CONCAVE"])
def test_wings_and_reflex_corners_get_valleys_and_ridge_caps_only_on_convex_edges(name):
    pts = globals()[name]
    r, _ = _roof(pts, "hip")
    sk = straight_skeleton(eave_ring(pts, r.overhang.value))
    from api.engine.geometry3d.roof_parts import _hip

    faces, arcs, _ = _hip(r, BASE, TAN30, r.overhang.value, r.verge_overhang.value, ET, DEFAULTS, [])
    valleys = [a for a in arcs if not _is_ridge(faces[a[2]], faces[a[3]])]
    reflex = sum(1 for i, p in enumerate(pts)
                 if (p[0] - pts[i - 1][0]) * (pts[(i + 1) % len(pts)][1] - p[1]) - (p[1] - pts[i - 1][1]) * (pts[(i + 1) % len(pts)][0] - p[0]) < 0)
    assert len(sk.faces) == len(sk.ring) and len(valleys) >= reflex > 0  # a valley starts at every reflex corner
    assert len(valleys) < len(arcs)  # and the rest are hips and ridges
    assert parts_of(r)["ridge"].is_watertight


def parts_of(r):
    return build_roof_parts(r)


def test_ridge_caps_sit_on_the_roof_and_do_not_sink_into_it():
    r, _ = _roof(L, "hip")
    parts = build_roof_parts(r)
    cap, surf = parts["ridge"], parts["surface"]
    heights = {round(z - z_at(surf, x, y, up=True), 3) for x, y, z in cap.vertices}
    # every corner lies on a roof face or above it: one cap height at the ridge, thinner toward the cap's edge
    low, high = DEFAULTS.roof_ridge_cap_edge_mm, DEFAULTS.roof_ridge_cap_h_mm
    assert heights >= {0.0, low, high} and all(h == 0.0 or low <= h <= high for h in heights)
    assert Polygon(eave_ring(L, r.overhang.value)).buffer(1e-3).covers(MultiPoint(cap.vertices[:, :2]))  # ends at the eave
    for x, y, z in {tuple(np.round(v, 6)) for v in cap.vertices}:
        assert z >= z_at(surf, x, y, up=True) - 1e-6
    assert volume_of_overlap(cap, sheet(parts), n=1500) == 0.0


def test_parts_do_not_overlap_each_other():
    for pts, kind in ((RECT, "gable"), (L, "hip"), (SLANTED, "shed")):
        r, _ = _roof(pts, kind)
        parts = build_roof_parts(r)
        s = sheet(parts)
        assert volume_of_overlap(s, s, n=300) > 0  # the check can see an overlap
        for name, m in parts.items():
            if name in ("surface", "soffit", "fascia"):
                continue
            assert m.is_watertight and m.volume > 0, (kind, name)
            assert volume_of_overlap(m, s, n=1500) == 0.0, (kind, name)


def test_gable_on_a_rotated_rectangle_has_a_ridge_along_its_long_axis():
    poly = affinity.rotate(Polygon(RECT), 25, origin=(0, 0))
    pts = list(poly.exterior.coords)[:-1]
    r, issues = _roof(pts, "gable")
    assert r.kind == "gable" and not issues and r.ridge_axis is None
    assert r.ridge_deg == pytest.approx(25.0)
    assert r.ridge_height.value == pytest.approx(2000 * TAN30)  # half the 4000 span x tan pitch
    parts = build_roof_parts(r)
    s = sheet(parts)
    assert s.is_watertight and s.volume == pytest.approx((7000 + 600) * (4000 + 1000) * ET)  # verges 300, eaves 500
    cx, cy = poly.centroid.coords[0]
    assert z_at(parts["soffit"], cx, cy, up=False) == pytest.approx(BASE + 2000 * TAN30)
    g = parts["gable_wall"]  # a triangle at each end wall, up to the ridge
    assert g.is_watertight and g.bounds[1][2] == pytest.approx(BASE + 2000 * TAN30)
    assert g.volume == pytest.approx(2 * 0.5 * 4000 * 2000 * TAN30 * (DEFAULTS.roof_gable_wall_mm + DEFAULTS.facade_skin_mm))  # its face is flush with the wall finish


@pytest.mark.parametrize(("span", "pitch"), [(4000, 15), (4000, 30), (5000, 45), (6400, 22.5)])
def test_gable_ridge_height_is_half_the_span_times_tan_pitch(span, pitch):
    r, _ = _roof([(0, 0), (span * 2, 0), (span * 2, span), (0, span)], "gable", pitch)
    assert r.ridge_height.value == pytest.approx(span / 2 * math.tan(math.radians(pitch)))
    parts = build_roof_parts(r)
    assert max(parts["soffit"].vertices[:, 2]) - BASE == pytest.approx(r.ridge_height.value)
    assert max(parts["surface"].vertices[:, 2]) - BASE == pytest.approx(ET + r.ridge_height.value)


def test_gable_needs_a_clear_axis_otherwise_hip_with_an_issue():
    sq, issues = _roof([(0, 0), (5000, 0), (5000, 5000), (0, 5000)], "gable")
    assert sq.kind == "hip" and [i.code for i in issues] == ["roof_ridge_ambiguous"]
    el, issues = _roof(L, "gable")
    assert el.kind == "hip" and [i.code for i in issues] == ["roof_shape_unsupported"]
    assert build_roof_parts(el)["surface"].is_empty is False


@pytest.mark.parametrize("pts", [RECT, SLANTED, L])
def test_shed_rises_to_one_side_and_its_high_wall_reaches_the_underside(pts):
    r, issues = _roof(pts, "shed")
    assert r.kind == "shed" and r.rise_deg is not None
    assert {i.code for i in issues} <= {"roof_shed_rise_high"}  # the 30 deg pitch here is explicit, so it is kept and reported
    parts = build_roof_parts(r)
    s = sheet(parts)
    assert s.is_watertight
    ux, uy = math.cos(math.radians(r.rise_deg)), math.sin(math.radians(r.rise_deg))
    depth = max(ux * x + uy * y for x, y in pts) - min(ux * x + uy * y for x, y in pts)
    assert r.ridge_height.value == pytest.approx(depth * TAN30)
    soffit = parts["soffit"]
    lows = [p for p in pts if abs(ux * p[0] + uy * p[1] - min(ux * x + uy * y for x, y in pts)) < 1e-6]
    assert lows and z_at(soffit, *lows[0], up=False) == pytest.approx(BASE)  # the low side sits on the wall tops
    w = parts["gable_wall"]
    assert w.is_watertight and w.bounds[0][2] == pytest.approx(BASE)
    # the wall rises exactly to the underside: every top vertex of it lies on the sheet's underside
    for x, y, z in {tuple(v) for v in w.vertices if v[2] > BASE + 1e-6}:
        assert z == pytest.approx(z_at(soffit, x, y, up=False), abs=1e-6)


def test_flat_roof_has_a_parapet_and_coping_from_settings():
    r, issues = _roof(RECT, "flat", None)
    assert r.kind == "flat" and not issues
    parts = build_roof_parts(r)
    top = BASE + r.thickness.value
    assert parts["surface"].bounds[:, 2].tolist() == [BASE, top]
    assert parts["parapet"].bounds[:, 2].tolist() == [BASE, top + DEFAULTS.roof_parapet_mm - DEFAULTS.roof_coping_mm]
    assert parts["coping"].bounds[:, 2].tolist() == [top + DEFAULTS.roof_parapet_mm - DEFAULTS.roof_coping_mm, top + DEFAULTS.roof_parapet_mm]
    assert all(m.is_watertight for m in parts.values())
    t, k = DEFAULTS.roof_parapet_thickness_mm, DEFAULTS.facade_skin_mm
    out, slab, inner = (7000 + 2 * k) * (4000 + 2 * k), 7000 * 4000, (7000 - 2 * t) * (4000 - 2 * t)
    assert parts["surface"].volume == pytest.approx(slab * r.thickness.value)
    # the edge of the slab stands out as a band below it
    band = (7000 + 2 * (k + DEFAULTS.roof_band_mm)) * (4000 + 2 * (k + DEFAULTS.roof_band_mm))
    assert parts["parapet"].volume == pytest.approx((out - inner) * (DEFAULTS.roof_parapet_mm - DEFAULTS.roof_coping_mm) + (band - slab) * r.thickness.value)
    custom = replace(DEFAULTS, roof_coping_mm=60.0, roof_coping_overhang_mm=50.0)
    assert build_roof_parts(r, custom)["coping"].bounds[:, 2].tolist()[1] - build_roof_parts(r, custom)["coping"].bounds[:, 2].tolist()[0] == 60.0
    flat = r.model_copy(update={"parapet_height": Measured(value=0.0, source="defaulted")})
    assert set(build_roof_parts(flat)) == {"surface"}  # a parapet height of 0 means none


def test_gutter_is_optional_and_follows_the_horizontal_eaves():
    r, _ = _roof(RECT, "gable")
    assert "gutter" not in build_roof_parts(r, replace(DEFAULTS, roof_gutter=False))
    g = build_roof_parts(r)["gutter"]
    assert g.is_watertight
    assert g.bounds[0][1] < -500 and g.bounds[1][1] > 4500  # beyond the 500 mm eaves on both long sides
    assert g.bounds[1][2] == pytest.approx(BASE + ET - 500 * TAN30 - DEFAULTS.roof_gutter_drop_mm)  # its rim just below the roof edge
    hip = build_roof_parts(_roof(L, "hip")[0])["gutter"]  # all round, mitred at the corners
    assert hip.is_watertight and hip.volume < 0.35 * 120 * 100 * Polygon(eave_ring(L, 500.0)).length  # a channel, not a box


def test_a_gutter_round_short_edges_is_square_and_closed():
    notched = [(0, 0), (4000, 0), (4000, 60), (4060, 60), (4060, 0), (7000, 0), (7000, 4000), (0, 4000)]
    from api.engine.geometry3d.roof_parts import _gutter

    ring = [np.array([*p, 0.0]) for p in notched]
    g = _gutter(list(zip(ring, ring[1:] + ring[:1], strict=True)), DEFAULTS)
    assert g.is_watertight and g.volume > 0


def test_a_strip_covers_the_ridge_of_a_shingle_roof():
    r, _ = _roof(RECT, "gable")
    high = {c: build_roof_parts(r.model_copy(update={"covering": c}))["ridge"].bounds[1][2] for c in ("tile", "shingle", "slate", "metal")}
    assert high["tile"] - high["shingle"] == pytest.approx(DEFAULTS.roof_ridge_cap_h_mm - DEFAULTS.roof_ridge_strip_mm)
    assert high["shingle"] == high["slate"] == high["metal"]


def test_overhangs_and_thickness_come_from_settings():
    s = replace(DEFAULTS, roof_overhang_mm=450.0, roof_verge_mm=250.0, roof_edge_mm=100.0)
    r, _ = _roof(RECT, "gable", settings=s)
    assert (r.overhang.value, r.verge_overhang.value, r.edge_thickness.value) == (450.0, 250.0, 100.0)
    m = sheet(build_roof_parts(r, s))
    assert m.volume == pytest.approx((7000 + 500) * (4000 + 900) * 100)


def test_invalid_geometry_falls_back_to_a_flat_roof_with_a_recorded_issue(monkeypatch):
    bowtie = [(0, 0), (6000, 4000), (6000, 0), (0, 4000)]
    r, issues = _roof(bowtie, "hip")
    assert r.kind == "flat" and [i.code for i in issues] == ["roof_outline_invalid"]
    assert set(build_roof_parts(r)) >= {"surface", "parapet"}
    monkeypatch.setattr(roofs_mod, "straight_skeleton", lambda *a, **k: (_ for _ in ()).throw(SkeletonError("boom")))
    r, issues = _roof(L, "hip")
    assert r.kind == "flat" and [i.code for i in issues] == ["roof_skeleton_failed"] and "boom" in issues[0].message


def test_terrace_is_planned_as_a_flat_deck_and_an_unknown_type_falls_back():
    (pl,), issues = plan_roofs([Outline(RECT, "walls", [])], "terrace", None)
    assert pl.kind == "terrace" and pl.eave == 0 and not issues  # no pitch needed
    (pl,), issues = plan_roofs([Outline(RECT, "walls", [])], "dome", 30.0)
    assert pl.kind == "flat" and pl.requested == "dome" and issues[0].code == "roof_type_unsupported"


def test_hip_roof_exports_to_ifc_with_its_parts():
    p = read_dxf(FIXTURES / "fixture_roofs.dxf", 3000, ceiling_height=3000, building_type="residential",
                 params={"roof_type": "shed"})
    data, issues = build_ifc([(p, (0, 0))])
    f = ifcopenshell.file.from_string(data.decode())
    (roof,) = f.by_type("IfcRoof")
    assert roof.PredefinedType == "SHED_ROOF" and not [i for i in issues if "roof" in i["code"]]
    items = roof.Representation.Representations[0].Items
    assert len(items) == 2  # the closed sheet (surface, soffit, fascia) and the wall under its high side
    assert [e.Name for e in f.by_type("IfcBuildingElementProxy") if e.Name.endswith("-gutter")] == ["roof-001-gutter"]  # beside the roof: it must not change the roof's size


NOTCH = [(0, 0), (8000, 0), (8000, 6000), (4400, 6000), (4400, 2000), (3600, 2000), (3600, 6000), (0, 6000)]  # 800 wide slot


NO_EAVE = replace(DEFAULTS, roof_overhang_mm=0.0)  # a wavy outline's valleys are narrower than the overhang


def _jagged(n):  # a zigzag of 200 mm that no simplification removes
    return [((4000 + (200 if a % 2 else -200)) * math.cos(a / n * 2 * math.pi), (3000 + (200 if a % 2 else -200)) * math.sin(a / n * 2 * math.pi)) for a in range(n)]


def _wavy(n):
    return [((4000 + 800 * math.cos(a / n * 40 * math.pi)) * math.cos(a / n * 2 * math.pi),
             (3000 + 600 * math.cos(a / n * 40 * math.pi)) * math.sin(a / n * 2 * math.pi)) for a in range(n)]


def test_300_vertex_outline_falls_back_fast_with_an_issue():
    import time

    t = time.perf_counter()
    r, issues = _roof(_jagged(300), "hip", settings=NO_EAVE)
    parts = build_roof_parts(r)
    assert r.kind == "flat" and [i.code for i in issues] == ["roof_skeleton_failed"] and "parapet" in parts
    assert time.perf_counter() - t < 5.0


def test_80_vertex_outline_gets_a_real_hip():
    import time

    t = time.perf_counter()
    r, issues = _roof(_wavy(80), "hip", settings=NO_EAVE)
    assert r.kind == "hip" and not issues and sheet(build_roof_parts(r)).is_watertight
    assert time.perf_counter() - t < 10.0


def test_event_limit_aborts_the_skeleton_instead_of_growing():
    with pytest.raises(SkeletonError, match="events|settle"):
        straight_skeleton(_wavy(80), max_events=50)


def test_outline_above_the_vertex_limit_is_simplified_then_refused():
    s = replace(DEFAULTS, roof_skeleton_max_vertices=60)
    r, issues = _roof(_wavy(200), "hip", settings=replace(s, roof_overhang_mm=0.0))  # 200 vertices: simplified within the tolerance, still too many
    assert r.kind == "flat" and [i.code for i in issues] == ["roof_skeleton_failed"] and "limit" in issues[0].message
    arc = [(5000 * math.cos(a / 400 * math.pi), 3000 * math.sin(a / 400 * math.pi)) for a in range(400)]
    r, issues = _roof(arc, "hip", settings=replace(DEFAULTS, roof_skeleton_max_vertices=100))
    assert r.kind == "hip" and not issues  # a smooth arc simplifies to few vertices
    notes = []
    flat = _roof(_wavy(200), "hip", settings=NO_EAVE)[0].model_copy(update={"kind": "hip"})
    assert build_roof_parts(flat, s, notes)["parapet"] is not None and notes[0][0] == "roof_skeleton_failed"  # export never raises


def test_overhang_that_closes_a_notch_is_a_flat_roof_with_an_issue_not_zero_overhang():
    r, issues = _roof(NOTCH, "hip")
    assert r.kind == "flat" and [i.code for i in issues] == ["roof_overhang_closed"]
    hip = r.model_copy(update={"kind": "hip", "pitch": Param(value=30.0, unit="deg", source="defaulted"),
                               "overhang": Measured(value=500.0, source="defaulted")})
    notes = []
    parts = build_roof_parts(hip, notes=notes)  # a stored hip roof that can no longer be built
    assert "parapet" in parts and [c for c, _ in notes] == ["roof_overhang_closed"]


def test_shed_notch_keeps_the_outline_and_says_so():
    shed = _roof(RECT, "shed")[0].model_copy(update={"polygon": NOTCH, "rise_deg": 90.0})
    notes = []
    parts = build_roof_parts(shed, notes=notes)
    assert sheet(parts).is_watertight and ("roof_overhang_closed", notes[0][1]) == notes[0]
    assert sheet(parts).bounds[0][0] == 0.0  # no overhang: the outline itself


def test_cap_that_does_not_fit_is_left_out_and_recorded():
    r, _ = _roof(RECT, "hip")
    notes = []
    parts = build_roof_parts(r, replace(DEFAULTS, roof_ridge_cap_w_mm=20000.0), notes)
    assert "ridge" not in parts and {c for c, _ in notes} == {"roof_ridge_cap_omitted"}


def test_repaired_outline_is_recorded():
    r, _ = _roof([(0, 0), (6000, 4000), (6000, 0), (0, 4000)], "hip")
    notes = []
    build_roof_parts(r, notes=notes)
    assert [c for c, _ in notes] == ["roof_outline_repaired"]


def test_build_notes_reach_the_project_issues():
    p = read_dxf(FIXTURES / "fixture_roofs.dxf", 3000, ceiling_height=3000, building_type="residential",
                 params={"roof_type": "hip"}, settings=replace(DEFAULTS, roof_ridge_cap_w_mm=20000.0))
    assert "roof_ridge_cap_omitted" in [i.code for i in p.issues]
    build_ifc([(p, (0, 0))])  # and the export still works


def test_near_the_vertex_cap_the_queue_stays_small():
    import time

    t = time.perf_counter()
    sk = straight_skeleton(_wavy(110))
    assert time.perf_counter() - t < 10.0
    assert sk.pushed < 5000 and sk.pushed < DEFAULTS.roof_skeleton_max_queue  # counted pushes, no tracemalloc


def test_queue_cap_aborts_with_a_skeleton_error_and_the_roof_falls_back():
    with pytest.raises(SkeletonError, match="queued"):
        straight_skeleton(_wavy(110), max_queue=30)
    s = replace(DEFAULTS, roof_skeleton_max_queue=30, roof_overhang_mm=0.0)
    r, issues = _roof(_wavy(110), "hip", settings=s)
    assert r.kind == "flat" and [i.code for i in issues] == ["roof_skeleton_failed"] and "queued" in issues[0].message


def test_roof_parts_are_built_once_and_callers_get_copies():
    from api.engine.geometry3d import roof_parts

    r, _ = _roof(L, "hip")
    roof_parts._build_cached.cache_clear()
    a, b = build_roof_parts(r), build_roof_parts(r)
    assert roof_parts._build_cached.cache_info().hits == 1
    a["surface"].apply_translation((0, 0, 1000))  # the GLB exporter moves its meshes
    assert b["surface"].bounds[0][2] == pytest.approx(build_roof_parts(r)["surface"].bounds[0][2])


def test_default_shed_is_low_and_capped_but_a_users_pitch_wins():
    span = [(0, 0), (12000, 0), (12000, 10000), (0, 10000)]  # a 10 m span across the rise
    (pl,), issues = plan_roofs([Outline(span, "walls", [])], "shed", 30.0, pitch_given=False)
    assert pl.ridge_height <= DEFAULTS.roof_shed_max_rise_mm + 1e-6 and pl.pitch < DEFAULTS.roof_shed_pitch_deg
    assert [i.code for i in issues] == ["roof_shed_pitch_lowered"]
    (pl,), issues = plan_roofs([Outline(span, "walls", [])], "shed", 30.0, pitch_given=True)
    assert pl.pitch is None and abs(pl.ridge_height - 10000 * math.tan(math.radians(30))) < 1
    assert [i.code for i in issues] == ["roof_shed_rise_high"]
    (pl,), issues = plan_roofs([Outline([(0, 0), (6000, 0), (6000, 3000), (0, 3000)], "walls", [])], "shed", 30.0, pitch_given=False)
    assert abs(pl.pitch - DEFAULTS.roof_shed_pitch_deg) < 1e-6 and not issues  # a small span keeps the default


def test_shed_over_a_500_vertex_arc_is_simplified_fast_and_closed():
    arc = [(8000 * math.cos(a / 500 * math.pi), 5000 * math.sin(a / 500 * math.pi)) for a in range(500)]
    shed = _roof(RECT, "shed")[0].model_copy(update={"polygon": arc, "rise_deg": 90.0})
    notes = []
    parts = build_roof_parts(shed, notes=notes)
    assert sheet(parts).is_watertight
    assert len(parts["surface"].faces) <= 2 * DEFAULTS.roof_skeleton_max_vertices  # built on the capped outline, not 500 vertices
    assert "roof_shed_simplified" in {c for c, _ in notes}


def test_skeleton_of_large_symmetric_outlines_still_builds():
    from api.engine.geometry2d.skeleton import straight_skeleton

    for pts in ([(x * 6, y * 6) for x, y in L], [(x * 6, y * 6) for x, y in T]):  # 48 m and 54 m wide
        sk = straight_skeleton(pts)
        assert len(sk.faces) == len(sk.ring)
    rot = math.radians(23.0)  # a rotated outline: collinear points carry float noise above 1e-6 mm
    turned = [(x * math.cos(rot) - y * math.sin(rot), x * math.sin(rot) + y * math.cos(rot)) for x, y in T]
    mid = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(turned, turned[1:] + turned[:1], strict=True)]
    noisy = [p for pair in zip(turned, mid, strict=True) for p in pair]  # collinear midpoints on every edge
    assert len(straight_skeleton(noisy).ring) == len(T)


def test_shed_outline_that_cannot_be_simplified_enough_becomes_a_flat_roof_with_an_issue():
    zig = [(i * 10.0, 0.0 if i % 2 else 400.0) for i in range(300)] + [(2990.0, 5000.0), (0.0, 5000.0)]  # jagged beyond the 50 mm step
    (pl,), issues = plan_roofs([Outline(zig, "walls", [])], "shed", 30.0, DEFAULTS)
    assert pl.kind == "flat" and "roof_skeleton_failed" in {i.code for i in issues}


def test_shed_outline_that_collapses_to_a_line_is_a_flat_roof_not_a_crash():
    sliver = [(i * 20.0, 0.0) for i in range(200)] + [(3980.0, 0.0), (0.0, 0.0)]  # 200 vertices on one line: no area left
    (pl,), issues = plan_roofs([Outline(sliver, "walls", [])], "shed", 30.0, DEFAULTS)
    assert pl.kind == "flat" and {i.code for i in issues} & {"roof_skeleton_failed", "roof_outline_invalid"}


def test_the_node_merge_keeps_its_loud_error_for_coincident_ring_vertices():
    from api.engine.geometry2d.skeleton import SkeletonError, _faces

    ring = [(0.0, 0.0), (4000.0, 0.0), (2000.0, 2000.0), (4000.0, 4000.0), (0.0, 4000.0), (2000.0, 2000.0)]
    with pytest.raises(SkeletonError, match="merged"):
        _faces(ring, [(x, y, 0.0) for x, y in ring], [], 1e-6)  # vertices 2 and 5 are one point, not neighbours


def test_wall_pieces_abutting_to_float_noise_give_one_roof_outline_and_coplanar_facets_no_ridge():
    pieces = [Polygon([(0, 0), (1000, 0), (1000, 200), (0, 200)]),
              Polygon([(1000 + 1e-10, 0), (2000, 0), (2000, 200), (1000 + 1e-10, 200)])]
    assert len(wall_outlines(pieces)) == 1
    face = np.array([(0, 0, 0), (1000, 0, 0), (1000, 1000, 500), (0, 1000, 500)], dtype=float)
    assert not _is_ridge(face, face + [0, 0, 1e-10])


def test_a_change_of_wall_thickness_does_not_break_the_eaves():
    tol = DEFAULTS.tolerance_mm
    notched = [(0, 0), (9000, 0), (9000, 365), (8880, 365), (8880, 6000), (0, 6000)]  # a thicker corner pier
    assert Polygon(straight_eaves(notched, 250, tol)).equals(Polygon([(0, 0), (8880, 0), (8880, 6000), (0, 6000)]))
    thin = [(0, 0), (9000, 0), (9000, 6000), (8600, 6000), (8600, 5900), (0, 5900)]
    assert len(straight_eaves(thin, 250, tol)) == 4
    wings = [(0, 0), (9000, 0), (9000, 6000), (5000, 6000), (5000, 4000), (0, 4000)]
    assert Polygon(straight_eaves(wings, 250, tol)).equals(Polygon(wings))  # a real wing stays
    skewed = [(0, 0), (9000, 0), (9000, 6000), (4000, 6200), (0, 6000)]
    assert Polygon(straight_eaves(skewed, 250, tol)).equals(Polygon(skewed))


def test_a_flat_roof_shows_the_edge_of_its_slab():
    r, _ = _roof(RECT, "flat", None)
    parts = build_roof_parts(r)
    parapet = parts["parapet"]
    assert parapet.is_watertight
    out = parapet.vertices[:, 0].max() - 7000
    assert out == pytest.approx(DEFAULTS.facade_skin_mm + DEFAULTS.roof_band_mm)
    proud = parapet.vertices[parapet.vertices[:, 0] > 7000 + DEFAULTS.facade_skin_mm + 1]
    assert proud[:, 2].max() <= BASE + 200 + 1e-6  # only the slab, never the parapet
