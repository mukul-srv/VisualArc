"""Rooms: closed regions from the wall graph, named by TEXT/MTEXT (Phase 1/08)."""

from pathlib import Path

import ezdxf
import pytest

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.geometry2d.rooms import RoomPiece, name_passages
from api.engine.settings import DEFAULTS

INPUT = Path(__file__).resolve().parents[3] / "fixtures" / "input"
OUTER = [(0, 0), (4400, 0), (4400, 3400), (0, 3400)]  # 200 mm walls: clear room 4000 x 3000
INNER = [(200, 200), (4200, 200), (4200, 3200), (200, 3200)]


def _box(tmp_path, labels=(), skip_top=False, extra=(), shift=0, height=2.5):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for loop in (OUTER, INNER):
        loop = [(x + shift, y) for x, y in loop]
        for i, a in enumerate(loop):
            b = loop[(i + 1) % 4]
            if skip_top and a[1] == b[1] == max(y for _, y in loop):
                continue
            msp.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    for a, b in extra:
        msp.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    for kind, text, at in labels:
        if kind == "TEXT":
            msp.add_text(text, height=height, dxfattribs={"layer": "A-ANNO-TEXT", "insert": at})
        else:
            msp.add_mtext(text, dxfattribs={"layer": "A-ANNO-TEXT", "insert": at})
    path = tmp_path / "box.dxf"
    doc.saveas(path)
    return read_dxf(path, 3000, ceiling_height=3000)


def _codes(p):
    return {i.code for i in p.issues}


def test_area_matches_hand_calculation_on_fixture_b():
    # L-shaped clear room: 5600 x 2600 + 2600 x 2000 mm (make_fixture_b docstring)
    (room,) = read_dxf(INPUT / "fixture_b.dxf", 3000, ceiling_height=3000).buildings[0].floors[0].rooms
    assert room.area.value == pytest.approx(5600 * 2600 + 2600 * 2000)
    assert (room.area.unit, room.area.source) == ("mm2", "inferred")
    assert (room.name, room.name_source) == ("Room 1", "defaulted")


def test_one_label_names_the_room(tmp_path):
    p = _box(tmp_path, [("TEXT", "Kitchen", (1000, 1000))])
    (room,) = p.buildings[0].floors[0].rooms
    assert (room.name, room.name_source) == ("Kitchen", "source_extracted")
    assert room.area.value == pytest.approx(4000 * 3000)
    assert len(room.label_sources) == 1
    assert not _codes(p) & {"room_name_defaulted", "room_name_ambiguous", "room_label_unplaced"}


def test_no_label_is_numbered_with_an_info_issue(tmp_path):
    p = _box(tmp_path)
    assert p.buildings[0].floors[0].rooms[0].name == "Room 1"
    assert "room_name_defaulted" in _codes(p)


def test_several_labels_take_first_in_reading_order_and_warn_with_all(tmp_path):
    # "Lower" is first in the file and further left, but "Upper" is higher on the plan
    p = _box(tmp_path, [("TEXT", "Lower", (500, 600)), ("MTEXT", "Upper", (2500, 2500))])
    (room,) = p.buildings[0].floors[0].rooms
    assert room.name == "Upper" and len(room.label_sources) == 2
    (issue,) = [i for i in p.issues if i.code == "room_name_ambiguous"]
    assert issue.severity == "warning" and "Lower" in issue.message and "Upper" in issue.message


def test_every_room_name_in_an_open_plan_names_the_space(tmp_path):
    p = _box(tmp_path, [("TEXT", "Dining", (2500, 600)), ("TEXT", "Kitchen", (500, 2500)), ("TEXT", "Tiles", (500, 1500)),
                        ("TEXT", "KITCHEN", (2500, 500))])
    assert p.buildings[0].floors[0].rooms[0].name == "Kitchen / Dining" and "room_name_ambiguous" in _codes(p)


def test_a_word_for_furniture_never_names_a_room(tmp_path):
    p = _box(tmp_path, [("TEXT", "ESTANTE 2", (500, 2500))])
    (room,) = p.buildings[0].floors[0].rooms
    assert (room.name, room.name_source) == ("Room 1", "defaulted")
    (issue,) = [i for i in p.issues if i.code == "room_name_defaulted"]
    assert "ESTANTE 2" in issue.message  # still told
    p = _box(tmp_path, [("TEXT", "ESTANTE", (500, 2500)), ("TEXT", "Atelier", (500, 600))])
    assert p.buildings[0].floors[0].rooms[0].name == "Atelier"
    p = _box(tmp_path, [("TEXT", "Bench Room", (500, 600))])
    assert p.buildings[0].floors[0].rooms[0].name == "Bench Room"


