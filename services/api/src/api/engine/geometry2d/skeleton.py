"""Straight skeleton of a simple polygon (Felkel and Obdrzalek wavefront simulation), own code
because the usable libraries are LGPL/GPL (polyskel, bpypolyskel, scikit-geometry, CGAL).

Every edge moves inwards at unit speed; `t` is the time a point is swept, so a roof of one pitch has
height `t x tan(pitch)` and the skeleton arcs are its ridges, hips and valleys. Works on any simple
polygon (orthogonal, slanted edges, polylines for arcs). Edge and split events are handled in time
order with a tolerance, so simultaneous events (rectangles, symmetric L/T/U wings) just give zero
length arcs that are merged afterwards. The result is checked (face planes, total area); a failure
raises `SkeletonError` and the caller reports it instead of guessing.
"""

import heapq
import math
from dataclasses import dataclass, replace

from api.engine.canonical.model import Point2
from api.engine.settings import DEFAULTS

# Tolerances. "Relative" ones scale with the polygon's largest extent (`size`), so they hold from a
# 2 m shed to a 200 m hall; the polygon is in mm.
ANTIPARALLEL = 1e-9  # 1 + n1.n2 below this: two edges fold onto each other (zero-width wavefront)
REL_EVENT = 1e-9  # relative: events closer than this in time or distance count as simultaneous
REL_COINCIDENT = 1e-6  # relative: points this close are one point (zero-length edge, vertex meets vertex)
REL_PLANE = 1e-6  # relative: a face node may sit this far off its edge's plane, and faces may mis-tile by this much area
COLLINEAR = 1e-12  # cross product of unit edge directions below this: parallel / not a turn
SPEED = 1e-9  # closing speed of a vertex against an edge below this: they never meet


class SkeletonError(ValueError):
    def __init__(self, message: str, code: str = "roof_skeleton_failed"):
        super().__init__(message)
        self.code = code  # the Issue code a caller records


@dataclass(frozen=True)
class Skeleton:
    ring: list[Point2]  # the cleaned polygon, CCW; edge i runs ring[i] -> ring[i+1]
    nodes: list[tuple[float, float, float]]  # x, y, t; the first len(ring) are the ring vertices
    faces: list[list[int]]  # per edge: node cycle (CCW), the edge itself first
    arcs: list[tuple[int, int, int, int]]  # (node a, node b, edge on one side, edge on the other)
    pushed: int = 0  # events queued while building it (a cost measure)


class _V:
    __slots__ = ("alive", "ein", "eout", "frozen", "next", "node", "prev", "t", "vx", "vy", "x", "y")

    def __init__(self, node, x, y, t, ein, eout, n_in, n_out):
        self.node, self.x, self.y, self.t, self.ein, self.eout = node, x, y, t, ein, eout
        den = 1 + n_in[0] * n_out[0] + n_in[1] * n_out[1]
        self.frozen = den < ANTIPARALLEL  # antiparallel edges: a zero-width wavefront, closed by the caller
        self.vx, self.vy = (0.0, 0.0) if self.frozen else ((n_in[0] + n_out[0]) / den, (n_in[1] + n_out[1]) / den)
        self.alive, self.prev, self.next = True, None, None

    def at(self, t):
        return self.x + self.vx * (t - self.t), self.y + self.vy * (t - self.t)


