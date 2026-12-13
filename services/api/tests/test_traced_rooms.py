"""Traced / unmapped drawings (R4 S4): fragments of one wall are joined, open drawn walls are closed when they would
make no room at all, and a traced room name closes its own room over narrow gaps."""

from dataclasses import replace
from pathlib import Path

import ezdxf
import pytest

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.canonical.model import SourceRef
from api.engine.geometry2d.rooms import Label, find_rooms
from api.engine.geometry2d.walls import PairedWall, Segment, pair_walls
from api.engine.settings import DEFAULTS

ROOT = Path(__file__).resolve().parents[3]

def _pieces(gap):
    """Two collinear pieces of a 200 wall, `gap` mm apart."""
    return [Segment(f"{n}{k}", "L", (x0, y), (x1, y)) for k, (x0, x1) in enumerate(((0, 2000), (2000 + gap, 4000)))
            for n, y in (("a", 0), ("b", 200))]


INFERRED = replace(DEFAULTS, merge_wall_fragments_handles=frozenset({"a0", "a1", "b0", "b1"}))


@pytest.mark.parametrize("gap, walls", [(300, 1), (350, 1), (351, 2), (800, 2)])
def test_inferred_pieces_are_joined_up_to_the_merge_gap_only(gap, walls):
    found, issues = pair_walls(_pieces(gap), INFERRED)
    assert len(found) == walls
    assert bool([i for i in issues if i.code == "wall_fragments_merged"]) == (walls == 1)


@pytest.mark.parametrize("gap", [100, 300, 350])
def test_explicit_walls_keep_their_small_gaps(gap):
    for settings in (DEFAULTS, replace(DEFAULTS, merge_wall_fragments_handles=frozenset({"a0", "b0"}))):  # one side drawn
        found, issues = pair_walls(_pieces(gap), settings)
        assert len(found) == 2 and not [i for i in issues if i.code == "wall_fragments_merged"]


def test_a_marker_in_the_gap_is_never_closed_over():
    assert len(pair_walls(_pieces(320), INFERRED, [(2000, 0, 2320, 200)])[0]) == 2


def test_a_clean_plan_gets_no_closing_fallback():
    p = read_dxf(ROOT / "fixtures/input/fixture_a.dxf", 3000, ceiling_height=3000)
    assert p.buildings[0].floors[0].rooms and not [i for i in p.issues if i.code == "room_closed_over_gaps"]


def test_drawn_walls_that_close_no_room_report_the_fallback_closure(tmp_path):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for x0, x1 in ((0, 1700), (2500, 4200)):  # the south wall, an 800 mm doorway with no marker or jambs
        for y in (0, 200):
            msp.add_line((x0, y), (x1, y), dxfattribs={"layer": "A-WALL"})
    for x0, y0, x1, y1 in ((0, 200, 0, 3000), (200, 200, 200, 2800), (4000, 200, 4000, 2800), (4200, 200, 4200, 3000),
                           (200, 2800, 4000, 2800), (0, 3000, 4200, 3000)):
        msp.add_line((x0, y0), (x1, y1), dxfattribs={"layer": "A-WALL"})
    doc.saveas(tmp_path / "open.dxf")
    off = read_dxf(tmp_path / "open.dxf", 3000, ceiling_height=3000, settings=replace(DEFAULTS, close_rooms_when_none=False, bridge_unmarked_gaps=False))
    on = read_dxf(tmp_path / "open.dxf", 3000, ceiling_height=3000, settings=replace(DEFAULTS, bridge_unmarked_gaps=False))
    assert not off.buildings[0].floors[0].rooms
    assert on.buildings[0].floors[0].rooms and "room_closed_over_gaps" in [i.code for i in on.issues]


def _box(doorway):
    """A 4 x 3 m room of 200 walls; the south wall has a `doorway` mm gap in the middle."""
    half = doorway / 2
    walls = [
        PairedWall("s1", (0, 0), (2000 - half, 0), 200, ()), PairedWall("s2", (2000 + half, 0), (4000, 0), 200, ()),
        PairedWall("n", (0, 3000), (4000, 3000), 200, ()),
        PairedWall("w", (0, -100), (0, 3100), 200, ()), PairedWall("e", (4000, -100), (4000, 3100), 200, ()),
    ]
    return walls


def _label(inferred=True):
    return Label("CHAMBER", (2000, 1500), SourceRef(layer="L", entity_handle="1"), inferred=inferred)


def test_a_traced_name_closes_its_room_over_a_doorway_and_marks_it_inferred():
    rooms, issues = find_rooms(_box(800), [], [_label()])
    (r,) = rooms
    assert r.name == "CHAMBER" and r.name_inferred and 10.5 < r.area / 1e6 < 11.5
    assert "room_closed_over_gaps" in [i.code for i in issues]


def test_a_wide_opening_and_a_drawn_label_close_nothing():
    for walls, label in ((_box(1500), _label()), (_box(800), _label(inferred=False))):
        rooms, issues = find_rooms(walls, [], [label])
        assert not rooms and "room_closed_over_gaps" not in [i.code for i in issues]
