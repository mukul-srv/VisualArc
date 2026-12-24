"""House styles: the roof, shades, stair cabin and open courtyards follow the kind of house (CI, no database)."""

import ezdxf
import pytest
from roofkit import sheet
from shapely.geometry import Point, Polygon
from test_terrace import codes, floor

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.check import check_glb
from api.engine.exporters.glb import build_scene, export_glb
from api.engine.exporters.ifc import build_ifc
from api.engine.geometry3d.facade import build_facade
from api.engine.geometry3d.roof_parts import build_roof_parts
from api.engine.settings import DEFAULTS

S = DEFAULTS
T = 200
STAIR = ((3000, 3000, 7760, 4200), ((3000, 3600), (7760, 3600)))
COURT = (6000, 5500, 9000, 7500)


def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _plan(tmp_path, labels=(), stair=None, court=None, windows=()):
    """12 x 10 m box with 200 mm walls; `court` is the clear inside of a walled courtyard; windows in the y = 0 wall."""
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()

    def ring(pts, layer="A-WALL"):
        msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer})

    ring(_rect(0, 0, 12000, 10000))
    ring(_rect(T, T, 12000 - T, 10000 - T))
    if court:
        x0, y0, x1, y1 = court
        ring(_rect(*court))
        ring(_rect(x0 - T, y0 - T, x1 + T, y1 + T))
    for x0, x1 in windows:
        ring(_rect(x0, 0, x1, T), "A-GLAZ")
    if stair:
        box, (a, b) = stair
        ring(_rect(*box), "A-FLOR-STRS")
        msp.add_line(a, b, dxfattribs={"layer": "A-FLOR-STRS"})
    for text, x, y in labels:
        msp.add_text(text, dxfattribs={"insert": (x, y), "height": 200, "layer": "A-AREA-IDEN"})
    doc.saveas(tmp_path / "p.dxf")
    return tmp_path / "p.dxf"


def _read(path, building="residential", hint=None, **params):
    return read_dxf(path, 3000, ceiling_height=3000, building_type=building, params=params, style_hint=hint)


def _roof(p):
    (r,) = floor(p).roofs
    return r


def _checked(p):
    """Every roof and facade part is a closed solid and the built 3D model matches the canonical model."""
    f, parts = floor(p), build_roof_parts(_roof(p))
    if _roof(p).kind != "flat":  # a sloped roof's top, underside and edge are three materials of one solid
        parts = {"sheet": sheet(parts), **{k: m for k, m in parts.items() if k not in ("surface", "soffit", "fascia")}}
    for m in (*parts.values(), *(v.mesh for v in build_facade(f, True).parts.values())):
        assert m.is_watertight and m.volume > 0
    assert not check_glb(p, export_glb(build_scene(p)))


def test_indian_house_has_a_parapet_cabin_and_window_shades(tmp_path):
    p = _read(_plan(tmp_path, [("POOJA", 1000, 1500)], STAIR, windows=[(8500, 9700)]))
    r, param = _roof(p), p.parameters["house_style"]
    assert (param.value, param.source) == ("indian", "inferred")
    style = S.house_style("indian")
    assert (r.kind, r.covering, r.cabin is not None, floor(p).sunshade.value) == ("flat", style.deck, True, style.sunshade_mm)
    assert {"roof_style_assumed", "roof_cabin_assumed"} <= set(codes(p))
    parts = build_roof_parts(r)
    deck = parts["surface"].bounds[1][2]
    assert parts["coping"].bounds[1][2] - deck == pytest.approx(style.parapet_mm)
    assert parts["cabin_roof"].bounds[1][2] - deck == pytest.approx(S.cabin_height_mm + S.cabin_roof_mm)
    # the cabin covers the stair opening, which goes through the roof and the ceiling
    assert Polygon(r.cabin.inside).buffer(1).covers(Polygon(r.deck_opening))
    assert any(Polygon(h).buffer(1).covers(Polygon(r.deck_opening)) for h in floor(p).ceilings[0].holes)
    shades = [v for v in build_facade(floor(p), True).parts.values() if v.part == "sunshade"]
    windows = [o for o in floor(p).openings if o.kind == "window"]
    assert len(shades) == len(windows) == 1
    (x0, y0, _), (x1, _, _) = shades[0].mesh.bounds
    assert x0 < 8500 and x1 > 9700 and y0 < -style.sunshade_mm + 100
    _checked(p)


