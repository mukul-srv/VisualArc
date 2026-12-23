"""IFC -> canonical Project (IfcOpenShell, used as a library only; it is LGPL).

One floor per IfcBuildingStorey. Geometry is read from the tessellated shape in world coordinates
(IfcOpenShell returns metres whatever the file's unit, so the unit of the IfcProject is honoured; storey
elevations are converted with the project's length unit). Every element keeps a SourceRef with
format "ifc", layer = IFC class and entity_handle = GlobalId. Values read from the geometry are
`source_extracted`, values derived from them `inferred`, nominal values `defaulted`.

Provenance note: Room has no `sources`, so a space's GlobalId rides in `label_sources`.

Supported: IfcWall (a rectangle: centreline + thickness), IfcSlab, IfcDoor / IfcWindow (hosted through
IfcOpeningElement), IfcSpace, IfcStair (straight block stairs), IfcColumn, IfcRoof. Anything else, and
anything that cannot be read, is an issue: nothing is dropped silently.
"""

import functools
import logging
import math
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element as uel
import ifcopenshell.util.unit as uunit
import numpy as np
import shapely
from pydantic import ValidationError
from shapely.geometry import MultiPoint, Polygon

from api.engine.adapters.dxf.reader import InputError
from api.engine.canonical.model import (
    Area,
    Building,
    Column,
    Floor,
    FloorBoundary,
    Issue,
    LineGeometry,
    Measured,
    Opening,
    OpeningDetail,
    Param,
    Project,
    Roof,
    Room,
    Slab,
    SourceRef,
    Stair,
    Wall,
    _axis,
)
from api.engine.geom import axis_of
from api.engine.geometry2d.stairs import turn_of, turned
from api.engine.limits import parser_slot
from api.engine.settings import DEFAULTS, Settings

HANDLED = ("IfcWall", "IfcSpace", "IfcSlab", "IfcDoor", "IfcWindow", "IfcColumn", "IfcStair", "IfcRoof", "IfcOpeningElement")
_MM = 1000.0  # IfcOpenShell geometry is metres


def is_ifc(path: Path) -> bool:
    """STEP header sniff (`ISO-10303-21;`), so an upload's kind never depends on its file name."""
    with path.open("rb") as f:  # NOSONAR: callers pass storage.upload_path (blob_path rejects ".." in the key)
        return f.read(64).lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"ISO-10303-21")


log = logging.getLogger(__name__)


def _guarded(fn):
    """Any failure inside the reader that is not already an InputError is one: the upload gets a 422, the log the cause."""
    @functools.wraps(fn)
    def run(*a, **kw):
        try:
            return fn(*a, **kw)
        except InputError:
            raise
        except Exception as e:
            log.exception("IFC read failed")
            raise InputError("the IFC file could not be read") from e
    return run


def _ptype(e):
    """PredefinedType, or ShapeType where the schema has that instead (IfcRoof in IFC2X3)."""
    return getattr(e, "PredefinedType", None) or getattr(e, "ShapeType", None)


def _ref(el) -> SourceRef:
    return SourceRef(format="ifc", layer=el.is_a(), entity_handle=el.GlobalId)


def _m(value: float, source="source_extracted") -> Measured:
    return Measured(value=float(value), source=source)


