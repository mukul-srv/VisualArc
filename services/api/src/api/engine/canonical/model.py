"""Canonical building model: the contract between adapters and geometry.

Units: millimetres. Coordinates: plan X/Y, right-handed (ADR-001).
Every important value is a `Measured` carrying its provenance.
"""

import itertools
import json
import math
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from api.engine.geom import axis_of
from api.engine.settings import DEFAULTS

# Vertical convention (0.8.0; ADR-001 addendum). A floor's `elevation` is the UNDERSIDE of its floor slab,
# the structural base: the grid/ground of a single-storey building. The slab fills base .. base + slab
# thickness inside the walls, so the FINISHED FLOOR (what you walk on, floor boundary, stair and ramp
# starts, column bases, balcony tops) is `elevation + slab thickness`. Walls start at the base, beside
# the slab, and rise to finished floor + wall height. Wall, ceiling, window-sill, lintel and railing
# heights are measured from the finished floor; the ceiling plane is finished floor + ceiling height;
# the roof sits on the wall tops. A floor without a slab (no floor boundary or no slab thickness) has
# its finished floor at `elevation`. The STOREY is the ceiling height: the next floor's slab underside
# is the ceiling plane and its finished floor is ceiling plane + slab, which is what a stair rises (ceiling
# height + slab thickness). Wall height may differ (walls above the ceiling form a void under the roof):
# stairs and the next floor still follow the ceiling, and `walls_above_ceiling` says so when either
# was given. Floor-to-floor stacking: elevations step by the floor-to-floor value.
# 0.7.1 (a slab per building part) was dropped again: a slab per floor boundary, as in 0.7.0; the
# optional Slab.boundary_ids of 0.7.1 stay readable; Slab.holes is empty except over a floor's own stair (0.16.0).
# 0.9.0: a floor boundary carries its provenance (`source_extracted` = drawn on the floor layer, `inferred` =
# derived from the closed outer wall perimeter when the drawing has no floor outline). Older files read as drawn.
# 0.10.0: user edits (Section D). Provenance gains `user_modified` (a value or name the user changed in the
# editor) and SourceRef.format gains "edit" (entity_handle = the edit op's id). Older files read unchanged.
# 0.11.0: IFC import. SourceRef.format gains "ifc" (layer = the IFC class, entity_handle = the GlobalId). Older files read unchanged.
# 0.12.0: Issue.suggestions (concrete, never auto-applied fixes: units, layer role, gap close, confirm an inferred element). Older files read unchanged.
# 0.13.0: diagonal walls. An Opening span may run along a diagonal host (it runs the way the host does); everything else is
# unchanged (a Wall centreline was always any line). Older files read unchanged.
# 0.14.0: roofs. Roof.kind/requested gain "shed"; a pitched roof records its verge overhang, sheet thickness,
# ridge direction (any angle) or shed rise direction, and a flat roof its parapet height. `overhang` is the eave
# beyond the wall line and `ridge_height` the rise of the underside at the highest point above the wall tops.
# Older files read unchanged.
# 0.15.0: terrace roofs. Roof.kind/requested gain "terrace" (a flat deck, kerb and railing); a terrace records its
# railing height, the stair that reaches it (`access`, drawn or inferred), the stairwell opening in the deck and the
# doorway gap in the kerb and railing. Stair.roof_id marks an inferred outside stair that only serves a roof.
# Older files read unchanged.
# 0.16.0: stairwell openings. Ceiling.holes: the ceiling is open over each stair of its floor (footprint plus
# `Settings.stairwell_clearance_mm`), as are the slab and floor boundary of a floor over its own stair.
# 0.18.0: door swings on diagonal hosts. Swing.opens_toward is optional and Swing gains `side` ("left"/"right" of
# the span direction start -> end, y up): exactly one of the two is set (axis doors keep opens_toward). Swing also
# gains `provenance` (source_extracted = the arc; user_provided = set in an edit). Older files read unchanged.
# 0.19.0: Project.check, how far the model is verified against its drawing, and the drawing-to-model transform of
# each floor. Absent reads as "not checked". Older files read unchanged.
# 0.20.0: Opening.kind gains "opening", an open passage: a hole down to the floor with no swing and no detail. Older
# files read unchanged.
# 0.21.0: turned flights and other column outlines. Stair and Ramp gain `turn` (degrees): `direction` is then read in the
# flight's own frame, which stands turned by that much in the plan. Column.shape gains "polygon" (a closed outline that
# is no rectangle). Older files read unchanged.
# 0.22.0: double doors. Swing gains `second_leaf`: the share of the width taken by a second leaf hung at the other end
# (`hinge` is then the wider leaf's). Absent = one leaf. Older files read unchanged.
# 0.23.0: house styles. Roof gains `covering` (what it is covered with, from the house style), `holes` (open to the sky)
# and `cabin` (the room over a stair that comes up through a flat roof); a flat roof can have `access` and
# `deck_opening` too. Floor gains `sunshade`. Absent = none. Older files read unchanged.
# 0.24.0: named outdoor areas. Balcony gains `name` (its label in the drawing) and `covered` (the label says it has a
# roof) and `canopy` (the light roof over it). Absent = no name, not known to be covered, no roof. Older files read unchanged.
SCHEMA_VERSION = "0.24.0"

