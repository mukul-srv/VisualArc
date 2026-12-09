"""Railings for a terrace: posts, a handrail and balusters, as three separate meshes (plan space, mm, Z up).

A railing runs along straight plan edges. Each edge is split into bays by posts that are at most
`terrace_post_pitch_mm` apart (corners and ends always get one); every bay is filled with evenly spaced
balusters so the clear gap never passes `terrace_baluster_gap_mm` (the 100 mm sphere rule). Heights are
functions of the distance along the edge, so a stair guard follows the steps with the same code.
"""

import itertools
import math
from collections.abc import Callable

import numpy as np
import trimesh

from api.engine.settings import DEFAULTS, Settings

_CUBE = np.array([(x, y, z) for z in (0, 1) for y in (0, 1) for x in (0, 1)], dtype=float)
_FACES = np.array([(0, 2, 1), (1, 2, 3), (4, 5, 6), (5, 7, 6), (0, 1, 4), (1, 5, 4),
                   (2, 6, 3), (3, 6, 7), (0, 4, 2), (2, 4, 6), (1, 3, 5), (3, 7, 5)])


def layout(length: float, s: Settings = DEFAULTS) -> tuple[list[float], list[float]]:
    """Distances of the post centres and of the baluster centres along an edge of this length."""
    bays = max(1, math.ceil(length / s.terrace_post_pitch_mm))
    posts = [length * i / bays for i in range(bays + 1)]
    bal = []
    for a, b in itertools.pairwise(posts):
        clear = b - a - s.terrace_post_mm
        k = max(0, math.ceil((clear - s.terrace_baluster_gap_mm) / (s.terrace_baluster_gap_mm + s.terrace_baluster_mm)))
        gap = (clear - k * s.terrace_baluster_mm) / (k + 1)
        bal += [a + s.terrace_post_mm / 2 + j * gap + (j - 0.5) * s.terrace_baluster_mm for j in range(1, k + 1)]
    return posts, bal


def _upright(items: list[tuple[float, float, float, float]], w: float) -> trimesh.Trimesh | None:
    """Square uprights: (x, y, z bottom, z top) each, `w` wide, centred on x, y."""
    if not items:
        return None
    n = len(items)
    v = np.empty((n, 8, 3))
    for i, (x, y, z0, z1) in enumerate(items):
        v[i] = _CUBE * (w, w, z1 - z0) + (x - w / 2, y - w / 2, z0)
    f = _FACES[None] + 8 * np.arange(n)[:, None, None]
    return trimesh.Trimesh(v.reshape(-1, 3), f.reshape(-1, 3), process=True)


def _bar(p, q, w: float, h: float) -> trimesh.Trimesh:
    """Bar from p to q (3D), `w` wide across the run, `h` tall, centred on the line."""
    p, q = np.array(p, dtype=float), np.array(q, dtype=float)
    d = (q - p)[:2]
    side = np.array([-d[1], d[0], 0.0]) / math.hypot(*d) * w / 2
    up = np.array([0.0, 0.0, h / 2])
    ring = [-side - up, side - up, side + up, -side + up]
    v = np.array([p + c for c in ring] + [q + c for c in ring])
    f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
         (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    m = trimesh.Trimesh(v, f, process=True)
    if m.volume < 0:
        m.invert()
    return m


def railing(
    edges: list[tuple[tuple[float, float], tuple[float, float]]],
    base: Callable[[float], float], top: Callable[[float], float], s: Settings = DEFAULTS,
) -> dict[str, trimesh.Trimesh]:
    """Parts post / handrail / baluster along the plan edges (start, end). `base(t)` is the height under the
    railing and `top(t)` the top of the handrail at distance t from the edge start."""
    posts, bals, rails = [], [], []
    for a, b in edges:
        length = math.dist(a, b)
        if length < s.tolerance_mm:
            continue
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length

        def at(t, a=a, ux=ux, uy=uy):
            return (a[0] + ux * t, a[1] + uy * t)

        ts, bs = layout(length, s)
        posts += [(*at(t), base(t), top(t)) for t in ts]
        bals += [(*at(t), base(t), top(t) - s.terrace_handrail_h_mm) for t in bs]
        rails += [_bar((*at(t0), top(t0) - s.terrace_handrail_h_mm / 2), (*at(t1), top(t1) - s.terrace_handrail_h_mm / 2),
                       s.terrace_handrail_w_mm, s.terrace_handrail_h_mm) for t0, t1 in itertools.pairwise(ts)]
    posts = list({(round(x, 3), round(y, 3), round(z0, 3), round(z1, 3)): (x, y, z0, z1) for x, y, z0, z1 in posts}.values())  # a corner is one post
    parts = {"post": _upright(posts, s.terrace_post_mm), "baluster": _upright(bals, s.terrace_baluster_mm),
             "handrail": trimesh.util.concatenate(rails) if rails else None}
    return {k: m for k, m in parts.items() if m is not None}
