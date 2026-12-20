"""EC-06: INSERTs on a wall layer are read through their contents, with provenance back to the INSERT."""
import ezdxf
import pytest

from api.engine.adapters.dxf.reader import read_dxf


def _ring(x0, y0, x1, y1):
    c = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return list(zip(c, c[1:] + c[:1]))


SIDES = _ring(0, 0, 4000, 3000) + _ring(200, 200, 3800, 2800)  # a wall is two parallel faces


def _read(tmp_path, xscale=1, nested=False):
    d = ezdxf.new("R2010", setup=False)
    d.header["$INSUNITS"] = 4  # millimetres
    d.layers.add("A-WALL")
    box = d.blocks.new("BOX")
    for a, b in SIDES:
        box.add_line(a, b, dxfattribs={"layer": "A-WALL"})
    name = "BOX"
    if nested:
        d.blocks.new("OUT").add_blockref("BOX", (0, 0))
        name = "OUT"
    ins = d.modelspace().add_blockref(name, (1000, 1000), dxfattribs={"layer": "A-WALL", "xscale": xscale})
    path = tmp_path / "b.dxf"
    d.saveas(path)
    return read_dxf(path, building_type="residential"), ins.dxf.handle


@pytest.mark.parametrize("xscale,nested", [(1, False), (-1, False), (1, True)])
def test_walls_inside_an_insert_are_read_with_provenance(tmp_path, xscale, nested):
    p, handle = _read(tmp_path, xscale, nested)
    walls = p.buildings[0].floors[0].walls
    assert len(walls) == 4, [(i.code, i.message) for i in p.issues]
    assert all(r.entity_handle.startswith(f"{handle}/") for w in walls for r in w.sources)
    assert "block_exploded" in {i.code for i in p.issues}
    assert "unsupported_entity" not in {i.code for i in p.issues}


@pytest.mark.parametrize("inner,read", [("0", True), ("MUEBLES", False)])
def test_only_layer_zero_contents_take_the_insert_layer(tmp_path, inner, read):
    d = ezdxf.new("R2010", setup=False)
    d.header["$INSUNITS"] = 4
    box = d.blocks.new("BOX")
    for a, b in SIDES:
        box.add_line(a, b, dxfattribs={"layer": inner})
    d.modelspace().add_blockref("BOX", (0, 0), dxfattribs={"layer": "A-WALL"})
    path = tmp_path / "b.dxf"
    d.saveas(path)
    codes = {i.code for i in read_dxf(path, building_type="residential").issues}
    assert ("block_exploded" in codes) is read  # a furniture block on a wall layer is not read as walls
    assert ("unsupported_entity" in codes) is not read


def test_an_entity_that_cannot_be_expanded_does_not_stop_the_coordinate_check(tmp_path, monkeypatch):
    from api.engine.adapters.dxf import reader

    real = reader.ezbbox.extents

    def extents(entities, **kw):  # a zero-scale nested INSERT or a broken DIMENSION raises inside ezdxf
        if any(e.dxftype() == "INSERT" for e in entities):
            raise ZeroDivisionError("float division")
        return real(entities, **kw)

    monkeypatch.setattr(reader.ezbbox, "extents", extents)
    p, _ = _read(tmp_path)
    assert len(p.buildings[0].floors[0].walls) == 4
