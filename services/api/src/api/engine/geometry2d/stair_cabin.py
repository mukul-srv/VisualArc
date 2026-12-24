"""The cabin (mumty) over the head of a drawn stair that comes up through a flat roof.

The stair is the one a terrace would use (`terrace._drawn`): inside the deck, level with it, with landing room.
The cabin covers the flight and the landing. A wall close to the roof edge moves out to it, so no strip of deck too
narrow to use is left. The door opens to clear deck: ahead of the stair, else beside the landing.
"""

from shapely.geometry import Polygon, box

from api.engine.canonical.model import Issue, Measured, Roof, Stair, StairCabin
from api.engine.geometry2d.stairs import turned
from api.engine.geometry2d.terrace import _drawn, deck_top
from api.engine.settings import DEFAULTS, Settings

_MIN_DOOR = 600.0  # mm: a narrower doorway cannot be walked through


def plan_cabin(roof: Roof, stairs: list[Stair], z_floor: float, s: Settings = DEFAULTS) -> tuple[Roof, list[Issue]]:
    """The roof with its stair, deck opening and cabin, or unchanged with the reason. A floor without a drawn stair
    says nothing: its roof is not used."""
    top = deck_top(roof, s)
    stairs = [st for st in stairs if not st.roof_id]
    if top is None or not stairs:
        return roof, []
    wall = s.cabin_wall_mm
    deck = Polygon(roof.polygon, roof.holes)

    def skipped(why: str, st: list[Stair]) -> tuple[Roof, list[Issue]]:
        return roof, [Issue(
            code="roof_cabin_skipped", severity="warning", sources=[r for x in st for r in x.sources],
            message=f"{roof.id}: no way out to the flat roof was built: {why}")]

    if not deck.is_valid:
        return skipped("the roof outline is not a valid polygon", stairs)
    inner = deck.buffer(-wall, join_style="mitre", mitre_limit=s.roof_mitre_limit)
    st, opening, gap, _ = _drawn(roof, stairs, deck, top, z_floor, s, inner=inner)
    if st is None:
        return skipped("no drawn stair ends level with it with room to step off", stairs)
    head = Polygon(gap).centroid
    base = (1.0, 0.0) if st.direction[1] == "x" else (0.0, 1.0)
    sign = 1 if st.direction[0] == "+" else -1
    (dx, dy), = turned([(sign * base[0], sign * base[1])], st.turn)
    # the stair's own frame: x along the climb, y to its left, the head at the origin
    into = lambda pts: [((x - head.x) * dx + (y - head.y) * dy, -(x - head.x) * dy + (y - head.y) * dx) for x, y in pts]
    out = lambda pts: [(head.x + a * dx - b * dy, head.y + a * dy + b * dx) for a, b in pts]
    ring = lambda b: [(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3])]
    local = Polygon(into(roof.polygon), [into(h) for h in roof.holes])
    xs, ys = zip(*into(st.polygon), strict=True)
    room = [min(xs), min(ys), s.terrace_landing_mm, max(ys)]
    outer = [room[0] - wall, room[1] - wall, room[2] + wall, room[3] + wall]
    e, tol, wide = s.cabin_edge_mm, s.tolerance_mm, list(outer)
    for i, strip in enumerate((
        box(outer[0] - e, outer[1], outer[0], outer[3]), box(outer[0], outer[1] - e, outer[2], outer[1]),
        box(outer[2], outer[1], outer[2] + e, outer[3]), box(outer[0], outer[3], outer[2], outer[3] + e),
    )):
        beyond = strip.difference(local.buffer(tol))
        if not beyond.is_empty:  # the roof edge is this near: the wall stands on it
            near = beyond.bounds[(i + 2) % 4]
            wide[i] = max(near - tol, outer[i]) if i > 1 else min(near + tol, outer[i])
    outer = next((o for o in (wide, outer) if box(*o).within(local.buffer(2 * tol))), None)
    if outer is None:
        return skipped(f"a cabin over {st.id} does not fit inside the roof outline", [st])
    room = [outer[0] + wall, outer[1] + wall, outer[2] - wall, outer[3] - wall]
    free = local.buffer(-s.roof_parapet_thickness_mm, join_style="mitre", mitre_limit=s.roof_mitre_limit).buffer(tol)
    ahead, beside = min(s.cabin_door_w_mm, room[3] - room[1]), min(s.cabin_door_w_mm, room[2])
    my, mx, reach = (room[1] + room[3]) / 2, room[2] / 2, s.terrace_landing_mm
    door = None
    for w, hole, clear in (  # each doorway: its first side runs along the wall, inside face first
        (ahead, [(room[2], my - ahead / 2), (room[2], my + ahead / 2), (outer[2], my + ahead / 2), (outer[2], my - ahead / 2)],
         box(outer[2], my - ahead / 2, outer[2] + reach, my + ahead / 2)),
        (beside, [(mx - beside / 2, room[3]), (mx + beside / 2, room[3]), (mx + beside / 2, outer[3]), (mx - beside / 2, outer[3])],
         box(mx - beside / 2, outer[3], mx + beside / 2, outer[3] + reach)),
        (beside, [(mx - beside / 2, room[1]), (mx + beside / 2, room[1]), (mx + beside / 2, outer[1]), (mx - beside / 2, outer[1])],
         box(mx - beside / 2, outer[1] - reach, mx + beside / 2, outer[1])),
    ):
        if w >= _MIN_DOOR and clear.within(free):
            door = hole
            break
    if door is None:
        return skipped(f"there is no clear roof beside the head of {st.id} for a door", [st])
    given = lambda v: Measured(value=v, source="defaulted")
    cabin = StairCabin(
        polygon=out(ring(outer)), inside=out(ring(room)), door=out(door), door_height=given(s.cabin_door_h_mm),
        height=given(s.cabin_height_mm), roof_thickness=given(s.cabin_roof_mm))
    return roof.model_copy(update={"access": st, "access_kind": "drawn", "deck_opening": opening, "cabin": cabin}), [Issue(
        code="roof_cabin_assumed", severity="warning", sources=st.sources,
        message=f"{roof.id}: {st.id} climbs to the flat roof, so a small covered room with a door was added over its head; "
        "it is not in the DXF")]
