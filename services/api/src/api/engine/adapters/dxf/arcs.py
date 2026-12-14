"""Curved wall lines (ARC, CIRCLE, bulged LWPOLYLINE segment) cut into straight chords.

Each chord is a normal wall `Segment` whose provenance is the source entity, so pairing, junctions, rooms and
openings need no curve rules. The two faces of a curved wall are concentric arcs with the same start and sweep;
they get the same chord count so their chords are parallel and pair. Nothing is dropped: the chord count, the
radius and the largest sagitta are reported, and a count held back by a limit says so.
"""

import math
from dataclasses import dataclass
from itertools import pairwise

from api.engine.canonical.model import Issue, Point2, SourceRef
from api.engine.geometry2d.openings import Marker
from api.engine.geometry2d.walls import Segment
from api.engine.settings import Settings


@dataclass(frozen=True)
class Arc:
    ref: SourceRef
    centre: Point2  # mm
    radius: float  # mm
    start: float  # radians, counter-clockwise from +x
    sweep: float  # radians, > 0 (2 pi = a full circle)
    p0: Point2 | None = None  # the drawn end points (polyline vertices), kept exactly; None = computed
    p1: Point2 | None = None


def arc_from_bulge(ref: SourceRef, a: Point2, b: Point2, bulge: float, settings: Settings) -> Arc | None:
    """The arc a polyline segment a->b with this bulge (tan of a quarter of the sweep) draws; None if degenerate:
    a zero-length chord or a sweep within the angle tolerance of a full turn (its radius is then numerically
    meaningless), both reported by the caller."""
    if bulge < 0:  # clockwise a->b is the counter-clockwise arc b->a
        a, b, bulge = b, a, -bulge
    d, sweep = math.dist(a, b), 4 * math.atan(bulge)
    if d <= settings.tolerance_mm or sweep <= 0 or sweep >= math.tau - math.radians(settings.diagonal_angle_tol_deg):
        return None
    r = d / (2 * math.sin(sweep / 2))
    off = r * math.cos(sweep / 2)  # centre lies left of a->b (right when the sweep is over half a turn: off < 0)
    c = ((a[0] + b[0]) / 2 - (b[1] - a[1]) / d * off, (a[1] + b[1]) / 2 + (b[0] - a[0]) / d * off)
    return Arc(ref, c, r, math.atan2(a[1] - c[1], a[0] - c[0]), sweep, a, b)


def bulge_is_flat(a: Point2, b: Point2, bulge: float, settings: Settings) -> bool:
    """A bulge so small that its arc stays within tolerance_mm of the chord, or whose radius is above
    arc_max_radius_mm: read as the straight chord. Exact: sagitta = chord * bulge / 2, radius = chord (1 + b^2) / 4b."""
    d, bulge = math.dist(a, b), abs(bulge)
    return bool(bulge) and d > settings.tolerance_mm and (
        d * bulge / 2 <= settings.tolerance_mm or d * (1 + bulge**2) / (4 * bulge) > settings.arc_max_radius_mm)


def chords_needed(sweep: float, radius: float, settings: Settings) -> int:
    """Chords that keep an arc within arc_chord_sagitta_mm (before the arc_max_chords cap). An arc so flat that
    the sagitta test cannot tell (acos of ~1) needs more than the cap."""
    half = math.acos(1 - min(1.0, settings.arc_chord_sagitta_mm / radius))
    return settings.arc_max_chords + 1 if half <= 0 else max(1, math.ceil(sweep / (2 * half) - 1e-9))


def _same(a: Arc, b: Arc, settings: Settings) -> bool:
    near = math.radians(settings.diagonal_angle_tol_deg)
    turn = (a.start - b.start + math.pi) % math.tau - math.pi
    return (math.dist(a.centre, b.centre) <= settings.diagonal_tol_mm and abs(turn) <= near
            and abs(a.sweep - b.sweep) <= near)


def _chords(a: Arc, cuts: list[float]) -> list[Point2]:
    """Points of arc `a` at the angles `cuts` (0 = its start, `sweep` = its end)."""
    pts = []
    for k, off in enumerate(cuts):
        if off == 0 and a.p0:
            pts.append(a.p0)
        elif off == a.sweep and a.p1:
            pts.append(a.p1)
        elif k == len(cuts) - 1 and a.sweep >= math.tau:
            pts.append(pts[0])  # a full circle closes on its first point
        else:
            t = a.start + off
            pts.append((a.centre[0] + a.radius * math.cos(t), a.centre[1] + a.radius * math.sin(t)))
    return pts


