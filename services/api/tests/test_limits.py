"""T21a: provisional complexity limits are enforced before interpretation, with clear
errors (CLI exit 3, API 422) and exactly at the documented boundary."""

import dataclasses
from pathlib import Path

import ezdxf
import pytest
from fastapi.testclient import TestClient

from api.cli import main
from api.engine.adapters.dxf.reader import InputError, check_complexity, read_dxf
from api.engine.settings import DEFAULTS
from api.main import app

ROOT = Path(__file__).resolve().parents[3]
INPUT = ROOT / "fixtures" / "input"


def _doc(walls=0, markers=0, extra=0, polyline_edges=0):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for i in range(walls):
        msp.add_line((0, i), (10, i), dxfattribs={"layer": "A-WALL"})
    if polyline_edges:  # open polyline with N edges = N+1 vertices
        pts = [(k, 0) for k in range(polyline_edges + 1)]
        msp.add_lwpolyline(pts, dxfattribs={"layer": "a-wall"})
    for i in range(markers):
        msp.add_lwpolyline(
            [(i, 0), (i + 0.5, 0), (i + 0.5, 1), (i, 1)],  # apart: exact copies count once
            close=True,
            dxfattribs={"layer": "A-DOOR" if i % 2 else "A-GLAZ"},
        )
    for i in range(extra):
        msp.add_text(f"t{i}", dxfattribs={"layer": "NOTES"})
    return doc


def _save(tmp_path, doc, name="t.dxf"):
    p = tmp_path / name
    doc.saveas(p)
    return p


def test_enforced_defaults_are_the_approved_values():
    assert DEFAULTS.max_wall_segments == 600
    assert DEFAULTS.max_opening_markers == 120
    assert DEFAULTS.max_entities == 20000
    assert DEFAULTS.max_dxf_bytes == 5 * 2**20


@pytest.mark.parametrize(
    "kwargs, field, limit",
    [
        ({"walls": 5}, "max_wall_segments", 5),
        ({"markers": 5}, "max_opening_markers", 5),
        ({"extra": 5}, "max_entities", 5),
    ],
)
def test_boundary_at_limit_passes_one_over_rejected(kwargs, field, limit):
    s = dataclasses.replace(
        DEFAULTS, max_wall_segments=10**6, max_opening_markers=10**6, max_entities=10**6
    )
    s = dataclasses.replace(s, **{field: limit})
    check_complexity(_doc(**kwargs), s)  # exactly at the limit: accepted
    over = {k: v + 1 for k, v in kwargs.items()}
    with pytest.raises(InputError) as e:
        check_complexity(_doc(**over), s)
    msg = str(e.value)
    assert str(limit) in msg and str(limit + 1) in msg and "provisional" in msg


def test_polyline_edges_count_as_wall_segments_case_insensitively():
    s = dataclasses.replace(DEFAULTS, max_wall_segments=7)
    check_complexity(_doc(polyline_edges=7), s)  # layer "a-wall", 7 edges
    with pytest.raises(InputError, match="8 wall segments"):
        check_complexity(_doc(polyline_edges=8), s)


def test_closed_polyline_counts_all_edges():
    doc = ezdxf.new("R2018", setup=False)
    doc.modelspace().add_lwpolyline(
        [(0, 0), (1, 0), (1, 1), (0, 1)], close=True, dxfattribs={"layer": "A-WALL"}
    )
    check_complexity(doc, dataclasses.replace(DEFAULTS, max_wall_segments=4))
    with pytest.raises(InputError, match="4 wall segments"):
        check_complexity(doc, dataclasses.replace(DEFAULTS, max_wall_segments=3))


def test_annotation_does_not_consume_the_wall_or_marker_caps():
    check_complexity(
        _doc(extra=4000), DEFAULTS
    )  # text on other layers: under 5000 total


