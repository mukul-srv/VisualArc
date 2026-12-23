"""User edits of one floor (Section D): move/resize/add/remove walls and openings, rename rooms.

Ids are positional (`wall-003`, renumbered on any change), so an edit never names an id: it carries a
snapshot of its target (`WallRef` / `OpeningRef`: geometry plus the source handles the model gave it).
Edits run at the reader's segment/marker level, before openings are resolved, so junctions, rooms,
roles, boundaries, slabs and roofs all re-derive. Ops apply in order on the drawing, so an op may target
what an earlier op made (its handle is that op's id). A target that is no longer in the drawing gives an
`edit_target_missing` warning and the op is skipped: nothing is dropped silently.
"""

import math
import re
from collections.abc import Sequence
from dataclasses import replace
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from api.engine.canonical.model import Issue, Room, SourceRef, Swing
from api.engine.geom import axis_of, inside
from api.engine.geometry2d.openings import Marker, Rect
from api.engine.geometry2d.walls import PairedWall, Segment
from api.engine.settings import DEFAULTS, Settings

HEIGHT_MAX = 20_000.0  # mm: above any storey; a height or sill past it is a typo
_T_MIN, _T_MAX = DEFAULTS.wall_thickness_min_mm, DEFAULTS.wall_thickness_max_mm  # a thinner or thicker wall is not built
COORD_MAX = 1e10  # mm: far beyond survey/UTM origins (~5e8); only an absurd value is refused


def _bounded(v: float, info: ValidationInfo) -> float:
    """New requests only: edits stored before this rule replay as saved (the railing bay cap bounds the build)."""
    if not (info.context or {}).get("stored") and abs(v) > COORD_MAX:
        raise ValueError(f"a coordinate must be within {COORD_MAX:g} mm")
    return v


def _range(lo: float, hi: float, what: str):
    """New requests only: a stored value out of range still loads (apply records an issue for it)."""
    def check(v: float | None, info: ValidationInfo):
        if v is not None and not (info.context or {}).get("stored") and not lo <= v <= hi:
            raise ValueError(f"{what} must be between {lo:g} and {hi:g} mm")
        return v
    return AfterValidator(check)


_THICK = _range(_T_MIN, _T_MAX, "thickness")
Thick = Annotated[float, Field(allow_inf_nan=False), _THICK]
F = Annotated[float, Field(allow_inf_nan=False), AfterValidator(_bounded)]
Pt = tuple[F, F]


def _axis(a: Pt, b: Pt, tol: float = DEFAULTS.edit_match_tolerance_mm) -> str | None:
    """"h" (constant y), "v" (constant x) or None (skewed or zero length), within the edit tolerance
    (the settings' value where the caller has settings)."""
    i = axis_of(a, b, tol)
    return None if i is None else "hv"[i]


def _need_line(a: Pt, b: Pt, what: str) -> None:
    if math.dist(a, b) <= DEFAULTS.edit_match_tolerance_mm:
        raise ValueError(f"{what} must have a length")


def _parallel(a: Pt, b: Pt, c: Pt, d: Pt) -> bool:
    """Whether a->b and c->d run along the same direction (either way), within a thousandth of a radian."""
    u, v = (b[0] - a[0], b[1] - a[1]), (d[0] - c[0], d[1] - c[1])
    return abs(u[0] * v[1] - u[1] * v[0]) <= 1e-3 * math.hypot(*u) * math.hypot(*v)


class _Frame:
    """A wall's own frame: s along start -> end, v across it (left of the direction), origin at its start."""

    def __init__(self, start: Pt, end: Pt):
        self.o, self.length = start, math.dist(start, end)
        self.u = ((end[0] - start[0]) / self.length, (end[1] - start[1]) / self.length)
        self.n = (-self.u[1], self.u[0])

    def to(self, p: Pt) -> tuple[float, float]:
        d = (p[0] - self.o[0], p[1] - self.o[1])
        return d[0] * self.u[0] + d[1] * self.u[1], d[0] * self.n[0] + d[1] * self.n[1]

    def at(self, s: float, v: float) -> Pt:
        return (self.o[0] + s * self.u[0] + v * self.n[0], self.o[1] + s * self.u[1] + v * self.n[1])


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class WallRef(_M):
    """A wall as the model had it: its centreline, thickness and the source entity handles of its faces."""

    start: Pt
    end: Pt
    thickness: Thick
    handles: list[str] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def _line(self) -> "WallRef":
        _need_line(self.start, self.end, "a wall")
        return self


class OpeningRef(_M):
    kind: Literal["door", "window", "opening"]
    start: Pt
    end: Pt
    handles: list[str] = Field(min_length=1, max_length=200)  # marker first, as in the model's sources

    @model_validator(mode="after")
    def _line(self) -> "OpeningRef":
        _need_line(self.start, self.end, "an opening")
        return self


class _Op(_M):
    id: str = Field(min_length=1, max_length=64)  # chosen by the client; becomes the edit's source handle

    @field_validator("id")
    @classmethod
    def _web_id(cls, v: str, info: ValidationInfo) -> str:
        # new requests use the web's `e<n>` (plan-edit.ts nextId); edits stored before that rule replay as saved
        if not (info.context or {}).get("stored") and not re.fullmatch(r"e[0-9]+", v):
            raise ValueError("edit id must look like e1, e2, ...")
        return v


class OpSwing(_M):
    """A door's swing as the user sets it: the hinge at an end of the op's span, the leaf opening to the left or
    right of the op's direction start -> end (y up). The same words on axis and diagonal hosts."""

    hinge: Literal["start", "end"]
    side: Literal["left", "right"]
    second_leaf: Annotated[float | None, Field(gt=0, le=0.5, allow_inf_nan=False)] = None  # as in the model's Swing


class _Dims(_M):
    height: Annotated[float | None, Field(gt=0, allow_inf_nan=False), _range(0, HEIGHT_MAX, "height")] = None
    sill_height: Annotated[float | None, Field(ge=0, allow_inf_nan=False), _range(0, HEIGHT_MAX, "sill height")] = None
    swing: OpSwing | None = None  # doors only; None = keep the swing read from the drawing


class SetWall(_Op):
    op: Literal["set_wall"]
    target: WallRef
    start: Pt
    end: Pt
    thickness: Thick

    @model_validator(mode="after")
    def _line(self) -> "SetWall":
        _need_line(self.start, self.end, "a wall")
        return self


class AddWall(_Op):
    op: Literal["add_wall"]
    start: Pt
    end: Pt
    thickness: Thick
    note: str | None = Field(None, max_length=200)  # set = the user confirmed a suggestion: measured from a picture, not typed

    @model_validator(mode="after")
    def _line(self) -> "AddWall":
        _need_line(self.start, self.end, "a wall")
        return self


class RemoveWall(_Op):
    op: Literal["remove_wall"]
    target: WallRef


