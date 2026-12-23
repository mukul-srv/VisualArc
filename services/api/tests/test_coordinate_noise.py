"""A plan whose coordinates carry noise (turned in CAD, saved with few digits) reads like the exact one."""

import math
import random

import pytest
from test_check_drawing import _draw, _floor, read  # noqa: F401

from api.engine.adapters.dxf.reader import read_dxf
from api.engine.perceive.primitives import steady
from api.engine.settings import DEFAULTS


def _noisy(doc, deg, noise):
    c, s = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}.get(deg, (math.cos(math.radians(deg)), math.sin(math.radians(deg))))
    r = random.Random(7)
    at = lambda p: (p[0] * c - p[1] * s + r.uniform(-noise, noise), p[0] * s + p[1] * c + r.uniform(-noise, noise))
    for e in doc.modelspace():
        if e.dxftype() == "LINE":
            e.dxf.start, e.dxf.end = at(e.dxf.start), at(e.dxf.end)
        elif e.dxftype() == "LWPOLYLINE":
            e.set_points([(*at(p), *p[2:]) for p in e.get_points("xyseb")])
        elif e.dxftype() == "TEXT":
            e.dxf.insert = at(e.dxf.insert)
        else:
            doc.modelspace().delete_entity(e)
    return doc


@pytest.mark.parametrize("noise", [1e-9, 1e-6, 1e-4, 1e-3])
@pytest.mark.parametrize("deg", [0, 90, 180, 270, 37])
def test_a_plan_with_coordinate_noise_reads_like_the_exact_one(tmp_path, deg, noise):
    got = []
    for n in (0, noise):
        _noisy(_draw(), deg, n).saveas(tmp_path / "p.dxf")
        p = read_dxf(tmp_path / "p.dxf", 2700)
        f = _floor(p)
        got.append(([round(w.thickness.value, 1) for w in f.walls], [(o.kind, round(o.width.value, 1)) for o in f.openings],
                    len(f.junctions), [r.name for r in f.rooms], [b.source for b in f.boundaries], [i.code for i in p.issues]))
    assert got[0] == got[1]


def test_a_drafting_error_of_a_hundredth_is_not_smoothed_away():
    doc = _draw()
    lines = [e for e in doc.modelspace() if e.dxftype() == "LINE"]
    lines[0].dxf.start = (lines[0].dxf.start[0], lines[0].dxf.start[1] + 0.01)
    f = steady(lines, lambda p: (p[0], p[1]), DEFAULTS)
    assert all(f(p) == (p[0], p[1]) for e in lines for p in (e.dxf.start, e.dxf.end))