Provenance = Literal["source_extracted", "user_provided", "defaulted", "inferred", "user_modified"]
Point2 = tuple[float, float]


class _Model(BaseModel):
    # forbid unknown keys so schema drift fails loudly instead of being dropped
    model_config = ConfigDict(frozen=True, extra="forbid")


class Measured(_Model):
    value: float = Field(allow_inf_nan=False)
    unit: Literal["mm"] = "mm"
    source: Provenance


class SourceRef(_Model):
    format: Literal["dxf", "edit", "ifc"] = "dxf"
    layer: str
    entity_handle: str


class Suggestion(_Model):
    """A fix the engine derived. Shown to the user, who confirms it through the existing control
    (units choice, layer mapping, scale); never applied by the engine."""
    kind: Literal["units", "layer_role", "gap_close", "confirm_inferred", "scale"]
    value: str  # units: mm|cm|m|in|ft; layer_role: door|window|stair|wall...; gap_close: the gap in mm; confirm_inferred: the element kind; scale: N of 1:N
    label: str  # plain-language fix, e.g. "choose units mm (scale x0.001)"


class Issue(_Model):
    code: str
    severity: Literal["blocking", "warning"]
    message: str
    sources: list[SourceRef] = []
    suggestions: list[Suggestion] = []


class LineGeometry(_Model):
    kind: Literal["line"] = "line"
    start: Point2
    end: Point2


def _axis(line: LineGeometry) -> int | None:
    """0 if the line runs along x, 1 if along y, None if skewed or degenerate."""
    return axis_of(line.start, line.end, DEFAULTS.tolerance_mm)


class Wall(_Model):
    id: str
    type: Literal["wall"] = "wall"
    centreline: LineGeometry
    thickness: Measured
    height: Measured | None  # None until supplied; missing height is a blocking issue
    sources: list[SourceRef]  # paired-line walls keep both boundary handles
    # None only when the role layers of its lines conflict (blocking issue)
    role: Literal["exterior", "interior"] | None = None
    role_source: Literal["source_extracted", "inferred"] | None = None

    @model_validator(mode="after")
    def _check_role(self) -> "Wall":
        if (self.role is None) != (self.role_source is None):
            raise ValueError(f"{self.id}: role and role_source go together")
        return self


class Junction(_Model):
    """Corner/T fill between paired-line walls; not drawn as such in the source."""

    id: str
    type: Literal["junction"] = "junction"
    polygon: list[Point2]  # closed ring, first point not repeated
    source: Literal["inferred"] = "inferred"
    wall_ids: list[str]  # walls it touches; height comes from these


class FloorBoundary(_Model):
    id: str
    type: Literal["floor_boundary"] = "floor_boundary"
    polygon: list[Point2]  # closed ring, first point not repeated
    sources: list[SourceRef]  # the polyline drawn; for an inferred boundary, the walls around it
    source: Literal["source_extracted", "inferred"] = "source_extracted"
    holes: list[list[Point2]] = []  # stairwell openings: no walkable floor over a stair arriving here