class _Ctx:
    def __init__(self, model, settings: Settings):
        self.model, self.s = model, settings
        self.geo = ifcopenshell.geom.settings()
        self.geo.set("use-world-coords", True)
        self.issues: list[Issue] = []
        self.cache: dict[int, tuple[np.ndarray, np.ndarray] | None] = {}

    def issue(self, code, message, els=(), severity="warning"):
        self.issues.append(Issue(code=code, severity=severity, message=message,
                                 sources=[_ref(e) for e in els][: self.s.unmapped_ref_cap]))

    def mesh(self, el):
        """(vertices in mm (N,3), faces (M,3)) in world coordinates, or None (an issue is recorded)."""
        if el.id() in self.cache:
            return self.cache[el.id()]
        out = None
        if el.Representation is None:
            self.issue("ifc_no_geometry", f"{el.is_a()} {el.GlobalId} has no geometry; not imported", [el])
        else:
            try:
                g = ifcopenshell.geom.create_shape(self.geo, el).geometry
                v = np.array(g.verts, dtype=float).reshape(-1, 3) * _MM
                f = np.array(g.faces, dtype=int).reshape(-1, 3)
                if len(v) and len(f):
                    out = (v, f)
            except Exception as e:  # noqa: BLE001  IfcOpenShell raises RuntimeError for unsupported shapes
                self.issue("ifc_geometry_unreadable",
                           f"{el.is_a()} {el.GlobalId}: geometry could not be read ({e}); not imported", [el])
        self.cache[el.id()] = out
        return out

    def footprint(self, el):
        """(Polygon in mm, zmin, zmax) of the shape seen from above, or None."""
        mv = self.mesh(el)
        if mv is None:
            return None
        v, f = mv
        tris = shapely.polygons(v[f][:, :, :2])  # one ring per triangle, built in one call
        poly = shapely.union_all(tris[shapely.area(tris) > 1e-9]).buffer(
            self.s.ifc_snap_mm / 10, join_style="mitre").buffer(-self.s.ifc_snap_mm / 10, join_style="mitre")
        if poly.is_empty:
            self.issue("ifc_geometry_unreadable", f"{el.is_a()} {el.GlobalId} has no footprint; not imported", [el])
            return None
        if poly.geom_type == "MultiPolygon":
            self.issue("ifc_footprint_parts", f"{el.is_a()} {el.GlobalId} has several separate parts; the "
                       "largest is imported", [el])
            poly = max(poly.geoms, key=lambda p: p.area)
        return poly.simplify(self.s.ifc_snap_mm / 10), float(v[:, 2].min()), float(v[:, 2].max())


def _rect_axes(poly: Polygon, tol: float):
    """(corners, long edge index) of the minimum rotated rectangle, axis-aligned corners snapped."""
    c = list(MultiPoint(list(poly.exterior.coords)).minimum_rotated_rectangle.exterior.coords)[:4]
    xs, ys = [p[0] for p in c], [p[1] for p in c]
    for coords in (xs, ys):  # an axis-aligned rectangle must come out exactly aligned
        for i in range(4):
            for j in range(i):
                if abs(coords[i] - coords[j]) <= tol:
                    coords[i] = coords[j]
    return list(zip(xs, ys, strict=True))


def _wall(ctx: _Ctx, el):
    fp = ctx.footprint(el)
    if fp is None:
        return None
    poly, z0, z1 = fp
    c = _rect_axes(poly, ctx.s.ifc_snap_mm)
    e0, e1 = math.dist(c[0], c[1]), math.dist(c[1], c[2])
    if poly.area < ctx.s.ifc_rect_fill * e0 * e1:
        ctx.issue("ifc_wall_approximated", f"IfcWall {el.GlobalId} is not a rectangle in plan; imported as its "
                  "bounding rectangle", [el])
    mid = lambda a, b: ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    if e0 >= e1:
        s, e, t = mid(c[0], c[3]), mid(c[1], c[2]), e1
    else:
        s, e, t = mid(c[0], c[1]), mid(c[3], c[2]), e0
    if (e[0], e[1]) < (s[0], s[1]):
        s, e = e, s
    return s, e, t, z0, z1


def _has_length_unit(model) -> bool:
    """A LENGTHUNIT in the project's unit assignment: without it the file's numbers have no unit and none is assumed."""
    return any(getattr(u, "UnitType", None) == "LENGTHUNIT"
               for a in model.by_type("IfcUnitAssignment") for u in a.Units or ())


@parser_slot
def open_ifc(path: Path):
    try:
        return ifcopenshell.open(str(path))
    except Exception as e:
        raise InputError(f"not a readable IFC file: {e}") from e


def read_with_storeys(path: Path):
    """(Project, storeys) from one parse of the file; no storeys when the read is blocked."""
    model = open_ifc(path)
    project = read_ifc(path, model=model)
    blocked = any(i.severity == "blocking" for i in project.issues)
    return project, [] if blocked else storeys(path, model)


