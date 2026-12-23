"""An open passage (kind `opening`): a hole in the wall from the floor up, with no leaf, swing or glass."""
import json

import ifcopenshell
import pytest
from pydantic import ValidationError
from test_facade import _house as _box
from test_symbols import GAP, _house, _read, _swing

from api.engine.adapters.ifc.reader import read_ifc
from api.engine.canonical.model import Opening, Project, load_project
from api.engine.edits import EditsRequest
from api.engine.exporters.ifc import build_ifc
from api.engine.geometry3d.extrude import build_meshes
from api.engine.geometry3d.facade import build_facade


def _floor(p):
    return p.buildings[0].floors[0]


@pytest.fixture
def passage(tmp_path) -> Project:
    return _read(_house(tmp_path, lambda pen: None, [GAP]))


def _ref(o):
    return {"kind": o.kind, "start": o.span.start, "end": o.span.end, "handles": [s.entity_handle for s in o.sources]}


def _set(o, kind, **kw):
    return {"op": "set_opening", "id": "e1", "target": _ref(o), "kind": kind, "start": o.span.start, "end": o.span.end, **kw}


def test_a_passage_is_a_plain_hole_with_the_door_head_height(passage, tmp_path):
    (o,) = _floor(passage).openings
    (door,) = _floor(_read(_house(tmp_path, _swing(2000, 900), [GAP]))).openings
    assert (o.kind, o.sill_height.value, o.sill_height.source, o.swing, o.detail) == ("opening", 0, "defaulted", None, None)
    assert (o.height.value, o.height.source) == (door.height.value, "defaulted")
    codes = {i.code: i.severity for i in passage.issues}
    assert codes["unmarked_gap_bridged"] == "warning" and not {"opening_detail_skipped", "door_swing_not_found"} & set(codes)
    meshes = build_meshes(_floor(passage))
    assert not [k for k in meshes if k.startswith(o.id)]
    assert meshes[o.wall_id].is_watertight


def test_the_drawing_check_asks_no_symbol_of_a_passage(passage):
    # the hole is in an outer wall, so it is asked about as a way out; the house has no dimension
    assert sorted(x.code for x in passage.check.findings) == ["gap_to_outside", "scale_not_proven"]


def test_only_a_plain_hole_can_be_a_passage(tmp_path):
    (door,) = _floor(_read(_house(tmp_path, _swing(2000, 900), [GAP]))).openings
    d = door.model_dump() | {"swing": {"hinge": "start", "opens_toward": "+y", "source": door.sources[0].model_dump()}}
    assert Opening.model_validate(d).swing and d["detail"]
    assert Opening.model_validate({**d, "kind": "opening", "swing": None, "detail": None}).kind == "opening"
    for part in ("swing", "detail"):
        with pytest.raises(ValidationError):
            Opening.model_validate({**d, "kind": "opening", "swing": None, "detail": None, part: d[part]})


def test_a_model_of_the_version_before_still_loads(tmp_path):
    p = _read(_house(tmp_path, _swing(2000, 900), [GAP]))
    old = json.loads(p.model_dump_json()) | {"schema_version": "0.19.0"}
    assert _floor(load_project(json.dumps(old))).openings == _floor(p).openings


def test_an_edit_changes_a_door_to_a_passage_and_back(tmp_path):
    path = _house(tmp_path, _swing(2000, 900), [GAP])
    (door,) = _floor(_read(path)).openings
    (o,) = _floor(_read(path, [_set(door, "opening")])).openings
    assert (o.kind, o.sill_height.value, o.sill_height.source, o.swing, o.detail) == ("opening", 0, "defaulted", None, None)
    (back,) = _floor(_read(path, [_set(door, "opening"), {**_set(o, "door"), "id": "e2"}])).openings
    assert back.kind == "door" and back.detail is not None
    (glass,) = _floor(_read(path, [_set(door, "opening"), {**_set(o, "window"), "id": "e2"}])).openings
    assert glass.kind == "window" and glass.sill_height.value > 0