def marker_span(m) -> tuple[Point2, float, Point2]:
    """Centre, length (its longer edge) and unit direction of an opening marker (rectangle or turned quad)."""
    pts = m.quad or ((m.rect[0], m.rect[1]), (m.rect[2], m.rect[1]), (m.rect[2], m.rect[3]), (m.rect[0], m.rect[3]))
    length, i = max((math.dist(pts[i], pts[(i + 1) % 4]), i) for i in (0, 1))
    a, b = pts[i], pts[i + 1]
    return ((sum(p[0] for p in pts) / 4, sum(p[1] for p in pts) / 4), length,
            ((b[0] - a[0]) / length, (b[1] - a[1]) / length))


def merge_runs(arcs: list[Arc], settings: Settings) -> list[Arc]:
    """Consecutive bulged segments of one polyline on the same circle (end of one = start of the next) as one
    arc, so a circle drawn as four quarters is one run and an opening on a seam does not straddle two arcs."""
    out: list[Arc] = []
    near = math.radians(settings.diagonal_angle_tol_deg)
    for a in arcs:
        b = out[-1] if out else None
        if (b is not None and b.ref.entity_handle == a.ref.entity_handle and b.p1 and a.p0
                and math.dist(b.p1, a.p0) <= settings.diagonal_tol_mm
                and math.dist(b.centre, a.centre) <= settings.diagonal_tol_mm
                and abs(b.radius - a.radius) <= settings.diagonal_tol_mm and b.sweep + a.sweep <= math.tau + near):
            sweep = b.sweep + a.sweep
            out[-1] = Arc(b.ref, b.centre, b.radius, b.start, math.tau if sweep >= math.tau - near else sweep, b.p0, a.p1)
        else:
            out.append(a)
    return out


def _cuts(sweep: float, step: float, guard: float, forced: list[list[float]]) -> list[float]:
    """Cut angles over 0..sweep: each forced stretch is one chord, the rest is cut evenly at about `step`. A free
    stretch shorter than `guard` is absorbed into its neighbour(s), so no chord is shorter than the wall is thick."""
    parts, cur = [], 0.0  # (from, to, forced)
    for lo, hi in forced:
        parts += [(cur, lo, False)] if lo > cur else []
        parts.append((lo, hi, True))
        cur = hi
    parts += [(cur, sweep, False)] if cur < sweep else []
    while (short := next((i for i, (a, b, f) in enumerate(parts) if not f and b - a < guard and len(parts) > 1), None)) is not None:
        lo, hi = max(short - 1, 0), min(short + 1, len(parts) - 1)
        parts[lo : hi + 1] = [(parts[lo][0], parts[hi][1], True)]
    cuts = [0.0]
    for a, b, f in parts:
        k = 1 if f else max(1, math.ceil((b - a) / step - 1e-9))
        if guard:
            k = min(k, max(1, math.floor((b - a) / guard)))
        cuts += [a + (b - a) * i / k for i in range(1, k + 1)]
    return cuts


def _pane(m: Marker, centre: Point2, radius: float, angle: float, length: float, width: float) -> Marker:
    """One pane of a faceted window: a rectangle `length` along the tangent at `angle`, for snap_markers."""
    n = (math.cos(angle), math.sin(angle))
    c = (centre[0] + n[0] * radius, centre[1] + n[1] * radius)
    quad = tuple((c[0] - n[1] * s + n[0] * t, c[1] + n[0] * s + n[1] * t)
                 for s, t in ((-length / 2, -width / 2), (length / 2, -width / 2), (length / 2, width / 2), (-length / 2, width / 2)))
    xs, ys = [p[0] for p in quad], [p[1] for p in quad]
    return Marker(m.kind, m.ref, (min(xs), min(ys), max(xs), max(ys)), m.inferred, quad, pane=True)


