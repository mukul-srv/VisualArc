"""The inferred-wall steps stay near-linear on dense input, and aggregated notes lose nothing."""

import sys
import time

from api.engine.adapters.dxf.reader import _aggregate
from api.engine.canonical.model import Issue, SourceRef
from api.engine.geometry2d.walls import PairedWall, Segment
from api.engine.perceive.complete import complete, short_strokes, windows
from api.engine.settings import DEFAULTS


def _seg(n, a, b):
    return Segment(str(n), "0", a, b)


def test_dense_lines_are_handled_in_time():
    long = [_seg(n, (0, 400.0 * n), (5000, 400.0 * n)) for n in range(4000)]
    short = [_seg(f"s{n}", (10.0 * n, 7), (10.0 * n, 57)) for n in range(15000)]
    start = time.perf_counter()
    kept, out = short_strokes(long + short, DEFAULTS)
    windows(long + [_seg(f"w{n}", (100, 400.0 * n + 100), (1100, 400.0 * n + 100)) for n in range(4000)], DEFAULTS)
    assert len(kept) + len(out) == len(long) + len(short)
    if sys.gettrace() is None:  # tracers (coverage) slow the run ~5x; the wall-clock bound is for plain runs
        assert time.perf_counter() - start < 10


def test_many_open_ends_are_completed_in_time():
    walls = [PairedWall(f"wall-{n}", (0, 1000.0 * n), (3000, 1000.0 * n), 200, []) for n in range(300)]
    walls += [PairedWall(f"post-{n}", (3150, 1000.0 * n - 400), (3150, 1000.0 * n + 400), 200, [])
              for n in range(300)]
    start = time.perf_counter()
    fills, _, issues = complete(walls, [], DEFAULTS)
    assert time.perf_counter() - start < 10
    assert fills and all(f.id.startswith("junction-gap-") for f in fills)
    assert fills[0].id in next(i for i in issues if i.code == "wall_ends_joined").message


def test_aggregated_notes_keep_every_message():
    notes = [Issue(code="x", severity="warning", message=f"note {n}",
                   sources=[SourceRef(layer="0", entity_handle=str(n))]) for n in range(30)]
    blocking = Issue(code="x", severity="blocking", message="stop")
    one, kept = _aggregate([*notes, blocking], DEFAULTS)
    assert kept == blocking and one.message.startswith("30 notes (first 20 of 30 sources listed)")
    assert all(f"note {n}" in one.message for n in range(30)) and len(one.sources) == 20
