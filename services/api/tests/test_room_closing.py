"""Room outlines closed over the gaps of an inferred plan: alcoves, closets, glazing. Nothing solid is built there."""

import ezdxf

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.geometry2d.rooms import RoomPiece, corridor_edges
from api.engine.geometry2d.walls import JunctionPiece, Segment, pair_walls
from api.engine.perceive.complete import complete, open_passages
from api.engine.settings import DEFAULTS


def _plan(tmp_path, *boxes, glazing=(), outlines=(), lean=0):
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for n, (x0, y0, x1, y1) in enumerate(boxes):
        up = 0 if n else lean  # the first box rises by this much along its length; its ends stay upright
        msp.add_lwpolyline([(x0, y0), (x1, y0 + up), (x1, y1 + up), (x0, y1)], close=True, dxfattribs={"layer": "WALLS"})
    for a, b in glazing:
        msp.add_line(a, b, dxfattribs={"layer": "GLASS"})
    for x0, y0, x1, y1 in outlines:
        msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": "AREAS"})
    doc.saveas(tmp_path / "p.dxf")
    p = read_dxf(tmp_path / "p.dxf", 3000, ceiling_height=3000)
    assert not [i for i in p.issues if i.severity == "blocking"]
    return p.buildings[0].floors[0]


SHELL = [(0, 0, 8000, 300), (0, 5700, 8000, 6000), (0, 300, 300, 5700), (7700, 300, 8000, 5700)]


def test_a_shower_beside_a_nib_wall_stays_in_its_room(tmp_path):
    wall = (300, 2000, 8000, 2100)
    assert len(_plan(tmp_path, *SHELL, wall, (1100, 300, 1200, 1200)).rooms) == 2  # a 0.8 m wide recess
    assert len(_plan(tmp_path, *SHELL, wall, (3100, 300, 3200, 1200)).rooms) == 3  # a room behind the same gap


def test_a_wall_end_inside_another_wall_is_filled_no_further_than_its_far_face():
    lines = [((0, 0), (4000, 0)), ((0, 300), (4000, 300)), ((1000, 290), (1000, 3000)), ((1200, 290), (1200, 3000))]
    walls, _ = pair_walls([Segment(f"H{n}", "A-WALL", a, b) for n, (a, b) in enumerate(lines)])
    fills, _, _ = complete(walls, [], DEFAULTS)
    assert len(walls) == 2 and all(y >= 0 for f in fills for _, y in f.polygon)


def _closet(tmp_path, *boxes):
    return _plan(tmp_path, *SHELL, (300, 3000, 1200, 3100), *boxes)


def test_an_open_closet_front_closes_its_room_level_with_the_wall_ends(tmp_path):
    floor = _closet(tmp_path, (300, 4200, 1200, 4300))  # two walls end level, 1.1 m apart
    assert min(r.area.value for r in floor.rooms) == 800 * 1100 and len(floor.rooms) == 2  # to the wall ends


def test_wall_ends_that_make_no_closet_close_nothing(tmp_path):
    assert len(_closet(tmp_path, (300, 4200, 2600, 4300)).rooms) == 1  # not level
    assert len(_closet(tmp_path, (300, 4900, 1200, 5000)).rooms) == 1  # 1.8 m apart: wider than a doorway


def test_a_passage_between_two_walls_is_no_closet(tmp_path):
    for boxes in ([(300, 2000, 4000, 2100), (300, 3200, 4000, 3300)],  # a dead-end corridor, open to the living room
                  [(1500, 2000, 6000, 2100), (1500, 3200, 6000, 3300)],  # open at both ends
                  [(3000, 2000, 4000, 2100), (3000, 3000, 4000, 3100)]):  # two free-standing walls
        (room,) = _plan(tmp_path, *SHELL, *boxes).rooms
        assert room.area.value > 30e6
    # narrower than the 1700 by 2100 room behind it: an undrawn doorway, whatever the size of the room
    rooms = _plan(tmp_path, *SHELL, (300, 2400, 2100, 2500), (2000, 300, 2100, 1500)).rooms
    assert min(round(r.area.value / 1e6, 2) for r in rooms) == 3.57


def test_lines_on_the_wall_faces_close_a_wide_gap_only_as_an_opening():
    rail = [((0, 0), (1000, 0)), ((0, 200), (1000, 200)), ((4000, 0), (5000, 0)), ((4000, 200), (5000, 200))]
    walls, _ = pair_walls([Segment(f"H{n}", "WALLS", a, b) for n, (a, b) in enumerate(rail)])
    faces = [((1000, 0), (4000, 0)), ((1000, 200), (4000, 200))]
    ends = [((1000, 0), (1000, 200)), ((4000, 0), (4000, 200))]

    def closed(layer, lines, caps="WALLS"):
        drawn = [Segment(f"D{n}", layer if n < 2 else caps, a, b) for n, (a, b) in enumerate([*lines, *ends])]
        return bool(complete(walls, [], DEFAULTS, drawn)[1])

    assert not closed("SLAB", faces)  # the edge of a slab or a beam; the walls' own ends are no window
    assert closed("SLAB", faces, "SLAB")  # a drawn box from jamb to jamb
    assert closed("A-GLAZ", faces) and closed("MY DOORS", faces)
    assert closed("SLAB", [((1000, 70), (4000, 70)), ((1000, 130), (4000, 130))])  # glass lies inside the wall