class SetOpening(_Op, _Dims):
    op: Literal["set_opening"]
    target: OpeningRef
    kind: Literal["door", "window", "opening"]
    start: Pt
    end: Pt

    @model_validator(mode="after")
    def _same_axis(self) -> "SetOpening":
        _need_line(self.start, self.end, "an opening")
        if self.swing and self.kind != "door":
            raise ValueError("only a door has a swing")
        if self.kind == "opening" and self.sill_height:
            raise ValueError("an open passage has no sill")
        if not _parallel(self.start, self.end, self.target.start, self.target.end):
            raise ValueError("an opening stays on its wall: its span must keep its direction")
        return self


class AddOpening(_Op, _Dims):
    op: Literal["add_opening"]
    wall: WallRef
    kind: Literal["door", "window", "opening"]
    start: Pt
    end: Pt

    @model_validator(mode="after")
    def _on_wall(self) -> "AddOpening":
        _need_line(self.start, self.end, "an opening")
        if self.swing and self.kind != "door":
            raise ValueError("only a door has a swing")
        if self.kind == "opening" and self.sill_height:
            raise ValueError("an open passage has no sill")
        if not _parallel(self.start, self.end, self.wall.start, self.wall.end):
            raise ValueError("an opening must run along its wall")
        return self


class RemoveOpening(_Op):
    op: Literal["remove_opening"]
    target: OpeningRef


class RenameRoom(_Op):
    op: Literal["rename_room"]
    point: Pt  # any point inside the room
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        if not (v := v.strip()):
            raise ValueError("a room name cannot be empty")
        return v


class IgnoreFinding(_Op):
    """The user's answer "this is right" to one finding of the drawing check. It changes no geometry and never
    reaches the engine; `api.check_status` matches it to the finding again after each generation."""

    op: Literal["ignore_finding"]
    code: str = Field(min_length=1, max_length=100)
    message: str = Field(max_length=2000)
    position: Pt | None = None  # model mm
    handles: list[Annotated[str, Field(max_length=100)]] = Field(default=[], max_length=200)


EditOp = Annotated[
    SetWall | AddWall | RemoveWall | SetOpening | AddOpening | RemoveOpening | RenameRoom | IgnoreFinding,
    Field(discriminator="op"),
]


class EditsRequest(_M):
    """The full ordered list of a floor's edits (replaces the stored list)."""

    edits: list[EditOp] = Field(max_length=DEFAULTS.max_edits)
    # ids of the stored edits this list was built on; when given, a floor edited since is refused (409)
    base: list[str] | None = Field(default=None, max_length=DEFAULTS.max_edits)

    @model_validator(mode="after")
    def _unique(self) -> "EditsRequest":
        ids = [e.id for e in self.edits]
        if len(set(ids)) < len(ids):
            raise ValueError("edit ids must be unique")
        return self


def rescale(edits: list[dict], factor: float) -> list[dict]:
    """Stored edits after the drawing's scale changed: positions and the drawing's own wall thicknesses follow it;
    a thickness, height or sill the user typed is a real measurement and stays. `edits` are in the order made."""
    def pt(p):
        return [p[0] * factor, p[1] * factor]

    out = []
    typed: set[str] = set()  # ids of the edits whose wall has the user's thickness, also after later moves
    for op in edits:
        new = {**op, **{k: pt(op[k]) for k in ("start", "end", "point", "position") if op.get(k)}}
        for key in ("target", "wall"):
            if ref := op.get(key):
                moved = {**ref, "start": pt(ref["start"]), "end": pt(ref["end"])}
                if "thickness" in ref:
                    users = not typed.isdisjoint(ref["handles"])  # an earlier edit's value, not the drawing's
                    if not users:
                        moved["thickness"] = ref["thickness"] * factor
                    if op.get("thickness") == ref["thickness"]:  # carried over, so it is what the target's was
                        new["thickness"] = moved["thickness"]
                        if users:
                            typed.add(op["id"])
                    elif "thickness" in op:
                        typed.add(op["id"])
                new[key] = moved
        if op["op"] == "add_wall":
            typed.add(op["id"])
        out.append(new)
    return out


