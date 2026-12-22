"""What counts as part of the drawing: hidden content, missing files, paper-only plans, copies (content.py)."""
import ezdxf
import pytest

from api.engine.adapters.dxf.inspect import build_inventory
from api.engine.adapters.dxf.reader import load_doc, read_dxf
from api.engine.adapters.dxf.split import detect_floors
from api.plan_overlay import segments_of

T = 200


def _faces(x=0, y=0, w=4000, h=3000):
    out = []
    for d in (0, T):
        c = [(x + d, y + d), (x + w - d, y + d), (x + w - d, y + h - d), (x + d, y + h - d)]
        out += list(zip(c, c[1:] + c[:1], strict=True))
    return out


def _new(**layers):
    """An empty mm drawing; layers: name=None | "off" | "frozen"."""
    d = ezdxf.new("R2018", setup=False)
    d.header["$INSUNITS"] = 4
    for name, state in {"A_WALL": None, **layers}.items():
        layer = d.layers.add(name.replace("_", "-"))
        if state:
            getattr(layer, {"off": "off", "frozen": "freeze"}[state])()
    return d


def _room(space, layer="A-WALL", **kw):
    for a, b in _faces(**kw):
        space.add_line(a, b, dxfattribs={"layer": layer})


def _read(d, tmp_path):
    path = tmp_path / "d.dxf"
    d.saveas(path)
    return read_dxf(path, building_type="residential"), path


def _walls(p):
    return [w for b in p.buildings for f in b.floors for w in f.walls]


def _issues(p, code):
    return [i for i in p.issues if i.code == code]


@pytest.mark.parametrize("state", ["off", "frozen"])
def test_hidden_layers_are_left_out_everywhere_and_listed(tmp_path, state):
    d = _new()
    old = d.layers.add("OLD")
    old.freeze() if state == "frozen" else old.off()
    msp = d.modelspace()
    _room(msp)
    _room(msp, "old", x=50000)  # names match in any case; far away, it would be a second floor
    ghost = msp.add_line((0, 1500), (4000, 1500), dxfattribs={"layer": "A-WALL", "invisible": 1})
    p, path = _read(d, tmp_path)
    assert len(_walls(p)) == 4
    (note,) = _issues(p, "hidden_content_not_built")
    assert f"layer old ({state}): 8 LINE" in note.message and "layer A-WALL (marked invisible): 1 LINE" in note.message
    assert ghost.dxf.handle in {r.entity_handle for r in note.sources}
    doc = load_doc(path)
    assert build_inventory(path)["entity_counts"] == {"LINE": 8}
    assert len(detect_floors(doc, 1.0).candidates) == 1
    assert len(segments_of(doc, None, 1.0, (0, 0))) == 8


@pytest.mark.parametrize("insert_state,inner,built", [
    (None, "0", True),
    (None, "HID", False),
    ("off", "0", False),  # layer 0 takes the layer of the INSERT
    ("off", "A-WALL", True),  # off hides only what is itself on an off layer
    ("frozen", "A-WALL", False),  # frozen hides all of it
])
@pytest.mark.parametrize("nested", [False, True])
def test_block_content_follows_the_layer_rules(tmp_path, insert_state, inner, built, nested):
    d = _new(HID="off", INS=insert_state)
    layer = "INS" if insert_state else "A-WALL"
    _room(d.blocks.new("ROOM"), inner)
    if nested:
        d.blocks.new("OUTER").add_blockref("ROOM", (0, 0))
    ins = d.modelspace().add_blockref("OUTER" if nested else "ROOM", (0, 0), dxfattribs={"layer": layer})
    path = tmp_path / "b.dxf"
    d.saveas(path)
    doc = load_doc(path)
    seen = [e for e in doc.modelspace() if e.dxf.handle == ins.dxf.handle]

    def lines(e):
        return [e] if e.dxftype() == "LINE" else [x for v in e.virtual_entities() for x in lines(v)]
    assert sum(len(lines(e)) for e in seen) == (8 if built else 0)
    assert bool(doc.set_aside.hidden or doc.set_aside.hidden_in_blocks) is not built


def test_one_block_shown_through_a_visible_and_an_off_insert(tmp_path):
    d = _new(GONE="off")
    b = d.blocks.new("MIX")
    b.add_line((0, 0), (1, 0), dxfattribs={"layer": "0"})
    b.add_line((0, 1), (1, 1), dxfattribs={"layer": "A-WALL"})
    msp = d.modelspace()
    msp.add_blockref("MIX", (0, 0), dxfattribs={"layer": "A-WALL"})
    msp.add_blockref("MIX", (9, 0), dxfattribs={"layer": "GONE"})
    d.saveas(tmp_path / "m.dxf")
    assert [len(list(e.virtual_entities())) for e in load_doc(tmp_path / "m.dxf").modelspace()] == [2, 1]


@pytest.mark.parametrize("visible", [False, True])
def test_a_plan_with_every_wall_layer_hidden_says_so(tmp_path, visible):
    d = _new()
    d.layers.get("A-WALL").off()
    _room(d.modelspace())
    if visible:  # something else is shown, but no wall layer is
        d.modelspace().add_line((0, 0), (4000, 0), dxfattribs={"layer": "FURNITURE"})
    p, _ = _read(d, tmp_path)
    (why,) = _issues(p, "wall_layers_hidden")
    assert why.severity == "blocking" and "A-WALL (off)" in why.message and not _walls(p)


def test_a_missing_external_file_is_named(tmp_path):
    d = _new()
    _room(d.modelspace())
    d.add_xref_def("C:\\jobs\\someone\\grid plan.dwg", "GRID")
    ins = d.modelspace().add_blockref("GRID", (0, 0))
    p, _ = _read(d, tmp_path)
    (note,) = _issues(p, "external_reference_missing")
    assert "grid plan.dwg" in note.message and "someone" not in note.message
    assert [r.entity_handle for r in note.sources] == [ins.dxf.handle] and len(_walls(p)) == 4


def test_a_plan_only_in_paper_space_is_blocked_with_the_reason(tmp_path):
    d = _new()
    _room(d.paperspace())
    p, _ = _read(d, tmp_path)
    (why,) = _issues(p, "plan_only_in_paper_space")
    assert why.severity == "blocking" and "Layout1 (8 entities)" in why.message and not _walls(p)


def test_exact_copies_count_once_and_are_recorded(tmp_path):
    d = _new()
    msp = d.modelspace()
    _room(msp)
    clean, _ = _read(d, tmp_path)
    (a, b), *_ = _faces()
    copies = [msp.add_line(b, a, dxfattribs={"layer": "A-WALL", "color": 1})]  # colour and direction do not matter
    msp.add_line(a, b, dxfattribs={"layer": "OTHER"})  # another layer: not a copy
    for _i in range(2):
        block = msp.add_lwpolyline([(900, 900), (1000, 900, 0, 0, 0.5)], dxfattribs={"layer": "OTHER"})
    copies.append(block)
    p, _ = _read(d, tmp_path)
    (note,) = _issues(p, "duplicates_counted_once")
    assert note.message.startswith("2 exact copies") and "A-WALL: 1 LINE" in note.message
    assert {r.entity_handle for r in note.sources} == {e.dxf.handle for e in copies}
    assert [(w.centreline, w.thickness) for w in _walls(p)] == [(w.centreline, w.thickness) for w in _walls(clean)]
