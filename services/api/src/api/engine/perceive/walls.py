"""Find walls without layer names: normalise every candidate layer, separate the noise, and keep the result
only when the existing pairing finds at least one wall."""

import math
import re
from collections import Counter
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase

from shapely.geometry import LineString
from shapely.ops import unary_union

from api.engine.adapters.dxf.split import strip_floor_prefix
from api.engine.canonical.model import Issue, SourceRef
from api.engine.conventions import known_roles, layer_hint_role, says_wall
from api.engine.geometry2d.floor import closed_outer_perimeter
from api.engine.geometry2d.openings import Marker, resolve_openings
from api.engine.geometry2d.rooms import find_rooms
from api.engine.geometry2d.walls import Segment, drawn_outlines
from api.engine.perceive.classify import hatched_lines, separate
from api.engine.perceive.complete import (
    complete,
    short_strokes,
    straighten,
    traced,
    windows,
)
from api.engine.perceive.primitives import edges
from api.engine.perceive.score import score, wall_length
from api.engine.settings import Settings

_OUTSIDE = "outside every hatched wall (the drawing marks its walls by hatching)"


@dataclass(frozen=True)
class Found:
    segments: tuple[Segment, ...] = ()  # wall-like lines; empty = nothing was auto-mapped
    handles: frozenset[str] = frozenset()  # entities accounted for here: the reader leaves them alone
    issues: tuple[Issue, ...] = ()
    markers: tuple[Marker, ...] = ()  # windows read from lines inside a wall
    outlines: frozenset = frozenset()  # (line handle, outline id) of walls drawn as closed outlines
    swings: tuple = ()  # arc centres of curved polyline edges (mm): evidence of a door


@dataclass(frozen=True)
class _Hypothesis:
    jitter: float  # 0 = the lines as drawn
    segments: list[Segment]
    markers: list[Marker]
    noise: dict[str, list[Segment]]
    changed: list[Segment]
    shift: float
    built: tuple  # (walls, junctions + virtual edges, openings, rooms)
    unread: list[Marker]  # window candidates left out because the openings never settled
    strips: int = 0  # read by the drawing's wall hatching: how many hatched strips
    outlines: frozenset = frozenset()  # read with the closed outlines as finished walls


def _read(wall_like: list[Segment], noise: dict, strips: int, settings: Settings) -> _Hypothesis | None:
    """One set of wall lines taken through windows, openings, completion and rooms; None when it holds no wall."""
    lines, skip, seen, unread = wall_like, set(), {}, []
    for _ in range(settings.auto_window_attempts):  # a window that makes no opening is no window: its lines go back
        wall_like, markers = windows(lines, settings, skip)
        res = resolve_openings(wall_like, markers, settings)
        placed = {o.marker.rect for o in res.openings}
        seen.update((m.rect, m) for m in markers)
        if not (failed := {m.rect for m in markers} - placed):
            break
        skip |= failed
    else:  # still failing: keep the windows that did make an opening
        wall_like, markers = windows(lines, settings, skip, placed)
        res = resolve_openings(wall_like, markers, settings)
        if {m.rect for m in markers} - {o.marker.rect for o in res.openings}:  # not even alone: read none
            wall_like, markers = lines, []
            res = resolve_openings(wall_like, markers, settings)
        kept = {m.rect for m in markers}
        unread = [m for rect, m in seen.items() if rect not in kept]
    walls, junctions = res.walls, res.junctions
    if strips and (alone := _swatches(walls, settings)):
        walls = [w for w in walls if w.id not in alone]
        junctions = [j for j in junctions if not alone & set(j.wall_ids)]
        # their lines go too: the adapter pairs the returned lines again
        shapes = [w.rect().buffer(settings.role_face_tolerance_mm) for w in res.walls if w.id in alone]
        dropped = [s for s in wall_like if any(g.covers(LineString([s.start, s.end])) for g in shapes)]
        wall_like = [s for s in wall_like if s not in dropped]
        noise = {**noise, "lone hatched strip (a legend swatch?)": dropped}
    if not walls:
        return None
    fills, virtual, _ = complete(walls, junctions, settings)
    pieces = [*junctions, *fills, *virtual]
    rooms, _ = find_rooms(walls, pieces, [], settings)
    return _Hypothesis(0.0, wall_like, markers, noise, [], 0.0, (walls, pieces, res.openings, rooms), unread, strips,
                       settings.drawn_outlines)


