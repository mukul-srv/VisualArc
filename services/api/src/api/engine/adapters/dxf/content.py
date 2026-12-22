"""What counts as part of the drawing. `keep_drawn` runs once, when a file is loaded, and takes out of the loaded
document what the drawing hides and what it holds twice, so every reader (inventory, floor split, scale, walls,
overlay) sees the same content. Everything taken out is recorded and reported by `content_issues`.

Visibility: an entity marked invisible, or on a layer that is off or frozen, is not drawn. In a block a layer-0
entity takes the layer of the INSERT. An INSERT on a frozen layer hides all its content; on a layer that is only
off it hides the content that is itself on an off layer (AutoCAD's rule; the ezdxf drawing add-on differs only in
that it also draws the content of an INSERT on a frozen layer)."""

from collections import Counter
from dataclasses import dataclass, field
from pathlib import PureWindowsPath

from ezdxf.lldxf.tagwriter import TagCollector

from api.engine.adapters.dxf.split import strip_floor_prefix
from api.engine.canonical.model import Issue, SourceRef
from api.engine.conventions import known_roles, layer_hint_role
from api.engine.settings import Settings

_LINEWORK = {"LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE", "INSERT", "MLINE"}
# handle, owner, colour, true colour, colour name, line weight, transparency, line type scale: not type, geometry or layer
_NOT_GEOMETRY = {5, 330, 62, 420, 430, 370, 440, 48}
_INVISIBLE = "marked invisible"


@dataclass
class SetAside:
    """What `keep_drawn` took out of a loaded document."""
    hidden: list[tuple] = field(default_factory=list)  # (modelspace entity, "off" | "frozen" | _INVISIBLE)
    hidden_in_blocks: dict[str, tuple[str, str, str]] = field(default_factory=dict)  # handle -> (layer, kind, why)
    duplicates: list = field(default_factory=list)  # modelspace entities
    duplicates_in_blocks: dict[str, object] = field(default_factory=dict)  # handle -> entity
    xrefs: dict[str, list] = field(default_factory=dict)  # wanted file -> the modelspace INSERTs that show it


def _hidden_layers(doc) -> dict[str, str]:
    return {l.dxf.name.lower(): "frozen" if l.is_frozen() else "off"
            for l in doc.layers if l.is_frozen() or l.is_off()}


def _shape(e) -> tuple | None:
    """Equal for two entities of the same type, geometry, layer and line type; None when it cannot be told."""
    tags = TagCollector()
    try:
        e.export_entity(tags)
        if hasattr(e, "process_sub_entities"):  # polyline vertices, block attributes
            e.process_sub_entities(lambda s: s.export_entity(tags))
    except Exception:  # noqa: BLE001 - content ezdxf can hold but not write: never called a duplicate
        return None
    values = [(t.code, str(t.value)) for t in tags.tags if t.code not in _NOT_GEOMETRY]
    if e.dxftype() == "LINE":  # drawn from either end it is the same line
        ends = sorted(v for c, v in values if c in (10, 11))
        values = [*(v for v in values if v[0] not in (10, 11)), *ends]
    return e.dxftype(), *values


def _once(entities: list) -> tuple[list, list]:
    """(the entities without exact copies, the copies)."""
    seen, kept, copies = set(), [], []
    for e in entities:
        shape = _shape(e)
        (copies if shape is not None and shape in seen else kept).append(e)
        seen.add(shape)
    return kept, copies


def keep_drawn(doc, settings: Settings) -> None:
    """Leave only what the drawing shows, once, in the modelspace and the blocks it uses. Needs blocks that end
    (`reader._check_blocks`)."""
    msp = doc.modelspace()
    aside = doc.set_aside = SetAside()
    if len(msp) > settings.max_entities:  # refused by check_complexity: no work on it
        return
    layers = _hidden_layers(doc)
    done: dict[tuple[str, str | None], tuple[str, list, frozenset]] = {}

    def shown(e, off: str | None, inside: bool) -> tuple[str | None, str | None, frozenset]:
        """(why it is hidden or None, the block an INSERT should show, the missing files in it). `off` = the layer of
        the INSERT around it, when that is off; `inside` = in a block."""
        inherits = inside and e.dxf.layer == "0"
        layer = off if inherits and off else e.dxf.layer
        state = layers.get(layer.lower()) if off or not inherits else None
        if e.dxf.get("invisible", 0):
            return _INVISIBLE, None, frozenset()
        if e.dxftype() != "INSERT":
            return state, None, frozenset()
        if state == "frozen":
            return state, None, frozenset()
        name, kept, wants = block(e.dxf.name, layer if state else None)
        return (state if not kept and not wants else None), name, wants

    def block(name: str, off: str | None) -> tuple[str, list, frozenset]:
        """The block as seen through an INSERT on a visible layer (`off` None) or on the layer `off`."""
        key = (name.lower(), off and off.lower())
        if key in done:
            return done[key]
        layout = doc.blocks.get(name)
        if layout is None:
            return name, [], frozenset()
        content, wants = list(layout), set()
        head = layout.block
        if not content and head is not None and (head.is_xref or head.is_xref_overlay or head.dxf.xref_path):
            wants.add(PureWindowsPath(head.dxf.xref_path).name or name)  # the name only: a path tells where it was drawn
        kept = []
        for e in content:
            why, sub, inner = shown(e, off, True)
            wants |= inner
            if why:
                aside.hidden_in_blocks[e.dxf.handle] = (off if off and e.dxf.layer == "0" else e.dxf.layer, e.dxftype(), why)
                continue
            if sub and sub != e.dxf.name:  # the same block shows less here than elsewhere
                e = e.copy()
                e.dxf.name = sub
                doc.entitydb.add(e)
            kept.append(e)
        kept, copies = _once(kept)
        aside.duplicates_in_blocks.update((e.dxf.handle, e) for e in copies)
        new = name if off is None else f"{name} (visible part {len(done)})"
        done[key] = new, kept, frozenset(wants)
        return done[key]

    kept = []
    for e in list(msp):
        why, sub, wants = shown(e, None, False)
        if why:
            aside.hidden.append((e, why))
            continue
        if sub:
            e.dxf.name = sub
        for file in wants:
            aside.xrefs.setdefault(file, []).append(e)
        kept.append(e)
    kept, aside.duplicates = _once(kept)
    for name, content, _ in list(done.values()):  # applied last: a block is judged by its full content
        (doc.blocks.get(name) if name in doc.blocks else doc.blocks.new(name)).entity_space.entities[:] = content
    msp.entity_space.entities[:] = kept


