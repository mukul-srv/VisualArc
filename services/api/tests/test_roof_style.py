from shapely.geometry import Polygon

from api.engine.canonical.model import Area, Room
from api.engine.geometry2d.roof_style import house_style_of
from api.engine.settings import HouseStyle, Settings


def _room(name, src="source_extracted"):
    return Room(id="r", name=name, name_source=src, polygon=[(0, 0), (1, 0), (1, 1)],
                area=Area(value=1.0, source="inferred"))


def test_majlis_or_maid_label_matches_case_insensitively():
    assert house_style_of([_room("BED"), _room("Maid Room")])[:2] == ("gulf", "Maid Room")
    assert house_style_of([_room("MAJLIS 1")])[:2] == ("gulf", "MAJLIS 1")


def test_store_alone_and_default_names_do_not_match():
    assert house_style_of([_room("STORE"), _room("KITCHEN"), _room("TRAY CEILING")]) is None
    assert house_style_of([_room("MAJLIS", "defaulted")]) is None
    assert house_style_of([_room("MAIDEN")]) is None  # whole words only


def test_words_are_settings_data():
    mine = Settings(house_styles=(("western", HouseStyle(words=("SALOON",))),))
    assert house_style_of([_room("SALOON")], mine)[0] == "western"
    assert house_style_of([_room("MAJLIS")], mine) is None


def test_indian_labels_tell_the_style_by_one_strong_word_or_two_hints():
    assert house_style_of([_room("LIVING"), _room("Pooja")])[:2] == ("indian", "Pooja")
    assert house_style_of([_room("SIT-OUT")])[0] == "indian"
    assert house_style_of([_room("TOILET")]) is None and house_style_of([_room("TOILET"), _room("TOILET 2")]) is None
    name, label, _ = house_style_of([_room("BED ROOM 1"), _room("TOILET")])
    assert name == "indian" and "BED ROOM 1" in label and "TOILET" in label
    assert house_style_of([_room("SIT OUT\n3 X 4")])[1] == "SIT OUT 3 X 4"  # a label of two lines reads as one
    assert house_style_of([_room("BEDROOM"), _room("TOILET")]) is None  # BED ROOM as two words is the hint
    assert house_style_of([_room("BED ROOM"), _room("TOILET"), _room("MAJLIS")])[0] == "gulf"  # a strong word first


def _plan(tmp_path, label, outline=None):
    import ezdxf

    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    outer = Polygon(outline or [(0, 0), (8000, 0), (8000, 5000), (0, 5000)])
    for poly in (outer, outer.buffer(-200, join_style=2)):
        loop = list(poly.exterior.coords)[:-1]
        for i, a in enumerate(loop):
            msp.add_line(a, loop[(i + 1) % len(loop)], dxfattribs={"layer": "A-WALL"})
    if label:
        msp.add_text(label, dxfattribs={"insert": (3000, 2500), "height": 200})
    doc.saveas(tmp_path / "p.dxf")
    return tmp_path / "p.dxf"


def _roof(p):
    return p.buildings[0].floors[0].roofs[0]


def test_majlis_label_defaults_flat_and_is_recorded(tmp_path):
    from api.engine.adapters.dxf.reader import read_dxf

    p = read_dxf(_plan(tmp_path, "MAJLIS"), 3000, ceiling_height=3000, building_type="residential")
    assert _roof(p).kind == "flat" and p.parameters["roof_type"].value == "flat"
    i = next(i for i in p.issues if i.code == "roof_style_assumed")
    assert "MAJLIS" in i.message and i.sources
    assert "roof_type_defaulted" not in [x.code for x in p.issues]


def test_user_choice_wins_and_plain_plans_keep_the_default(tmp_path):
    from api.engine.adapters.dxf.reader import read_dxf

    p = read_dxf(_plan(tmp_path, "MAJLIS"), 3000, ceiling_height=3000, building_type="residential", params={"roof_type": "hip"})
    assert _roof(p).kind == "hip" and "roof_style_assumed" not in [x.code for x in p.issues]
    q = read_dxf(_plan(tmp_path, "BEDROOM"), 3000, ceiling_height=3000, building_type="residential")
    assert _roof(q).kind == "gable"


def test_flat_by_label_gets_the_flat_material_and_a_commercial_flat_default_is_not_explained(tmp_path):
    from api.engine.adapters.dxf.reader import read_dxf
    from api.engine.exporters.glb import build_scene

    p = read_dxf(_plan(tmp_path, "MAJLIS"), 3000, ceiling_height=3000, building_type="residential")
    roof_id = _roof(p).id
    assert build_scene(p).geometry[roof_id].visual.material.name == "roof_flat"
    c = read_dxf(_plan(tmp_path, "MAJLIS"), 3000, ceiling_height=3000, building_type="commercial")
    assert _roof(c).kind == "flat" and "roof_style_assumed" not in [x.code for x in c.issues]



L = [(0, 0), (9000, 0), (9000, 4500), (4500, 4500), (4500, 8500), (0, 8500)]


def test_roof_parts_have_no_sliver_faces_and_stay_closed_for_every_style(tmp_path):
    """A sliver (zero-area) face gave NaN normals, so GLTFLoader refused the file; closed parts stay closed."""
    import numpy as np

    from api.engine.adapters.dxf.reader import read_dxf
    from api.engine.geometry3d.extrude import build_roof_extras

    for outline in (None, L):
        for rt in ("gable", "hip", "shed", "flat"):
            p = read_dxf(_plan(tmp_path, None, outline), 3000, ceiling_height=3000, building_type="residential", params={"roof_type": rt})
            for pid, (part, _, m) in build_roof_extras(p.buildings[0].floors[0]).items():
                tri = m.vertices[m.faces]
                area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
                assert area.min() > 1.0, (rt, pid)
                if part not in ("fascia", "soffit"):
                    assert m.is_watertight, (rt, pid)