class Param(_Model):
    """One project parameter (engine/parameters.py) with its provenance: `user_provided`
    (the user's value) or `defaulted` (the building-type preset's)."""

    value: float | str
    unit: Literal["mm", "deg", "none"]
    source: Provenance

    @field_validator("value")
    @classmethod
    def _finite(cls, v):
        if isinstance(v, float) and not math.isfinite(v):
            raise ValueError("value must be a finite number")
        return v


class Area(_Model):
    value: float = Field(allow_inf_nan=False)
    unit: Literal["mm2"] = "mm2"
    source: Provenance


class Room(_Model):
    """Closed region enclosed by walls (inner faces). Name: the label inside it, else "Room N"."""

    id: str
    type: Literal["room"] = "room"
    name: str
    name_source: Provenance  # source_extracted (a drawing label) or defaulted ("Room N")
    polygon: list[Point2]
    holes: list[list[Point2]] = []  # free-standing wall pieces inside; `area` excludes them
    area: Area  # derived from the walls, so inferred
    label_sources: list[SourceRef] = []  # every label inside, reading order; the first names it

    @model_validator(mode="after")
    def _check(self) -> "Room":
        if self.area.value <= 0:
            raise ValueError(f"{self.id}: room area must be > 0")
        return self


class Slab(_Model):
    """Floor slab of one floor boundary: from the floor's `elevation` (structural base) up by
    `thickness`, whose top is the finished floor. The walls start at the same base beside it."""

    id: str
    type: Literal["slab"] = "slab"
    boundary_id: str | None = None  # the floor boundary it lies under
    boundary_ids: list[str] = []  # every floor boundary inside it (its top face is theirs)
    polygon: list[Point2]  # the floor boundary's ring
    holes: list[list[Point2]] = []  # stairwell openings (0.16.0); 0.7.1 had them too
    thickness: Measured
    sources: list[SourceRef]  # the boundary's sources

    @model_validator(mode="after")
    def _check(self) -> "Slab":
        if self.thickness.value <= 0:
            raise ValueError(f"{self.id}: slab thickness must be > 0 mm")
        return self


class Column(_Model):
    """Column from a closed outline (at any angle) or a circle on the column layer, extruded
    from the floor elevation to the ceiling-height parameter."""

    id: str
    type: Literal["column"] = "column"
    shape: Literal["rect", "polygon", "circle"]
    polygon: list[Point2] | None = None  # rect: the 4 corners; polygon: the outline (L, hexagon...)
    centre: Point2 | None = None  # circle
    radius: Measured | None = None  # circle
    height: Measured | None  # ceiling height (None only when that is missing: blocking)
    sources: list[SourceRef] = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> "Column":
        outline = self.shape != "circle"
        own = (self.polygon,) if outline else (self.centre, self.radius)
        other = (self.centre, self.radius) if outline else (self.polygon,)
        if any(v is None for v in own) or any(v is not None for v in other):
            raise ValueError(f"{self.id}: {self.shape} column needs exactly its own footprint fields")
        if self.radius is not None and self.radius.value <= 0:
            raise ValueError(f"{self.id}: radius must be > 0 mm")
        return self


class Canopy(_Model):
    """Light roof over a covered veranda or terrace: a sheet over `polygon` that falls at `pitch` towards `fall_deg` (plan
    direction, degrees from +x). `top` is its highest point above the finished floor. Assumed: no plan draws it."""

    polygon: list[Point2]
    top: Measured
    thickness: Measured
    pitch: Param
    fall_deg: float
    covering: Literal["tile", "shingle", "metal", "slate", "membrane", "mosaic"] | None = None  # None: a plain slab
    posts: list[list[Point2]] = []  # assumed ones; where the drawing has posts, those are columns


class Balcony(_Model):
    """Balcony or terrace: a slab outside the walls with a railing on its free edges.
    The drawing does not say which of the two it is, so no distinction is made."""

    id: str
    type: Literal["balcony"] = "balcony"
    name: str | None = None  # a veranda, terrace or porch that the drawing names
    covered: bool = False  # its name says that it has a roof
    canopy: Canopy | None = None
    polygon: list[Point2]
    thickness: Measured | None = None  # slab thickness; None = drawn as a flat surface
    railing_height: Measured | None = None  # None: no railing built (value missing)
    railing_thickness: Measured | None = None
    railings: list[LineGeometry] = []  # outline edges not shared with the building walls
    sources: list[SourceRef] = Field(min_length=1)