def _swatches(walls, settings: Settings) -> set[str]:
    """Hatched walls in a cluster of only short ones, far from the rest: a key to the hatching, not the building."""
    shapes = [w.rect() for w in walls]
    near = unary_union([g.buffer(settings.complete_virtual_max_mm / 2) for g in shapes])
    out: set[str] = set()
    for part in getattr(near, "geoms", [near]):
        cluster = [w for w, g in zip(walls, shapes, strict=True) if part.intersects(g)]
        if all(math.dist(w.start, w.end) < settings.hatch_swatch_max_mm for w in cluster):
            out |= {w.id for w in cluster}
    return out


def _hypotheses(solid: list[Segment], settings: Settings) -> tuple[list[_Hypothesis], tuple[int, float] | None]:
    """The readings worth comparing (the lines as drawn, and straightened when traced), those that hold at least
    one wall; and (wall-like lines, straightening tolerance) of the most cleaned reading over the limit."""
    out, over = [], None
    for jitter in (0.0, *(settings.trace_jitter_mm if traced(solid, settings) else ())):
        lines, changed, shift = straighten(solid, jitter, settings) if jitter else (solid, [], 0.0)
        wall_like, noise = separate(lines, settings)
        if jitter:
            wall_like, short = short_strokes(wall_like, settings)
            if short:
                noise["short traced strokes"] = short
        if len(wall_like) > settings.perception_max_wall_lines:
            over = (len(wall_like), jitter)
            continue
        readings = [(wall_like, noise, 0)]
        if not jitter and (got := hatched_lines(lines, wall_like, settings)):
            kept, left, strips = got
            readings.append((kept, {**noise, _OUTSIDE: left} if left else noise, strips))
        if not jitter and (outlines := drawn_outlines(lines, settings)):  # first: it wins a tie
            readings = [(*r, o) for o in (outlines, frozenset()) for r in readings]
        for wall_like, noise, strips, *how in readings:
            if h := _read(wall_like, noise, strips, replace(settings, drawn_outlines=how[0]) if how else settings):
                out.append(replace(h, jitter=jitter, changed=changed, shift=shift))
    return out, over


def _skipped(reason: str) -> Found:
    return Found(issues=(Issue(code="layers_auto_map_skipped", severity="warning",
                               message=f"walls could not be inferred from the unmapped layers: {reason}"),))


def _states(names: set[str], settings: Settings) -> dict[str, set[str]]:
    """State word -> the layers read for that state (its own plus the layers naming no state), when the names
    carry more than one state; else empty."""
    def words(n):
        return re.split(r"[^A-Z0-9]+", strip_floor_prefix(n, settings).upper())
    said: dict[tuple, str] = {}  # state -> the first of its words the drawing uses, to name it by
    for n in sorted(names):
        for g in settings.layer_state_words:
            if w := next((w for w in words(n) if w in g), None):
                said.setdefault(g, w)
    def state(n):
        return next((said[g] for g in settings.layer_state_words if set(words(n)) & set(g)), None)
    by = {n: state(n) for n in names}
    seen = sorted({v for v in by.values() if v})
    return {w: {n for n, v in by.items() if v in (None, w)} for w in seen} if len(seen) > 1 else {}


