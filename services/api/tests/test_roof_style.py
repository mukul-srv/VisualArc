from api.engine.canonical.model import Area, Room
from api.engine.geometry2d.roof_style import flat_roof_label
from api.engine.settings import Settings


def _room(name, src="source_extracted"):
    return Room(id="r", name=name, name_source=src, polygon=[(0, 0), (1, 0), (1, 1)],
                area=Area(value=1.0, source="inferred"))


def test_majlis_or_maid_label_matches_case_insensitively():
    assert flat_roof_label([_room("BED"), _room("Maid Room")])[0] == "Maid Room"
    assert flat_roof_label([_room("MAJLIS 1")])[0] == "MAJLIS 1"


def test_store_alone_and_default_names_do_not_match():
    assert flat_roof_label([_room("STORE"), _room("KITCHEN")]) is None
    assert flat_roof_label([_room("MAJLIS", "defaulted")]) is None
    assert flat_roof_label([_room("MAIDEN")]) is None  # whole words only


def test_words_are_settings_data():
    assert flat_roof_label([_room("SALOON")], Settings(flat_roof_label_words=("SALOON",))) is not None
    assert flat_roof_label([_room("MAJLIS")], Settings(flat_roof_label_words=())) is None


def _plan(tmp_path, label):
    import ezdxf

    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for loop in ([(0, 0), (8000, 0), (8000, 5000), (0, 5000)], [(200, 200), (7800, 200), (7800, 4800), (200, 4800)]):
        for i, a in enumerate(loop):
            msp.add_line(a, loop[(i + 1) % 4], dxfattribs={"layer": "A-WALL"})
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