def test_cabin_door_opens_on_the_deck(tmp_path):
    r = _roof(_read(_plan(tmp_path, stair=STAIR), house_style="indian"))
    door, deck = Polygon(r.cabin.door), Polygon(r.polygon)
    outside = door.buffer(S.terrace_landing_mm / 2).difference(Polygon(r.cabin.polygon))
    assert Polygon(r.cabin.polygon).buffer(1).covers(door)
    assert deck.intersection(outside).area > 0.5 * outside.area


def test_no_drawn_stair_makes_no_cabin(tmp_path):
    p = _read(_plan(tmp_path), house_style="indian")
    assert _roof(p).cabin is None and not {"roof_cabin_assumed", "roof_cabin_skipped"} & set(codes(p))


def test_plain_house_stays_as_the_preset_says(tmp_path):
    p = _read(_plan(tmp_path, [("BEDROOM", 1000, 1500)], STAIR, windows=[(8500, 9700)]))
    assert (p.parameters["house_style"].value, p.parameters["house_style"].source) == ("classic", "defaulted")
    assert _roof(p).kind == S.preset("residential").roof_type
    assert _roof(p).cabin is None and not floor(p).sunshade


@pytest.mark.parametrize("style", [n for n, _ in S.house_styles])
def test_every_style_builds_a_checked_model(tmp_path, style):
    p = _read(_plan(tmp_path, stair=STAIR, windows=[(8500, 9700)]), house_style=style)
    want = S.house_style(style)
    assert p.parameters["house_style"].source == "user_provided"
    assert _roof(p).kind == (want.roof_type or S.preset("residential").roof_type)
    assert "roof_style_assumed" not in codes(p)
    _checked(p)


def test_a_given_roof_type_beats_the_style(tmp_path):
    p = _read(_plan(tmp_path, [("POOJA", 1000, 1500)]), roof_type="hip")
    assert _roof(p).kind == "hip" and "roof_style_assumed" not in codes(p)


def test_a_stair_that_ends_at_the_courtyard_does_not_reach_the_terrace(tmp_path):
    p = _read(_plan(tmp_path, [("OPEN TO SKY", 7000, 3300)], court=(6000, 2500, 9000, 4500),
                    stair=((1800, 3000, 5800, 4000), ((1800, 3500), (5800, 3500)))), roof_type="terrace")
    r = _roof(p)
    if r.gap:
        assert not any(Polygon(h).intersects(Polygon(r.gap)) for h in r.holes)
    assert r.holes and not r.deck_opening


@pytest.mark.parametrize("params", [{"house_style": "indian"}, {"roof_type": "hip"}])
def test_courtyard_is_open_through_roof_and_ceiling(tmp_path, params):
    p = _read(_plan(tmp_path, [("OPEN TO SKY", 6500, 6500)], court=COURT), **params)
    r, middle = _roof(p), Point(7500, 6500)
    (hole,) = r.holes
    assert r.kind == "flat" and Polygon(hole).contains(middle)
    assert ("roof_courtyard_flat" in codes(p)) == ("roof_type" in params)  # a sloped roof made flat says so
    for m in build_roof_parts(r).values():
        assert not any(t.area > 1 and t.contains(middle) for t in (Polygon(v[:, :2]).convex_hull for v in m.triangles))
    assert not any(Polygon(c.polygon, c.holes).contains(middle) for c in floor(p).ceilings)
    _checked(p)


def test_a_hint_from_another_floor_is_followed_but_is_not_this_floors_own(tmp_path):
    p = _read(_plan(tmp_path), hint="gulf")
    assert _roof(p).kind == "flat"
    assert (p.parameters["house_style"].value, p.parameters["house_style"].source) == ("gulf", "defaulted")
    own = _read(_plan(tmp_path, [("POOJA", 1000, 1500)]), hint="gulf")
    assert own.parameters["house_style"].value == "indian"


def test_ifc_keeps_the_cabin_and_the_open_courtyard(tmp_path):
    p = _read(_plan(tmp_path, [("OPEN TO SKY", 6500, 6500)], STAIR, COURT), house_style="indian")
    assert _roof(p).cabin and _roof(p).holes
    data, issues = build_ifc([(p, (0.0, 0.0))])
    assert data.startswith(b"ISO-10303-21")
    assert [i["code"] for i in issues if "cabin" in i["code"]] == ["ifc_cabin_proxy"] * 3