def unbuilt_walls(before: dict, after: dict, old: list[dict], ops: list[dict], missing: set[str],
                  settings: Settings = DEFAULTS, closed_over: bool = False, had_closed: bool = False) -> list[Issue]:
    """Blocking issues when a save would lose walls or rooms: a wall the user added or moved is not built, wall
    material that was there and that no edit removes is gone, or a room no removal explains is gone (`closed_over` =
    the rooms only close through the reader's inferred gap closing; `had_closed` = the stored floor needed it too,
    so only a closing over ground this save took a wall off counts).
    Reading a drawing may build in part; saving an edit may not.
    `before`/`after` = canonical floors, `old`/`ops` = the stored and the new edits, `missing` = ids not applied."""
    tol = settings.edit_match_tolerance_mm

    def rect(start, end, t):
        return PairedWall("", tuple(start), tuple(end), t, ()).rect()

    def union(shapes):
        return unary_union(list(shapes)).buffer(tol, join_style="mitre")

    def walls(floor):
        return [(w, rect(w["centreline"]["start"], w["centreline"]["end"], w["thickness"]["value"]))
                for w in floor["walls"]]

    def taken(some):  # the footprints these ops take away
        return [rect(o["target"]["start"], o["target"]["end"], o["target"]["thickness"])
                for o in some if o["op"] in ("remove_wall", "set_wall") and o["id"] not in missing]

    made = ("add_wall", "set_wall")
    now = walls(after)
    solid = union(r for _, r in now)
    filled = union([*(r for _, r in now), *(Polygon(j["polygon"]) for j in after["junctions"])])

    def unbuilt(part, own, start, end) -> bool:
        """`part` of the wall `own` (start->end) is not there. A corner or T fill only completes a wall that is
        built running the same way: a fill alone does not stand for a wall."""
        if part.difference(solid).area <= tol * tol:
            return False
        if part.difference(filled).area > tol * tol:
            return True
        return not any(_parallel(start, end, w["centreline"]["start"], w["centreline"]["end"])
                       and r.intersection(own).area > tol * tol for w, r in now)

    out = []
    for n, op in enumerate(ops):
        if op["op"] not in made or op["id"] in missing:
            continue
        own = rect(op["start"], op["end"], op["thickness"])
        if unbuilt(own.difference(union(taken(ops[n + 1:]))), own, op["start"], op["end"]):
            out.append(Issue(
                code="edit_wall_not_built", severity="blocking",
                message=f"edit {op['id']} ({op['op']}): the wall cannot be built as drawn (it clashes with the "
                "lines around it); move it clear of other walls or onto them",
                sources=[_ref(op["id"])]))
    kept = {o["id"] for o in ops}
    undone = [rect(o["start"], o["end"], o["thickness"]) for o in old if o["op"] in made and o["id"] not in kept]
    allowed = union([*taken(ops), *undone])
    def trimmed(w, own):
        """Ground where a wall crossing a moved one may now end early (the joint followed): between the moved
        wall's old and new place. Only for a wall that is still built along its line."""
        a, b, by = w["centreline"]["start"], w["centreline"]["end"], w["thickness"]["value"]
        if not any(_parallel(a, b, n["centreline"]["start"], n["centreline"]["end"]) and r.intersection(own).area > tol
                   for n, r in now):
            return []

        def longer(start, end, t):  # past its ends, over the corner
            (x0, y0), (x1, y1) = start, end
            ux, uy = (x1 - x0) / math.dist(start, end) * by, (y1 - y0) / math.dist(start, end) * by
            return rect((x0 - ux, y0 - uy), (x1 + ux, y1 + uy), t)

        return [unary_union([longer(t["start"], t["end"], t["thickness"]),
                             longer(o["start"], o["end"], o["thickness"])]).convex_hull
                for o in ops if o["op"] == "set_wall" and o not in old and o["id"] not in missing
                for t in [o["target"]] if not _parallel(a, b, t["start"], t["end"])]

    lost = [w for w, r in walls(before)
            if unbuilt(r.difference(union([allowed, *trimmed(w, r)])), r, w["centreline"]["start"],
                       w["centreline"]["end"])]
    if lost:
        out.append(Issue(
            code="edit_wall_lost", severity="blocking",
            message=f"{len(lost)} wall(s) that were there would be lost by this save",
            sources=[SourceRef.model_validate(x) for w in lost for x in w["sources"]][:settings.unmapped_ref_cap]))
    changed = [o for o in ops if o not in old] + [o for o in old if o not in ops]
    if changed and all(o["op"] not in (*made, "remove_wall") for o in changed):
        return out  # openings and room names move no wall: never refused for rooms
    removed = [o["target"] for o in ops if o["op"] == "remove_wall" and o not in old and o["id"] not in missing]
    removed += [o for o in old if o["op"] in made and o["id"] not in kept]
    lost = _rooms_lost(before, after, removed, tol)
    if closed_over and had_closed:
        # a new closing = a room edge over no wall where a wall stood; more than its thickness, so not one it crossed
        gone = [o["target"] for o in ops if o["op"] in ("remove_wall", "set_wall") and o not in old
                and o["id"] not in missing] + [o for o in old if o["op"] in made and o not in ops]
        bare = unary_union([Polygon(r["polygon"], r["holes"]).boundary for r in after["rooms"]]).difference(filled)
        closed_over = any(bare.intersection(rect(o["start"], o["end"], o["thickness"]).buffer(tol)).length
                          > o["thickness"] + 5 * tol for o in gone)
    if lost or closed_over:
        out.append(Issue(
            code="edit_room_lost", severity="blocking",
            message="this save would open up the walls so that "
            + (f"{lost} room(s) are lost" if lost else "rooms no longer close")
            + "; keep the walls joined, or remove the wall to merge rooms",
            sources=[_ref(o["id"]) for o in ops if o not in old][:settings.unmapped_ref_cap]))
    return out


def _rooms_lost(before: dict, after: dict, removed: list[dict], tol: float) -> int:
    """Rooms of `before` that are gone and no removal (`removed`: start, end, thickness) explains. Every room needs a
    room of its own in `after`; without one it must have merged, across a removed wall, into the room of a neighbour
    of that wall, or have been opened to the outside by removing a wall that is not itself interior."""
    was, now = ([Polygon(r["polygon"], r["holes"]) for r in f["rooms"]] for f in (before, after))
    group = [{i} for i in range(len(was))]
    opened: set[int] = set()
    for o in removed:
        fr, h = _Frame(o["start"], o["end"]), o["thickness"] / 2
        edges = [(fr.at(0, v), fr.at(fr.length, v)) for v in (-h, h)]
        if fr.length < o["thickness"]:  # a stub: the rooms it parts may lie past its ends
            edges += [(fr.at(x, -h), fr.at(x, h)) for x in (0, fr.length)]
        strips = unary_union([LineString(e).buffer(tol, cap_style="flat") for e in edges])
        beside = [i for i, r in enumerate(was) if r.boundary.intersection(strips).length > 5 * tol]
        merged = set().union(*(group[i] for i in beside))
        for i in merged:
            group[i] = merged
        shape = Polygon(_quad(fr, 0, fr.length, -h, h))
        # the removed wall's own role: a wall it only meets (running another way) says nothing
        if any(w.get("role") != "interior"
               and _parallel(o["start"], o["end"], w["centreline"]["start"], w["centreline"]["end"])
               and Polygon(_quad(_Frame(w["centreline"]["start"], w["centreline"]["end"]), 0,
                                 math.dist(w["centreline"]["start"], w["centreline"]["end"]),
                                 -w["thickness"]["value"] / 2, w["thickness"]["value"] / 2)
                           ).intersection(shape).area > tol * o["thickness"]
               for w in before["walls"]):
            opened.update(beside)
    # a room covers another when they share more than half of the smaller one (a moved wall's strip does not count)
    cover = [[j for j, q in enumerate(now) if r.intersection(q).area > 0.5 * min(r.area, q.area)] for r in was]
    owner: dict[int, int] = {}

    def place(i: int, seen: set[int]) -> bool:  # one-to-one matching, so a shrunk room does not look merged
        for j in cover[i]:
            if j not in seen:
                seen.add(j)
                if j not in owner or place(owner[j], seen):
                    owner[j] = i
                    return True
        return False

    unmatched = [i for i in range(len(was)) if not place(i, set())]
    return sum(not (any(owner[j] in group[i] for j in cover[i]) or (not cover[i] and i in opened)) for i in unmatched)


def _ref(op_id: str) -> SourceRef:
    return SourceRef(format="edit", layer="edit", entity_handle=op_id)


def edit_ref(ref: SourceRef, edit_ids: set[str]) -> SourceRef:
    """A source reference made by an edit is marked as such (its layer is kept)."""
    return ref.model_copy(update={"format": "edit"}) if ref.entity_handle in edit_ids else ref


def _missing(op: _Op, what: str) -> Issue:
    return Issue(
        code="edit_target_missing", severity="warning",
        message=f"edit {op.id} ({op.op}): {what} is not in the drawing any more (it was changed since the "
        "edit was made); this edit was not applied",
        sources=[_ref(op.id)])


def _gone(op: _Op, m: Marker, why: str) -> Issue:
    return Issue(
        code="edit_opening_removed", severity="warning",
        message=f"edit {op.id} ({op.op}): the {m.kind} {m.ref.entity_handle} was removed: {why}",
        sources=[_ref(op.id), m.ref])


