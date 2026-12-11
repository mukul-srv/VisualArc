"""Traced / unmapped drawings (R4 S4): fragments of one wall are joined, open drawn walls are closed when they would
make no room at all, and a traced room name closes its own room over narrow gaps."""

from dataclasses import replace

from api.engine.canonical.model import SourceRef
from api.engine.geometry2d.rooms import Label, find_rooms
from api.engine.geometry2d.walls import PairedWall, Segment, pair_walls
from api.engine.settings import DEFAULTS

MERGE = replace(DEFAULTS, merge_wall_fragments_mm=DEFAULTS.trace_merge_gap_mm)


def _pieces(gap):
    """Two collinear pieces of a 200 wall, `gap` mm apart."""
    return [Segment(f"{n}{k}", "L", (x0, y), (x1, y)) for k, (x0, x1) in enumerate(((0, 2000), (2000 + gap, 4000)))
            for n, y in (("a", 0), ("b", 200))]


def test_a_small_gap_between_collinear_pieces_is_one_wall_only_when_asked():
    walls, issues = pair_walls(_pieces(300), MERGE)
    assert [(w.start[0], w.end[0]) for w in walls] == [(0, 4000)]
    assert [i.code for i in issues if i.code == "wall_fragments_merged"] == ["wall_fragments_merged"]
    assert len(pair_walls(_pieces(300))[0]) == 2  # a drawing that maps its layers keeps the gap


def test_a_door_sized_gap_is_never_merged():
    walls, issues = pair_walls(_pieces(800), MERGE)
    assert len(walls) == 2 and not [i for i in issues if i.code == "wall_fragments_merged"]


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
