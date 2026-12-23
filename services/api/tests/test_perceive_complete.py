"""Intent completion (engine/perceive/complete.py): synthetic plans on a layer whose name says nothing."""

from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import ezdxf

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.geometry2d.walls import JunctionPiece, PairedWall
from api.engine.perceive import walls as perceive_walls
from api.engine.perceive.complete import complete
from api.engine.settings import DEFAULTS

H = {"wall_height": 2700, "ceiling_height": 2700}


def _read(tmp_path: Path, lines, settings=DEFAULTS):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    for a, b in lines:
        doc.modelspace().add_line(a, b, dxfattribs={"layer": "SCAN"})
    path = tmp_path / "scan.dxf"
    doc.saveas(path)
    p = read_dxf(path, settings=settings, **H)
    assert not [i for i in p.issues if i.severity == "blocking"]
    return p.buildings[0].floors[0], {i.code: i for i in p.issues}


def _rect(x0, y0, x1, y1):
    return list(pairwise([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]))


def _open_bottom():
    """6 x 4 m room with 200 mm walls, without the bottom wall's two face lines (given by the caller)."""
    return [(a, b) for a, b in _rect(0, 0, 6000, 4000) + _rect(200, 200, 5800, 3800) if not a[1] == b[1] <= 200]


def _two_rooms(gap: float):
    """The room split by a 100 mm partition from the top wall down, stopping `gap` short of the bottom wall."""
    inner = [(a, b) for a, b in _rect(200, 200, 5800, 3800) if not a[1] == b[1] == 3800]
    return [*_rect(0, 0, 6000, 4000), *inner, ((200, 3800), (3000, 3800)), ((3100, 3800), (5800, 3800)),
            ((3000, 200 + gap), (3000, 3800)), ((3100, 200 + gap), (3100, 3800))]


def test_an_end_that_almost_meets_a_wall_is_joined_and_marked(tmp_path):
    floor, issues = _read(tmp_path, _two_rooms(150))
    assert len(floor.rooms) == 2
    assert "inferred" in issues["wall_ends_joined"].message and issues["wall_ends_joined"].sources
    (partition,) = [w for w in floor.walls if w.thickness.value == 100]
    assert min(partition.centreline.start[1], partition.centreline.end[1]) == 350  # the measured end stays


def test_a_doorway_beside_a_corner_is_an_open_passage_with_nothing_solid_in_it(tmp_path):
    floor, issues = _read(tmp_path, _two_rooms(900))
    assert len(floor.rooms) == 2
    assert [(o.kind, o.width.value) for o in floor.openings] == [("opening", 900)]
    assert "unmarked_gap_bridged" in issues and "wall_ends_joined" not in issues
    assert not [j for j in floor.junctions if any(2900 < x < 3200 and 250 < y < 1000 for x, y in j.polygon)]


def test_a_third_line_inside_a_wall_is_a_window(tmp_path):
    bottom = [((0, 0), (6000, 0)), ((200, 200), (5800, 200)), ((2000, 100), (3200, 100))]
    floor, issues = _read(tmp_path, _open_bottom() + bottom)
    (o,) = floor.openings
    assert (o.kind, o.width.value, o.width.source) == ("window", 1200, "inferred")
    assert len(floor.walls) == 4 and len(floor.rooms) == 1 and "window_from_inner_lines" in issues


def test_when_windows_never_settle_the_valid_ones_stay_and_the_rest_are_reported(tmp_path, monkeypatch):
    resolve = perceive_walls.resolve_openings

    def refuse_left(segments, markers, settings):  # the left window never makes an opening
        res = resolve(segments, markers, settings)
        return replace(res, openings=[o for o in res.openings if o.marker.rect[0] > 2000])

    monkeypatch.setattr(perceive_walls, "resolve_openings", refuse_left)
    bottom = [((0, 0), (6000, 0)), ((200, 200), (5800, 200)), ((800, 100), (1700, 100)), ((3000, 100), (4200, 100))]
    floor, issues = _read(tmp_path, _open_bottom() + bottom, replace(DEFAULTS, auto_window_attempts=1))
    assert [(o.kind, o.width.value) for o in floor.openings if o.width.value == 1200] == [("window", 1200)]
    assert "1 window(s)" in issues["window_from_inner_lines"].message
    assert "1 line(s)" in issues["window_lines_not_read"].message and issues["window_lines_not_read"].sources


