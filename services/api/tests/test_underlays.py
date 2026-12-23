"""Trace-assist underlays (Phase 1/25): image checks, user-given calibration, empty floor, traced walls."""

import dataclasses
import io
import math
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from api import jobs, underlays
from api.engine.settings import DEFAULTS
from api.main import app

INPUT = Path(__file__).resolve().parents[3] / "fixtures" / "input"
P = "/api/v1/projects"


def _png(w=400, h=300, fmt="PNG", mode="RGB") -> bytes:
    out = io.BytesIO()
    Image.new(mode, (w, h), "white").save(out, fmt)
    return out.getvalue()


def test_calibration_is_user_provided_and_checked():
    c = underlays.calibration((0, 0), (300, 400), 5000)  # 500 px apart
    assert c["mm_per_px"] == pytest.approx(10) and c["source"] == "user_provided"
    with pytest.raises(ValueError, match="px apart"):
        underlays.calibration((1, 1), (2, 2), 1000)
    for bad in (0, -5, math.inf, math.nan):
        with pytest.raises(ValueError, match="positive"):
            underlays.calibration((0, 0), (100, 0), bad)


def test_images_are_judged_by_content_and_capped(monkeypatch):
    png, w, h = underlays.normalize(_png())
    assert (w, h) == (400, 300) and png[:8] == b"\x89PNG\r\n\x1a\n"
    jpg, w, h = underlays.normalize(_png(fmt="JPEG"))  # JPEG is re-encoded as PNG
    assert jpg[:4] == b"\x89PNG"
    rgba, *_ = underlays.normalize(_png(mode="RGBA"))
    assert Image.open(io.BytesIO(rgba)).mode == "RGB"  # alpha is dropped
    # black lines on a transparent background: the background becomes white, the lines stay black
    clear = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    clear.paste((0, 0, 0, 255), (10, 10, 60, 20))
    buf = io.BytesIO()
    clear.save(buf, "PNG")
    out = Image.open(io.BytesIO(underlays.normalize(buf.getvalue())[0]))
    assert out.getpixel((150, 80)) == (255, 255, 255) and out.getpixel((30, 15)) == (0, 0, 0)
    # EXIF orientation 6 (rotate to upright): a 200x100 landscape file is stored 100x200
    photo = Image.new("RGB", (200, 100), "white")
    exif = Image.Exif()
    exif[0x0112] = 6
    buf = io.BytesIO()
    photo.save(buf, "JPEG", exif=exif)
    _, w, h = underlays.normalize(buf.getvalue())
    assert (w, h) == (100, 200)
    for bad, msg in ((_png(fmt="GIF"), "not a readable"), (b"MZ\x90\x00 not an image", "not a readable"), (b"", "not a readable")):
        with pytest.raises(ValueError, match=msg):
            underlays.normalize(bad)
    small = dataclasses.replace(DEFAULTS, underlay_max_pixels=1000, underlay_max_bytes=2000)
    monkeypatch.setattr(underlays, "DEFAULTS", small)
    with pytest.raises(ValueError, match="pixels"):
        underlays.normalize(_png(100, 100))  # a small file with too many pixels: the decompression-bomb case
    with pytest.raises(ValueError, match="MB"):
        underlays.normalize(b"x" * 3000)
    monkeypatch.setattr(underlays, "DEFAULTS", dataclasses.replace(DEFAULTS, underlay_max_side_px=100))
    _, w, h = underlays.normalize(_png(400, 300))
    assert (w, h) == (100, 75)  # downscaled, aspect kept


def test_a_pdf_page_is_rendered_as_the_picture():
    for name in ("fixture_raster.pdf", "fixture_plan.pdf"):
        png, w, h = underlays.normalize((INPUT / name).read_bytes())
        assert w > 100 and h > 100 and png[:4] == b"\x89PNG"
    with pytest.raises(ValueError, match="could not be opened"):
        underlays.normalize(b"%PDF-1.4\nbroken")


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(jobs, "submit", lambda job_id: None)
    return TestClient(app)