def _seg(s: Segment, tol: float):
    """(axis, constant coordinate, lo, hi) of an axis-parallel segment, else None."""
    i = axis_of(s.start, s.end, tol)
    if i is None:
        return None
    return "hv"[i], (s.start[1 - i] + s.end[1 - i]) / 2, min(s.start[i], s.end[i]), max(s.start[i], s.end[i])


def _make(handle: str, layer: str, axis: str, c: float, lo: float, hi: float) -> Segment:
    return Segment(handle, layer, (lo, c) if axis == "h" else (c, lo),
                   (hi, c) if axis == "h" else (c, hi))


def _wall(start: Pt, end: Pt, t: float):
    """(axis, centre coordinate, lo, hi, rect) of a wall. shortcut: the axis test uses the default edit tolerance
    (no settings reach here); thread `settings` through its callers if the tolerance ever becomes a request setting."""
    if _axis(start, end) == "h":
        c, lo, hi = (start[1] + end[1]) / 2, min(start[0], end[0]), max(start[0], end[0])
        return "h", c, lo, hi, (lo, c - t / 2, hi, c + t / 2)
    c, lo, hi = (start[0] + end[0]) / 2, min(start[1], end[1]), max(start[1], end[1])
    return "v", c, lo, hi, (c - t / 2, lo, c + t / 2, hi)


def _goes_on(span: tuple[float, float], others: list[tuple[float, float]], tol: float) -> bool:
    """Lines on the same line go on from both ends of the span: it is a piece of a crossing wall's face, no end cap."""
    lo, hi = span
    return any(a < lo - tol <= b for a, b in others) and any(a <= hi + tol < b for a, b in others)


def _drop_across(segs: list[Segment], axis: str, rect: Rect, tol: float) -> list[Segment]:
    """Remove the lines running across a wall from one face to the other inside `rect` (jambs, end caps): what
    they closed is gone. One drawn in pieces has them on the end of `rect`. A crossing
    wall's own lines are longer than that or run along the wall, so they stay."""
    cross = (rect[3] - rect[1]) if axis == "h" else (rect[2] - rect[0])
    ends = (rect[0], rect[2]) if axis == "h" else (rect[1], rect[3])

    def across(s: Segment) -> bool:
        a = _seg(s, tol)
        return (a is not None and a[0] != axis
                and (a[3] - a[2] >= cross - tol or min(abs(a[1] - e) for e in ends) <= tol)
                and inside(rect, s.start, tol) and inside(rect, s.end, tol))

    def cap(s: Segment) -> bool:
        a = _seg(s, tol)
        return not _goes_on(a[2:4], [b[2:4] for o in segs if o is not s and (b := _seg(o, tol)) and b[0] == a[0]
                                     and abs(b[1] - a[1]) <= tol], tol)

    return [s for s in segs if not (across(s) and cap(s))]


def _clip(segs: list[Segment], ref: WallRef, tol: float):
    """Cut the wall's span out of the face lines it owns. (segments, layer, both faces found)."""
    axis, c, lo, hi, _ = _wall(ref.start, ref.end, ref.thickness)
    faces = (c - ref.thickness / 2, c + ref.thickness / 2)
    out, found, layer = [], [False, False], None
    for s in segs:
        a = _seg(s, tol)
        hit = a and s.handle in ref.handles and a[0] == axis and a[3] > lo + tol and a[2] < hi - tol
        side = [abs(a[1] - f) <= tol for f in faces] if hit else [False, False]
        if not any(side):
            out.append(s)
            continue
        found = [x or y for x, y in zip(found, side, strict=True)]
        layer = s.layer
        if lo - a[2] > tol:  # the face line goes on past the wall: that part stays
            out.append(_make(s.handle, s.layer, axis, a[1], a[2], lo))
        if a[3] - hi > tol:
            out.append(_make(s.handle, s.layer, axis, a[1], hi, a[3]))
    return out, layer, all(found)


def _markers_in(markers: list[Marker], rect: Rect, tol: float) -> list[Marker]:
    return [m for m in markers if inside(rect, ((m.rect[0] + m.rect[2]) / 2, (m.rect[1] + m.rect[3]) / 2), tol)]


def _close_gap(segs: list[Segment], axis: str, lo: float, hi: float, faces, layer: str, handle: str, tol: float):
    """Make the wall solid again across [lo, hi]: join the face lines either side of the gap (or extend one)."""
    for c in faces:
        runs = [(s, a) for s in segs if (a := _seg(s, tol)) and a[0] == axis and abs(a[1] - c) <= tol]
        if whole := next((x for x in runs if x[1][2] <= lo + tol and x[1][3] >= hi - tol), None):
            # a line already runs across it (an added opening never broke the face): one line with those it touches
            _, (_, _, a, b) = whole
            met = [x for x in runs if x is not whole and x[1][2] <= b + tol and x[1][3] >= a - tol]
            if met:
                gone, s = {id(x[0]) for x in (whole, *met)}, max(met, key=lambda x: x[1][3] - x[1][2])[0]  # keeps the wall's own handle
                segs = [*(x for x in segs if id(x) not in gone),
                        _make(s.handle, s.layer, axis, c, min(a, *(x[1][2] for x in met)), max(b, *(x[1][3] for x in met)))]
            continue
        left = right = None
        for i, s in enumerate(segs):
            a = _seg(s, tol)
            if a and a[0] == axis and abs(a[1] - c) <= tol:
                if abs(a[3] - lo) <= tol:
                    left = i
                elif abs(a[2] - hi) <= tol:
                    right = i
        keep = [s for i, s in enumerate(segs) if i not in (left, right)]
        if left is not None and right is not None:
            segs = [*keep, _make(segs[left].handle, segs[left].layer, axis, c, _seg(segs[left], tol)[2], _seg(segs[right], tol)[3])]
        elif left is not None:
            segs = [*keep, _make(segs[left].handle, segs[left].layer, axis, c, _seg(segs[left], tol)[2], hi)]
        elif right is not None:
            segs = [*keep, _make(segs[right].handle, segs[right].layer, axis, c, lo, _seg(segs[right], tol)[3])]
        else:
            segs = [*segs, _make(handle, layer, axis, c, lo, hi)]
    return segs


# --- walls and openings off the axes: the same steps in the wall's own frame (s along, v across) ---

def _par(s: Segment, fr: _Frame, tol: float):
    """(v, lo, hi) of a segment running along the frame's direction, else None."""
    (s0, v0), (s1, v1) = fr.to(s.start), fr.to(s.end)
    return ((v0 + v1) / 2, min(s0, s1), max(s0, s1)) if abs(v1 - v0) <= tol and abs(s1 - s0) > tol else None


def _quad(fr: _Frame, a: float, b: float, v0: float, v1: float) -> tuple[Pt, ...]:
    return (fr.at(a, v0), fr.at(b, v0), fr.at(b, v1), fr.at(a, v1))