def clean_ring(points: list[Point2], tol: float) -> list[Point2]:
    """CCW ring without repeated or (nearly) collinear vertices."""
    pts = [p for i, p in enumerate(points) if math.dist(p, points[i - 1]) > tol]
    if len(pts) > 1 and math.dist(pts[0], pts[-1]) <= tol:
        pts.pop()
    changed = True
    while changed and len(pts) > 3:
        changed = False
        for i, p in enumerate(pts):
            a, b = pts[i - 1], pts[(i + 1) % len(pts)]
            if math.dist(a, b) <= tol:
                raise SkeletonError("the polygon has a spike (two edges fold back on each other)")
            cross = (p[0] - a[0]) * (b[1] - p[1]) - (p[1] - a[1]) * (b[0] - p[0])
            if abs(cross) <= tol * math.dist(a, b):  # p lies within tol of the chord a-b
                pts.pop(i)
                changed = True
                break
    area = sum(p[0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * p[1] for i, p in enumerate(pts))
    if len(pts) < 3 or abs(area) < tol * tol:
        raise SkeletonError("the polygon has no area")
    return pts if area > 0 else pts[::-1]


def straight_skeleton(
    points: list[Point2],
    tol: float = DEFAULTS.tolerance_mm,
    max_events: int = DEFAULTS.roof_skeleton_max_events,
    max_queue: int = DEFAULTS.roof_skeleton_max_queue,
) -> Skeleton:
    span = max(max(p[0] for p in points) - min(p[0] for p in points), max(p[1] for p in points) - min(p[1] for p in points))
    ring = clean_ring(points, max(tol, REL_COINCIDENT * span))  # relative, like every other tolerance here
    n = len(ring)
    size = max(max(p[0] for p in ring) - min(p[0] for p in ring), max(p[1] for p in ring) - min(p[1] for p in ring))
    eps = REL_EVENT * size + REL_EVENT  # event tolerance (time and distance)
    d, nm, c = [], [], []
    for i, (a, b) in enumerate(zip(ring, ring[1:] + ring[:1], strict=True)):
        ln = math.dist(a, b)
        d.append(((b[0] - a[0]) / ln, (b[1] - a[1]) / ln))
        nm.append((-d[i][1], d[i][0]))
        c.append(nm[i][0] * a[0] + nm[i][1] * a[1])
    nodes = [(x, y, 0.0) for x, y in ring]
    arcs: list[tuple[int, int, int, int]] = []
    verts = [_V(i, ring[i][0], ring[i][1], 0.0, (i - 1) % n, i, nm[(i - 1) % n], nm[i]) for i in range(n)]
    if any(v.frozen for v in verts):
        raise SkeletonError("the polygon has a spike (two edges fold back on each other)")
    for i, v in enumerate(verts):
        v.prev, v.next = verts[i - 1], verts[(i + 1) % n]
    alive: set[_V] = set(verts)
    heap: list = []
    seq = 0
    pushed = 0

    def push(t, kind, *data):
        nonlocal seq, pushed
        seq += 1
        pushed += 1
        if len(heap) >= max_queue:
            raise SkeletonError("too many queued wavefront events (outline too complex)")
        heapq.heappush(heap, (t, kind, seq, data))

    def reflex(v):
        a, b = d[v.ein], d[v.eout]
        return a[0] * b[1] - a[1] * b[0] < -COLLINEAR

    def edge_event(v, w):
        if v.frozen or w.frozen:
            return
        e = d[v.eout]
        l0 = e[0] * (w.x - v.x - w.vx * w.t + v.vx * v.t) + e[1] * (w.y - v.y - w.vy * w.t + v.vy * v.t)
        slope = e[0] * (w.vx - v.vx) + e[1] * (w.vy - v.vy)
        if slope < -COLLINEAR:
            t = -l0 / slope
            if t >= max(v.t, w.t) - eps:
                push(t, 0, v, w)

    def schedule(v):
        edge_event(v.prev, v)
        edge_event(v, v.next)
        if v.frozen or not reflex(v):
            return
        # No bisector-wedge filter here: the edge pieces change before the event is due, so filtering now
        # drops real events (3400 random polygons caught it). pop() checks the live piece instead.
        for e in {u.eout for u in alive}:
            if e in (v.ein, v.eout):
                continue
            k = nm[e][0] * v.vx + nm[e][1] * v.vy - 1
            if k < -SPEED:
                t = (c[e] - nm[e][0] * v.x - nm[e][1] * v.y + (k + 1) * v.t) / k
                if t > v.t + eps:  # a vertex already on the edge is settled by settle()/edge events; splitting again livelocks
                    push(t, 1, v, e)

    def kill(v):
        v.alive = False
        alive.discard(v)

    def new_node(x, y, t):
        nodes.append((x, y, t))
        return len(nodes) - 1

    def lav_size(v):
        k, u = 1, v.next
        while u is not v:
            k, u = k + 1, u.next
        return k

    def close_if_degenerate(v):
        if lav_size(v) <= 2:
            u = v.next
            if u is not v:
                arcs.append((v.node, u.node, v.ein, v.eout))
                kill(u)
            kill(v)

    ztol = REL_COINCIDENT * size + REL_COINCIDENT  # also the node merge of _faces

    def settle(x):
        """Merge a new vertex with a neighbour at the same point (a zero-length edge, e.g. two reflex
        vertices meeting): the older vertex ends there, the pair continues as one vertex."""
        while x.alive and lav_size(x) > 2:
            for y, y_first in ((x.prev, True), (x.next, False)):
                px, py = y.at(x.t)
                if y.alive and math.hypot(px - x.x, py - x.y) <= ztol:
                    if y.node != x.node:
                        arcs.append((y.node, x.node, y.ein, y.eout))
                    ein, eout = (y.ein, x.eout) if y_first else (x.ein, y.eout)
                    m = _V(x.node, x.x, x.y, x.t, ein, eout, nm[ein], nm[eout])
                    m.prev, m.next = (y.prev, x.next) if y_first else (x.prev, y.next)
                    m.prev.next = m
                    m.next.prev = m
                    kill(x)
                    kill(y)
                    alive.add(m)
                    x = m
                    break
            else:
                return x
        return x

    def fold(x):
        """x has antiparallel edges f (in) and g (out): a zero-width spike. The shorter side of the
        spike vanishes at once; when both sides are equally long their end vertices meet."""
        y, z, t = x.prev, x.next, x.t
        u = d[x.ein]
        s_m = u[0] * x.x + u[1] * x.y
        ly, lz = (s_m - u[0] * q[0] - u[1] * q[1] for q in (y.at(t), z.at(t)))
        if abs(ly - lz) <= ztol:
            nn = new_node(*y.at(t), t)
            arcs.extend([(x.node, nn, x.ein, x.eout), (y.node, nn, y.ein, y.eout), (z.node, nn, z.ein, z.eout)])
            for k in (x, y, z):
                kill(k)
            if lav_size(y) > 3 or z.next is not y:
                n_ = _V(nn, *y.at(t), t, y.ein, z.eout, nm[y.ein], nm[z.eout])
                n_.prev, n_.next = y.prev, z.next
                n_.prev.next = n_
                n_.next.prev = n_
                alive.add(n_)
                return n_
            return None
        old, keep_prev = (z, True) if lz < ly else (y, False)  # the nearer end vertex swallows the tip
        px, py = old.at(t)
        nn = new_node(px, py, t)
        arcs.extend([(x.node, nn, x.ein, x.eout), (old.node, nn, old.ein, old.eout)])
        ein, eout = (x.ein, old.eout) if keep_prev else (old.ein, x.eout)
        m = _V(nn, px, py, t, ein, eout, nm[ein], nm[eout])
        m.prev, m.next = (y, old.next) if keep_prev else (old.prev, z)
        m.prev.next = m
        m.next.prev = m
        kill(x)
        kill(old)
        alive.add(m)
        return m

    def finish(x):
        while x is not None and x.alive:
            x = settle(x)
            if lav_size(x) <= 2:
                close_if_degenerate(x)
                return
            if not x.frozen:
                schedule(x)
                return
            x = fold(x)

    for v in verts:
        schedule(v)
    budget = max_events  # events processed; more means a runaway
    while heap:
        budget -= 1
        if budget < 0:
            raise SkeletonError("the wavefront simulation did not settle (degenerate polygon)")
        t, kind, _, data = heapq.heappop(heap)
        if kind == 0:
            v, w = data
            if not (v.alive and w.alive and v.next is w):
                continue
            p = tuple((a + b) / 2 for a, b in zip(v.at(t), w.at(t), strict=True))
            m_node = new_node(p[0], p[1], t)
            third = w.next
            if third.next is v and third is not v:  # a triangle: is the third vertex at the same point?
                q = third.at(t)
                if math.dist(q, p) <= REL_COINCIDENT * size + 10 * eps:
                    for x in (v, w, third):
                        arcs.append((x.node, m_node, x.ein, x.eout))
                        kill(x)
                    continue
            arcs += [(v.node, m_node, v.ein, v.eout), (w.node, m_node, w.ein, w.eout)]
            m = _V(m_node, p[0], p[1], t, v.ein, w.eout, nm[v.ein], nm[w.eout])
            m.prev, m.next = v.prev, w.next
            v.prev.next = m
            w.next.prev = m
            kill(v)
            kill(w)
            alive.add(m)
            finish(m)
        else:
            v, e = data
            if not v.alive:
                continue
            p = v.at(t)
            hit = None
            for a in alive:  # the fragment of edge e that holds the point (e may have been split)
                if a.eout == e and a.next.ein == e:
                    s0, s1 = (d[e][0] * q[0] + d[e][1] * q[1] for q in (a.at(t), a.next.at(t)))
                    if s0 - REL_COINCIDENT * size - eps <= d[e][0] * p[0] + d[e][1] * p[1] <= s1 + REL_COINCIDENT * size + eps:
                        hit = a
                        break
            if hit is None or hit is v or hit.next is v:
                continue
            a, b = hit, hit.next
            nn = new_node(p[0], p[1], t)
            arcs.append((v.node, nn, v.ein, v.eout))
            v1 = _V(nn, p[0], p[1], t, v.ein, e, nm[v.ein], nm[e])
            v2 = _V(nn, p[0], p[1], t, e, v.eout, nm[e], nm[v.eout])
            v1.prev, v1.next, v2.prev, v2.next = v.prev, b, a, v.next
            v.prev.next = v1
            b.prev = v1
            a.next = v2
            v.next.prev = v2
            kill(v)
            alive.update((v1, v2))
            finish(v1)
            finish(v2)
    if alive:
        raise SkeletonError("the wavefront did not collapse (degenerate polygon)")
    return replace(_faces(ring, nodes, arcs, max(tol, ztol)), pushed=pushed)


def _faces(ring, nodes, arcs, tol) -> Skeleton:
    n = len(ring)
    parent = list(range(len(nodes)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    order = sorted(range(len(nodes)), key=lambda i: (nodes[i][0], nodes[i][1]))
    for ai, i in enumerate(order):  # merge coincident nodes (simultaneous events), same time as well
        for j in order[ai + 1 :]:
            if nodes[j][0] - nodes[i][0] > tol:
                break
            if i < n and j < n and (j - i) % n in (1, n - 1):
                continue  # neighbours on the ring: its edges are longer than the tolerance
            if abs(nodes[j][2] - nodes[i][2]) <= tol and math.dist(nodes[i][:2], nodes[j][:2]) <= tol:
                ri, rj = find(i), find(j)
                parent[max(ri, rj)] = min(ri, rj)
    roots = sorted({find(i) for i in range(len(nodes))})
    index = {r: k for k, r in enumerate(roots)}
    # ring vertices keep their indices 0..n-1 (they are never merged: ring edges are longer than tol)
    ids = [index[find(i)] for i in range(len(nodes))]
    if ids[:n] != list(range(n)):
        raise SkeletonError("polygon vertices merged")
    out_nodes = [None] * len(roots)
    for i in range(len(nodes) - 1, -1, -1):
        out_nodes[ids[i]] = nodes[i]
    seen, out_arcs = set(), []
    for a, b, e1, e2 in arcs:
        a, b = ids[a], ids[b]
        if a != b and (min(a, b), max(a, b), min(e1, e2), max(e1, e2)) not in seen:
            seen.add((min(a, b), max(a, b), min(e1, e2), max(e1, e2)))
            out_arcs.append((a, b, e1, e2))
    per_edge: list[list[tuple[int, int]]] = [[] for _ in range(n)]
    for a, b, e1, e2 in out_arcs:
        per_edge[e1].append((a, b))
        per_edge[e2].append((a, b))
    faces = []
    for e in range(n):
        start, cur, cyc = e, (e + 1) % n, [e, (e + 1) % n]
        used: set[int] = set()
        while cur != start:
            step = next(((k, a if b == cur else b) for k, (a, b) in enumerate(per_edge[e])
                         if k not in used and cur in (a, b)), None)
            if step is None:
                raise SkeletonError(f"face {e} is open")
            used.add(step[0])
            cur = step[1]
            if cur != start:
                cyc.append(cur)
        faces.append(cyc)
    sk = Skeleton(ring, out_nodes, faces, out_arcs)
    _check(sk, tol)
    return sk


def _check(sk: Skeleton, tol: float) -> None:
    """Every face node sits at its edge's own distance, faces are positive and tile the polygon."""
    ring, n = sk.ring, len(sk.ring)
    total = 0.0
    for e, cyc in enumerate(sk.faces):
        a, b = ring[e], ring[(e + 1) % n]
        ln = math.dist(a, b)
        nx, ny = -(b[1] - a[1]) / ln, (b[0] - a[0]) / ln
        area = 0.0
        for k, i in enumerate(cyc):
            x, y, t = sk.nodes[i]
            if abs((x - a[0]) * nx + (y - a[1]) * ny - t) > REL_PLANE * max(1.0, ln) + tol:
                raise SkeletonError(f"face {e} is not on its plane")
            x2, y2, _ = sk.nodes[cyc[(k + 1) % len(cyc)]]
            area += x * y2 - x2 * y
        if area < -tol:
            raise SkeletonError(f"face {e} is inverted")
        total += area / 2
    poly_area = sum(p[0] * ring[(i + 1) % n][1] - ring[(i + 1) % n][0] * p[1] for i, p in enumerate(ring)) / 2
    if abs(total - poly_area) > REL_PLANE * poly_area:
        raise SkeletonError("the roof faces do not cover the polygon")