def _refs(entities, settings: Settings) -> list[SourceRef]:
    return [SourceRef(layer=e.dxf.layer, entity_handle=e.dxf.handle) for e in entities[:settings.unmapped_ref_cap]]


def _kinds(kinds) -> str:
    return ", ".join(f"{n} {kind}" for kind, n in sorted(Counter(kinds).items()))


def content_issues(doc, settings: Settings) -> list[Issue]:
    """What `keep_drawn` set aside, one warning per reason."""
    aside, out = getattr(doc, "set_aside", None) or SetAside(), []
    if aside.hidden or aside.hidden_in_blocks:
        groups: dict[tuple[str, str], list[str]] = {}
        for e, why in aside.hidden:
            groups.setdefault((e.dxf.layer, why), []).append(e.dxftype())
        for layer, kind, why in aside.hidden_in_blocks.values():
            groups.setdefault((layer, why), []).append(f"{kind} inside blocks")
        out.append(Issue(
            code="hidden_content_not_built", severity="warning",
            message="the drawing hides these, so they were not read: "
            + "; ".join(f"layer {layer} ({why}): {_kinds(kinds)}" for (layer, why), kinds in sorted(groups.items()))
            + ". To include them, make them visible in the CAD file and upload it again",
            sources=_refs([e for e, _ in aside.hidden], settings)))
    if aside.duplicates or aside.duplicates_in_blocks:
        copies = [*aside.duplicates, *aside.duplicates_in_blocks.values()]
        out.append(Issue(
            code="duplicates_counted_once", severity="warning",
            message=f"{len(copies)} exact copies of an entity in the same place were counted once: "
            + "; ".join(f"layer {layer}: {_kinds(e.dxftype() for e in copies if e.dxf.layer == layer)}"
                        for layer in sorted({e.dxf.layer for e in copies})),
            sources=_refs(aside.duplicates, settings)))
    for file, inserts in sorted(aside.xrefs.items()):
        out.append(Issue(
            code="external_reference_missing", severity="warning",
            message=f"the drawing shows another file, {file}, that is not part of the upload, so its content is "
            f"missing ({len(inserts)} reference(s)). Bind it into the drawing in the CAD program and upload it again",
            sources=_refs(inserts, settings)))
    return out


def why_no_plan(doc, settings: Settings) -> Issue | None:
    """The blocking reason when a drawing gives no walls because its plan is hidden or only on a paper layout."""
    aside = getattr(doc, "set_aside", None) or SetAside()
    roles = known_roles(settings)

    def walls(names) -> list[str]:
        return sorted(n for n in set(names) if (roles.get(strip_floor_prefix(n, settings).upper())
                                                or layer_hint_role(n, settings) or "").startswith("wall"))

    visible = [e for e in doc.modelspace() if e.dxftype() in _LINEWORK]
    hidden = [(e.dxf.layer, e.dxftype(), why) for e, why in aside.hidden]
    hidden = [(layer, why) for layer, kind, why in [*hidden, *aside.hidden_in_blocks.values()] if kind in _LINEWORK]
    names = walls(layer for layer, _ in hidden)
    if hidden and (not visible or (names and not walls(e.dxf.layer for e in visible))):
        said = ", ".join(f"{n} ({'; '.join(sorted({w for l, w in hidden if l == n}))})"
                         for n in names or sorted({layer for layer, _ in hidden}))
        return Issue(code="wall_layers_hidden", severity="blocking",
                     message=f"the walls are hidden in the drawing, so there is nothing to build: {said}. "
                     "Make them visible in the CAD file and upload it again")
    if visible:
        return None
    states = _hidden_layers(doc)
    pages = {p.name: n for p in doc.layouts if not p.is_modelspace
             if (n := sum(e.dxftype() in _LINEWORK and not e.dxf.get("invisible", 0)
                          and e.dxf.layer.lower() not in states for e in p))}
    return Issue(code="plan_only_in_paper_space", severity="blocking",
                 message="the model space of the drawing has no lines; they are only on the paper layout(s) "
                 + ", ".join(f"{name} ({n} entities)" for name, n in pages.items())
                 + ", which are not read. Copy the plan into model space at real size and upload it again") if pages else None
