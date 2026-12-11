import time
from itertools import pairwise

import pytest

from api.engine.perceive import text as t

# stroke letters on a 4 x 6 grid
GLYPHS = {
    "H": [[(0, 0), (0, 6)], [(4, 0), (4, 6)], [(0, 3), (4, 3)]],
    "A": [[(0, 0), (2, 6), (4, 0)], [(1, 3), (3, 3)]],
    "L": [[(0, 6), (0, 0), (4, 0)]],
}


def traced(word: str, x: float, y: float, k: float = 1.0) -> list:
    return [((x + (i * 6 + a[0]) * k, y + a[1] * k), (x + (i * 6 + b[0]) * k, y + b[1] * k))
            for i, c in enumerate(word) for line in GLYPHS[c] for a, b in pairwise(line)]


# a 1000 x 600 outline (long segments plus a short jamb joined to it) around one traced word
OUTLINE = [((0, 0), (1000, 0)), ((1000, 0), (1000, 600)), ((1000, 600), (0, 600)), ((0, 600), (0, 8)),
           ((0, 8), (0, 0))]
SHEET = OUTLINE + traced("HALL", 400, 300, 1.5)


def test_only_separate_small_strokes_cluster():
    (cluster,), skipped = t.text_clusters(SHEET)
    assert skipped == 0
    assert sum(map(len, cluster)) == len(SHEET) - len(OUTLINE)
    dashes = [((100 + i * 8, 100), (104 + i * 8, 100)) for i in range(20)]
    assert t.text_clusters(OUTLINE + dashes) == ([], 0)
    assert t.text_clusters([]) == ([], 0)


def test_ocr_reads_traced_word_in_drawing_units():
    items, issues = t.read_text(SHEET)
    assert not issues
    (item,) = items
    assert item.text.upper() == "HALL"
    assert item.x == pytest.approx(416.5, abs=5)
    assert item.y == pytest.approx(304.5, abs=5)
    assert item.height == pytest.approx(9)


def test_entity_text_wins_over_ocr(monkeypatch):
    monkeypatch.setattr(t, "_engine", lambda: pytest.fail("OCR not needed"))
    given = [t.TextItem("Hall", 400, 300, 9)]
    assert t.read_text(SHEET, given) == (given, [])


def test_ocr_that_cannot_load_is_an_issue(monkeypatch):
    def broken():
        raise ImportError("libGL.so.1")

    monkeypatch.setattr(t, "_engine", broken)
    items, issues = t.read_text(SHEET)
    assert items == []
    assert [i.code for i in issues] == ["ocr_unavailable"]


def test_failed_and_capped_clusters_are_reported(monkeypatch):
    def broken(_image, **_):
        raise RuntimeError("boom")

    monkeypatch.setattr(t, "_engine", lambda: broken)
    two = SHEET + traced("LAH", 100, 100, 1.5)
    _, issues = t.read_text(two, settings=t.TextSettings(max_clusters=1))
    assert [i.code for i in issues] == ["text_clusters_capped", "ocr_failed"]


def test_cluster_picture_is_capped():
    seen = []

    def spy(image, **_):
        seen.append(image.shape[0] * image.shape[1])
        return None, 0

    (cluster,), _ = t.text_clusters(SHEET)
    t._read_cluster(spy, cluster, t.TextSettings(max_cluster_px=20_000))
    assert seen[0] <= 20_500


@pytest.mark.parametrize(("note", "n"), [
    ("1:50", 50), ("SCALE 1 : 100", 100), ('scale 1/4"=1\'', 48), ("¼″ = 1′-0″", 48), ('1 1/2" = 1 ft', 8),
    ('1/0" = 1\'', None), ("11:30", None), ("1:2.5", None), ("CHAMBER", None),
])
def test_scale_note(note, n):
    assert t.parse_scale_note(note) == n


@pytest.mark.parametrize(("label", "found"), [
    ("15 x 20", ((15, 20), None)), ("12'-6\"", ((12.5,), "ft")), ("15'0\" × 20'6\"", ((15, 20.5), "ft")),
    ("12' x 14", ((12, 14), "ft")), ('6"', ((6,), "in")), ("3,5 m", ((3.5,), "m")),
    ("3500mm x 4000mm", ((3500, 4000), "mm")),
    ("1,200 x 2,400", ((1200, 2400), None)), ("1,200 mm", ((1200,), "mm")), ("1,200", None), ("1,200 m", None),
    ("0,500 m", ((0.5,), "m")), ("3 m x 4 ft", None), ("177", None), ("BATH 2", None),
])
def test_dimension(label, found):
    assert t.parse_dimension(label) == found


@pytest.mark.parametrize(("title", "floor"), [
    ("-FIRST FLOOR PLAN-", "first floor"), ("Ground-floor", "ground floor"), ("2nd storey", "2nd floor"),
    ("BASEMENT PLAN", "basement"), ("LIVING ROOM", None),
])
def test_floor_title(title, floor):
    assert t.parse_floor_title(title) == floor


def test_split_words_of_one_line_are_joined():
    words = [((130, 10, 180, 30), "ROOM", 12), ((10, 10, 120, 30), "LIVING", 14), ((10, 50, 120, 70), "PANTRY", 14),
             ((400, 10, 450, 30), "CLOS", 14)]
    assert [(i.text, i.height) for i in t._lines(words)] == [("LIVING ROOM", 14), ("PANTRY", 14), ("CLOS", 14)]


def test_dense_lettering_clusters_in_linear_time():
    # 40 000 glyphs sharing the same x range: pairwise comparison would take minutes
    dense = [((x, y * 0.01), (x + 3, y * 0.01 + 3)) for x in (100, 110) for y in range(20_000)]
    start = time.monotonic()
    clusters, skipped = t.text_clusters(OUTLINE + dense)
    assert time.monotonic() - start < 20
    assert (len(clusters), skipped) == (1, 0)


@pytest.mark.parametrize(("limits", "code"), [
    ({"max_total_px": 1}, "text_budget_reached"), ({"max_seconds": 0}, "text_budget_reached"),
    ({"max_glyphs": 3}, "text_glyphs_capped"),
])
def test_limits_are_reported(monkeypatch, limits, code):
    monkeypatch.setattr(t, "_engine", lambda: lambda _image, **_: (None, 0))
    two = SHEET + traced("LAH", 100, 100, 1.5)
    _, issues = t.read_text(two, settings=t.TextSettings(**limits))
    assert code in [i.code for i in issues]
