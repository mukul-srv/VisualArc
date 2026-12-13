import math
import time
from dataclasses import dataclass

import pytest

from api.engine.geometry2d.walls import Segment
from api.engine.perceive.scale import _room_size, estimate_scale
from api.engine.perceive.sheet import read_sheet


@dataclass
class Text:
    text: str
    x: float = 0.0
    y: float = 0.0


@dataclass
class Arc:
    radius: float
    sweep: float = math.pi / 2


def line(x0, y0, x1, y1):
    return Segment(f"{x0},{y0},{x1},{y1}", "0", (x0, y0), (x1, y1))


def rect(x0, y0, x1, y1):
    return [line(x0, y0, x1, y0), line(x1, y0, x1, y1), line(x1, y1, x0, y1), line(x0, y1, x0, y0)]


N = 96.0  # the synthetic sheet is a building drawn at 1:96, in paper mm


def paper(real_mm):
    return real_mm / N


def building(x=0.0, y=0.0, stairs=True):
    """9 x 7 m, 200 mm walls, one partition and a stair, in paper units."""
    t, w, h = paper(200), paper(9000), paper(7000)
    out = rect(x, y, x + w, y + h) + rect(x + t, y + t, x + w - t, y + h - t)
    out += [line(x + w / 2, y + t, x + w / 2, y + h - t), line(x + w / 2 + t, y + t, x + w / 2 + t, y + h - t)]
    if stairs:
        sx, sy = x + paper(600), y + paper(1000)
        out += [line(sx, sy + i * paper(275), sx + paper(1000), sy + i * paper(275)) for i in range(10)]
    return out


DOORS = [Arc(paper(850)), Arc(paper(860)), Arc(paper(845))]


def test_agreeing_cues_are_applied():
    r = estimate_scale(building(), DOORS)
    assert r.applied and r.provenance == "inferred"
    assert r.ratio == pytest.approx(N, rel=0.05)
    assert {c.source for c in r.candidates} == {"door", "stair", "wall"}
    assert all(c.low <= c.ratio <= c.high for c in r.candidates)


def test_one_cue_is_only_a_guess():
    r = estimate_scale(rect(0, 0, 90, 70), DOORS)
    assert not r.applied and r.ratio == pytest.approx(N, rel=0.05)


def test_disagreeing_cues_are_only_a_guess():
    r = estimate_scale(building(stairs=False), [Arc(paper(850) * 2)] * 3)
    assert not r.applied and r.ratio == pytest.approx(N / 2, rel=0.05)  # the door cue outranks the wall cue


def test_no_cue():
    r = estimate_scale(rect(0, 0, 90, 70))
    assert (r.ratio, r.applied, r.candidates) == (None, False, ())


def test_user_value_wins_and_is_validated():
    r = estimate_scale(building(), DOORS, user_ratio=50)
    assert (r.ratio, r.applied, r.provenance) == (50, True, "user_provided") and r.candidates
    for bad in (0, -1, math.nan, math.inf):
        with pytest.raises(ValueError):
            estimate_scale(building(), user_ratio=bad)


@pytest.mark.parametrize("note", ['SCALE 1/8" = 1\'-0"', "Scale ⅛\"=1'", "SCALE 1:96"])
def test_note_confirmed_by_doors(note):
    r = estimate_scale(building(stairs=False), DOORS, [Text(note)])
    assert r.applied and r.ratio == pytest.approx(N)  # the stated number, not the prior's


@pytest.mark.parametrize("fmt", [lambda mm: f"{mm:.0f}", lambda mm: f"{mm / 1000:g} m", lambda mm: f"{round(mm / 304.8)}'-0\""])
def test_dimension_text_against_drawn_length(fmt):
    lengths = [3048.0, 6096.0, 9144.0]
    segs = [line(0, i * 40, paper(v), i * 40) for i, v in enumerate(lengths)]
    texts = [Text(fmt(v), paper(v) / 2, i * 40 + 1) for i, v in enumerate(lengths)]
    r = estimate_scale(segs, texts=texts)
    assert [c.source for c in r.candidates] == ["dimensions"]
    assert r.ratio == pytest.approx(N, rel=0.01)


def test_full_size_drawing_is_never_rescaled():
    full = [Segment(s.handle, s.layer, (s.start[0] * N, s.start[1] * N), (s.end[0] * N, s.end[1] * N)) for s in building()]
    r = estimate_scale(full, [Arc(900.0)] * 3, [Text("SCALE 1:100")])
    assert (r.ratio, r.applied, r.provenance) == (1.0, True, "source_extracted")
    assert "note" not in {c.source for c in r.candidates}


