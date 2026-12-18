"""Inferred floor boundaries for plans with an outside room (bay, curved bay) and a round room.
Plans are generated here with ezdxf; expected areas come from the generating dimensions."""

import math

import ezdxf
import pytest
from shapely.geometry import Polygon

from api.engine.adapters.dxf.reader import read_dxf

T = 200.0
W, D = 6000.0, 4000.0  # outer size of the house


def _plan(tmp_path, draw):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    doc.layers.add("A-WALL")
    draw(doc.modelspace())
    path = tmp_path / "plan.dxf"
    doc.saveas(path)
    return read_dxf(path)


def _wall(msp, *pts, close=False):
    msp.add_lwpolyline(pts, close=close, dxfattribs={"layer": "A-WALL"})


def _house(msp):
    _wall(msp, (0, 0), (W, 0), (W, D), (0, D), close=True)
    _wall(msp, (T, T), (W - T, T), (W - T, D - T), (T, D - T), close=True)


def _bay(msp):
    _house(msp)
    # room 2000 x 1500 (inside faces) outside the top wall, x 2000..4000
    _wall(msp, (1800, D), (1800, D + 1700), (4200, D + 1700), (4200, D))
    _wall(msp, (2000, D), (2000, D + 1500), (4000, D + 1500), (4000, D))


def _curved_bay(msp):
    _house(msp)
    for r in (1500, 1300):
        msp.add_arc((3000, D), r, 0, 180, dxfattribs={"layer": "A-WALL"})


def _round(msp):
    for r in (3000, 2750):
        msp.add_circle((0, 0), r, dxfattribs={"layer": "A-WALL"})


def _result(tmp_path, draw):
    project = _plan(tmp_path, draw)
    return project, {i.code for i in project.issues}


@pytest.mark.parametrize(
    ("draw", "area"),
    [
        (_bay, (W - 2 * T) * (D - 2 * T) + 2000 * 1500),
        (_curved_bay, (W - 2 * T) * (D - 2 * T) + math.pi * 1300**2 / 2),
        (_round, math.pi * 2750**2),
    ],
    ids=["bay", "curved_bay", "round"],
)
def test_outside_room_and_round_room_infer_one_floor(tmp_path, draw, area):
    project, issues = _result(tmp_path, draw)
    assert "floor_boundary_not_inferred" not in issues
    assert "floor_boundary_inferred" in issues
    floors = [Polygon(b.polygon) for bl in project.buildings for fl in bl.floors for b in fl.boundaries]
    assert sum(f.area for f in floors) == pytest.approx(area, rel=0.02)
