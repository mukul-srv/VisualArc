"""Lamp placement of the light bake."""

from api.bake_lamps import grid_spots


def test_small_room_is_left_to_the_single_lamp():
    assert grid_spots([(0, 0), (3, 0), (3, 3), (0, 3)]) == []


def test_every_side_of_a_wall_slit_gets_a_lamp():
    # one outline around two spaces split by a 0.1 m wall: out, up, across the top, down to the wall and back
    room = [(0, 0), (6, 0), (6, 8), (0, 8), (0, 3.1), (6, 3.1), (6, 3), (0, 3)]
    spots = grid_spots(room)
    assert any(y < 3 for _, y in spots) and any(y > 3.1 for _, y in spots)
    assert not any(3 <= y <= 3.1 for _, y in spots)


def test_lamps_stay_on_the_floor_of_an_l_shaped_room():
    spots = grid_spots([(0, 0), (8, 0), (8, 3), (3, 3), (3, 8), (0, 8)])
    assert spots and not any(x > 3 and y > 3 for x, y in spots)


def test_a_huge_room_gets_a_bounded_number_of_lamps():
    assert len(grid_spots([(0, 0), (50, 0), (50, 50), (0, 50)])) == 16