def _bounds(pts) -> Rect:
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _marker_at(kind: str, ref: SourceRef, fr: _Frame, a: float, b: float, v0: float, v1: float, inferred=False, pane=False,
               placed=False) -> Marker:
    """A marker over s in [a, b] across v0..v1 of the frame: a turned one when the frame is, else axis-aligned."""
    quad = _quad(fr, a, b, v0, v1)
    if _axis(fr.at(0, 0), fr.at(1, 0)) is None:
        return Marker(kind, ref, _bounds(quad), inferred, quad, pane, placed=placed)
    return Marker(kind, ref, _bounds(quad), inferred, pane=pane, placed=placed)


def _clip_diag(segs: list[Segment], ref: WallRef, tol: float):
    """Cut the wall's span out of the face lines it owns (see _clip). (segments, layer, both faces found)."""
    fr, t = _Frame(ref.start, ref.end), ref.thickness
    out, found, layer = [], [False, False], None
    for sg in segs:
        a = _par(sg, fr, tol) if sg.handle in ref.handles else None
        side = [abs(a[0] - f) <= tol for f in (-t / 2, t / 2)] if a else [False, False]
        if not (a and any(side) and a[2] > tol and a[1] < fr.length - tol):
            out.append(sg)
            continue
        found = [x or y for x, y in zip(found, side, strict=True)]
        layer = sg.layer
        if a[1] < -tol:  # the face line goes on past the wall: that part stays
            out.append(Segment(sg.handle, sg.layer, fr.at(a[1], a[0]), fr.at(0, a[0])))
        if a[2] > fr.length + tol:
            out.append(Segment(sg.handle, sg.layer, fr.at(fr.length, a[0]), fr.at(a[2], a[0])))
    return out, layer, all(found)


def _drop_across_diag(segs: list[Segment], poly: Polygon, fr: _Frame, across: float, tol: float) -> list[Segment]:
    """_drop_across for a turned rectangle: lines not along it, as long as it is wide, lying inside it."""
    box, at = poly.buffer(tol), [fr.to(p)[0] for p in poly.exterior.coords]

    def on_end(sg: Segment) -> bool:
        return any(all(abs(fr.to(p)[0] - e) <= tol for p in (sg.start, sg.end)) for e in (min(at), max(at)))

    def crossing(sg: Segment) -> bool:
        return (_par(sg, fr, tol) is None and (math.dist(sg.start, sg.end) >= across - tol or on_end(sg))
                and box.contains(Point(sg.start)) and box.contains(Point(sg.end)))

    def up(sg: Segment) -> tuple[float, float, float] | None:
        (s0, v0), (s1, v1) = fr.to(sg.start), fr.to(sg.end)
        return (s0, min(v0, v1), max(v0, v1)) if abs(s0 - s1) <= tol else None

    def cap(sg: Segment) -> bool:
        a = up(sg)
        return a is None or not _goes_on(a[1:], [b[1:] for o in segs if o is not sg and (b := up(o)) and abs(b[0] - a[0]) <= tol], tol)

    return [sg for sg in segs if not (crossing(sg) and cap(sg))]


def _close_gap_diag(segs: list[Segment], fr: _Frame, lo: float, hi: float, faces, layer: str, handle: str, tol: float):
    """_close_gap in the frame: make the wall solid again across [lo, hi] on each face line v."""
    for v in faces:
        runs = [(sg, a) for sg in segs if (a := _par(sg, fr, tol)) and abs(a[0] - v) <= tol]
        if whole := next((x for x in runs if x[1][1] <= lo + tol and x[1][2] >= hi - tol), None):  # see _close_gap
            _, (_, a, b) = whole
            met = [x for x in runs if x is not whole and x[1][1] <= b + tol and x[1][2] >= a - tol]
            if met:
                gone, sg = {id(x[0]) for x in (whole, *met)}, max(met, key=lambda x: x[1][2] - x[1][1])[0]
                segs = [*(x for x in segs if id(x) not in gone), Segment(sg.handle, sg.layer, fr.at(min(a, *(x[1][1] for x in met)), v),
                                                                         fr.at(max(b, *(x[1][2] for x in met)), v))]
            continue
        left = right = None
        for i, sg in enumerate(segs):
            a = _par(sg, fr, tol)
            if a and abs(a[0] - v) <= tol:
                if abs(a[2] - lo) <= tol:
                    left = i
                elif abs(a[1] - hi) <= tol:
                    right = i
        keep = [sg for i, sg in enumerate(segs) if i not in (left, right)]
        if left is not None and right is not None:
            segs = [*keep, Segment(segs[left].handle, segs[left].layer, segs[left].start, segs[right].end)
                    if _par(segs[left], fr, tol)[1] < _par(segs[right], fr, tol)[1]
                    else Segment(segs[left].handle, segs[left].layer, segs[right].start, segs[left].end)]
        elif left is not None:
            segs = [*keep, Segment(segs[left].handle, segs[left].layer, fr.at(_par(segs[left], fr, tol)[1], v), fr.at(hi, v))]
        elif right is not None:
            segs = [*keep, Segment(segs[right].handle, segs[right].layer, fr.at(lo, v), fr.at(_par(segs[right], fr, tol)[2], v))]
        else:
            segs = [*segs, Segment(handle, layer, fr.at(lo, v), fr.at(hi, v))]
    return segs


def _faces_any(handle: str, layer: str, start: Pt, end: Pt, t: float) -> list[Segment]:
    fr = _Frame(start, end)
    return [Segment(handle, layer, fr.at(0, -t / 2), fr.at(fr.length, -t / 2)),
            Segment(handle, layer, fr.at(0, t / 2), fr.at(fr.length, t / 2))]


def _marker_span(m: Marker, fr: _Frame) -> tuple[float, float]:
    pts = m.quad or ((m.rect[0], m.rect[1]), (m.rect[2], m.rect[1]), (m.rect[2], m.rect[3]), (m.rect[0], m.rect[3]))
    ss = [fr.to(p)[0] for p in pts]
    return min(ss), max(ss)