@parser_slot
@_guarded
def storeys(path: Path, model=None) -> list[dict]:
    """The file's storeys, lowest first: key (GlobalId), name, elevation in mm (None when the file has none).
    `model`: the file already opened by open_ifc (a request parses it once)."""
    model = model or open_ifc(path)
    unit_mm = uunit.calculate_unit_scale(model) * _MM
    return [{"key": s.GlobalId, "name": s.Name or s.GlobalId,
             "elevation": None if s.Elevation is None else float(s.Elevation) * unit_mm}
            for s in sorted(model.by_type("IfcBuildingStorey"), key=lambda s: (s.Elevation or 0.0, s.GlobalId))]


@parser_slot
@_guarded
def read_ifc(path: Path, storey: str | None = None, floor_id: str | None = None, floor_name: str | None = None,
             floor_elevation: float | None = None, elevation_assumed: str | None = None,
             settings: Settings = DEFAULTS, model=None) -> Project:
    """The file as a Project (one floor per storey); `storey` = a storey GlobalId reads only that floor,
    named/identified/elevated by the caller's values when given (an elevation the caller assumed is
    `defaulted`, one equal to the storey's own stays `source_extracted`)."""
    project = {"id": path.stem, "source_file": path.name}
    model = model or open_ifc(path)
    if model.schema not in ("IFC2X3", "IFC4", "IFC4X3_ADD2", "IFC4X3"):
        raise InputError(f"IFC schema {model.schema} is not supported")
    if not model.by_type("IfcProject") or not _has_length_unit(model):
        return Project(**project, issues=[Issue(
            code="ifc_units_missing", severity="blocking",
            message="the IFC file has no length unit (IfcProject.UnitsInContext); refusing to guess")])
    elements = [*model.by_type("IfcElement"), *model.by_type("IfcSpace")]
    if len(elements) > settings.max_ifc_elements:
        raise InputError(f"the IFC file has {len(elements)} elements, limit {settings.max_ifc_elements} "
                         "(provisional)")
    ctx = _Ctx(model, settings)
    storeys = sorted(model.by_type("IfcBuildingStorey"), key=lambda s: (s.Elevation or 0.0, s.GlobalId))
    if not storeys:
        return Project(**project, issues=[Issue(
            code="ifc_no_storeys", severity="blocking", message="the IFC file has no IfcBuildingStorey")])
    if storey is not None:
        match = [s for s in storeys if s.GlobalId == storey]
        if not match:
            raise InputError(f"unknown storey {storey}")
        storeys = match
    unit_mm = uunit.calculate_unit_scale(model) * _MM  # project length unit -> mm (storey Elevation)
    floors, seen = [], set()
    for i, st in enumerate(storeys):
        seen.add(st.id())
        floors.append(_floor(ctx, st, floor_id or f"floor-{i}", floor_name or st.Name or f"Storey {i}",
                             floor_elevation, unit_mm, elevation_assumed))
    if storey is None:  # elements outside every storey, once for the whole file
        placed = {e.id() for st in model.by_type("IfcBuildingStorey") for e in uel.get_decomposition(st)}
        loose = defaultdict(list)
        for e in sorted(elements, key=lambda e: (e.GlobalId, e.id())):  # handled types too: none is dropped
            if e.id() not in placed:
                loose[e.is_a()].append(e)
        for cls, items in sorted(loose.items()):
            ctx.issue("ifc_not_in_storey", f"{len(items)} {cls} not in any storey; not imported", items)
    return Project(**project, buildings=[Building(id="bldg-0", floors=floors)], issues=sorted(ctx.issues, key=lambda i: (i.code, i.message)),
                   parameters={"ifc_schema": Param(value=model.schema, unit="none", source="source_extracted")})