def test_a_gap_with_jambs_and_nothing_else_is_an_open_passage(tmp_path):
    bottom = [((0, 0), (2000, 0)), ((2900, 0), (6000, 0)), ((200, 200), (2000, 200)), ((2900, 200), (5800, 200)),
              ((2000, 0), (2000, 200)), ((2900, 0), (2900, 200))]
    floor, issues = _read(tmp_path, _open_bottom() + bottom)
    assert [(o.kind, o.width.value) for o in floor.openings] == [("opening", 900)]
    assert "open passage" in issues["unmarked_gap_bridged"].message and len(floor.rooms) == 1


def test_dashes_drawn_as_pieces_are_not_walls(tmp_path):
    dashes = [((800 + 400 * i, y), (1000 + 400 * i, y)) for i in range(5) for y in (2000, 2150)]
    floor, issues = _read(tmp_path, _two_rooms(0) + dashes)
    assert "10 dashed" in issues["noise_segments_skipped"].message
    assert len(floor.rooms) == 2


def test_traced_fragments_become_straight_walls(tmp_path):
    wobble = (0, 6, -5, 4, -6)
    lines = []
    for a, b in _rect(0, 0, 6000, 4000) + _rect(200, 200, 5800, 3800):
        n = int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) // 120)
        across = 1 if a[1] == b[1] else 0
        pts = []
        for i in range(n + 1):
            p = [a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n]
            p[across] += wobble[i % len(wobble)]
            pts.append(tuple(p))
        lines += pairwise(pts)
    floor, issues = _read(tmp_path, lines)
    assert len(floor.walls) == 4 and len(floor.rooms) == 1
    assert all(abs(w.thickness.value - 200) < 10 and w.thickness.source == "inferred" for w in floor.walls)
    assert issues["traced_lines_straightened"].sources and "plausibility" in issues["traced_lines_straightened"].message


def _corner_doorway(bottom_from: float):
    """6 x 4 m room, 200 mm walls: the left wall stops 1 m above the bottom wall, which starts at `bottom_from`."""
    return [((0, 1200), (0, 4000)), ((200, 1200), (200, 3800)), ((0, 4000), (6000, 4000)),
            ((200, 3800), (5800, 3800)), ((6000, 4000), (6000, 0)), ((5800, 3800), (5800, 200)),
            ((6000, 0), (bottom_from, 0)), ((5800, 200), (bottom_from, 200))]


def test_a_doorway_in_a_corner_closes_virtually(tmp_path):
    floor, issues = _read(tmp_path, _corner_doorway(200.4))
    assert len(floor.rooms) == 1 and issues["room_closed_virtually"].message.startswith("1 opening")


def test_a_corner_open_both_ways_stays_open(tmp_path):
    floor, _ = _read(tmp_path, _corner_doorway(200 + DEFAULTS.complete_snap_mm + 100))
    assert not floor.rooms


def test_float_noise_beside_a_filled_corner_is_no_fill():
    # the corner is filled already, and the wall's outer face lies 3e-8 mm past the fill: a strip of 6e-6 mm2, no ring
    noise = 3e-8
    wall = PairedWall("wall-001", (0, 100), (900, 100), 200, ())
    side = PairedWall("wall-002", (1100 + noise, 200), (1100 + noise, 3000), 200, ())
    fills, _, _ = complete([wall, side], [JunctionPiece("junction-001", [(950, 0), (1200, 0), (1200, 200), (950, 200)], [])], DEFAULTS)
    assert [f.polygon for f in fills] == [[(900, 0), (950, 0), (950, 200), (900, 200)]]
    # a real gap far under a millimetre is still closed, or the rooms beside the wall become one
    side = replace(side, start=(1100, 200), end=(1100, 3000))
    fills, _, _ = complete([wall, side], [JunctionPiece("junction-001", [(900.01, 0), (1200, 0), (1200, 200), (900.01, 200)], [])],
                           DEFAULTS)
    assert len(fills) == 1


def test_a_wall_that_stops_a_hair_short_still_parts_two_rooms(tmp_path):
    for gap in (0.003, 0.3):
        assert len(_read(tmp_path, _two_rooms(gap))[0].rooms) == 2