def _follow(segs: list[Segment], op, faces: list[Segment], layer: str, settings: Settings) -> list[Segment]:
    """Keep joined lines joined to a moved, re-sized or turned wall, and add the wall's new `faces`: a line ending on
    one of its old faces is extended or trimmed to the new face, and a corner leg of a face (past the wall's end, up
    to a crossing line) becomes part of the new face. Where a face goes on into the next wall in line, a short step
    line joins the two; where it goes on past a crossing wall, that wall is never shortened.
    Nothing else moves. A wall turned by more than 45 degrees, or a line that would flip, is left as it is (the save
    guard reports a loss)."""
    tol, t = settings.edit_match_tolerance_mm, op.target
    fr = _Frame(t.start, t.end)
    (s0, v0), (s1, v1) = sorted((fr.to(op.start), fr.to(op.end)))  # the new centreline in the old wall's frame
    if s1 - s0 <= tol or abs(v1 - v0) > s1 - s0:
        return segs + faces
    slope = 0.0 if abs(v1 - v0) <= tol else (v1 - v0) / (s1 - s0)
    offset = op.thickness / 2 * math.hypot(1, slope)
    reach = settings.wall_thickness_max_mm
    out, added = list(segs), []
    for side in (-1, 1):
        old, base = side * t.thickness / 2, v0 - slope * s0 + side * offset  # the new face: v = base + slope * s
        face = next(f for f in faces
                    if side * (fr.to(f.start)[1] + fr.to(f.end)[1] - fr.to(op.start)[1] - fr.to(op.end)[1]) > 0)
        on_old = [(i, sg, par) for i, sg in enumerate(out)
                  if (par := _par(sg, fr, tol)) and abs(par[0] - old) <= tol]
        crossing = [fr.to(p) for sg in out if _par(sg, fr, tol) is None for p in (sg.start, sg.end)]
        a, b = max(0.0, s0), min(fr.length, s1)
        legs, corner, through = set(), {}, []
        for end, outward, kept in ((0.0, -1, abs(s0) <= tol), (fr.length, 1, abs(s1 - fr.length) <= tol)):
            if any(tol < outward * ((par[1] if outward > 0 else par[2]) - end) <= reach for _, _, par in on_old):
                through.append(end)
            if not kept:
                continue
            for i, sg, par in on_old:
                near, far = (par[1], par[2]) if outward > 0 else (par[2], par[1])
                if (abs(near - end) <= tol and tol < outward * (far - end) <= reach
                        and any(abs(s - far) <= tol and abs(v - old) <= tol for s, v in crossing)):
                    legs.add(i)
                    corner[end] = (far, fr.at(far, base + slope * far))
                    a, b = min(a, far), max(b, far)
            goes_on = any(i not in legs and abs((par[1] if outward > 0 else par[2]) - end) <= tol
                          for i, _, par in on_old)
            if goes_on and abs(base + slope * end - old) > tol:  # close the step to the next wall in line
                added.append(Segment(op.id, layer, fr.at(end, old), fr.at(end, base + slope * end), step=True))
        out = [sg for i, sg in enumerate(out) if i not in legs]
        for i, sg in enumerate(out):
            if _par(sg, fr, tol) is not None:
                continue
            ends = [sg.start, sg.end]
            for k in (0, 1):
                (s, v), (so, vo) = fr.to(ends[k]), fr.to(ends[1 - k])
                if not (abs(v - old) <= tol and a - tol <= s <= b + tol and abs(v - vo) > tol):
                    continue
                if any(abs(s - end) <= tol for end in through) and (base + slope * s - old) * (vo - old) > 0:
                    continue  # the crossing wall's face there still has to reach the next wall
                den = (v - vo) - slope * (s - so)
                f = (base + slope * so - vo) / den if abs(den) > tol else 0.0
                if f * math.dist(ends[0], ends[1]) <= tol:
                    continue
                x = so + f * (s - so)
                ends[k] = fr.at(x, base + slope * x)
                for end in (0.0, fr.length):
                    if abs(s - corner.get(end, (end,))[0]) <= tol and abs((s0, s1)[end > 0] - end) <= tol:
                        corner[end] = (s, ends[k])
            out[i] = replace(sg, start=ends[0], end=ends[1])
        ends = [face.start, face.end]
        for end, (_, point) in corner.items():  # the face ends where the joined lines now do
            k = min((0, 1), key=lambda k: abs(fr.to(ends[k])[0] - (s0, s1)[end > 0]))
            if math.dist(ends[k], point) > tol:
                ends[k] = point
        added.append(Segment(face.handle, face.layer, *ends))
    return out + added


def _rejoin(segs: list[Segment], ref: WallRef, tol: float) -> list[Segment]:
    """Where a removed wall met a face line that stopped at both its sides, extend one piece to meet the other.
    At a corner only one side stops: carry that line across to where the removed wall's far face still ends,
    or the wall outline stays open and no junction is filled anywhere along it.
    Every line is kept, so each keeps its source handle."""
    fr, half = _Frame(ref.start, ref.end), ref.thickness / 2
    out = list(segs)
    for end in (0.0, fr.length):
        stops = {}  # side of the removed wall -> (index of a line stopping there, its near end, its far end)
        for i, sg in enumerate(out):
            for near, far in ((sg.start, sg.end), (sg.end, sg.start)):
                (s, v), (so, vo) = fr.to(near), fr.to(far)
                if (abs(s - end) <= tol and abs(so - end) <= tol and abs(abs(v) - half) <= tol
                        and abs(vo) > abs(v) + tol and v * vo > 0):
                    stops[v > 0] = (i, near, far)
        if len(stops) == 2:
            (_, meet, _), (j, _, far) = stops[False], stops[True]
            out[j] = Segment(out[j].handle, out[j].layer, meet, far)
        elif stops:
            (side, (j, _, far)), = stops.items()
            across = fr.at(end, -half if side else half)
            meet = next((p for sg in out for p in (sg.start, sg.end) if math.dist(p, across) <= tol), None)
            if meet:
                out[j] = Segment(out[j].handle, out[j].layer, meet, far)
    return out


