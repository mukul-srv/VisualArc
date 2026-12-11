"""The corpus outcome rule: full / partial / fail."""

import sys
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from scorecard import outcome, score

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