Direction = Literal["+x", "-x", "+y", "-y"]


class Stair(_Model):
    """Straight flight from a rectangle on the stair layer. `direction` (towards the top) comes
    from the arrow line; without it (or without the heights) nothing is built and an issue says
    why. Steps are solid blocks: `riser_count` risers of `riser_height`, `riser_count - 1`
    treads of `tread_depth` (the top riser meets the floor above). A flight at an angle has a `turn`:
    turned back by it about the origin, `polygon` is axis-aligned and `direction` holds."""

    id: str
    type: Literal["stair"] = "stair"
    polygon: list[Point2]  # the 4 corners of the drawn flight
    direction: Direction | None = None
    turn: float = Field(0.0, allow_inf_nan=False)  # degrees, counterclockwise
    total_rise: Measured | None = None  # ceiling height + slab thickness: up to the next finished floor (inferred)
    rise_param: Measured | None = None  # target riser height used to count the steps
    run_param: Measured | None = None  # nominal tread depth, compared with the drawing
    riser_count: int | None = None
    riser_height: Measured | None = None  # total_rise / riser_count (inferred)
    tread_depth: Measured | None = None  # drawn length / (riser_count - 1) (inferred)
    sources: list[SourceRef] = Field(min_length=1)  # outline first, then the arrow
    roof_id: str | None = None  # an inferred outside stair that only serves this terrace roof

    @model_validator(mode="after")
    def _check(self) -> "Stair":
        steps = (self.riser_count, self.riser_height, self.tread_depth)
        if any(v is None for v in steps) and any(v is not None for v in steps):
            raise ValueError(f"{self.id}: step fields go together")
        if self.riser_count is not None and self.direction is None:
            raise ValueError(f"{self.id}: steps need a direction")
        if self.riser_count is not None and self.riser_count < 2:
            raise ValueError(f"{self.id}: a stair needs at least 2 risers")
        return self


class Ramp(_Model):
    """Inclined slab over a rectangle on the ramp layer, rising `rise` towards `direction` (`turn` as for a Stair)."""

    id: str
    type: Literal["ramp"] = "ramp"
    polygon: list[Point2]
    direction: Direction | None = None
    turn: float = Field(0.0, allow_inf_nan=False)
    rise: Measured | None = None  # ceiling height + slab thickness (inferred)
    thickness: Measured | None = None  # slab thickness parameter
    slope: float | None = None  # rise / drawn length, unitless
    sources: list[SourceRef] = Field(min_length=1)


class StairCabin(_Model):
    """The room over the head of a stair that comes up through a flat roof (mumty). Inferred, never drawn."""

    polygon: list[Point2]  # outside of its walls
    inside: list[Point2]
    door: list[Point2]  # the doorway, through one wall
    door_height: Measured
    height: Measured  # wall height above the deck
    roof_thickness: Measured