def apply_geometry_edits(
    segments: list[Segment], markers: list[Marker], ops: Sequence, settings: Settings = DEFAULTS
) -> tuple[list[Segment], list[Marker], list[Issue]]:
    """Wall and opening ops on the reader's wall face segments and opening markers, in order."""
    tol = settings.edit_match_tolerance_mm
    segs, mks, issues = list(segments), list(markers), []
    wall_layer = settings.wall_layer

    def faces_of(handle, layer, start, end, t):
        axis, c, lo, hi, _ = _wall(start, end, t)
        return [_make(handle, layer, axis, c - t / 2, lo, hi), _make(handle, layer, axis, c + t / 2, lo, hi)]

    def centre(m: Marker) -> Pt:
        pts = m.quad or ((m.rect[0], m.rect[1]), (m.rect[2], m.rect[3]))
        return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))

    def marker_of(t) -> Marker | None:
        """The marker an opening op targets: the first with a target handle. The panes of a faceted window share
        one, as do the openings of one marker over several gaps: of those the nearest."""
        hits = [m for m in mks if m.ref.entity_handle in t.handles]
        if len(hits) < 2:
            return hits[0] if hits else None
        mid = ((t.start[0] + t.end[0]) / 2, (t.start[1] + t.end[1]) / 2)
        return min(hits, key=lambda m: math.dist(centre(m), mid))

    for op in ops:
        odd = [n for n, v, lo, hi in (("thickness", getattr(op, "thickness", None), _T_MIN, _T_MAX),
                                      ("height", getattr(op, "height", None), 0, HEIGHT_MAX),
                                      ("sill height", getattr(op, "sill_height", None), 0, HEIGHT_MAX))
               if v is not None and not lo <= v <= hi]
        if odd:  # stored before the bounds: applied as saved, but said
            issues.append(Issue(code="edit_value_out_of_range", severity="warning",
                                message=f"edit {op.id} ({op.op}): {', '.join(odd)} is outside the usual range; applied as saved",
                                sources=[_ref(op.id)]))
        turned = (
            (op.op in ("remove_wall", "set_wall") and (_axis(op.target.start, op.target.end, tol) is None
                                                       or (op.op == "set_wall" and _axis(op.start, op.end, tol) is None)))
            or (op.op == "add_opening" and _axis(op.wall.start, op.wall.end, tol) is None)
            or (op.op in ("remove_opening", "set_opening") and _axis(op.target.start, op.target.end, tol) is None)
        )
        if turned:  # a wall or opening off the axes: the same edit in the wall's own frame
            if op.op in ("remove_wall", "set_wall"):
                t = op.target
                fr = _Frame(t.start, t.end)
                if _axis(t.start, t.end, tol) is None:
                    clipped, layer, ok = _clip_diag(segs, t, tol)
                    poly = Polygon(_quad(fr, 0, fr.length, -t.thickness / 2, t.thickness / 2))
                    if ok:
                        segs = _drop_across_diag(clipped, poly, fr, t.thickness, tol)
                else:  # an axis-aligned wall made diagonal: clip with the axis rules
                    axis, _, lo, hi, rect = _wall(t.start, t.end, t.thickness)
                    clipped, layer, ok = _clip(segs, t, tol)
                    poly = Polygon(_quad(fr, 0, fr.length, -t.thickness / 2, t.thickness / 2))
                    if ok:
                        segs = _drop_across(clipped, axis, rect, tol)
                if not ok:
                    issues.append(_missing(op, "the wall"))
                    continue
                box = poly.buffer(tol)
                on_wall = [m for m in mks if box.contains(Point(centre(m)))]
                mks = [m for m in mks if m not in on_wall]
                if op.op == "remove_wall":
                    segs = _rejoin(segs, t, tol)
                    issues += [_gone(op, m, "it was in the removed wall") for m in on_wall]
                    continue
                new = _Frame(op.start, op.end)
                h = op.thickness / 2
                faces = _faces_any(op.id, layer, op.start, op.end, op.thickness)
                segs = _follow(segs, op, faces, layer, settings)
                for m in on_wall:  # openings travel with their wall
                    a, b = _marker_span(m, fr)
                    if abs(new.length - fr.length) > tol:  # a length change: the opening keeps its place in the plan
                        pa, pb = (new.to(fr.at(x, 0)) for x in (a, b))
                        if abs(pa[1]) > tol or abs(pb[1]) > tol:
                            issues.append(_gone(op, m, "it no longer fits the edited wall"))
                            continue
                        a, b = pa[0], pb[0]
                    if a < -tol or b > new.length + tol:
                        issues.append(_gone(op, m, "it no longer fits the edited wall"))
                        continue
                    mks.append(replace(_marker_at(m.kind, m.ref, new, a, b, -h, h, m.inferred, m.pane), guessed=m.guessed,
                                       placed=m.placed))
            elif op.op == "add_opening":
                w = op.wall
                if not _clip_diag(segs, w, tol)[2]:
                    issues.append(_missing(op, "the wall the opening goes in"))
                    continue
                fr, half = _Frame(w.start, w.end), w.thickness / 2
                a, b = sorted(fr.to(p)[0] for p in (op.start, op.end))
                layer = settings.window_layer if op.kind == "window" else settings.door_layer
                mks.append(_marker_at(op.kind, SourceRef(format="edit", layer=layer, entity_handle=op.id), fr, a, b, -half, half))
            else:  # remove_opening / set_opening
                t = op.target
                m = marker_of(t)
                if m is None:
                    issues.append(_missing(op, "the opening"))
                    continue
                fr = _Frame(t.start, t.end)
                pts = m.quad or ((m.rect[0], m.rect[1]), (m.rect[2], m.rect[1]), (m.rect[2], m.rect[3]), (m.rect[0], m.rect[3]))
                lo, hi = _marker_span(m, fr)
                vs = [fr.to(p)[1] for p in pts]
                v0, v1 = min(vs), max(vs)
                layer = next((x.layer for x in segs if x.layer in settings.wall_layers), wall_layer)
                segs = _close_gap_diag(
                    _drop_across_diag(segs, Polygon(_quad(fr, lo, hi, v0, v1)), fr, v1 - v0, tol),
                    fr, lo, hi, (v0, v1), layer, op.id, tol)
                mks.remove(m)
                if op.op == "set_opening":
                    a, b = sorted(fr.to(p)[0] for p in (op.start, op.end))
                    mks.append(_marker_at(op.kind, SourceRef(format="edit", layer=m.ref.layer, entity_handle=op.id), fr, a, b, v0, v1, pane=m.pane,
                                          placed=m.placed))
            continue
        if op.op in ("remove_wall", "set_wall"):
            t = op.target
            axis, _, lo, hi, rect = _wall(t.start, t.end, t.thickness)
            clipped, layer, ok = _clip(segs, t, tol)
            if not ok:
                issues.append(_missing(op, "the wall"))
                continue
            segs = _drop_across(clipped, axis, rect, tol)
            on_wall = _markers_in(mks, rect, tol)
            mks = [m for m in mks if m not in on_wall]
            if op.op == "remove_wall":
                segs = _rejoin(segs, t, tol)
                issues += [_gone(op, m, "it was in the removed wall") for m in on_wall]
                continue
            n_axis, _, n_lo, n_hi, n_rect = _wall(op.start, op.end, op.thickness)
            segs = _follow(segs, op, faces_of(op.id, layer, op.start, op.end, op.thickness), layer, settings)
            for m in on_wall:  # openings travel with their wall
                m_lo, m_hi = (m.rect[0], m.rect[2]) if axis == "h" else (m.rect[1], m.rect[3])
                shift = n_lo - lo if abs((n_hi - n_lo) - (hi - lo)) <= tol else 0.0
                if n_axis != axis or m_lo + shift < n_lo - tol or m_hi + shift > n_hi + tol:
                    issues.append(_gone(op, m, "it no longer fits the edited wall"))
                    continue
                a, b = m_lo + shift, m_hi + shift
                moved = (a, n_rect[1], b, n_rect[3]) if n_axis == "h" else (n_rect[0], a, n_rect[2], b)
                mks.append(replace(m, rect=moved, quad=None))
        elif op.op == "add_wall":
            segs += (faces_of if _axis(op.start, op.end, tol) else _faces_any)(op.id, wall_layer, op.start, op.end, op.thickness)
        elif op.op == "add_opening":
            w = op.wall
            axis, c, _, _, _ = _wall(w.start, w.end, w.thickness)
            if not _clip(segs, w, tol)[2]:  # only to find its faces; nothing is kept
                issues.append(_missing(op, "the wall the opening goes in"))
                continue
            i = 0 if axis == "h" else 1
            a, b = sorted((op.start[i], op.end[i]))
            half = w.thickness / 2
            rect = (a, c - half, b, c + half) if axis == "h" else (c - half, a, c + half, b)
            layer = settings.window_layer if op.kind == "window" else settings.door_layer
            mks.append(Marker(op.kind, SourceRef(format="edit", layer=layer, entity_handle=op.id), rect))
        elif op.op in ("remove_opening", "set_opening"):
            t = op.target
            m = marker_of(t)
            if m is None:
                issues.append(_missing(op, "the opening"))
                continue
            axis = _axis(t.start, t.end, tol)
            lo, hi = (m.rect[0], m.rect[2]) if axis == "h" else (m.rect[1], m.rect[3])
            faces = (m.rect[1], m.rect[3]) if axis == "h" else (m.rect[0], m.rect[2])
            layer = next((s.layer for s in segs if s.layer in settings.wall_layers), wall_layer)
            segs = _close_gap(_drop_across(segs, axis, m.rect, tol), axis, lo, hi, faces, layer, op.id, tol)
            mks.remove(m)
            if op.op == "set_opening":
                i = 0 if axis == "h" else 1
                a, b = sorted((op.start[i], op.end[i]))
                rect = (a, faces[0], b, faces[1]) if axis == "h" else (faces[0], a, faces[1], b)
                mks.append(Marker(op.kind, SourceRef(format="edit", layer=m.ref.layer, entity_handle=op.id), rect, pane=m.pane, placed=m.placed))
    return segs, mks, issues