def test_drawing_units_are_respected():
    inches = [Segment(s.handle, s.layer, (s.start[0] / 25.4, s.start[1] / 25.4), (s.end[0] / 25.4, s.end[1] / 25.4))
              for s in building()]
    r = estimate_scale(inches, [Arc(a.radius / 25.4) for a in DOORS], unit_mm=25.4)
    assert r.applied and r.ratio == pytest.approx(N, rel=0.05)


def wall_with_doorways(widths, glazed=False, y=0.0, jambs=True):
    """A 200 mm wall (paper units) with an opening of each real width, optionally with a glass line in it."""
    out, x = [], 0.0
    for w in widths:
        end = x + paper(2000)
        out += [line(x, y, end, y), line(x, y + paper(200), end, y + paper(200))]
        if glazed:
            out.append(line(end, y + paper(100), end + paper(w), y + paper(100)))
        x = end + paper(w)
        if jambs:
            out += [line(end, y, end, y + paper(200)), line(x, y, x, y + paper(200))]
    return out + [line(x, y, x + paper(2000), y), line(x, y + paper(200), x + paper(2000), y + paper(200))]


def test_doorway_gaps_give_the_door_cue():
    r = estimate_scale(wall_with_doorways([850, 860, 840]))
    door = next(c for c in r.candidates if c.source == "door")
    assert door.count == 3 and door.ratio == pytest.approx(N, rel=0.03)


def test_glazed_gaps_are_not_doorways():
    r = estimate_scale(wall_with_doorways([850, 860, 840], glazed=True))
    assert "door" not in {c.source for c in r.candidates}


def test_gaps_without_jambs_are_not_doorways():
    r = estimate_scale(wall_with_doorways([850, 860, 840], jambs=False))
    assert "door" not in {c.source for c in r.candidates}


def test_a_stair_outranks_gaps_for_the_best_guess():
    r = estimate_scale(wall_with_doorways([2300, 2300, 2300], y=paper(9000)) + building())
    assert [c.source for c in r.candidates][:2] == ["stair", "door"]


def test_unswung_plan_reaches_consensus():
    r = estimate_scale(wall_with_doorways([850, 860, 840], y=paper(9000)) + building())
    assert r.applied and r.ratio == pytest.approx(N, rel=0.05)
    assert {"door", "stair"} <= {c.source for c in r.candidates}


@pytest.mark.parametrize("a, b, label", [
    (15 * 304.8, 20 * 304.8, "15 x 20"),
    (14 * 304.8 + 2 * 25.4, 18 * 304.8 + 6 * 25.4, "14'2\" x 18'-6\""),
    (14 * 304.8 + 2 * 25.4, 18 * 304.8, "14\u20192 X 18\u2019"),
    (3600, 4200, "3.6 x 4.2 m"),
    (3600, 4200, "4200 x 3600"),
])
def test_room_labels_against_the_enclosed_space(a, b, label):
    rooms, texts = [], []
    for x in (0.0, paper(a) + 10):
        rooms += rect(x, 0, x + paper(a), paper(b))
        texts.append(Text(label, x + paper(a) / 2, paper(b) / 2))
    r = estimate_scale(rooms, texts=texts)
    room = next(c for c in r.candidates if c.source == "room")
    assert room.count == 2 and room.ratio == pytest.approx(N, rel=0.01)


def test_room_label_that_does_not_fit_its_space_is_ignored():
    rooms = rect(0, 0, 40, 40) + rect(50, 0, 90, 40)
    r = estimate_scale(rooms, texts=[Text("10 x 30", 20, 20), Text("10 x 30", 70, 20)])
    assert "room" not in {c.source for c in r.candidates}


def scaled(segments, k):
    return [Segment(s.handle, s.layer, (s.start[0] * k, s.start[1] * k), (s.end[0] * k, s.end[1] * k)) for s in segments]