def _trace(c, **q):
    return c.post("/api/v1/trace/floors", params={"floor_name": "Ground", "project_name": "Traced", **q}, content=_png())


def test_empty_floor_from_an_image_then_calibrate_and_trace(client):
    r = _trace(client, filename="scan.png")
    assert r.status_code == 201, r.text
    body = r.json()
    pid, fid = body["project_id"], body["floor"]["id"]
    assert body["floor"]["underlay"]["calibration"] is None
    assert "trace_floor_empty" in {i["code"] for i in body["issues"]}  # empty is reported, not hidden
    m = client.get(f"{P}/{pid}").json()
    assert m["floors"][0]["underlay"]["width_px"] == 400
    img = client.get(f"{P}/{pid}/floors/{fid}/underlay")
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert img.headers["cache-control"] == "private, no-cache" and "etag" in img.headers  # revalidated, not cached for an hour
    assert client.get(f"{P}/{pid}/floors/{fid}/underlay", headers={"if-none-match": img.headers["etag"]}).status_code == 304
    plan = client.get(f"{P}/{pid}/floors/{fid}/plan").json()
    assert plan["source"]["segments"] == [] and plan["model"]["walls"] == []
    assert plan["underlay"]["url"].endswith("/underlay") and plan["underlay"]["calibration"] is None
    # two clicks on the image + a real distance
    url = f"{P}/{pid}/floors/{fid}/underlay/calibration"
    assert client.put(url, json={"p1": [0, 0], "p2": [3, 4], "distance_mm": 1000}).status_code == 422  # too close
    assert client.put(url, json={"p1": [0, 0], "p2": [900, 0], "distance_mm": 1000}).status_code == 422  # off the image
    assert client.put(url, json={"p1": [0, 0], "p2": [100, 0], "distance_mm": -1}).status_code == 422
    n = len(client.get(f"{P}/{pid}/versions").json())
    r = client.put(url, json={"p1": [0, 100], "p2": [300, 350], "distance_mm": 5000})
    assert r.status_code == 422  # (300, 350) is below the 300 px high image
    r = client.put(url, json={"p1": [0, 100], "p2": [300, 100], "distance_mm": 6000})
    assert r.status_code == 200 and r.json()["calibration"]["mm_per_px"] == pytest.approx(20)
    cal = client.get(f"{P}/{pid}").json()["floors"][0]["underlay"]["calibration"]
    assert cal["source"] == "user_provided" and cal["distance_mm"] == 6000
    assert len(client.get(f"{P}/{pid}/versions").json()) == n + 1
    # trace a wall with the normal editing ops; the server builds the floor from them
    edit = {"op": "add_wall", "id": "e1", "start": [0, 0], "end": [4000, 0], "thickness": 200}
    jid = client.put(f"/api/v1/jobs/projects/{pid}/floors/{fid}/edits", json={"edits": [edit]}).json()["job_id"]
    jobs.execute(jid)
    job = client.get(f"/api/v1/jobs/{jid}").json()
    assert job["stage"] == "done", job
    plan = client.get(f"{P}/{pid}/floors/{fid}/plan").json()
    assert len(plan["model"]["walls"]) == 1 and plan["model"]["walls"][0]["provenance"] == "user_modified"
    assert plan["underlay"]["calibration"]["source"] == "user_provided"  # kept through the replay


def test_access_and_bad_input(client):
    assert client.post("/api/v1/trace/floors", params={"floor_name": "G"}, content=_png()).status_code == 422  # no project
    assert client.post("/api/v1/trace/floors", params={"floor_name": "G", "project_name": "x", "project_id": "y"},
                       content=_png()).status_code == 422
    assert client.post("/api/v1/trace/floors", params={"floor_name": "G", "project_name": "x"}, content=b"").status_code == 422
    assert client.post("/api/v1/trace/floors", params={"floor_name": "G", "project_name": "x"},
                       content=b"GIF89a....").status_code == 422
    r = _trace(client)
    pid, fid = r.json()["project_id"], r.json()["floor"]["id"]
    other = TestClient(app)  # another user
    assert other.get(f"{P}/{pid}/floors/{fid}/underlay").status_code == 404
    assert other.put(f"{P}/{pid}/floors/{fid}/underlay/calibration",
                     json={"p1": [0, 0], "p2": [100, 0], "distance_mm": 1000}).status_code == 404
    assert other.post("/api/v1/trace/floors", params={"floor_name": "G", "project_id": pid}, content=_png()).status_code == 404
    # a second traced floor joins the project
    again = client.post("/api/v1/trace/floors", params={"floor_name": "First", "project_id": pid, "elevation": 3000}, content=_png())
    assert again.status_code == 201 and len(client.get(f"{P}/{pid}").json()["floors"]) == 2