class Roof(_Model):
    """Roof over one building outline. `kind` is what was built, `requested` what the parameters asked
    for (they differ when the outline cannot take it, with an issue). `polygon` is the wall outline (a drawn
    roof-plan outline is shrunk by its clearance to the walls, which becomes the overhang). Flat: a slab on the wall tops with a parapet. Pitched (gable, hip,
    shed): a thin sheet whose underside passes through the wall tops and rises at `pitch`; it extends
    `overhang` (eaves) and `verge_overhang` (sloped edges) beyond the outline. `ridge_height` is the rise of the underside at the highest
    point above the wall tops (gable: half the span x tan pitch)."""

    id: str
    type: Literal["roof"] = "roof"
    kind: Literal["flat", "gable", "hip", "shed", "terrace"]
    requested: Literal["flat", "gable", "hip", "shed", "terrace"]
    polygon: list[Point2]
    outline_source: Literal["roof_layer", "walls"]
    base_elevation: Measured | None = None  # floor elevation + wall height (inferred); None: no walls
    thickness: Measured | None = None  # flat roofs
    parapet_height: Measured | None = None  # flat roofs: parapet top above the slab top, 0 = none
    overhang: Measured | None = None  # pitched roofs: eaves
    verge_overhang: Measured | None = None  # pitched roofs; absent = same as `overhang`
    edge_thickness: Measured | None = None  # pitched roofs: sheet thickness = fascia height
    pitch: Param | None = None  # pitched roofs, degrees
    ridge_axis: Literal["x", "y"] | None = None  # gable: the ridge runs along it (None: neither axis)
    ridge_deg: float | None = None  # gable: ridge direction in the plan, degrees from +x
    rise_deg: float | None = None  # shed: plan direction the roof rises towards, degrees from +x
    ridge_height: Measured | None = None  # pitched roofs (inferred)
    covering: Literal["tile", "shingle", "metal", "slate", "membrane", "mosaic"] | None = None  # assumed (house style)
    holes: list[list[Point2]] = []  # flat roofs: courtyards, open to the sky
    cabin: StairCabin | None = None  # flat roofs: over the head of a drawn stair (`access`, `deck_opening`)
    type_param: Param | None = None  # the roof_type parameter with its provenance
    sources: list[SourceRef] = []  # roof-plan outline; empty when taken from the walls
    # terrace only: a flat deck whose kerb carries a railing on every open edge
    railing_height: Measured | None = None  # railing top above the deck
    access: Stair | None = None  # the stair that reaches the deck (drawn, or inferred outside the walls); None = none fits
    access_kind: Literal["drawn", "inferred"] | None = None
    deck_opening: list[Point2] | None = None  # stairwell cut from the deck over a drawn stair
    gap: list[Point2] | None = None  # doorway: the kerb and railing are open inside this rectangle


FLAT_ROOFS = ("flat", "terrace")  # roof kinds built as a deck on the wall tops


class Ceiling(_Model):
    """Slab at floor elevation + user ceiling height, one per floor boundary."""

    id: str
    type: Literal["ceiling"] = "ceiling"
    polygon: list[Point2]  # same ring as its boundary (a stairwell that reaches the edge is cut out of it)
    holes: list[list[Point2]] = []  # stairwell openings inside the ring
    # derived sum (floor elevation + ceiling height): never source_extracted
    elevation: Measured
    height: Measured | None = None  # the ceiling-height parameter it was built from
    sources: list[SourceRef]  # the boundary's sources


# shortcut: model invariants use DEFAULTS.tolerance_mm, not a caller's Settings;
# pass it via validation context if tolerance ever becomes per-run.
class Swing(_Model):
    """Door swing read from the drawn arc or open leaf; the leaf is modelled closed."""

    hinge: Literal["start", "end"]  # the span end the (wider) leaf hangs at (start = lower coordinate)
    opens_toward: Literal["+x", "-x", "+y", "-y"] | None = None  # plan direction the leaf swings to (axis hosts)
    side: Literal["left", "right"] | None = None  # diagonal hosts: left/right of the span start -> end, y up
    second_leaf: float | None = Field(default=None, gt=0, le=0.5)  # double door: the other leaf's share of the width
    provenance: Literal["source_extracted", "user_provided"] = "source_extracted"
    source: SourceRef  # the arc or leaf, or the edit that set it

    @model_validator(mode="after")
    def _one_side(self) -> "Swing":
        if (self.opens_toward is None) == (self.side is None):
            raise ValueError("a swing has exactly one of opens_toward (axis host) and side (diagonal host)")
        return self


class OpeningDetail(_Model):
    """Medium detail (frame + one panel), all nominal Settings values, never read from the drawing.
    Frame: `frame_width` wide around the opening (jambs + head; a window also a sill), full wall
    depth. Panel: a door leaf or window glass box, `panel_thickness` thick, centred in the wall."""

    frame_width: Measured
    panel: Literal["leaf", "glass"]
    panel_thickness: Measured

    @model_validator(mode="after")
    def _check(self) -> "OpeningDetail":
        if self.frame_width.value <= 0 or self.panel_thickness.value <= 0:
            raise ValueError("frame width and panel thickness must be > 0 mm")
        return self