def _unsupported(ctx: _Ctx, els, where: str):
    by = defaultdict(list)
    for e in els:
        if not e.is_a("IfcOpeningElement") and not any(e.is_a(h) for h in HANDLED):
            by[e.is_a()].append(e)
    for cls, items in sorted(by.items()):
        ctx.issue("ifc_unsupported_entity", f"{len(items)} {cls} ({where}) not imported: unsupported type", items)


def _floor(ctx: _Ctx, st, fid: str, name: str, forced_elev: float | None, unit_mm: float,
           assumed: str | None = None) -> Floor:
    s = ctx.s
    els = sorted(uel.get_decomposition(st), key=lambda e: (e.is_a(), getattr(e, "GlobalId", None) or "", e.id()))  # stable ids
    _unsupported(ctx, els, f"storey {st.Name or st.GlobalId}")
    of = lambda cls: [e for e in els if e.is_a(cls)]
    # slabs first: the finished level (elevation + slab thickness) is the reference of every height
    slabs, roofs = [], []
    for e in of("IfcSlab"):
        (roofs if _ptype(e) == "ROOF" else slabs).append(e)
    roofs += of("IfcRoof")
    slab_fp = [(e, ctx.footprint(e)) for e in slabs]
    slab_fp = [(e, f) for e, f in slab_fp if f is not None]
    walls = [(e, _wall(ctx, e)) for e in of("IfcWall")]
    walls = [(e, w) for e, w in walls if w is not None]
    if forced_elev is not None:
        own = None if st.Elevation is None else float(st.Elevation) * unit_mm
        elev = forced_elev
        src = ("defaulted" if assumed else "source_extracted" if own is not None and abs(own - elev) <= s.ifc_snap_mm
               else "user_provided")
    elif st.Elevation is not None:
        elev, src = float(st.Elevation) * unit_mm, "source_extracted"
    else:
        zs = [w[3] for _, w in walls] + [f[1] for _, f in slab_fp]
        elev, src = (min(zs) if zs else 0.0), "inferred"
        ctx.issue("ifc_elevation_inferred", f"storey {st.Name or st.GlobalId} has no Elevation; the lowest "
                  f"element level {elev:g} mm is used", [st])
    for e, (_, z0, _) in slab_fp:
        if abs(z0 - elev) > s.ifc_snap_mm:
            ctx.issue("ifc_slab_off_elevation", f"IfcSlab {e.GlobalId} starts {z0 - elev:g} mm from the storey "
                      "elevation; the elevation is read as the underside of the floor slab", [e])
    slab_models = [Slab(id=f"slab-{n:03d}", polygon=list(p.exterior.coords)[:-1],
                        holes=[list(r.coords)[:-1] for r in p.interiors], thickness=_m(z1 - z0), sources=[_ref(e)])
                   for n, (e, (p, z0, z1)) in enumerate(slab_fp, 1) if z1 - z0 > 0]
    for e, (_, z0, z1) in slab_fp:
        if z1 - z0 <= 0:
            ctx.issue("ifc_slab_no_thickness", f"IfcSlab {e.GlobalId} has no thickness; not imported", [e])
    finished = elev + max((sl.thickness.value for sl in slab_models), default=0.0)

    wall_models, wall_of = [], {}
    for n, (e, (a, b, t, z0, z1)) in enumerate(walls, 1):
        if z1 - finished <= 0 or t <= 0:
            ctx.issue("ifc_wall_degenerate", f"IfcWall {e.GlobalId} has no height above the finished floor or "
                      "no thickness; not imported", [e])
            continue
        w = Wall(id=f"wall-{n:03d}", centreline=LineGeometry(start=a, end=b), thickness=_m(t),
                 height=_m(z1 - finished), sources=[_ref(e)])
        wall_models.append(w)
        wall_of[e.id()] = w
    low = min((w.height.value for w in wall_models), default=None)
    if low is not None and low < ctx.s.min_standard_wall_height_mm:
        ctx.issue("wall_height_below_standard", f"lowest wall height {low:g} mm is below the standard "
                  f"{ctx.s.min_standard_wall_height_mm:g} mm; kept as in the file, so tall furniture is lowered or left out")
    openings = _openings(ctx, els, wall_of, finished, wall_models)

    rooms, heights = [], []
    for e in of("IfcSpace"):
        fp = ctx.footprint(e)
        if fp is None:
            continue
        p, z0, z1 = fp
        heights.append(z1 - finished)
        label = (e.LongName or e.Name or "").strip()
        n = len(rooms) + 1
        rooms.append(Room(id=f"room-{n:03d}", name=label or f"Room {n}", name_source="source_extracted" if label else "defaulted",
                          polygon=list(p.exterior.coords)[:-1], holes=[list(r.coords)[:-1] for r in p.interiors],
                          area=Area(value=p.area, source="inferred"), label_sources=[_ref(e)]))
    ceiling = None
    if heights and max(heights) > 0:
        ceiling = _m(max(heights))
    else:
        ctx.issue("ifc_ceiling_height_missing", f"storey {st.Name or st.GlobalId} has no IfcSpace: no ceiling "
                  "height is known and none is assumed", [st])
    cols = [c for e in of("IfcColumn") if (c := _column(ctx, e)) is not None]
    stairs = [c for e in of("IfcStair") if (c := _stair(ctx, e)) is not None]
    roof_models = [c for e in roofs if (c := _roof(ctx, e)) is not None]
    for lst, pre in ((cols, "column"), (stairs, "stair"), (roof_models, "roof")):
        for n, x in enumerate(lst, 1):
            lst[n - 1] = x.model_copy(update={"id": f"{pre}-{n:03d}"})
    boundaries = _boundaries(ctx, st, slab_models, rooms, wall_models)
    if slab_models:  # each slab lies under the boundary of its own footprint
        slab_models = [sl.model_copy(update={"boundary_id": b.id}) for sl, b in zip(slab_models, boundaries, strict=True)]
    return Floor(id=fid, name=name, elevation=Measured(value=elev, source=src), ceiling_height=ceiling,
                 boundaries=boundaries, walls=wall_models, openings=openings, slabs=slab_models, rooms=rooms, columns=cols,
                 stairs=stairs, roofs=roof_models)


