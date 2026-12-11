"""Find walls without layer names: normalise every candidate layer, separate the noise, and keep the result
only when the existing pairing finds at least one wall."""

from collections import Counter
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase

from api.engine.adapters.dxf.split import strip_floor_prefix
from api.engine.canonical.model import Issue, SourceRef
from api.engine.conventions import known_roles, layer_hint_role
from api.engine.geometry2d.walls import Segment, pair_walls
from api.engine.perceive.classify import separate
from api.engine.perceive.primitives import edges
from api.engine.settings import Settings


@dataclass(frozen=True)
class Found:
    segments: tuple[Segment, ...] = ()  # wall-like lines; empty = nothing was auto-mapped
    handles: frozenset[str] = frozenset()  # entities accounted for here: the reader leaves them alone
    issues: tuple[Issue, ...] = ()


def _skipped(reason: str) -> Found:
    return Found(issues=(Issue(code="layers_auto_map_skipped", severity="warning",
                               message=f"walls could not be inferred from the unmapped layers: {reason}"),))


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

    # layers named as walls are used alone when they do hold walls
    for chosen in ({n for n, hint in layers.items() if hint}, set(layers)):
        used = [r for r in read if r[0].dxf.layer in chosen]
        solid = [s for _, segs, _, dashed in used if not dashed for s in segs]
        if not solid:
            continue
        # before anything is judged by size: at sheet scale every threshold below would be wrong
        longest = max(max(c) - min(c) for c in zip(*(p for s in solid for p in (s.start, s.end))))
        if longest < settings.plausible_footprint_mm[0]:
            return _skipped(f"their lines span only {longest:g} mm, so the drawing is at sheet scale (or in other "
                            "units) and wall thicknesses cannot be recognised")
        wall_like, noise = separate(solid, settings)
        if len(wall_like) > settings.max_wall_segments:
            return _skipped(f"{len(wall_like)} wall-like lines, over the limit of {settings.max_wall_segments}; "
                            "map the wall layer under Layer conventions")
        if pair_walls(wall_like, replace(settings, merge_across_layers=True))[0]:
            break
    else:
        return Found()

    cap = settings.unmapped_ref_cap
    if dashed := [s for _, segs, _, d in used if d for s in segs]:
        noise["dashed (overhead or hidden)"] = dashed
    refs = list(dict.fromkeys(s.ref for s in wall_like))
    per_layer = Counter(s.layer for s in wall_like)
    issues = [Issue(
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
    return Found(tuple(wall_like), frozenset(r[0].dxf.handle for r in used), tuple(issues))