class Opening(_Model):
    """Door, window or open passage in a host wall (ADR-002 Option B)."""

    id: str  # "opening-001", sorted by (span.start y, x)
    type: Literal["opening"] = "opening"
    kind: Literal["door", "window", "opening"]  # from the marker's layer; "opening" = nothing is drawn in the gap
    wall_id: str  # merged host wall on the same Floor
    span: LineGeometry  # on host centreline, start = lower coordinate
    offset: Measured  # host.centreline.start -> span.start
    width: Measured  # == |span|
    height: Measured
    sill_height: Measured  # above floor elevation
    sources: list[SourceRef] = Field(min_length=1)  # marker first, then jamb lines
    swing: Swing | None = None  # doors only; None = no arc symbol found (never guessed)
    detail: OpeningDetail | None = None  # None = open passage, or too small for frame + panel

    @model_validator(mode="after")
    def _check(self) -> "Opening":
        if self.width.value <= 0 or self.height.value <= 0:
            raise ValueError(f"{self.id}: width and height must be > 0 mm")
        if self.sill_height.value < 0 or self.offset.value < 0:
            raise ValueError(f"{self.id}: sill_height and offset must be >= 0 mm")
        if self.kind == "opening" and (self.swing or self.detail):
            raise ValueError(f"{self.id}: an open passage has no swing, frame or panel")
        axis = _axis(self.span)
        length = math.dist(self.span.start, self.span.end)
        if axis is not None:
            if self.span.end[axis] < self.span.start[axis]:
                raise ValueError(f"{self.id}: span must start at the lower coordinate")
        elif length <= DEFAULTS.tolerance_mm:
            raise ValueError(f"{self.id}: span must be non-degenerate")
        if abs(self.width.value - length) > DEFAULTS.tolerance_mm:
            raise ValueError(
                f"{self.id}: width {self.width.value} != span length {length}"
            )
        return self


class PlanOffset(_Model):
    """Translation applied when a floor was split out of a consolidated drawing:
    plan = source - offset. Pure translation, so no dimension changes."""

    x: float
    y: float
    unit: Literal["mm"] = "mm"
    source: Provenance


class Floor(_Model):
    id: str
    name: str
    elevation: Measured  # underside of the floor slab (see the vertical convention at the top)
    ceiling_height: Measured | None = None  # None -> blocking when walls exist
    walls: list[Wall] = []
    junctions: list[Junction] = []
    boundaries: list[FloorBoundary] = []
    openings: list[Opening] = []
    ceilings: list[Ceiling] = []
    slabs: list[Slab] = []
    rooms: list[Room] = []
    columns: list[Column] = []
    balconies: list[Balcony] = []
    stairs: list[Stair] = []
    roofs: list[Roof] = []
    ramps: list[Ramp] = []
    sunshade: Measured | None = None  # depth of the shade over exterior windows; None = none (house style)
    plan_offset: PlanOffset | None = None  # None = plan coordinates are the source's

    @property
    def finished_level_mm(self) -> float:
        """Top of the floor slab: what is walked on; elevation itself when there is no slab."""
        return self.elevation.value + max((s.thickness.value for s in self.slabs), default=0.0)

    @model_validator(mode="after")
    def _check_ceiling(self) -> "Floor":
        if self.ceiling_height is not None and self.ceiling_height.value <= 0:
            raise ValueError(f"{self.id}: ceiling height must be > 0 mm")
        return self

    @model_validator(mode="after")
    def _check_openings(self) -> "Floor":
        tol = DEFAULTS.tolerance_mm
        ids = [o.id for o in self.openings]
        if len(set(ids)) != len(ids):
            raise ValueError(f"{self.id}: duplicate opening ids")
        walls = {w.id: w for w in self.walls}
        runs: dict[str, list[tuple[float, float, str]]] = {}
        for o in self.openings:
            w = walls.get(o.wall_id)
            if w is None:
                raise ValueError(f"{o.id}: wall {o.wall_id!r} is not on {self.id}")
            c, axis = w.centreline, _axis(o.span)
            if _axis(c) is None:  # diagonal host: the span runs the way its wall does, on the centreline, between its ends
                length = math.dist(c.start, c.end)
                dx, dy = (c.end[0] - c.start[0]) / length, (c.end[1] - c.start[1]) / length
                rel = [(p[0] - c.start[0], p[1] - c.start[1]) for p in (o.span.start, o.span.end)]
                along = [r[0] * dx + r[1] * dy for r in rel]
                if any(abs(-r[0] * dy + r[1] * dx) > 1e-4 for r in rel) or along[0] < -1e-4 or along[1] > length + 1e-4 or along[1] <= along[0]:
                    raise ValueError(f"{o.id}: span is not within {w.id}'s centreline")
                span_run = (along[0], along[1])
            else:
                off = 1 - axis
                lo, hi = sorted((c.start[axis], c.end[axis]))
                if (
                    _axis(c) != axis
                    or abs(o.span.start[off] - c.start[off]) > tol
                    or abs(o.span.end[off] - c.start[off]) > tol
                    or o.span.start[axis] < lo - tol
                    or o.span.end[axis] > hi + tol
                ):
                    raise ValueError(f"{o.id}: span is not within {w.id}'s centreline")
                span_run = (o.span.start[axis], o.span.end[axis])
            if abs(o.offset.value - math.dist(c.start, o.span.start)) > tol:
                raise ValueError(f"{o.id}: offset != distance from {w.id} start")
            top = o.sill_height.value + o.height.value
            if w.height is not None and top > w.height.value + tol:
                raise ValueError(f"{o.id}: sill + height exceeds {w.id} height")
            runs.setdefault(w.id, []).append((*span_run, o.id))
        for spans in runs.values():
            spans.sort()
            for (_, hi, a), (lo, _, b) in itertools.pairwise(spans):
                if lo < hi - tol:
                    raise ValueError(f"{a} and {b} overlap along their host wall")
        return self