def _boundaries(ctx: _Ctx, st, slabs, rooms, walls) -> list[FloorBoundary]:
    """The floor outline a viewer walks on: the IfcSlab footprints (as read), else the IfcSpace footprints, else
    the convex hull of the walls (the last two `inferred`, with an issue). None of it: an issue, no outline."""
    if slabs:
        out = []
        for n, sl in enumerate(slabs, 1):
            out.append(FloorBoundary(id=f"fb-{n:03d}", polygon=sl.polygon, holes=sl.holes, sources=sl.sources))
        return out
    where = f"storey {st.Name or st.GlobalId}"
    if rooms:
        ctx.issue("floor_boundary_inferred", f"{where} has no IfcSlab: the floor outline is taken from its "
                  f"{len(rooms)} IfcSpace footprint(s)", [st])
        return [FloorBoundary(id=f"fb-{n:03d}", polygon=r.polygon, holes=r.holes, sources=r.label_sources,
                              source="inferred") for n, r in enumerate(rooms, 1)]
    pts = [p for w in walls for p in (w.centreline.start, w.centreline.end)]
    hull = MultiPoint(pts).convex_hull if len(pts) >= 3 else None
    if hull is not None and hull.geom_type == "Polygon":
        ctx.issue("floor_boundary_inferred", f"{where} has no IfcSlab or IfcSpace: the floor outline is the convex "
                  "hull of its walls; check it", [st])
        return [FloorBoundary(id="fb-001", polygon=list(hull.exterior.coords)[:-1], sources=[s for w in walls for s in w.sources][: ctx.s.unmapped_ref_cap],
                              source="inferred")]
    ctx.issue("floor_boundary_not_inferred", f"{where} has no IfcSlab, IfcSpace or enough walls: no floor outline",
              [st])
    return []