def test_glazing_drawn_from_a_corner_to_a_wall_end_closes_a_wide_gap(tmp_path):
    boxes = [*SHELL[:3], (7700, 3000, 8000, 5700)]  # 2.7 m of the right wall is glass
    panes = [((x, 300), (x, 3000)) for x in (7800, 7850, 7900)]
    assert len(_plan(tmp_path, *boxes, glazing=panes).rooms) == 1
    assert not _plan(tmp_path, *boxes).rooms


def _half_open(tmp_path, *labels):
    """A closed room on the left with a nib wall 0.8 m short of its far side, and one on the right whose corner is open."""
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for x0, y0, x1, y1 in (*SHELL[:3], (7700, 1300, 8000, 5700), (4000, 300, 4100, 5700), (300, 2000, 3200, 2100)):
        msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": "A-WALL"})
    for text, at in labels:
        msp.add_text(text, height=100, dxfattribs={"layer": "TEXT"}).set_placement(at)
    doc.saveas(tmp_path / "h.dxf")
    p = read_dxf(tmp_path / "h.dxf", 3000, ceiling_height=3000)
    return sorted((r.name, r.area.value) for r in p.buildings[0].floors[0].rooms), {i.code for i in p.issues}


def test_closing_an_open_room_leaves_the_closed_ones_as_they_were(tmp_path):
    living = ("Living", 3700 * 5400 - 2900 * 100)
    rooms, codes = _half_open(tmp_path, ("Living", (1000, 4000)), ("Bedroom", (5000, 3000)))
    assert living in rooms and [n for n, _ in rooms] == ["Bedroom", "Living"] and "room_closed_over_gaps" in codes


def test_a_closed_room_is_split_only_where_it_holds_a_name_for_each_part(tmp_path):
    rooms, _ = _half_open(tmp_path, ("Living", (1000, 4000)), ("Dining", (1000, 1000)), ("Bedroom", (5000, 3000)))
    assert [n for n, _ in rooms] == ["Bedroom", "Dining", "Living"]
    rooms, _ = _half_open(tmp_path, ("Living", (1000, 4000)), ("12 m2", (1000, 1000)), ("Bedroom", (5000, 3000)))
    assert [n for n, _ in rooms] == ["Bedroom", "Living"]


def test_an_open_space_that_nothing_names_is_not_closed_beside_closed_rooms(tmp_path):
    rooms, codes = _half_open(tmp_path, ("Living", (1000, 4000)))
    assert [n for n, _ in rooms] == ["Living"] and "room_closed_over_gaps" not in codes


def test_a_corridor_that_bends_is_not_cut_where_a_wall_ends_beside_it(tmp_path):
    room, side = (300, 1300, 6000, 1400), (6000, 1300, 6100, 5700)
    assert len(_plan(tmp_path, *SHELL[:3], (7700, 1300, 8000, 5700), room, side).rooms) == 2  # the gap is as wide as the hall
    assert len(_plan(tmp_path, *SHELL[:3], (7700, 1300, 8000, 5700), room, (6000, 1100, 6100, 5700)).rooms) == 3  # a doorway is narrower


def test_a_corridor_is_found_when_its_wall_leans_and_one_edge_closes_two_gaps():
    hall = RoomPiece("a", "Room 1", False, [(0, 0), (3000, 0), (3000, 1050), (0, 1025)], [], 3.1e6, [])
    lobby = RoomPiece("b", "Room 2", False, [(3200, -4000), (4400, -4000), (4400, 1060), (3200, 1052)], [], 6e6, [])
    porch = RoomPiece("c", "Room 3", False, [(1000, 1200), (3300, 1200), (3300, 3200), (1000, 3200)], [], 4.6e6, [])
    edge = JunctionPiece("e", [(3000, 0), (3200, 0), (3200, 1060), (3400, 1060), (3400, 1200), (3000, 1200)], [])
    assert [c.bounds for c in corridor_edges([hall, lobby, porch], [edge], [], DEFAULTS)] == [(3001, 1, 3199, 1051)]
    line = Segment("1", "DOORS", (3100, 0), (3100, 1050))
    assert corridor_edges([hall, lobby, porch], [edge], [line], DEFAULTS) == []  # a drawn leaf or sill keeps them parted