def test_an_empty_floor_builds_a_loadable_glb(tmp_path):
    import trimesh

    from api.engine.adapters.dxf.reader import make_blank_dxf, read_dxf
    from api.pipeline import write_artifacts

    src = tmp_path / "blank.dxf"
    make_blank_dxf(src)
    names = write_artifacts(read_dxf(src, 3000, ceiling_height=2700), tmp_path / "out", "model")
    assert "model.glb" in names
    assert len(trimesh.load(tmp_path / "out" / "model.glb", file_type="glb").geometry) == 0
    # an unmarked empty drawing still blocks
    import ezdxf

    plain = tmp_path / "plain.dxf"
    doc = ezdxf.new("R2018", setup=False)
    doc.units = ezdxf.units.MM
    doc.saveas(plain)
    assert {i.code for i in read_dxf(plain, 3000).issues} >= {"no_walls", "no_plan_geometry"}


def test_a_stranger_cannot_add_a_traced_floor_and_leaves_nothing_behind(client, tmp_path):
    pid = _trace(client).json()["project_id"]
    before = sorted(p.name for p in tmp_path.glob("*.dxf"))
    other = TestClient(app)
    r = other.post("/api/v1/trace/floors", params={"floor_name": "G", "project_id": pid}, content=_png())
    assert r.status_code == 404
    assert sorted(p.name for p in tmp_path.glob("*.dxf")) == before  # no blank DXF written for the refused request