def test_default_limits_reject_601_wall_lines_fast_via_read_dxf(tmp_path):
    p = _save(tmp_path, _doc(walls=601))
    with pytest.raises(InputError, match="601 wall segments.*limit is 600"):
        read_dxf(p, 3000, ceiling_height=3000)


def test_cli_exits_3_with_clear_message(tmp_path, capsys):
    p = _save(tmp_path, _doc(walls=601))
    with pytest.raises(SystemExit) as e:
        main(
            ["interpret", str(p), "--wall-height", "3000", "--ceiling-height", "3000", "--out", str(tmp_path / "o")]
        )
    assert e.value.code == 3
    err = capsys.readouterr().err
    assert "601 wall segments" in err and "limit is 600" in err


def test_api_upload_rejected_422_and_cleaned_up(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path / "data"))
    p = _save(tmp_path, _doc(markers=121))
    r = TestClient(app).post("/api/v1/uploads", content=p.read_bytes())
    assert r.status_code == 422
    assert (
        "121 opening markers" in r.json()["detail"]
        and "limit is 120" in r.json()["detail"]
    )
    assert list((tmp_path / "data").glob("*.dxf")) == []


def test_committed_fixtures_are_within_the_limits():
    for f in INPUT.glob("*.dxf"):
        check_complexity(ezdxf.readfile(f))  # includes fixture_d (9 tiles)


# --- R2: bounded work and hostile input ---------------------------------------------------------------------

from unittest import mock

from api.engine.adapters.dxf import reader as _reader
from api.engine.adapters.dxf.reader import load_doc


def _boom(*a, **k):
    raise AssertionError("the expensive step ran on an input the limits should have stopped")


def _read(tmp_path, doc, rejected=True):
    """read_dxf of `doc`. `rejected`: the input must stop at the limits, so neither the chord tessellation
    nor the wall pairing may run (a deterministic stand-in for 'fast': it is the work that is bounded)."""
    path = _save(tmp_path, doc)
    if not rejected:
        return read_dxf(path, 3000, ceiling_height=3000)
    with mock.patch.object(_reader, "tessellate", _boom), mock.patch.object(_reader, "pair_walls", _boom):
        return read_dxf(path, 3000, ceiling_height=3000)


def test_circles_on_a_wall_layer_count_as_chords(tmp_path):
    doc = _doc()
    for i in range(40):  # 40 x 20 chords (r 400 mm, 5 mm sagitta) > 600
        doc.modelspace().add_circle((i * 1000, 0), 400, dxfattribs={"layer": "A-WALL"})
    with pytest.raises(InputError, match="800 wall segments"):
        _read(tmp_path, doc)


def test_bulged_polyline_edges_count_as_chords(tmp_path):
    doc = _doc()
    doc.modelspace().add_lwpolyline([(k * 100, 0, 0, 0, 0.5) for k in range(301)], format="xyseb",
                                    dxfattribs={"layer": "A-WALL"})
    with pytest.raises(InputError, match="wall segments"):
        _read(tmp_path, doc)


def test_inserts_on_opening_layers_count_as_markers(tmp_path):
    doc = _doc()
    doc.blocks.new("D").add_line((0, 0), (1, 0))
    for i in range(121):  # apart: exact copies count once
        doc.modelspace().add_blockref("D", (i, 0), dxfattribs={"layer": "A-DOOR"})
    with pytest.raises(InputError, match="121 opening markers"):
        _read(tmp_path, doc)


def test_a_tiny_bulge_and_a_huge_radius_read_as_straight(tmp_path):
    doc = _doc()
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0, 0, 0, 1e-20), (5000, 0, 0, 0, 0)], format="xyseb", dxfattribs={"layer": "A-WALL"})
    msp.add_arc((0, 0), 5e9, 0, 1e-15, dxfattribs={"layer": "A-WALL"})  # over arc_max_radius_mm, inside the coordinate bound
    msp.add_circle((0, 0), 5e9, dxfattribs={"layer": "A-WALL"})
    codes = [i.code for i in _read(tmp_path, doc, rejected=False).issues]
    assert codes.count("arc_treated_straight") == 3


