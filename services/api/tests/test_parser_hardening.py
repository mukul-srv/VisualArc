"""Audit 2026-12-19 lane P: parser and DoS limits (MINSERT, regex length, stair counts, per-user slots, child output)."""

import sys
import threading
from dataclasses import replace

import ezdxf
import pytest
from test_stairs import PARAMS, STAIRS, _codes, _floor, _read
from test_terrace import RECT, S, codes, make, read

from api.engine import limits
from api.engine.adapters.dwg import convert
from api.engine.adapters.dxf.interpret import _parse
from api.engine.adapters.dxf.reader import InputError, read_dxf
from api.engine.adapters.pdf.scale import _notes
from api.engine.perceive.scale import _room_size, _stated_mm


def test_minsert_grid_counts_against_the_block_expansion_limit(tmp_path):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    blk = doc.blocks.new("B")
    blk.add_line((0, 0), (1, 0))
    msp = doc.modelspace()
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "A-WALL"})
    msp.add_blockref("B", (0, 0), dxfattribs={"column_count": 400, "row_count": 400, "column_spacing": 5, "row_spacing": 5})
    path = tmp_path / "grid.dxf"
    doc.saveas(path)
    with pytest.raises(InputError, match="blocks expand to over"):
        read_dxf(path, 3000, ceiling_height=3000, building_type="residential")


def test_isolated_read_gives_the_same_project_as_a_direct_read():
    from pathlib import Path

    from api.engine.canonical.model import Project
    from api.engine.isolate import isolated
    from api.generations import _read_dxf_child
    fx = Path(__file__).resolve().parents[3] / "fixtures" / "input" / "fixture_a.dxf"
    kw = {"wall_height": 3000, "ceiling_height": 3000}
    direct = read_dxf(fx, **kw)
    via_child = isolated(_read_dxf_child, fx, kw, decode=Project.model_validate)
    assert via_child.model_dump() == direct.model_dump()


def test_long_text_is_not_matched_by_the_scale_regexes():
    long = "1" + " " * 5000 + "x"
    assert _parse(long) is None and _parse("12.5 mm") == (12.5, "mm")
    assert _notes([{"text": "1:" + " " * 300 + "100"}]) == [] and len(_notes([{"text": "scale 1:100"}])) == 1
    assert _stated_mm("1" + " " * 500) is None and _room_size("1" + " " * 500 + "x 2") is None
    assert _room_size("3 x 4 m") is not None


def test_a_drawn_stair_with_absurd_riser_count_is_reported_not_built():
    p = _read(STAIRS, {**PARAMS, "stair_rise": 1})
    assert "stair_too_many_risers" in _codes(p)
    assert all(s.riser_count is None for s in _floor(p).stairs)


def test_inferred_terrace_stair_over_the_riser_cap_is_not_added(tmp_path):
    p = read(make(tmp_path, RECT), settings=replace(S, max_risers=2))
    assert "terrace_no_stair" in codes(p) and "terrace_stair_inferred" not in codes(p)


def test_inside_stair_search_stays_bounded_with_a_tiny_cell_cap(tmp_path):
    p = read(make(tmp_path, RECT), settings=replace(S, terrace_max_cells=4))
    assert "terrace_stair_inferred" in codes(p) or "terrace_no_stair" in codes(p)


def test_one_user_cannot_hold_two_parser_slots(monkeypatch):
    cfg = replace(limits.DEFAULTS, parser_own_wait_s=0.2)
    monkeypatch.setattr(limits, "DEFAULTS", cfg)
    inside, release = threading.Event(), threading.Event()

    @limits.parser_slot
    def hold():
        inside.set()
        release.wait(5)

    @limits.parser_slot
    def quick():
        return "ok"

    def as_user(u, fn):
        limits.slot_owner.set(lambda: u)
        return fn()

    t = threading.Thread(target=as_user, args=("u1", hold))
    t.start()
    assert inside.wait(5)
    with pytest.raises(limits.Busy, match="already have"):
        as_user("u1", quick)
    assert as_user("u2", quick) == "ok"  # another user still gets a slot
    release.set()
    t.join(5)
    assert as_user("u1", quick) == "ok" and not limits._users


@pytest.mark.parametrize("cap", [{"parser_own_queue": 1}, {"parser_queue_total": 1}])  # per user, and over all users
def test_a_read_waits_for_the_users_own_earlier_one_but_only_a_few_may_wait(cap, monkeypatch):
    monkeypatch.setattr(limits, "DEFAULTS", replace(limits.DEFAULTS, parser_wait_s=0.05, parser_own_wait_s=10, **cap))
    inside, release, done = threading.Event(), threading.Event(), []

    @limits.parser_slot
    def hold():
        inside.set()
        release.wait(5)

    @limits.parser_slot
    def quick():
        done.append("ok")

    def as_user(fn):
        limits.slot_owner.set(lambda: "u1")
        fn()

    first, second = (threading.Thread(target=as_user, args=(f,)) for f in (hold, quick))
    first.start()
    assert inside.wait(5)
    second.start()
    second.join(0.3)  # past parser_wait_s: still waiting, not refused
    assert second.is_alive() and limits._users["u1"][1] == 2
    with pytest.raises(limits.Busy, match="already have"):  # the queue is full: refused at once
        as_user(quick)
    release.set()
    first.join(5)
    second.join(5)
    assert done == ["ok"] and not limits._users


@pytest.mark.skipif(sys.platform == "darwin", reason="no memory cap on macOS")
def test_converter_memory_is_limited():
    code = "b = bytearray(400 * 2**20); print('allocated')"
    run = lambda memory: convert._run([sys.executable, "-c", code], timeout=60, max_file=10**6, memory=memory)
    capped, roomy = run(200 * 2**20), run(2 * 2**30)
    assert capped.returncode != 0 and "allocated" not in capped.stdout
    assert roomy.returncode == 0 and "allocated" in roomy.stdout


def test_child_output_is_read_as_a_bounded_tail():
    r = convert._run([sys.executable, "-c", "import sys;sys.stderr.write('x'*500000);sys.stdout.write('ok')"], timeout=60)
    assert r.stdout == "ok" and len(r.stderr) == convert._OUT_TAIL


@pytest.mark.skipif(sys.platform == "win32", reason="rlimits are POSIX")
def test_converter_output_file_size_is_limited(tmp_path):
    out = tmp_path / "big"
    code = f"open({str(out)!r},'wb').write(b'x'*100000)"
    r = convert._run([sys.executable, "-c", code], timeout=60, max_file=1000)
    assert r.returncode != 0 and (not out.exists() or out.stat().st_size <= 1000)
