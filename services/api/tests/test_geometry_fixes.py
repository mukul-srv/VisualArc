"""R9: geometry correctness fixes (diagonal floor boundary, report footprint, label on a room edge, IFC roof fallback)."""

from pathlib import Path

import pytest
from shapely.geometry import Polygon
from shapely.ops import unary_union

from api.engine.canonical.model import (
    Building,
    Floor,
    LineGeometry,
    Measured,
    Project,
    SourceRef,
    Wall,
)
from api.engine.exporters.ifc import build_ifc
from api.engine.exporters.report import _footprint
from api.engine.geometry2d.floor import closed_outer_perimeter
from api.engine.geometry2d.rooms import Label, find_rooms
from api.engine.geometry2d.walls import JunctionPiece, PairedWall

OUTLINE = [(0, 0), (6000, 0), (6000, 3000), (3000, 4732), (0, 4732)]  # one wall at 30 degrees


def _walls(pts, t=200.0):
    return [PairedWall(f"w{i}", pts[i], pts[(i + 1) % len(pts)], t, ()) for i in range(len(pts))]


def _corner_pieces(pts, walls, t=200.0):
    ring = Polygon(pts).buffer(t / 2, join_style="mitre").difference(Polygon(pts).buffer(-t / 2, join_style="mitre"))
    gap = ring.difference(unary_union([w.rect() for w in walls]).buffer(1e-6))
    return [JunctionPiece(f"j{i}", list(g.exterior.coords)[:-1], []) for i, g in enumerate(getattr(gap, "geoms", [gap]))
            if g.area > 1]


def test_a_closed_outline_with_a_30_degree_wall_infers_a_boundary():
    walls = _walls(OUTLINE)
    inside = closed_outer_perimeter(walls, _corner_pieces(OUTLINE, walls))
    assert inside is not None and inside.area == pytest.approx(Polygon(OUTLINE).buffer(-100, join_style="mitre").area, rel=1e-3)


def test_a_label_on_a_room_edge_is_placed():
    pts = [(0, 0), (5000, 0), (5000, 5000), (0, 5000)]
    walls = _walls(pts)
    ref = SourceRef(layer="TEXT", entity_handle="1")
    rooms, issues = find_rooms(walls, _corner_pieces(pts, walls), [Label("Hall", (100, 2500), ref)])  # on the inner face
    assert "room_label_unplaced" not in {i.code for i in issues} and rooms[0].name == "Hall"


def test_report_footprint_of_a_diagonal_wall_is_its_rectangle_bounds():
    w = Wall(id="w", centreline=LineGeometry(start=(0, 0), end=(3000, 1732)),
             thickness=Measured(value=200, source="source_extracted"), height=Measured(value=2700, source="user_provided"),
             sources=[SourceRef(layer="A-WALL", entity_handle="1")])
    f = Floor(id="f", name="L0", elevation=Measured(value=0, source="defaulted"), walls=[w])
    p = Project(id="p", source_file="x.dxf", buildings=[Building(id="b", floors=[f])])
    from shapely.geometry import LineString

    x0, y0, x1, y1 = LineString([(0, 0), (3000, 1732)]).buffer(100, cap_style="flat").bounds
    assert _footprint(p) == pytest.approx((x1 - x0, y1 - y0))


def test_a_roof_without_a_soffit_exports_as_a_flat_roof_with_an_issue(monkeypatch):
    from api.engine.exporters import ifc

    fixtures = Path(__file__).resolve().parents[3] / "fixtures" / "expected"
    p = Project.model_validate_json((fixtures / "fixture_roofs.canonical.json").read_text("utf-8"))
    real = ifc.build_roof_parts
    monkeypatch.setattr(ifc, "build_roof_parts", lambda r, *a, **k: {k2: m for k2, m in real(r, *a, **k).items() if k2 != "soffit"})
    _, issues = build_ifc([(p, (0, 0))])
    assert "ifc_roof_fallback" in {i["code"] for i in issues}


def test_a_zero_length_wall_does_not_break_the_boundary_or_the_footprint():
    pts = [(0, 0), (4000, 0), (4000, 4000), (0, 4000)]
    walls = [*_walls(pts), PairedWall("z", (2000, 2000), (2000, 2000), 200, ())]
    closed_outer_perimeter(walls, _corner_pieces(pts, walls[:4]))  # no ZeroDivisionError
    w = Wall(id="z", centreline=LineGeometry(start=(5, 5), end=(5, 5)),
             thickness=Measured(value=200, source="source_extracted"), height=Measured(value=2700, source="user_provided"),
             sources=[SourceRef(layer="A-WALL", entity_handle="1")])
    try:
        f = Floor(id="f", name="L0", elevation=Measured(value=0, source="defaulted"), walls=[w])
    except ValueError:
        return  # the model refuses a zero-length wall: unreachable from a Project
    assert _footprint(Project(id="p", source_file="x.dxf", buildings=[Building(id="b", floors=[f])])) == (200, 200)


def test_boundary_labels_go_to_the_room_they_touch():
    # two rooms side by side sharing a 200 mm wall; a label on each room's inner face of that wall
    pts = [(0, 0), (8000, 0), (8000, 4000), (0, 4000)]
    walls = [*_walls(pts), PairedWall("mid", (4000, 0), (4000, 4000), 200, ())]
    pieces = _corner_pieces(pts, walls[:4])
    ref = SourceRef(layer="TEXT", entity_handle="1")
    rooms, _ = find_rooms(walls, pieces, [Label("West", (3900, 2000), ref), Label("East", (4100, 2000), ref)])
    assert sorted((r.name, min(p[0] for p in r.polygon)) for r in rooms) == [("East", 4100.0), ("West", 100.0)]
