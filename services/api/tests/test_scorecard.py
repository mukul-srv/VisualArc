"""The corpus outcome rule: full / partial / fail."""

import sys
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from scorecard import _rank, outcome, score, score_corpus_file

INPUT = ROOT.parents[1] / "fixtures" / "input"


def test_outcome_rule():
    assert outcome(["units_missing"], 4, 1, 0) == ("fail", "units_missing")
    assert outcome([], 4, 0, 0) == ("fail", "no rooms")
    assert outcome([], 4, 2, 1) == ("partial", "rooms missing")
    assert outcome([], 4, 2, 0) == ("full", "")


def test_a_fixture_and_a_drawing_without_walls(tmp_path):
    assert score(INPUT / "fixture_a.dxf")["outcome"] == "full"
    doc = ezdxf.new(units=4)
    doc.modelspace().add_line((0, 0), (1000, 0))
    doc.saveas(tmp_path / "nothing.dxf")
    assert score(tmp_path / "nothing.dxf")["outcome"] == "fail"


def test_a_note_outside_the_walls_is_not_an_unclosed_room(tmp_path):
    doc = ezdxf.new(units=4)
    msp = doc.modelspace()
    doc.layers.add("A-WALL")
    for y in (0, 150, 3000, 3150):  # four 150 mm walls round a 4 m x 3 m room
        msp.add_line((0, y), (4150, y), dxfattribs={"layer": "A-WALL"})
    for x in (0, 150, 4000, 4150):
        msp.add_line((x, 0), (x, 3150), dxfattribs={"layer": "A-WALL"})
    msp.add_text("KITCHEN", dxfattribs={"insert": (2000, 1500), "height": 200})
    msp.add_text("SEE NOTE: KITCHEN SPEC", dxfattribs={"insert": (2000, -3000), "height": 200})
    doc.saveas(tmp_path / "plan.dxf")
    got = score(tmp_path / "plan.dxf")
    assert got["labelled"] == 1 and got["unclosed"] == 0


def test_a_picture_is_scored_only_with_the_users_scale(tmp_path):
    import cv2
    import numpy as np

    img = np.full((600, 800), 255, np.uint8)
    for a, b in [((100, 100), (500, 100)), ((100, 400), (500, 400)), ((100, 100), (100, 400)), ((500, 100), (500, 400))]:
        cv2.line(img, a, b, 0, 14)  # a filled bar reads as a double wall
    pic = tmp_path / "plan.png"
    pic.write_bytes(cv2.imencode(".png", img)[1].tobytes())
    asked = score_corpus_file(pic, None)
    assert asked["outcome"] == "fail" and "scale needed" in asked["reason"]
    row = score_corpus_file(pic, {"mm_per_px": 10})
    assert row["walls"] == 4 and row["rooms"] == 1 and row["outcome"] == "full"


def test_a_page_closing_named_rooms_beats_a_page_with_more_unnamed_rooms():
    plan = {"outcome": "partial", "labelled": 6, "unclosed": 1, "openings": 4, "rooms": 6, "walls": 114}
    other = {"outcome": "full", "labelled": 0, "unclosed": 0, "openings": 0, "rooms": 9, "walls": 200}
    failed = {"outcome": "fail", "walls": 0, "rooms": 0}
    assert max([other, failed, plan], key=_rank) is plan