def test_a_doorway_beside_a_corner_is_an_open_passage_between_its_two_rooms(tmp_path):
    wall = (300, 3000, 6800, 3100)  # ends 900 mm before the right wall
    floor = _plan(tmp_path, *SHELL, wall)
    (o,) = floor.openings
    assert (o.kind, o.width.value, len(floor.rooms)) == ("opening", 900, 2)
    assert sorted((o.span.start, o.span.end)) == [(6800, 3050), (7700, 3050)]
    one = [((6800, 3000), (7700, 3000))]  # the edge of a floor finish, or a closet front
    assert [o.kind for o in _plan(tmp_path, *SHELL, wall, glazing=one).openings] == ["opening"]
    closet = _closet(tmp_path, (300, 4200, 1200, 4300))
    assert [(o.kind, o.width.value) for o in closet.openings] == [("opening", 1100)]


    niche = _plan(tmp_path, *SHELL, (300, 2400, 2100, 2500), (2000, 300, 2100, 1500))  # two walls end at one gap
    assert [(o.kind, o.width.value) for o in niche.openings] == [("opening", 900)]


def test_an_open_edge_with_two_lines_or_one_room_at_it_is_no_passage(tmp_path):
    (wall,), _ = pair_walls([Segment(f"H{y}", "WALLS", (0, y), (2000, y)) for y in (0, 100)])
    edge = JunctionPiece("e", [(2000, 0), (2900, 0), (2900, 100), (2000, 100)], [wall.id])
    over, under = (RoomPiece(n, n, False, [(0, a), (2900, a), (2900, b), (0, b)], [], 8.7e6, [])
                   for n, a, b in (("a", 100, 3100), ("b", -3000, 0)))
    lines = [Segment(f"D{y}", "ANY", (2000, y), (2900, y)) for y in (0, 100)]
    assert len(open_passages([edge], [over, under], [wall], lines[:1], DEFAULTS)) == 1
    assert not open_passages([edge], [over, under], [wall], lines, DEFAULTS)  # a wall or glass, not an empty gap
    assert not open_passages([edge], [over], [wall], [], DEFAULTS)
    assert not _plan(tmp_path, *SHELL, (300, 2000, 8000, 2100), (1100, 300, 1200, 1200)).openings  # a shower


def test_an_open_space_is_split_where_the_drawing_outlines_its_rooms(tmp_path):
    nook = (5000, 300, 5100, 1000)  # beside a nib wall that the outlines stop short of
    left, right = (320, 320, 5000, 5680), (5000, 1000, 7680, 5680)
    rooms = _plan(tmp_path, *SHELL, nook, outlines=[left, right]).rooms
    assert sorted(r.area.value for r in rooms) == [2700 * 5400 - 100 * 700, 4700 * 5400]  # to the wall faces, nothing lost
    pocket = [(6500, 2800, 7700, 2900), (6500, 2900, 6600, 3100)]  # the edge runs through it: its inside opens upwards
    rooms = _plan(tmp_path, *SHELL, *pocket, outlines=[(300, 300, 7700, 3000), (300, 3000, 7700, 5700)]).rooms
    assert sorted(r.area.value for r in rooms) == [7400 * 2700 - 1200 * 100 - 100 * 100 - 1100 * 100, 7400 * 2700 - 100 * 100 + 1100 * 100]
    for outlines in ([left],  # one room outlined
                     [left, (4000, 320, 7680, 5680)],  # they overlap
                     [(320, 320, 3000, 3000), (3000, 320, 6000, 3000)]):  # tables or rugs: most of the space is not outlined
        assert len(_plan(tmp_path, *SHELL, nook, outlines=outlines).rooms) == 1


def test_a_wall_end_reaches_an_outer_wall_that_leans_a_little(tmp_path):
    boxes = [*SHELL[:3], (7700, 1300, 8000, 5700), (300, 1300, 6000, 1400), (6000, 1300, 6100, 5700)]
    straight, leaning = (_plan(tmp_path, *boxes, lean=n).rooms for n in (0, 5))
    assert len(straight) == len(leaning) == 2
    for a, b in zip(straight, leaning, strict=True):
        assert abs(a.area.value - b.area.value) < 8000 * 5


def test_room_outlines_that_do_not_touch_split_nothing(tmp_path):
    outlines = [(320, 320, 3900, 5680), (4100, 320, 7680, 5680)]
    assert len(_plan(tmp_path, *SHELL, outlines=outlines).rooms) == 1


def test_a_shell_with_one_slightly_leaning_wall_is_one_room(tmp_path):
    for lean in (0.01, 0.5, 1, 2, 3, 5, 8, -0.5, -2, -5):
        model = _plan(tmp_path, *SHELL, lean=lean)
        assert (len(model.walls), len(model.rooms)) == (4, 1), lean
