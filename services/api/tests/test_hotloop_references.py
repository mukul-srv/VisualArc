"""R28: the faster loops give what the plain ones gave (brute-force references, small random cases)."""

import math
import random

from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union

from api.engine.canonical.model import SourceRef
from api.engine.geometry2d.openings import _caps, _coincide, _geom, _plugs, _refs
from api.engine.geometry2d.rooms import _open_ends
from api.engine.geometry2d.walls import (
    PairedWall,
    Segment,
    _Axial,
    _overlap_pairs,
    find_junctions,
)
from api.engine.settings import DEFAULTS

TOL = DEFAULTS.tolerance_mm


def _seg(h, a, b, layer="A-WALL"):
    return Segment(h, layer, a, b)


def test_overlap_pairs_equal_the_all_pairs_loop():
    rnd = random.Random(1)
    axial = []
    for k in range(80):
        lo = rnd.choice([0, 100, 250, 1000]) + rnd.random() * 500
        axial.append(_Axial(_seg(str(k), (0, 0), (1, 0)), rnd.choice("hv"), rnd.random() * 3000, lo, lo + rnd.random() * 800))
    brute = [(i, j) for i in range(len(axial)) for j in range(i + 1, len(axial))
             if axial[i].axis == axial[j].axis and min(axial[i].hi, axial[j].hi) - max(axial[i].lo, axial[j].lo) > TOL]
    got = [(i, j) for i, j in _overlap_pairs(axial, TOL)
           if min(axial[i].hi, axial[j].hi) - max(axial[i].lo, axial[j].lo) > TOL]
    assert got == brute


def _plug_world(seed):
    rnd = random.Random(seed)
    walls, n = [], 0
    for y in (0.0, 1500.0, 3000.0):
        x = 0.0
        for _ in range(5):
            length = rnd.choice([800.0, 1000.0, 1200.0])
            walls.append(PairedWall(f"w{n}", (x, y), (x + length, y), 200.0, (_seg(f"a{n}", (x, y - 100), (x + length, y - 100)), _seg(f"b{n}", (x, y + 100), (x + length, y + 100)))))
            n += 1
            gap = rnd.choice([300.0, 400.0])
            if rnd.random() < 0.6:  # a wall of its own whose two faces are the end caps of its neighbours
                s1, s2 = _seg(f"c{n}", (x + length, y - 100), (x + length, y + 100)), _seg(f"d{n}", (x + length + gap, y - 100), (x + length + gap, y + 100))
                walls.append(PairedWall(f"p{n}", (x + length, y), (x + length + gap, y), 200.0, (s1, s2)))
                n += 1
            x += length + gap
    return walls


def _plugs_reference(walls, tol):
    out = []
    for p in walls:
        s1, s2 = p.sources[:2]
        for wa in walls:
            for wb in walls:
                if p is wa or p is wb or wa is wb:
                    continue
                (ax, ca, _, hi_a), (bx, cb, lo_b, _) = _geom(wa), _geom(wb)
                if ax != bx or abs(ca - cb) > tol or abs(wa.thickness - wb.thickness) > tol or lo_b - hi_a <= tol:
                    continue
                end_a, start_b = _caps(wa)[1], _caps(wb)[0]
                if (_coincide(s1, end_a, tol) and _coincide(s2, start_b, tol)) or (_coincide(s2, end_a, tol) and _coincide(s1, start_b, tol)):
                    out.append((p.id, wa.id, wb.id, [r.entity_handle for r in _refs([p, wa, wb])]))
    return out


def test_plugs_equal_the_triple_loop():
    for seed in range(4):
        walls = _plug_world(seed)
        got = [(i.sources[0].entity_handle,) for i in _plugs(walls, TOL)]
        ref = _plugs_reference(walls, TOL)
        assert ref, "the world must contain jamb pairs"
        assert [i.sources for i in _plugs(walls, TOL)] == [
            [r for w in (next(x for x in walls if x.id == pid), next(x for x in walls if x.id == a), next(x for x in walls if x.id == b)) for r in _refs([w])]
            for pid, a, b, _ in ref]
        assert len(got) == len(ref)