def test_an_arc_beyond_the_coordinate_bound_is_refused_not_dropped(tmp_path):
    doc = _doc()
    doc.modelspace().add_circle((0, 0), 1e18, dxfattribs={"layer": "A-WALL"})
    with pytest.raises(InputError, match="coordinates beyond"):
        _read(tmp_path, doc, rejected=False)


@pytest.mark.parametrize("depth, fan", [(7, 10), (9, 1)])
def test_nested_blocks_are_rejected_fast(tmp_path, depth, fan):
    doc = _doc()
    doc.blocks.new("B0").add_line((0, 0), (1, 0))
    for i in range(1, depth + 1):
        b = doc.blocks.new(f"B{i}")
        for _ in range(fan):
            b.add_blockref(f"B{i - 1}", (0, 0))
    doc.modelspace().add_blockref(f"B{depth}", (0, 0), dxfattribs={"layer": "A-DOOR"})
    with pytest.raises(InputError, match="blocks"):
        _read(tmp_path, doc)


def test_a_self_referencing_block_is_rejected(tmp_path):
    doc = _doc()
    doc.blocks.new("S").add_blockref("S", (0, 0))
    doc.modelspace().add_blockref("S", (0, 0), dxfattribs={"layer": "A-DOOR"})
    with pytest.raises(InputError, match="contains itself"):
        _read(tmp_path, doc)


def test_modest_blocks_still_read(tmp_path):
    doc = _doc()
    doc.blocks.new("B0").add_line((0, 0), (1, 0))
    doc.blocks.new("B1").add_blockref("B0", (0, 0))
    doc.modelspace().add_blockref("B1", (0, 0), dxfattribs={"layer": "A-DOOR"})
    assert load_doc(_save(tmp_path, doc))


def test_a_truncated_file_is_an_input_error(tmp_path):
    p = _save(tmp_path, _doc(walls=20))
    p.write_bytes(p.read_bytes()[:700])
    with pytest.raises(InputError):
        load_doc(p)


def test_a_one_point_closed_marker_is_reported_not_a_crash(tmp_path):
    doc = _doc()
    doc.modelspace().add_lwpolyline([(0, 0)], close=True, dxfattribs={"layer": "A-DOOR"})
    assert "invalid_opening_marker" in [i.code for i in _read(tmp_path, doc, rejected=False).issues]


@pytest.mark.parametrize("make", [
    lambda m: m.add_line((0, 0), (float("nan"), 5), dxfattribs={"layer": "A-WALL"}),
    lambda m: m.add_line((0, 0), (float("inf"), 5), dxfattribs={"layer": "A-WALL"}),
    lambda m: m.add_lwpolyline([(0, 0), (float("nan"), 3)], dxfattribs={"layer": "A-WALL"}),
    lambda m: m.add_circle((float("nan"), 0), 100, dxfattribs={"layer": "A-WALL"}),
    lambda m: m.add_circle((0, 0), float("nan"), dxfattribs={"layer": "A-WALL"}),
    lambda m: m.add_blockref("B", (float("nan"), 0), dxfattribs={"layer": "A-DOOR"}),
    lambda m: m.doc.blocks.get("B").add_line((0, 0), (float("inf"), 1)),  # inside a block definition
    lambda m: m.doc.blocks.get("B").add_circle((float("nan"), 0), 5),
])
def test_non_finite_values_are_refused_with_422(tmp_path, monkeypatch, make):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path / "data"))
    doc = _doc(walls=2)
    doc.blocks.new("B").add_line((0, 0), (1, 0))
    make(doc.modelspace())
    p = _save(tmp_path, doc)
    r = TestClient(app).post("/api/v1/uploads", content=p.read_bytes())
    assert r.status_code == 422 and "finite" in r.json()["detail"]
    with pytest.raises(InputError, match="finite"):
        load_doc(p)