def find_walls(entities, mm, settings: Settings) -> Found:
    if not entities:
        return Found()
    mapped = {*known_roles(settings), *settings.ignore_layers}  # the user's and the preset's roles win
    skip = (*settings.non_floor_layer_patterns, *settings.auto_skip_layer_patterns)
    layers = {}  # entity layer -> its name hint, for the layers that may hold walls
    for name in dict.fromkeys(e.dxf.layer for e in entities):
        up = strip_floor_prefix(name, settings).upper()
        hint = layer_hint_role(name, settings)
        if up not in mapped and hint in (None, "wall") and not any(fnmatchcase(up, p) for p in skip):
            layers[name] = hint
    linetypes = {l.dxf.name: l.dxf.get("linetype", "") for l in entities[0].doc.layers}
    read: list[tuple] = []  # (entity, segments, curved edges, dashed)
    for e in entities:
        if e.dxf.layer not in layers or (got := edges(e, mm, settings)) is None:
            continue
        lt = e.dxf.get("linetype", "BYLAYER")
        lt = (linetypes.get(e.dxf.layer, "") if lt.upper() == "BYLAYER" else lt).upper()
        read.append((e, *got, any(fnmatchcase(lt, p) for p in settings.auto_skip_linetypes)))

    lines_only: list[Segment] = []  # plausible-size lines with no parallel pair: a plan drawn in single lines

    def attempt(chosen):  # a Found when it ends the search (skipped), else (used lines, readings with walls) or None
        used = [r for r in read if r[0].dxf.layer in chosen]
        solid = [s for _, segs, _, dashed in used if not dashed for s in segs]
        if not solid:
            return None
        tiny: list[Segment] = []
        if len(solid) > settings.perception_max_segments:  # glyph outlines and fill edges: noise by size, counted not read
            tiny = [s for s in solid if math.dist(s.start, s.end) < settings.wall_thickness_min_mm]
            solid = [s for s in solid if math.dist(s.start, s.end) >= settings.wall_thickness_min_mm]
        if len(solid) > settings.perception_max_segments:  # before anything that grows faster than the lines
            return _skipped(f"{len(solid)} straight edges, over the limit of {settings.perception_max_segments}")
        # before anything is judged by size: at sheet scale every threshold below would be wrong
        longest = max(max(c) - min(c) for c in zip(*(p for s in solid for p in (s.start, s.end))))
        if longest < settings.plausible_footprint_mm[0]:
            return _skipped(f"their lines span only {longest:g} mm, so the drawing is at sheet scale (or in other "
                            "units) and wall thicknesses cannot be recognised")
        found, over = _hypotheses(solid, replace(settings, merge_across_layers=True))
        if found:
            return used, found, tiny
        if over:
            count, jitter = over
            how = f"straightened with a {jitter:g} mm tolerance" if jitter else "as drawn"
            return _skipped(f"{count} wall-like lines {how}, over the limit of {settings.perception_max_wall_lines}; "
                            "map the wall layer under Layer conventions")
        lines_only[:] = solid
        return None

    def plausibility(found):
        longest = max(wall_length(h.built[0]) for h in found)
        return max(score(*h.built, longest, settings) for h in found)

    def closed_by(h):
        return closed_outer_perimeter(h.built[0], h.built[1], settings)

    def reach(h):
        return unary_union([w.rect() for w in h.built[0]]).convex_hull.area

    # layers named as walls are used alone when they do hold walls; layers of different states of the drawing
    # (before / after) are alternative plans, so each state is read alone and the most plausible is kept
    named = {n for n, hint in layers.items() if hint}
    states = _states(named, settings)
    state_note = None
    if len(states) > 1:
        tried = [(w, attempt(n)) for w, n in states.items()]
        if any(isinstance(r, Found) for _, r in tried):
            return next(r for _, r in tried if isinstance(r, Found))
        tried = [(w, r) for w, r in tried if r]
        if tried:
            word, (used, found, tiny) = max(tried, key=lambda t: plausibility(t[1][1]))
            left = sorted(set(named) - set(states[word]))
            state_note = Issue(
                code="layer_states_separated", severity="warning",
                message=f"layers {', '.join(sorted(n for n in named))} hold more than one state of the drawing; "
                f"the {word} state was used, the most plausible plan ({', '.join(sorted(states[word]))}), "
                f"and {', '.join(left)} were left out. Confirm that this is the state to build, or map the layers "
                "under Layer conventions to choose")
    if state_note is None:
        for chosen in (named, set(layers)):
            r = attempt(chosen)
            if isinstance(r, Found):
                return r
            if r:
                used, found, tiny = r
                # a layer named WANDSCHRANK holds a cupboard: its walls close no building and stand in a small part of
                # the one all layers close. Walls across most of it are the walls, though an end of them is open.
                if chosen != set(layers) and not all(says_wall(n, settings) for n in chosen) and not any(map(closed_by, found)):
                    every = attempt(set(layers))
                    whole = [c.area for h in every[1] if (c := closed_by(h))] if isinstance(every, tuple) else []
                    if whole and max(map(reach, found)) < max(whole) / 2:
                        used, found, tiny = every
                break
        else:
            # the reader's single-line fallback decides whether they are walls (only if they close rooms);
            # no handles are claimed, so lines it leaves out stay reported as unmapped
            return Found(tuple(lines_only))

    cap = settings.unmapped_ref_cap
    longest = max(wall_length(h.built[0]) for h in found)
    scores = [score(*h.built, longest, settings) for h in found]
    closed = [closed_by(h) is not None for h in found]
    # hatching is the drafter's own wall mark: a hatched reading that closes the building wins, whatever the score
    # (which favours length, and so a noisy reading)
    plain = [i for i, h in enumerate(found) if not h.strips]
    hatched = [i for i, h in enumerate(found) if h.strips and closed[i]]
    pick = max(hatched or plain or range(len(found)), key=lambda i: scores[i])
    best = found[pick]
    wall_like, noise = best.segments, dict(best.noise)
    if tiny:
        key = "shorter than the thinnest wall"
        noise[key] = [*noise.get(key, []), *tiny]
    if dashed := [s for _, segs, _, d in used if d for s in segs]:
        noise["dashed (overhead or hidden)"] = noise.get("dashed (overhead or hidden)", []) + dashed
    refs = list(dict.fromkeys(s.ref for s in wall_like))
    per_layer = Counter(s.layer for s in wall_like)
    issues = [*([state_note] if state_note else []), Issue(
        code="layers_auto_mapped", severity="warning",
        message="nothing is on a mapped wall or floor layer, so walls were inferred from parallel line pairs on "
        + ", ".join(f"{n} ({c} lines{', name says wall' if layers[n] else ''})" for n, c in per_layer.items())
        + "; map the layers under Layer conventions to override",
        sources=refs[:cap])]
    parts = [f"{len(segs)} {reason}" for reason, segs in noise.items()]
    curved = [SourceRef(layer=e.dxf.layer, entity_handle=e.dxf.handle) for e, _, n, _ in used if n]
    if curved:
        parts.append(f"{sum(n for _, _, n, _ in used)} curved edges")
    if parts:
        lost = [*(s.ref for segs in noise.values() for s in segs), *curved]
        issues.append(Issue(code="noise_segments_skipped", severity="warning",
                            message=f"line segments not read as walls: {', '.join(parts)}",
                            sources=list(dict.fromkeys(lost))[:cap]))
    if best.jitter:
        other = max((score(*h.built, longest, settings) for h in found if h is not best and not h.strips),
                    default=None)
        mine = score(*best.built, longest, settings)
        than = "the only reading with walls" if other is None else f"{mine - other:+.2f} over the next reading"
        issues.append(Issue(
            code="traced_lines_straightened", severity="warning",
            message=f"the lines look traced from a picture: {len(best.changed)} pieces were straightened and joined "
            f"(moved up to {best.shift:.0f} mm, tolerance {best.jitter:g} mm; plausibility {mine:.2f}, {than})",
            sources=list(dict.fromkeys(s.ref for s in best.changed))[:cap]))
    if best.strips:
        issues.append(Issue(
            code="walls_from_hatching", severity="warning",
            message=f"the drawing marks its walls by hatching: {best.strips} hatched strips were read as walls, "
            f"{len(noise.get(_OUTSIDE, []))} lines outside them left out",
            sources=refs[:cap]))
    if best.markers:
        issues.append(Issue(
            code="window_from_inner_lines", severity="warning",
            message=f"{len(best.markers)} window(s) read from a line drawn inside a wall (inferred)",
            sources=[m.ref for m in best.markers][:cap]))
    if best.unread:
        issues.append(Issue(
            code="window_lines_not_read", severity="warning",
            message=f"{len(best.unread)} line(s) inside walls could be windows but did not resolve into openings; "
            "they were not read as windows",
            sources=[m.ref for m in best.unread][:cap]))
    swings = tuple(mm(a.ocs().to_wcs(a.dxf.center)) for e, _, n, _ in used if n
                   for a in e.virtual_entities() if a.dxftype() == "ARC")
    return Found(tuple(wall_like), frozenset(r[0].dxf.handle for r in used), tuple(issues), tuple(best.markers), best.outlines,
                 swings)