def _openings(ctx: _Ctx, els, wall_of, finished, wall_models) -> list[Opening]:
    kept: list[Opening] = []
    cand = []
    for e in els:
        if e.is_a("IfcOpeningElement") and not e.HasFillings:
            if (got := _passage(ctx, e, wall_of, finished)) is not None:
                cand.append(got)
            continue
        if not (e.is_a("IfcDoor") or e.is_a("IfcWindow")):
            continue
        hole = next((r.RelatingOpeningElement for r in getattr(e, "FillsVoids", [])), None)
        host = next((r.RelatingBuildingElement for r in hole.VoidsElements), None) if hole is not None else None
        w = wall_of.get(host.id()) if host is not None else None
        if w is None:
            ctx.issue("ifc_opening_no_host", f"{e.is_a()} {e.GlobalId} is not in an opening of an imported wall; "
                      "not imported", [e])
            continue
        mv = ctx.mesh(e)
        if mv is None:
            continue
        cand.append((e, w, mv[0]))
    def make(e, w, v, n: int) -> Opening | None:
        """The Opening of door/window `e` in wall `w` (id number n), or None with an issue."""
        axis = _axis(w.centreline)
        if axis is None:
            ctx.issue("ifc_opening_not_axis_aligned", f"{e.is_a()} {e.GlobalId} sits in a wall that is not "
                      "axis-aligned; openings need an axis-aligned wall, not imported", [e])
            return None
        c = w.centreline
        u = v[:, axis] - c.start[axis]
        lo, hi = max(float(u.min()), 0.0), min(float(u.max()), math.dist(c.start, c.end))
        a = [c.start[0], c.start[1]]
        b = list(a)
        a[axis], b[axis] = c.start[axis] + lo, c.start[axis] + hi
        door = e.is_a("IfcDoor")
        height = float(v[:, 2].max() - v[:, 2].min())
        sill = float(v[:, 2].min()) - finished
        try:
            return Opening(
                id=f"opening-{n:03d}", kind="door" if door else "window" if e.is_a("IfcWindow") else "opening", wall_id=w.id,
                span=LineGeometry(start=tuple(a), end=tuple(b)), offset=_m(lo, "inferred"),
                width=_m(hi - lo), height=_m(height), sill_height=_m(max(sill, 0.0) if sill > -ctx.s.ifc_snap_mm else sill),
                sources=[_ref(e)], detail=None if e.is_a("IfcOpeningElement") else _detail(hi - lo, height, door, ctx.s))
        except (ValueError, ValidationError) as err:
            reject(e, err)
            return None

    def reject(e, err):
        ctx.issue("ifc_opening_invalid", f"{e.is_a()} {e.GlobalId} does not fit its wall ({"; ".join(str(err).splitlines()[1::2])[:200]}); "
                  "not imported", [e])

    # fast path: build every opening, validate the floor once; only a failure falls back to one-by-one
    mark = len(ctx.issues)
    built = [(e, w, v, make(e, w, v, n)) for n, (e, w, v) in enumerate(cand, 1)]
    built = [x for x in built if x[3] is not None]
    try:
        Floor(id="check", name="check", elevation=_m(0), walls=wall_models, openings=[x[3] for x in built])
        kept = [x[3] for x in built]
    except (ValueError, ValidationError):
        del ctx.issues[mark:]  # the one-by-one pass records them again, with the right host
        for e, w, v in cand:  # an opening that overlaps one already kept is dropped, as ever
            o = make(e, w, v, len(kept) + 1)
            if o is None:
                continue
            try:
                Floor(id="check", name="check", elevation=_m(0), walls=wall_models, openings=[*kept, o])
            except (ValueError, ValidationError) as err:
                reject(e, err)
                continue
            kept.append(o)
    kept.sort(key=lambda o: (o.span.start[1], o.span.start[0]))
    return [o.model_copy(update={"id": f"opening-{n:03d}"}) for n, o in enumerate(kept, 1)]