@pytest.mark.parametrize("units, mm, header", [
    ("m", 1000.0, 1.0), ("in", 25.4, 1.0), ("ft", 304.8, 1.0), ("cm", 10.0, 1.0),
    ("m", 1000.0, 25.4), ("in", 25.4, 10.0), ("mm", 1.0, 1000.0),
])
def test_wrong_units_are_a_units_correction_not_a_scale(units, mm, header):
    drawn = N / mm  # building() is paper mm at 1:N; this redraws it full size in `units`
    r = estimate_scale(scaled(building(), drawn), [Arc(a.radius * drawn) for a in DOORS], unit_mm=header)
    assert (r.units, r.applied, r.provenance) == (units, True, "inferred")
    assert r.ratio == pytest.approx(mm / header)  # snapped exactly


def test_plot_scale_note_does_not_hide_wrong_units():
    r = estimate_scale(scaled(building(), N / 1000), [Arc(a.radius * N / 1000) for a in DOORS], [Text("SCALE 1:100")])
    assert r.units == "m" and r.ratio == 1000


def test_a_noted_sheet_near_a_unit_factor_stays_a_scale():
    drawn = N / 25
    r = estimate_scale(scaled(building(), drawn), [Arc(a.radius * drawn) for a in DOORS], [Text("SCALE 1:25")])
    assert (r.units, r.ratio) == (None, 25)


def test_ordinary_sheet_scale_has_no_units_correction():
    assert estimate_scale(building(), DOORS).units is None


@pytest.mark.parametrize("label", ["1,200 x 3,600", "1,200 x 3,600 mm"])
def test_thousands_separator_is_not_a_decimal(label):
    assert _room_size(label) == (1200, 3600)
    assert _room_size("3,6 x 4,2 m") == (3600, 4200)


def test_dense_input_is_bounded_and_truncation_reported():
    hatch = [line(0, i * 0.01, 5, i * 0.01) for i in range(3000)]
    dashes = [line(10 + k * 8, i * 0.01, 15 + k * 8, i * 0.01) for i in range(1500) for k in range(3)]
    start = time.perf_counter()
    r = estimate_scale(hatch + dashes, texts=[Text("15 x 20", 20, 5), Text("3600", 2, 2)] * 600)
    read_sheet(hatch + dashes, [Text("FIRST FLOOR", 1, 1)] * 5000)
    assert time.perf_counter() - start < 30  # about 2 s here; unbounded loops take minutes
    assert any("longest of 7500 lines" in m for m in r.limits)
    assert any("dimension texts" in m for m in r.limits)


def test_sheet_frame_plans_furniture_and_order():
    frame = rect(0, 0, 210, 297) + rect(2, 2, 208, 295)  # a double border
    low, high = building(40, 40), building(40, 170, stairs=False)
    caption = [line(60 + i * 3, 20, 62 + i * 3, 22) for i in range(30)]
    segs = frame + high + caption + low
    sheet = read_sheet(segs)
    assert set(sheet.frame) == set(frame)
    assert [set(p.segments) for p in sheet.plans] == [set(low), set(high)]
    assert set(sheet.furniture) == set(caption)
    assert len(sheet.frame) + len(sheet.furniture) + sum(len(p.segments) for p in sheet.plans) == len(segs)


def test_fragmented_traced_frame_is_found():
    side = [line(i, 0, i + 1, 0) for i in range(200)] + [line(i, 280, i + 1, 280) for i in range(200)]
    side += [line(0, i, 0, i + 1) for i in range(280)] + [line(200, i, 200, i + 1) for i in range(280)]
    assert set(read_sheet(side + building(40, 40)).frame) == set(side)


def test_running_head_outside_the_frame_does_not_hide_it():
    frame, head = rect(0, 0, 210, 290), [line(90, 295, 120, 295)]
    sheet = read_sheet(frame + head + building(40, 40))
    assert set(sheet.frame) == set(frame) and set(sheet.furniture) == set(head)


def test_outer_wall_is_not_a_frame():
    walls = building()
    sheet = read_sheet(walls)
    assert sheet.frame == () and len(sheet.plans) == 1 and len(sheet.plans[0].segments) == len(walls)


def test_side_by_side_plans_go_left_to_right_and_titles_win():
    left, right = building(0, 0), building(150, 0)
    assert [p.bbox[0] for p in read_sheet(right + left).plans] == [0, 150]
    texts = [Text("SECOND FLOOR PLAN", 40, -5), Text("First Floor", 190, -5)]
    assert [p.title for p in read_sheet(left + right, texts).plans] == ["First Floor", "SECOND FLOOR PLAN"]


def test_empty():
    assert read_sheet([]).plans == () and estimate_scale([]).ratio is None