def test_failed_trace_floor_leaves_the_data_dir_unchanged(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    c = TestClient(app)
    first = c.post("/api/v1/trace/floors", params={"floor_name": "G", "project_name": "T", "elevation": 0}, content=_png())
    assert first.status_code == 201, first.text
    pid = first.json()["project_id"]
    before = {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*")}
    dup = c.post("/api/v1/trace/floors", params={"floor_name": "G", "project_id": pid, "elevation": 3000}, content=_png())
    assert dup.status_code == 422
    assert {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*")} == before


def test_a_scale_change_leaves_a_traced_floor_alone(client, monkeypatch):
    monkeypatch.setattr(jobs, "submit", lambda _: None)
    pid = _trace(client).json()["project_id"]
    job = client.post(f"/api/v1/jobs/projects/{pid}/parameters", json={"scale_ratio": 50}).json()
    jobs.execute(job["job_id"])
    assert client.get(f"/api/v1/jobs/{job['job_id']}").json()["status"] == "succeeded"
    assert "scale" not in client.get(f"/api/v1/projects/{pid}").json()["floors"][0]


def _plan_picture() -> bytes:
    """A 800 x 600 px picture: a room (filled bars 12 px thick, one cross wall), a text block and a hatched patch."""
    import cv2
    import numpy as np

    img = np.full((600, 800), 255, np.uint8)
    for a, b in [((100, 100), (500, 100)), ((100, 400), (500, 400)), ((100, 100), (100, 400)), ((500, 100), (500, 400)), ((300, 100), (300, 400))]:
        cv2.line(img, a, b, 0, 12)
    for i in range(0, 120, 8):  # hatch: many close parallel lines
        cv2.line(img, (600 + i, 100), (620 + i, 380), 0, 1)
    cv2.putText(img, "The quick brown fox jumps over lazy dogs", (40, 500), cv2.FONT_HERSHEY_SIMPLEX, 0.8, 0, 2)
    return cv2.imencode(".png", img)[1].tobytes()


def test_detector_finds_the_drawn_walls_and_nothing_in_text_or_hatch():
    from api.engine.perceive.raster import detect

    walls = detect(_plan_picture(), 10.0, ocr=False)["walls"]  # 10 mm per pixel; plan y = (600 - py) * 10
    assert walls and all(100 <= w["thickness"] <= 160 for w in walls)  # 12 px bars = 120 mm (+ edge pixels)
    def covered(a, b):  # share of the expected wall a -> b lying within 60 mm of a found wall's centreline
        n = 40
        hit = 0
        for k in range(n + 1):
            p = [a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n]
            for w in walls:
                (x0, y0), (x1, y1) = w["start"], w["end"]
                d2 = (x1 - x0) ** 2 + (y1 - y0) ** 2
                t = max(0, min(1, ((p[0] - x0) * (x1 - x0) + (p[1] - y0) * (y1 - y0)) / d2))
                if math.dist(p, (x0 + t * (x1 - x0), y0 + t * (y1 - y0))) <= 60:
                    hit += 1
                    break
        return hit / (n + 1)
    for a, b in [((1000, 5000), (5000, 5000)), ((1000, 2000), (5000, 2000)), ((1000, 2000), (1000, 5000)),
                 ((5000, 2000), (5000, 5000)), ((3000, 2000), (3000, 5000))]:
        assert covered(a, b) >= 0.8, (a, b, walls)
    for w in walls:  # nothing from the text (plan y 900..1200) or the hatch (plan x 6000..7300)
        for x, y in (w["start"], w["end"]):
            assert 1500 <= y <= 5200 and 800 <= x <= 5200, w


def _drawn(lines, width, size=(600, 800), extra=None) -> bytes:
    import cv2
    import numpy as np

    img = np.full(size, 255, np.uint8)
    for a, b in lines:
        cv2.line(img, a, b, 0, width)
    if extra:
        extra(img, cv2)
    return cv2.imencode(".png", img)[1].tobytes()


ROOM = [((100, 100), (500, 100)), ((100, 400), (500, 400)), ((100, 100), (100, 400)), ((500, 100), (500, 400)), ((300, 100), (300, 400))]


def test_a_plan_of_single_thin_lines_gives_walls_with_assumed_thickness_and_closed_rooms():
    from shapely.geometry import LineString
    from shapely.ops import polygonize, unary_union

    from api.engine.perceive.raster import detect

    walls = detect(_drawn(ROOM, 2), 10.0, ocr=False)["walls"]
    assert len(walls) == 5 and all(w["kind"] == "single" and w["thickness"] == DEFAULTS.raster_single_thickness_mm for w in walls)
    rooms = list(polygonize(unary_union([LineString([w["start"], w["end"]]) for w in walls])))
    assert len(rooms) == 2  # the cross wall splits the outline into two closed rooms: its ends meet the outline
    assert all(w["kind"] == "double" for w in detect(_plan_picture(), 10.0, ocr=False)["walls"])  # measured thickness


def test_the_longest_pieces_are_kept_when_a_picture_has_more_pieces_than_the_cap(monkeypatch):
    from api.engine.perceive import raster

    monkeypatch.setattr(raster, "MAX_PIECES", 40)
    noise = [((x, y), (x + 14, y)) for x in range(10, 590, 20) for y in range(500, 790, 12)]  # far more short pieces than the cap
    walls = raster.detect(_drawn([*noise, *ROOM], 2, size=(800, 600)), 10.0, ocr=False)["walls"]
    assert len([w for w in walls if w["kind"] == "single"]) >= 5  # the room's walls survive the cap


def test_a_single_line_on_a_double_line_wall_is_dropped():
    import numpy as np

    from api.engine.perceive.raster import _from_piece, _singles

    double = {"p": (np.array([100.0, 100.0]), np.array([500.0, 100.0])), "t": 120.0, "kind": "double"}  # 12 px thick at 10 mm/px
    frame = [_from_piece(100, 100, 100, 400), _from_piece(500, 100, 500, 400), _from_piece(100, 400, 500, 400), _from_piece(300, 100, 300, 400)]
    at = lambda y, doubles: [w for w in _singles(frame + [_from_piece(100, y, 500, y)], set(), doubles, 10.0, DEFAULTS)
                             if np.allclose([w["p"][0][1], w["p"][1][1]], y)]
    assert at(100, []) and at(100, [])[0]["kind"] == "single"  # alone it is a one-line wall
    assert not at(100, [double])  # on the centreline of a double wall: dropped
    assert not at(105, [double])  # on its face (5 px off the centreline, 6 px half thickness)
    assert at(250, [double])  # elsewhere it stays


def test_a_dangling_single_line_and_single_line_hatch_are_not_suggested():
    from api.engine.perceive.raster import detect

    singles = lambda extra: [w for w in detect(_drawn(ROOM + extra, 2), 10.0, ocr=False)["walls"] if w["kind"] == "single"]
    assert len(singles([])) == 5
    assert len(singles([((100, 250), (260, 250))])) == 5  # one end stops 40 px (400 mm) short of the cross wall: not joined
    hatch = [((110, y), (290, y)) for y in range(130, 380, 8)]  # dense parallel lines between two walls
    assert not [w for w in singles(hatch) if w["start"][1] == w["end"][1] and 2100 < w["start"][1] < 4900]  # none of the hatch lines (the frame lines next to it may go too)


def test_a_dimension_line_with_ticks_and_text_is_not_a_wall():
    from api.engine.perceive.raster import detect

    def dimension(img, cv2):
        cv2.line(img, (100, 40), (500, 40), 0, 2)
        for x in (100, 500):
            cv2.line(img, (x, 30), (x, 50), 0, 2)
        cv2.putText(img, "4000", (270, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.6, 0, 2)

    walls = detect(_drawn(ROOM, 2, extra=dimension), 10.0, ocr=False)["walls"]
    assert len(walls) == 5 and all(w["start"][1] <= 5200 and w["end"][1] <= 5200 for w in walls)  # plan y of the dimension is 5600


def test_wall_ends_meet_at_the_corners():
    from api.engine.perceive.raster import detect

    walls = detect(_plan_picture(), 10.0, ocr=False)["walls"]
    for corner in [(1000, 5000), (5000, 5000), (1000, 2000), (5000, 2000)]:  # the drawn corners, plan mm
        ends = [e for w in walls for e in (w["start"], w["end"]) if math.dist(e, corner) < 300]
        assert len(ends) >= 2, corner
        assert max(math.dist(a, b) for a in ends for b in ends) <= 1.0, (corner, ends)


def test_a_cross_wall_does_not_split_the_wall_it_meets():
    from api.engine.perceive.raster import detect

    walls = detect(_plan_picture(), 10.0, ocr=False)["walls"]
    for y in (5000, 2000):  # the two long walls the cross wall (x 3000) meets
        along = [w for w in walls if abs(w["start"][1] - y) < 100 and abs(w["end"][1] - y) < 100]
        assert len(along) == 1 and abs(along[0]["end"][0] - along[0]["start"][0]) >= 3900, along


def test_an_unreadable_picture_is_a_plain_422_and_a_noisy_one_is_capped(client, monkeypatch):
    import dataclasses

    from api.engine.perceive import raster

    with pytest.raises(ValueError, match="could not be read"):
        raster.detect(b"not a picture", 10.0)
    body = client.post("/api/v1/trace/floors", params={"floor_name": "G", "project_name": "T"}, content=_plan_picture()).json()
    pid, fid = body["project_id"], body["floor"]["id"]
    client.put(f"{P}/{pid}/floors/{fid}/underlay/calibration", json={"p1": [0, 100], "p2": [100, 100], "distance_mm": 1000})
    monkeypatch.setattr(underlays, "detect", lambda *a, **k: raster.detect(b"not a picture", 10.0))
    underlays._suggest.cache_clear()
    r = client.get(f"{P}/{pid}/floors/{fid}/underlay/suggestions")
    assert r.status_code == 422 and "could not be read" in r.json()["detail"]
    capped = dataclasses.replace(DEFAULTS, raster_max_lines=3)
    out = raster.detect(_plan_picture(), 10.0, ocr=False, s=capped)
    assert out["truncated"] is True and not raster.detect(_plan_picture(), 10.0, ocr=False)["truncated"]


def test_suggestions_need_the_scale_and_are_cached(client, monkeypatch):
    body = client.post("/api/v1/trace/floors", params={"floor_name": "G", "project_name": "T"}, content=_plan_picture()).json()
    pid, fid = body["project_id"], body["floor"]["id"]
    url = f"{P}/{pid}/floors/{fid}/underlay/suggestions"
    r = client.get(url)
    assert r.status_code == 409 and "scale" in r.json()["detail"]
    client.put(f"{P}/{pid}/floors/{fid}/underlay/calibration", json={"p1": [0, 100], "p2": [100, 100], "distance_mm": 1000})
    calls = []
    real = underlays.detect
    monkeypatch.setattr(underlays, "detect", lambda *a, **k: calls.append(1) or real(*a, ocr=False))
    underlays._suggest.cache_clear()
    first = client.get(url)
    assert first.status_code == 200 and first.json()["walls"]
    assert client.get(url).json() == first.json() and len(calls) == 1  # cached per picture and scale
    assert client.get(f"{P}/nope/floors/{fid}/underlay/suggestions").status_code in (403, 404)


def test_suggestions_refuse_when_another_detect_holds_the_lock(client, monkeypatch):
    body = client.post("/api/v1/trace/floors", params={"floor_name": "G", "project_name": "T"}, content=_plan_picture()).json()
    pid, fid = body["project_id"], body["floor"]["id"]
    client.put(f"{P}/{pid}/floors/{fid}/underlay/calibration", json={"p1": [0, 100], "p2": [100, 100], "distance_mm": 1000})
    monkeypatch.setattr(underlays, "DEFAULTS", dataclasses.replace(DEFAULTS, parser_wait_s=0.1))
    with underlays._suggest_lock:
        r = client.get(f"{P}/{pid}/floors/{fid}/underlay/suggestions")
    assert r.status_code == 429


def test_a_confirmed_suggestion_is_user_provided(client):
    body = _trace(client).json()
    pid, fid = body["project_id"], body["floor"]["id"]
    client.put(f"{P}/{pid}/floors/{fid}/underlay/calibration", json={"p1": [0, 100], "p2": [300, 100], "distance_mm": 6000})
    edit = {"op": "add_wall", "id": "e1", "start": [0, 0], "end": [4000, 0], "thickness": 200, "note": "confirmed from picture suggestion"}
    jid = client.put(f"/api/v1/jobs/projects/{pid}/floors/{fid}/edits", json={"edits": [edit]}).json()["job_id"]
    jobs.execute(jid)
    assert client.get(f"/api/v1/jobs/{jid}").json()["stage"] == "done"
    walls = client.get(f"{P}/{pid}/floors/{fid}/plan").json()["model"]["walls"]
    assert len(walls) == 1 and walls[0]["provenance"] == "user_provided"


def _right_wall_pieces(extra, width=12):
    from api.engine.perceive.raster import detect

    walls = detect(_drawn(ROOM, width, extra=extra), 10.0, ocr=False)["walls"]
    return [w for w in walls if abs(w["start"][0] - 5000) < 100 and abs(w["end"][0] - 5000) < 100]  # plan x of the wall at px 500


@pytest.mark.parametrize("right", [497, 494, 490, 484])  # the lettering ends inside the wall, on its face, and short of it
def test_lettering_touching_one_wall_face_does_not_split_the_wall(right):
    def kitchen(img, cv2):
        tw = cv2.getTextSize("KITCHEN", cv2.FONT_HERSHEY_SIMPLEX, 1.2, 3)[0][0]
        cv2.putText(img, "KITCHEN", (right - tw, 270), cv2.FONT_HERSHEY_SIMPLEX, 1.2, 0, 3)

    assert len(_right_wall_pieces(kitchen)) == 1


def test_a_door_gap_in_both_faces_keeps_the_wall_split():
    def door(img, cv2):
        cv2.rectangle(img, (480, 250), (520, 280), 255, -1)  # clears both faces and the wall between

    assert len(_right_wall_pieces(door)) == 2


@pytest.mark.parametrize("off", [2, 3])  # px outside the face line: near enough to count as the face
def test_short_strokes_along_a_face_across_a_door_gap_keep_the_wall_split(off):
    def door_with_lettering(img, cv2):
        cv2.rectangle(img, (480, 250), (520, 280), 255, -1)
        for x in (494 - off, 506 + off):  # both faces, stroke by stroke across the whole gap
            for y in range(248, 282, 17):
                cv2.line(img, (x, y), (x, min(y + 14, 282)), 0, 2)

    assert len(_right_wall_pieces(door_with_lettering)) == 2


def test_lettering_strokes_past_a_wall_end_and_along_its_faces_do_not_lengthen_the_wall():
    from api.engine.perceive.raster import detect

    def wall(img, cv2):
        cv2.rectangle(img, (100, 294), (500, 306), 0, -1)  # square end: faces at y 294 and 306, ending at x 500

    def labelled(img, cv2):
        wall(img, cv2)
        for y in (294, 306):
            for x in (506, 529, 552):  # 18 px strokes, each about 5 px past the one before
                cv2.line(img, (x, y), (x + 18, y), 0, 2)

    ends = lambda extra: [(w["start"], w["end"]) for w in detect(_drawn([], 1, extra=extra), 10.0, ocr=False)["walls"]]
    plain = ends(wall)
    assert len(plain) == 1 and ends(labelled) == plain


def test_a_face_broken_by_a_small_gap_is_still_one_line():
    from api.engine.perceive import raster

    [line] = raster.merge_collinear([raster._from_piece(0, 0, 100, 0), raster._from_piece(106, 0, 200, 0)])
    assert line.extent == (0, 200)


def test_a_noisy_picture_is_not_quadratic_in_its_pieces():
    import random
    import time

    from api.engine.perceive import raster

    rnd = random.Random(1)
    pieces = []
    for _ in range(3000):
        x, y, n = rnd.uniform(0, 3000), rnd.uniform(0, 2000), rnd.uniform(30, 300)
        pieces.append(raster._from_piece(x, y, x + n, y + rnd.uniform(-2, 2)) if rnd.random() < 0.5 else raster._from_piece(x, y, x + rnd.uniform(-2, 2), y + n))
    start = time.perf_counter()
    lines = sorted(raster.merge_collinear(pieces), key=lambda l: -l.length)[: DEFAULTS.raster_max_lines]
    walls, used = raster._pair(lines, 10.0, DEFAULTS)
    raster._singles(lines, used, walls, 10.0, DEFAULTS)
    assert time.perf_counter() - start < 5  # the loop version took 15 s for the merge alone; about 1 s now


def test_walls_built_by_an_automatic_picture_read_raise_one_flag_and_hand_confirmed_ones_do_not():
    from api.engine.edits import PICTURE_AUTO_NOTE, AddWall, auto_read_issue

    wall = lambda i, note: AddWall(op="add_wall", id=i, start=(0, 0), end=(1000, 0), thickness=100, note=note)
    assert auto_read_issue([wall("e1", "confirmed from picture suggestion"), wall("e2", None)]) == []
    [issue] = auto_read_issue([wall("e0", None), wall("e1", PICTURE_AUTO_NOTE), wall("e2", PICTURE_AUTO_NOTE)])
    assert issue.code == "picture_auto_read" and issue.severity == "warning"
    assert [r.entity_handle for r in issue.sources] == ["e1", "e2"] and "2 wall(s)" in issue.message
    # any later edit means the user has been in the plan: reviewed, no warning
    assert auto_read_issue([wall("e1", PICTURE_AUTO_NOTE), wall("e2", None)]) == []
    assert auto_read_issue([wall("e1", None), wall("e2", PICTURE_AUTO_NOTE)])[0].code == "picture_auto_read"