def _passage(ctx: _Ctx, e, wall_of, finished: float):
    """(hole, wall, vertices above the floor) when an unfilled opening of an imported wall is an open passage: down to
    the floor and through the whole wall. shortcut: other holes (ducts, niches) stay unread, as the model has no such kind."""
    w = next((wall_of[r.RelatingBuildingElement.id()] for r in e.VoidsElements if r.RelatingBuildingElement.id() in wall_of), None)
    if w is None or (axis := _axis(w.centreline)) is None or (mv := ctx.mesh(e)) is None:
        return None
    v, snap, half = mv[0].copy(), ctx.s.ifc_snap_mm, w.thickness.value / 2
    across = v[:, 1 - axis] - w.centreline.start[1 - axis]
    if v[:, 2].min() > finished + snap or v[:, 2].max() <= finished or across.min() > snap - half or across.max() < half - snap:
        return None
    v[:, 2] = np.where(v[:, 2] <= finished + snap, finished, v[:, 2])
    return e, w, v


def _detail(width: float, height: float, door: bool, s: Settings) -> OpeningDetail | None:
    """Nominal frame + panel (never in an IFC opening), same rule as the DXF reader."""
    fw = s.opening_frame_width_mm
    if width <= 2 * fw or height <= (fw if door else 2 * fw):
        return None
    return OpeningDetail(
        frame_width=Measured(value=fw, source="defaulted"), panel="leaf" if door else "glass",
        panel_thickness=Measured(value=s.door_leaf_thickness_mm if door else s.window_glass_thickness_mm,
                                 source="defaulted"))


def _column(ctx: _Ctx, e) -> Column | None:
    fp = ctx.footprint(e)
    if fp is None:
        return None
    p, z0, z1 = fp
    if z1 - z0 <= 0:
        ctx.issue("ifc_column_no_height", f"IfcColumn {e.GlobalId} has no height; not imported", [e])
        return None
    cx, cy = p.centroid.x, p.centroid.y
    r = max(math.dist((cx, cy), q) for q in p.exterior.coords)
    if p.area >= ctx.s.ifc_circle_fill * math.pi * r * r:
        return Column(id="column-0", shape="circle", centre=(cx, cy), radius=_m(r, "inferred"),
                      height=_m(z1 - z0), sources=[_ref(e)])
    c = _rect_axes(p, ctx.s.ifc_snap_mm)
    if p.area < ctx.s.ifc_rect_fill * math.dist(c[0], c[1]) * math.dist(c[1], c[2]):
        ctx.issue("ifc_column_approximated", f"IfcColumn {e.GlobalId} is neither a rectangle nor a circle in "
                  "plan; imported as its bounding rectangle", [e])
    return Column(id="column-0", shape="rect", polygon=c, height=_m(z1 - z0), sources=[_ref(e)])


def _stair(ctx: _Ctx, e) -> Stair | None:
    mv = ctx.mesh(e)
    fp = ctx.footprint(e)
    if mv is None or fp is None:
        return None
    v = mv[0]
    tol = ctx.s.ifc_snap_mm
    c = _rect_axes(fp[0], tol)
    a, b = max(pairwise(c[:3]), key=lambda e: math.dist(*e))
    turn = 0.0
    if axis_of(a, b, tol) is None and fp[0].area >= ctx.s.ifc_rect_fill * math.dist(c[0], c[1]) * math.dist(c[1], c[2]):
        turn = turn_of(b[0] - a[0], b[1] - a[1])[1]
    x0, y0, x1, y1 = Polygon(turned(fp[0].exterior.coords, -turn)).bounds  # in the flight's own frame
    poly = turned([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], turn)
    if fp[0].area < ctx.s.ifc_rect_fill * (x1 - x0) * (y1 - y0):
        ctx.issue("ifc_stair_approximated", f"IfcStair {e.GlobalId} is not a rectangle in plan; imported as its "
                  "bounding rectangle", [e])
    base = Stair(id="stair-0", polygon=poly, turn=turn, sources=[_ref(e)])
    axis = 0 if x1 - x0 >= y1 - y0 else 1
    z0 = float(v[:, 2].min())
    levels = sorted({round(float(z) / tol) * tol for z in v[:, 2] if z > z0 + tol})
    if not levels:
        ctx.issue("ifc_stair_steps_unreadable", f"IfcStair {e.GlobalId} has no readable steps; imported as "
                  "its footprint only", [e])
        return base
    if len(levels) + 1 > DEFAULTS.max_risers:
        ctx.issue("ifc_stair_steps_unreadable", f"IfcStair {e.GlobalId} has over {DEFAULTS.max_risers} steps; "
                  "imported as its footprint only", [e])
        return base
    rise = levels[0] - z0
    if any(abs((b - a) - rise) > 2 * tol for a, b in zip([z0, *levels], levels, strict=False)):
        ctx.issue("ifc_stair_steps_unreadable", f"IfcStair {e.GlobalId} has uneven steps (not a straight "
                  "block stair); imported as its footprint only", [e])
        return base
    top = np.array(turned(v[v[:, 2] >= levels[-1] - tol][:, :2], -turn))[:, axis]
    lo, hi = (x0, x1) if axis == 0 else (y0, y1)
    sign = 1 if float(top.mean()) > (lo + hi) / 2 else -1
    n = len(levels) + 1
    return Stair(id="stair-0", polygon=poly, direction=("+" if sign > 0 else "-") + "xy"[axis], turn=turn,
                 total_rise=_m(n * rise, "inferred"), riser_count=n, riser_height=_m(rise, "inferred"),
                 tread_depth=_m((hi - lo) / len(levels), "inferred"), sources=[_ref(e)])