def user_swing(op, span: tuple[Pt, Pt], settings: Settings = DEFAULTS) -> Swing:
    """The swing an edit sets on the opening it made (`span` = the built opening's span, start -> end). The op's hinge
    and side are read against the op's own start -> end (a drag can run either way), so a reversed op is mapped."""
    return swing_on(span, (op.start, op.end), op.swing.hinge, op.swing.side, op.swing.second_leaf, "user_provided", _ref(op.id), settings)


def swing_on(span: tuple[Pt, Pt], run: tuple[Pt, Pt], hinge: str, side: str, second: float | None, provenance: str,
             source: SourceRef, settings: Settings = DEFAULTS) -> Swing:
    """The swing of the opening over `span`, from a hinge and a side that are said against the direction of `run`."""
    (sx, sy), (ex, ey) = span
    if (run[1][0] - run[0][0]) * (ex - sx) + (run[1][1] - run[0][1]) * (ey - sy) < 0:
        hinge = {"start": "end", "end": "start"}[hinge]
        side = {"left": "right", "right": "left"}[side]
    sign = 1 if side == "left" else -1
    lx, ly = -(ey - sy) * sign, (ex - sx) * sign  # the side's direction, perpendicular to the span
    toward = None
    if _axis(span[0], span[1], settings.edit_match_tolerance_mm):  # axis host: the enum names the side
        toward = f"{'+' if lx + ly > 0 else '-'}{'x' if abs(lx) > abs(ly) else 'y'}"
    return Swing(
        hinge=hinge, opens_toward=toward, side=None if toward else side, second_leaf=second, provenance=provenance, source=source,
    )


def opening_dimensions(ops: Sequence, settings: Settings = DEFAULTS) -> dict[str, tuple[float | None, float | None, bool, bool]]:
    """Per edited opening (its marker handle = the op id): the height and sill the user gave, if any, and whether
    its width and its offset really changed against the snapshot the edit started from (a new opening: both)."""
    tol = settings.edit_match_tolerance_mm
    out = {}
    for o in ops:
        if o.op == "add_opening":
            out[o.id] = (o.height, o.sill_height, True, True)
        elif o.op == "set_opening":
            if _axis(o.start, o.end, tol) is None:  # turned: the span's own length, and where its lower-y end lies
                lo = lambda a, b: min((a, b), key=lambda p: (p[1], p[0]))
                width = abs(math.dist(o.start, o.end) - math.dist(o.target.start, o.target.end)) > tol
                moved = math.dist(lo(o.start, o.end), lo(o.target.start, o.target.end)) > tol
                out[o.id] = (o.height, o.sill_height, width, moved)
                continue
            i = 0 if _axis(o.start, o.end, tol) == "h" else 1
            new, old = sorted((o.start[i], o.end[i])), sorted((o.target.start[i], o.target.end[i]))
            out[o.id] = (o.height, o.sill_height, abs((new[1] - new[0]) - (old[1] - old[0])) > tol, abs(new[0] - old[0]) > tol)
    return out


def modified_thickness(ops: Sequence, settings: Settings = DEFAULTS) -> set[str]:
    """Ids of the edits that give a wall a thickness the user chose (a new wall, or a changed thickness)."""
    tol = settings.edit_match_tolerance_mm
    return {o.id for o in ops if (o.op == "add_wall" and not o.note) or (o.op == "set_wall" and abs(o.thickness - o.target.thickness) > tol)}


def apply_room_edits(rooms: list[Room], ops: Sequence) -> tuple[list[Room], list[Issue]]:
    """Rename the room containing the point. Applied after rooms are found."""
    out, issues = list(rooms), []
    for op in (o for o in ops if o.op == "rename_room"):
        i = next((i for i, r in enumerate(out) if Polygon(r.polygon, r.holes).contains(Point(op.point))), None)
        if i is None:
            issues.append(_missing(op, "a room at that point"))
            continue
        out[i] = out[i].model_copy(update={"name": op.name, "name_source": "user_modified"})
    return out, issues


PICTURE_AUTO_NOTE = "built automatically from picture"  # the note on every wall of "read the picture and build"; the web app sends the same text


def auto_read_issue(ops: Sequence, ref_cap: int = 20) -> list[Issue]:
    """One warning when walls came from an automatic picture read and no edit follows it: a later saved edit = reviewed."""
    auto = [i for i, o in enumerate(ops) if o.op == "add_wall" and o.note == PICTURE_AUTO_NOTE]
    ids = [ops[i].id for i in auto]
    if not ids or auto[-1] != len(ops) - 1:
        return []
    more = f"; first {ref_cap} listed" if len(ids) > ref_cap else ""
    return [Issue(code="picture_auto_read", severity="warning", sources=[_ref(i) for i in ids[:ref_cap]],
                  message=f"{len(ids)} wall(s) were read from the picture automatically, with low confidence: "
                  f"check them in the plan editor{more}")]


def confirmed_walls(ops: Sequence) -> set[str]:
    """Ids of the new walls the user confirmed from a picture suggestion (thickness stays `user_provided`)."""
    return {o.id for o in ops if o.op == "add_wall" and o.note}