def test_label_outside_and_unclosed_walls_are_reported(tmp_path):
    p = _box(tmp_path, [("TEXT", "Garden", (9000, 9000))])
    assert "room_label_unplaced" in _codes(p)
    p = _box(tmp_path, [("TEXT", "Hall", (1000, 1000))], skip_top=True)
    assert not p.buildings[0].floors[0].rooms
    assert {"no_closed_rooms", "room_label_unplaced"} <= _codes(p)


def test_open_outline_is_reported_even_when_another_room_closes(tmp_path):
    # a closed box, plus a second box (no label inside it) with its top wall missing
    closed = _box(tmp_path, [("TEXT", "Hall", (1000, 1000))])
    assert "room_outline_open" not in _codes(closed)
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for shift, skip in ((0, False), (6000, True)):
        for loop in (OUTER, INNER):
            loop = [(x + shift, y) for x, y in loop]
            for i, a in enumerate(loop):
                b = loop[(i + 1) % 4]
                if not (skip and a[1] == b[1] == max(y for _, y in loop)):
                    msp.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    doc.saveas(tmp_path / "two.dxf")
    p = read_dxf(tmp_path / "two.dxf", 3000, ceiling_height=3000)
    assert len(p.buildings[0].floors[0].rooms) == 1  # only the closed one
    (issue,) = [i for i in p.issues if i.code == "room_outline_open"]
    assert issue.severity == "warning" and issue.sources
    assert "no_closed_rooms" not in _codes(p)


def test_obstruction_keeps_polygon_and_area_consistent(tmp_path):
    # a free-standing 1000 x 200 wall piece inside the 4000 x 3000 room
    p = _box(tmp_path, extra=[((1000, 1000), (2000, 1000)), ((1000, 1200), (2000, 1200))])
    (room,) = p.buildings[0].floors[0].rooms
    assert len(room.holes) == 1
    assert room.area.value == pytest.approx(4000 * 3000 - 1000 * 200)
    assert "room_has_obstruction" in _codes(p)


def test_labels_without_walls_are_reported(tmp_path):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    doc.modelspace().add_text("Lost", dxfattribs={"layer": "A-ANNO-TEXT", "insert": (0, 0)})
    doc.saveas(tmp_path / "t.dxf")
    p = read_dxf(tmp_path / "t.dxf", 3000, ceiling_height=3000)
    assert {"no_walls", "rooms_not_built"} <= _codes(p)


def _front(tmp_path, glazing=(), noise=0.0):
    """A shell with a 4.5 m open front (x 500..5000, y 0..200); `glazing` = y of lines drawn across it on another layer."""
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    mid = 2000
    for a, b in (((0, 0), (500, 0)), ((200, 200), (500, 200)), ((500, 0), (500, 200)),
                 ((5000, 0), (5500, 0)), ((5000, 200), (5300, 200)), ((5000, 0), (5000, 200)),
                 ((0, 0), (0, mid)), ((200, 200), (200, mid)), ((0, mid + noise), (0, 4000)),
                 ((200, mid + noise), (200, 3800)), ((0, 4000), (5500, 4000)), ((200, 3800), (5300, 3800)),
                 ((5500, 4000), (5500, 0)), ((5300, 3800), (5300, 200))):
        msp.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    block = doc.blocks.new("frame")  # a sliding door drawn as a block: its lines count too
    for y in glazing:
        block.add_line((500, y), (2500, y))
        msp.add_line((2500, y), (5000, y), dxfattribs={"layer": "OTHER"})
    if glazing:
        msp.add_blockref("frame", (0, 0), dxfattribs={"layer": "OTHER"})
    path = tmp_path / "front.dxf"
    doc.saveas(path)
    return read_dxf(path, 3000, ceiling_height=3000)


def test_a_wide_glazed_front_closes_the_room_and_a_bare_gap_does_not(tmp_path):
    p = _front(tmp_path, glazing=(60, 140))
    assert len(p.buildings[0].floors[0].rooms) == 1 and "opening_from_symbol" in _codes(p)  # its glass is read as a window
    assert not _front(tmp_path).buildings[0].floors[0].rooms
    assert not _front(tmp_path, glazing=(60,)).buildings[0].floors[0].rooms  # one line: a threshold, not a window