def test_an_edit_adds_a_passage(tmp_path):
    path = _house(tmp_path, lambda pen: None)
    w = next(w for w in _floor(_read(path)).walls if w.centreline.start[1] == w.centreline.end[1] == 100)
    wall = {"start": w.centreline.start, "end": w.centreline.end, "thickness": w.thickness.value,
            "handles": [s.entity_handle for s in w.sources]}
    add = {"op": "add_opening", "id": "e1", "wall": wall, "kind": "opening", "start": [2000, 100], "end": [2900, 100]}
    (o,) = _floor(_read(path, [add])).openings
    assert (o.kind, o.width.value, o.sill_height.value, o.detail) == ("opening", 900, 0, None)
    for bad in ({"sill_height": 300}, {"swing": {"hinge": "start", "side": "left"}}):
        with pytest.raises(ValidationError):
            EditsRequest.model_validate({"edits": [{**add, **bad}]})


def _ifc(p):
    return ifcopenshell.file.from_string(build_ifc([(p, (0, 0))])[0].decode())


def _back(f, tmp_path):
    f.write(str(tmp_path / "x.ifc"))
    return _floor(read_ifc(tmp_path / "x.ifc"))


def test_ifc_has_the_hole_with_no_filling_and_reads_it_back(passage, tmp_path):
    f = _ifc(passage)
    (hole,) = f.by_type("IfcOpeningElement")
    assert not hole.HasFillings and not f.by_type("IfcDoor") and not f.by_type("IfcWindow")
    (o,), (q,) = _floor(passage).openings, _back(f, tmp_path).openings
    assert (q.kind, q.sill_height.value, q.detail) == ("opening", 0, None)
    assert (q.width.value, q.height.value) == pytest.approx((o.width.value, o.height.value))


@pytest.mark.parametrize("turn", [0, 30])
def test_an_edit_reaches_a_passage_no_marker_was_drawn_for(tmp_path, turn):
    path = _house(tmp_path, lambda pen: None, [GAP, (3500, 4400)], turn=turn)
    before = _read(path)
    o, other = sorted(_floor(before).openings, key=lambda o: o.offset.value)
    for kind in ("door", "window"):
        p = _read(path, [_set(o, kind)])
        assert "edit_target_missing" not in {i.code for i in p.issues}
        got = {x.kind: x for x in _floor(p).openings}
        assert set(got) == {kind, "opening"}
        assert [*got[kind].span.start, *got["opening"].span.end] == pytest.approx([*o.span.start, *other.span.end], abs=1e-6)
        assert sum(i.code == "unmarked_gap_bridged" for i in p.issues) == 1  # the other one is still said
    p = _read(path, [{"op": "remove_opening", "id": "e1", "target": _ref(o)}])
    (left,) = _floor(p).openings
    assert left.span.end == pytest.approx(other.span.end, abs=1e-6) and len(_floor(p).walls) == len(_floor(before).walls)


def test_an_ifc_hole_above_the_floor_is_no_passage(passage, tmp_path):
    (o,) = _floor(passage).openings
    path = tmp_path / "house.dxf"
    f = _ifc(_read(path, [_set(o, "window")]))
    f.remove(f.by_type("IfcRelFillsElement")[0])
    f.remove(f.by_type("IfcWindow")[0])
    assert _back(f, tmp_path).openings == []


def test_the_plinth_is_open_at_a_passage(tmp_path):
    f = _floor(_box(tmp_path))
    f = f.model_copy(update={"openings": [
        o.model_copy(update={"kind": "opening", "swing": None, "detail": None}) if o.kind == "door" else o for o in f.openings]})
    (o,) = [o for o in f.openings if o.kind == "opening"]
    a, b = sorted(p[0] for p in (o.span.start, o.span.end))
    assert not any(a + 1 < v[0] < b - 1 and v[1] < 0 for v in build_facade(f, True).parts["plinth-001"].mesh.vertices)
