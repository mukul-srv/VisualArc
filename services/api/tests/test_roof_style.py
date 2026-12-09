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