class Building(_Model):
    id: str
    floors: list[Floor] = []


class CheckFinding(_Model):
    code: str
    message: str
    floor_id: str
    position: Point2 | None = None  # model mm
    sources: list[SourceRef] = []


class CheckFloor(_Model):
    """Drawing to model, per floor: model mm = drawing units * scale - offset."""

    floor_id: str
    scale: float = Field(gt=0, allow_inf_nan=False)
    offset: Point2


class Check(_Model):
    """`status` is derived, never set: a stored value is ignored and computed again."""

    completed: bool = False  # every check ran to the end and had evidence to work on
    findings: list[CheckFinding] = []
    reason: str | None = None  # why not checked
    floors: list[CheckFloor] = []

    @model_validator(mode="before")
    @classmethod
    def _drop_status(cls, data):
        return {k: v for k, v in data.items() if k != "status"} if isinstance(data, dict) else data

    @model_validator(mode="after")
    def _reason_when_not_completed(self) -> "Check":
        if not self.completed and not self.reason:
            raise ValueError("a check that did not complete needs a reason")
        return self

    @computed_field
    @property
    def status(self) -> Literal["checked", "to_check", "not_checked"]:
        if not self.completed:
            return "not_checked"
        return "to_check" if self.findings else "checked"


class Project(_Model):
    schema_version: str = SCHEMA_VERSION
    id: str
    units: Literal["mm"] = "mm"
    source_file: str
    buildings: list[Building] = []
    issues: list[Issue] = []
    parameters: dict[str, Param] = {}
    check: Check | None = None  # None = not checked (no drawing check, or an older model)


class ModelTooNew(Exception):
    """The stored model was written by a newer schema than this server understands."""


def _ver(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.split("."))


def load_canonical_dict(blob: str) -> dict:
    """The stored model as plain JSON for callers that only walk it; same version gate as load_project."""
    data = json.loads(blob)
    try:
        newer = _ver(str(data.get("schema_version", SCHEMA_VERSION))) > _ver(SCHEMA_VERSION)
    except ValueError:  # unparsable version: let validation decide
        newer = False
    if newer:
        raise ModelTooNew(f"model schema {data['schema_version']} is newer than this server ({SCHEMA_VERSION})")
    return data


def load_project(blob: str) -> Project:
    """Parse a stored canonical model; ModelTooNew when its schema_version is above ours."""
    return Project.model_validate(load_canonical_dict(blob))