def _roof(ctx: _Ctx, e) -> Roof | None:
    fp = ctx.footprint(e)
    if fp is None:
        return None
    p, z0, z1 = fp
    kind = {"FLAT_ROOF": "flat", "GABLE_ROOF": "gable", "HIP_ROOF": "hip"}.get(_ptype(e))
    if kind is None and e.is_a("IfcSlab"):
        kind = "flat"  # an IfcSlab ROOF is a flat roof slab
    if kind is None:
        ctx.issue("ifc_roof_unclassified", f"IfcRoof {e.GlobalId} has type {_ptype(e)}; only "
                  "FLAT_ROOF, GABLE_ROOF and HIP_ROOF are imported", [e])
        return None
    if kind == "flat":
        if p.interiors:
            ctx.issue("ifc_roof_holes_ignored", f"{e.is_a()} {e.GlobalId} has {len(p.interiors)} opening(s) in "
                      "plan; a roof has no openings here, so it is imported solid", [e])
        return Roof(id="roof-0", kind="flat", requested="flat", polygon=list(p.exterior.coords)[:-1],
                    outline_source="roof_layer", base_elevation=_m(z0), thickness=_m(z1 - z0),
                    sources=[_ref(e)])
    x0, y0, x1, y1 = p.bounds
    v = ctx.mesh(e)[0]
    top = v[v[:, 2] >= z1 - ctx.s.ifc_snap_mm]
    along_x = np.ptp(top[:, 0]) >= np.ptp(top[:, 1])
    half_span = min(x1 - x0, y1 - y0) / 2
    if p.area < ctx.s.ifc_rect_fill * (x1 - x0) * (y1 - y0):
        ctx.issue("ifc_roof_approximated", f"IfcRoof {e.GlobalId} is not a rectangle in plan; imported as its "
                  "bounding rectangle", [e])
    # the IFC has no sheet: take the nominal sheet thickness and ridge cap off the top, so the underside rises from z0 to the ridge
    rise = (z1 - z0) - ctx.s.roof_edge_mm - ctx.s.roof_ridge_cap_h_mm
    if rise <= 0:
        ctx.issue("ifc_roof_unclassified", f"IfcRoof {e.GlobalId} is not taller than a roof sheet; not imported", [e])
        return None
    return Roof(id="roof-0", kind=kind, requested=kind, polygon=[(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
                outline_source="roof_layer", base_elevation=_m(z0), overhang=_m(0.0, "inferred"),
                pitch=Param(value=math.degrees(math.atan2(rise, half_span)), unit="deg", source="inferred"),
                ridge_axis="x" if along_x else "y", ridge_height=_m(rise, "inferred"), sources=[_ref(e)])