def tessellate(arcs: list[Arc], settings: Settings, markers=()) -> tuple[list[Segment], list[Issue], list]:
    """Chord segments (in input order), the issues for a list of arcs, and the markers. An opening marker on a curved wall gets one chord of its own: the cuts of the wall's arcs
    are put at the marker's ends, so the opening lies on one straight chord (a flat door leaf in a curved wall),
    only arc_opening_margin_mm longer than it each side. A window whose one chord would stray more than
    arc_opening_sagitta_warn_mm from the arc is replaced by several pane markers, each on a chord of its own."""
    arcs = merge_runs(arcs, settings)
    groups: list[list[Arc]] = []
    for a in arcs:
        for g in groups:
            if _same(g[0], a, settings):
                g.append(a)
                break
        else:
            groups.append([a])
    sag, tol = settings.arc_chord_sagitta_mm, settings.diagonal_tol_mm
    cuts: dict[int, list[float]] = {}  # id(arc) -> its cut angles from its start (0 .. sweep)
    extra: list[Issue] = []  # openings whose flat chord strays far from the arc
    held: dict[str, set[str]] = {}  # entity handle -> why a count is coarser than the sagitta limit
    panes: dict[int, list] = {}  # marker index -> its pane markers

    def hold(g: list[Arc], why: str) -> None:
        for a in g:
            held.setdefault(a.ref.entity_handle, set()).add(why)

    for g in groups:
        sweep, rmax, rmin = g[0].sweep, max(a.radius for a in g), min(a.radius for a in g)
        radii = sorted({round(a.radius / tol) * tol for a in g})
        n = chords_needed(sweep, rmax, settings)
        if n > settings.arc_max_chords:
            n = settings.arc_max_chords
            hold(g, f"limit of {settings.arc_max_chords} chords per arc")
        guard, pier = 0.0, settings.arc_opening_margin_mm
        if len(radii) > 1:  # a chord shorter than the wall is thick would read as the end cap of its neighbours
            gap = min(b - a for a, b in pairwise(radii))
            guard = 2 * math.asin(min(1.0, gap / (2 * rmin)))
            if (fit := max(1, math.floor(sweep / guard))) < n:
                n = fit
                hold(g, f"chords kept at least {gap:g} mm (the wall thickness) long")
        spans = []  # (mid, half) of the markers on this arc, radians from its start
        on_arc = []  # (marker index, marker, length, mid, half, panes wanted)
        for idx, m in enumerate(markers):
            c, length, _ = marker_span(m)
            dx, dy = c[0] - g[0].centre[0], c[1] - g[0].centre[1]
            if rmin - settings.wall_thickness_max_mm <= math.hypot(dx, dy) <= rmax + settings.wall_thickness_max_mm:
                # the inner (shorter) face chord runs past the marker by the small margin each side, so the flat
                # chord is the opening's own span and its gap to the arc is the sagitta of the opening width
                half = math.asin(min(1.0, (length / 2 + pier) / rmin))
                mid = (math.atan2(dy, dx) - g[0].start) % math.tau
                spans.append((mid, half))
                k = 1
                if (m.kind == "window" and len(radii) > 1
                        and rmax * (1 - math.cos(half)) > settings.arc_opening_sagitta_warn_mm):
                    k = min(chords_needed(2 * half, rmax, settings), settings.arc_max_chords)
                    while k > 1 and (2 * rmin * math.sin(half / k) - 2 * pier < settings.arc_opening_min_pane_mm
                                     or 2 * half / k < guard):
                        k -= 1
                on_arc.append((idx, m, length, mid, half, k))
        origin = 0.0
        if sweep >= math.tau and spans:  # a circle has no end: start it in the widest gap between the markers
            spans.sort()
            nxt = spans[1:] + spans[:1]
            gaps = [(b[0] - b[1] - a[0] - a[1]) % math.tau for a, b in zip(spans, nxt, strict=True)]
            k = max(range(len(spans)), key=gaps.__getitem__)
            origin = (spans[k][0] + spans[k][1] + gaps[k] / 2) % math.tau
        stretches = sorted(
            (max(0.0, m - half), min(sweep, m + half))
            for mid, half in spans
            for m in (mid - origin, mid - origin + math.tau, mid - origin - math.tau))  # an arc may run past a turn
        forced: list[list[float]] = []  # the stretches (from the origin) that must be one chord each, merged
        for lo, hi in stretches:
            if hi - lo > tol / rmax:
                if forced and lo <= forced[-1][1]:
                    forced[-1][1] = max(forced[-1][1], hi)
                else:
                    forced.append([lo, hi])
        for idx, m, length, mid, half, k in on_arc:
            at = None  # start of the marker's own stretch; None = clipped by the arc end or shared with another marker
            if k > 1 and idx not in panes:
                at = next((lo for lo, hi in forced for c in (mid - origin, mid - origin + math.tau, mid - origin - math.tau)
                           if abs(lo - (c - half)) < 1e-9 and abs(hi - (c + half)) < 1e-9), None)
            if at is None:
                k = 1
            dev = rmax * (1 - math.cos(half / k))
            if k > 1:
                step = 2 * half / k
                width = 2 * rmin * math.sin(step / 2) - 2 * pier
                i = next(i for i, f in enumerate(forced) if f[0] == at)
                forced[i : i + 1] = [[at + step * j, at + step * (j + 1)] for j in range(k)]
                panes[idx] = [
                    _pane(m, g[0].centre, (rmin + rmax) / 2 * math.cos(step / 2), g[0].start + origin + at + step * (j + 0.5),
                          width, min(rmax - rmin, width / 2))
                    for j in range(k)]
                over = (f", over the {settings.arc_opening_sagitta_warn_mm:g} mm limit (no more panes fit: each at "
                        f"least {settings.arc_opening_min_pane_mm:g} mm wide, at most {settings.arc_max_chords} chords)"
                        if dev > settings.arc_opening_sagitta_warn_mm else "")
                extra.append(Issue(
                    code="opening_faceted", severity="warning",
                    message=f"window marker {m.ref.entity_handle} ({length:g} mm) on a curve of radius {rmax:.0f} mm "
                    f"is built as {k} flat panes of {width:.0f} mm; largest deviation from the arc {dev:.1f} mm{over}",
                    sources=[m.ref, g[0].ref]))
            elif dev > settings.arc_opening_sagitta_warn_mm and idx not in panes:  # panes: said above
                extra.append(Issue(
                    code="opening_chord_deviates", severity="warning",
                    message=f"{m.kind} marker {m.ref.entity_handle} is {length:g} mm wide on a curve of radius "
                    f"{rmax:.0f} mm: a door or window frame is flat, so its wall chord lies up to {dev:.1f} mm "
                    f"off the true arc (limit {settings.arc_opening_sagitta_warn_mm:g} mm); use a narrower "
                    "opening or a larger radius",
                    sources=[m.ref, g[0].ref]))
        for a in g:
            cuts[id(a)] = [origin + x for x in _cuts(sweep, sweep / n, guard, forced)]

    segs: list[Segment] = []
    by_entity: dict[str, list[Arc]] = {}
    for a in arcs:
        pts = _chords(a, cuts[id(a)])
        segs += [Segment(a.ref.entity_handle, a.ref.layer, p, q) for p, q in pairwise(pts)]
        by_entity.setdefault(a.ref.entity_handle, []).append(a)

    issues: list[Issue] = extra
    for handle, ents in by_entity.items():
        ref = ents[0].ref
        lo, hi = min(a.radius for a in ents), max(a.radius for a in ents)
        chords = sum(len(cuts[id(a)]) - 1 for a in ents)
        worst = max(a.radius * (1 - math.cos(max(b - c for c, b in pairwise(cuts[id(a)]) ) / 2)) for a in ents)
        radius = f"{lo:.1f}" if hi - lo <= tol else f"{lo:.1f} to {hi:.1f}"
        issues.append(Issue(
            code="arc_tessellated", severity="warning",
            message=f"curved wall line {handle}: radius {radius} mm, sweep "
            f"{math.degrees(sum(a.sweep for a in ents)):.1f} deg, cut into {chords} straight chords (largest "
            f"sagitta {worst:.2f} mm); each chord is a wall line sourced to {handle}",
            sources=[ref]))
        if handle in held:
            issues.append(Issue(
                code="arc_chords_coarse", severity="warning",
                message=f"curved wall line {handle}: chords are coarser than the {sag:g} mm sagitta limit "
                f"(largest {worst:.2f} mm) because of the " + " and the ".join(sorted(held[handle])),
                sources=[ref]))
    for g in groups:
        if len(g) == 1:
            issues.append(Issue(
                code="arc_unpaired", severity="warning",
                message=f"curved wall line {g[0].ref.entity_handle} has no concentric partner with the same "
                "start and sweep, so its chords cannot pair into a wall; draw both faces of a curved wall "
                "as arcs about one centre over the same angles",
                sources=[g[0].ref]))
    out = [p for i, m in enumerate(markers) for p in panes.get(i, [m])]
    return segs, issues, out