def test_rooms_close_between_pieces_that_abut_only_to_float_noise(tmp_path):
    p = _front(tmp_path, glazing=(60, 140), noise=1e-11)
    assert len(p.buildings[0].floors[0].rooms) == 1


def test_an_opening_word_never_names_a_room(tmp_path):
    p = _box(tmp_path, [("TEXT", "SLIDING DOOR", (1000, 1000)), ("TEXT", "Kitchen", (2000, 1500))])
    (room,) = p.buildings[0].floors[0].rooms
    assert room.name == "Kitchen"
    assert "room_label_opening_skipped" in _codes(p)
    assert "room_label_unplaced" not in _codes(p)


def test_a_name_that_starts_in_the_next_room_names_the_room_it_sits_in(tmp_path):
    # two rooms 1900 mm wide with 200 mm between them: the right one's name starts inside the left one
    wall = [((2100, 200), (2100, 3200)), ((2300, 200), (2300, 3200))]
    p = _box(tmp_path, [("TEXT", "Kitchen", (400, 1000)), ("TEXT", "Bathroom suite", (2000, 2000))], extra=wall, height=250)
    assert [r.name for r in sorted(p.buildings[0].floors[0].rooms, key=lambda r: min(r.polygon))] == ["Kitchen", "Bathroom suite"]


@pytest.mark.parametrize("size", ["8'2\" x 8'1\"", "2.5m x 3.1m", "3500 x 4000", "12.5 m²", "3.2 м²"])
def test_a_size_never_names_a_room(tmp_path, size):
    p = _box(tmp_path, [("TEXT", size, (500, 2500))])
    assert p.buildings[0].floors[0].rooms[0].name == "Room 1"
    p = _box(tmp_path, [("TEXT", size, (500, 2500)), ("TEXT", "Atelier", (500, 600))])
    assert p.buildings[0].floors[0].rooms[0].name == "Atelier" and "room_name_ambiguous" not in _codes(p)


@pytest.mark.parametrize("name", ["WC 1.2 m²", "M1", "Bed 2"])
def test_a_name_with_a_number_in_it_stays_a_name(tmp_path, name):
    assert _box(tmp_path, [("TEXT", name, (500, 2500))]).buildings[0].floors[0].rooms[0].name == name


def test_a_tiny_closed_space_is_a_void_unless_it_is_named(tmp_path):
    # a 200 x 300 mm shaft in the corner, closed off by 100 mm walls
    shaft = [((200, 500), (400, 500)), ((400, 500), (400, 200)), ((200, 600), (500, 600)), ((500, 600), (500, 200))]
    p = _box(tmp_path, [("TEXT", "Kitchen", (2000, 2000))], extra=shaft)
    assert [r.name for r in p.buildings[0].floors[0].rooms] == ["Kitchen"] and "room_region_unusable" in _codes(p)
    p = _box(tmp_path, [("TEXT", "Kitchen", (2000, 2000)), ("TEXT", "Shaft", (290, 340))], extra=shaft, height=10)
    assert {r.name for r in p.buildings[0].floors[0].rooms} == {"Kitchen", "Shaft"}


@pytest.mark.parametrize(("ways", "size", "name"), [
    ([("opening", (0, 500)), ("opening", (1000, 500))], 1000, "Passage"),
    ([("opening", (0, 500)), ("door", (1000, 500))], 1000, None),  # a door: a small room
    ([("opening", (0, 500)), ("opening", (500, 1000))], 1000, None),  # a corner, not a way through
    ([("opening", (0, 500))], 1000, None),
    ([("opening", (0, 1000)), ("opening", (2000, 1000))], 2000, None),  # as large as a room
])
def test_a_small_space_between_two_open_gaps_is_a_passage(ways, size, name):
    r = RoomPiece("r3", "Room 3", False, [(0, 0), (size, 0), (size, size), (0, size)], [], size * size, [])
    out = name_passages([r], [(kind, at, 0.0) for kind, at in ways], DEFAULTS)
    assert out == ({"Room 3": name} if name else {})


def test_a_passage_takes_no_name_that_a_room_has():
    def room(name, x, labelled=False):
        return RoomPiece(name, name, labelled, [(x, 0), (x + 900, 0), (x + 900, 900), (x, 900)], [], 900 * 900, [])
    ways = [("opening", (x + dx, 450), 0.0) for x in (0, 5000) for dx in (0, 900)]
    out = name_passages([room("Passage", 9000, True), room("Room 1", 0), room("Room 2", 5000)], ways, DEFAULTS)
    assert out == {"Room 1": "Passage 2", "Room 2": "Passage 3"}