def _random_grid_walls(seed):
    rnd = random.Random(seed)
    walls = []
    for k in range(12):
        x, y, length = rnd.randrange(0, 6) * 1000.0, rnd.randrange(0, 6) * 1000.0, rnd.choice([1000.0, 2000.0])
        a, b = ((x, y), (x + length, y)) if k % 2 else ((x, y), (x, y + length))
        walls.append(PairedWall(f"w{k}", a, b, 200.0, (_seg(f"s{k}", a, b), _seg(f"t{k}", a, b))))
    return walls


def _open_ends_reference(walls, pieces):
    free = []
    for w in walls:
        others = unary_union([v.rect() for v in walls if v.id != w.id])
        h = w.thickness / 2
        nx, ny = ((0, 1) if w.start[1] == w.end[1] else (1, 0))
        for x, y in (w.start, w.end):
            cap = LineString([(x - nx * h, y - ny * h), (x + nx * h, y + ny * h)])
            if cap.intersection(others).length < w.thickness - TOL:
                free.append((w.id, (x, y)))
    return free


def test_open_ends_equal_the_union_of_everything():
    for seed in range(6):
        walls = _random_grid_walls(seed)
        issues = _open_ends(walls, [], DEFAULTS)
        ref = _open_ends_reference(walls, [])
        text = issues[0].message if issues else ""
        assert (f"{len(ref)} wall end(s)" in text) if ref else not issues


def test_junction_touching_walls_equal_the_distance_test():
    walls = [PairedWall("a", (0.0, 0.0), (2000.0, 0.0), 200.0, (_seg("a1", (0, -100), (2000, -100)), _seg("a2", (0, 100), (2000, 100)))),
             PairedWall("b", (0.0, 0.0), (0.0, 2000.0), 200.0, (_seg("b1", (-100, 0), (-100, 2000)), _seg("b2", (100, 0), (100, 2000)))),
             PairedWall("far", (5000.0, 5000.0), (7000.0, 5000.0), 200.0, (_seg("f1", (5000, 4900), (7000, 4900)), _seg("f2", (5000, 5100), (7000, 5100))))]
    segs = [s for w in walls for s in w.sources]
    pieces, _ = find_junctions(segs, walls)
    assert pieces
    for p in pieces:
        assert p.wall_ids == [w.id for w in walls if w.rect().distance(Polygon(p.polygon)) <= TOL]


def test_inferred_inside_stair_is_the_first_clear_position_of_the_plain_search():
    from api.engine.canonical.model import Measured
    from api.engine.geometry2d.terrace import infer_inside

    s = DEFAULTS
    floors = [box(0, 0, 8000, 5000)]
    hard = [box(0, 0, 1500, 5000)]
    rise, run = Measured(value=175.0, source="defaulted"), Measured(value=280.0, source="defaulted")
    st = infer_inside(floors, hard, [], 3000.0, rise, run, "stair-x", [SourceRef(layer="A-ROOF", entity_handle="1")], s)
    n = max(s.terrace_stair_min_risers, round(3000.0 / 175.0))
    length, width = (n - 1) * 280.0, s.terrace_stair_width_mm
    free = unary_union(floors).difference(unary_union(hard).buffer(s.terrace_stair_clearance_mm))
    edge = unary_union(floors).boundary
    x0, y0, x1, y1 = free.bounds
    found = []
    for dirn, (w, h) in (("+x", (length, width)), ("-x", (length, width)), ("+y", (width, length)), ("-y", (width, length))):
        for i in range(int((x1 - x0 - w) // s.terrace_stair_step_mm) + 1):
            for j in range(int((y1 - y0 - h) // s.terrace_stair_step_mm) + 1):
                ax, ay = x0 + i * s.terrace_stair_step_mm, y0 + j * s.terrace_stair_step_mm
                rect = Polygon([(ax, ay), (ax + w, ay), (ax + w, ay + h), (ax, ay + h)])
                if free.contains(rect):
                    found.append((round(rect.distance(edge), 3), ay, ax, dirn))
    best = min(found)
    assert st is not None and st.direction == best[3]
    assert math.isclose(min(p[0] for p in st.polygon), best[2], abs_tol=1e-3) and math.isclose(min(p[1] for p in st.polygon), best[1], abs_tol=1e-3)