def snap_markers(markers: list, chords: list[Segment], settings: Settings) -> tuple[list, list[Issue]]:
    """Opening markers drawn on a curved wall, resolved against the chord under them.

    A marker whose centre lies on a chord pair (the wall's two faces) and whose long edge is within the turn
    to the neighbouring chord of that chord's direction is replaced by the rectangle it would be on that chord:
    same centre and length, turned onto the chord, its width the wall's thickness. A marker whose length runs
    past the chord pair's ends straddles two chords: reported, left as drawn. Every snap is reported, except
    those of pane markers (already reported as `opening_faceted`)."""
    tol, near = settings.diagonal_tol_mm, math.radians(settings.diagonal_angle_tol_deg)
    thk_min, thk_max = settings.wall_thickness_min_mm, settings.wall_thickness_max_mm
    out, issues = [], []

    def frame(s: Segment):
        d = math.dist(s.start, s.end)
        return ((s.end[0] - s.start[0]) / d, (s.end[1] - s.start[1]) / d), d

    for m in markers:
        c, length, mu = marker_span(m)
        hit = None
        for s in chords:
            u, d = frame(s)
            n = (-u[1], u[0])
            along = (c[0] - s.start[0]) * u[0] + (c[1] - s.start[1]) * u[1]
            across = (c[0] - s.start[0]) * n[0] + (c[1] - s.start[1]) * n[1]
            if -tol <= along <= d + tol and abs(across) <= thk_max and (hit is None or abs(across) < hit[0]):
                hit = (abs(across), s, u, n)
        if hit is None:
            out.append(m)
            continue
        _, s0, u, n = hit
        mates = [s for s in chords if abs(frame(s)[0][0] * u[1] - frame(s)[0][1] * u[0]) <= math.sin(near)
                 and thk_min - tol <= abs((s.start[0] - s0.start[0]) * n[0] + (s.start[1] - s0.start[1]) * n[1]) <= thk_max + tol]
        if not mates:
            out.append(m)
            continue
        faces = [s0, min(mates, key=lambda s: abs((s.start[0] - s0.start[0]) * n[0] + (s.start[1] - s0.start[1]) * n[1]))]
        # the chords are flat, so the drawn centre can lie beside the chord pair (by up to the sagitta): the marker
        # is placed on the pair, offsets are taken from the centre
        off = [(s.start[0] - c[0]) * n[0] + (s.start[1] - c[1]) * n[1] for s in faces]
        nxt = [math.acos(min(1.0, abs(frame(t)[0][0] * u[0] + frame(t)[0][1] * u[1])))
               for t in chords if t is not s0 and t.handle == s0.handle
               and (math.dist(t.start, s0.end) <= tol or math.dist(t.end, s0.start) <= tol
                    or math.dist(t.start, s0.start) <= tol or math.dist(t.end, s0.end) <= tol)]
        turn = math.acos(min(1.0, abs(mu[0] * u[0] + mu[1] * u[1])))
        if not nxt or turn > max(nxt) + near:  # not along this curve
            out.append(m)
            continue
        spans = [sorted((q[0] - c[0]) * u[0] + (q[1] - c[1]) * u[1] for q in (s.start, s.end)) for s in faces]
        lo, hi = max(sp[0] for sp in spans), min(sp[1] for sp in spans)
        if -length / 2 < lo - tol or length / 2 > hi + tol:
            issues.append(Issue(
                code="opening_straddles_chords", severity="warning",
                message=f"{m.kind} marker {m.ref.entity_handle} on curved wall {s0.handle} is {length:g} mm long "
                f"but the chord pair under its centre spans {hi - lo:g} mm, so it runs onto another chord or past "
                "the wall's end; it was not moved. Move the marker onto the wall",
                sources=[m.ref, s0.ref]))
            out.append(m)
            continue
        lo_v, hi_v = sorted(off)
        corners = tuple((c[0] + u[0] * t + n[0] * v, c[1] + u[1] * t + n[1] * v)
                        for t, v in ((-length / 2, lo_v), (length / 2, lo_v), (length / 2, hi_v), (-length / 2, hi_v)))
        xs, ys = [p[0] for p in corners], [p[1] for p in corners]
        axial = min(abs(u[0]), abs(u[1])) <= math.sin(near)
        out.append(Marker(m.kind, m.ref, (min(xs), min(ys), max(xs), max(ys)), m.inferred, None if axial else corners, m.pane))
        if m.pane:
            continue
        issues.append(Issue(
            code="opening_snapped_to_chord", severity="warning",
            message=f"{m.kind} marker {m.ref.entity_handle} lies on curved wall {s0.handle}: turned "
            f"{math.degrees(turn):.2f} deg onto the chord under its centre and widened to the wall's "
            f"{hi_v - lo_v:.1f} mm, length {length:g} mm kept",
            sources=[m.ref, s0.ref]))
    return out, issues
