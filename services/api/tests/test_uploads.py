import io
from pathlib import Path

import ezdxf
import pytest
from fastapi.testclient import TestClient
from jobhelp import generate

from api.engine.settings import DEFAULTS
from api.main import app

FIXTURE_A = Path(__file__).resolve().parents[3] / "fixtures" / "input" / "fixture_a.dxf"
URL = "/api/v1/uploads"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    return TestClient(app)


def _stored(tmp_path: Path) -> list[Path]:
    return list(tmp_path.iterdir())


def test_valid_upload_returns_preflight(client, tmp_path):
    r = client.post(URL, content=FIXTURE_A.read_bytes())
    assert r.status_code == 201
    body = r.json()
    assert len(body["upload_id"]) == 32
    assert body["inventory"]["layers"] and body["inventory"]["entity_counts"]
    assert body["needs"] == []  # heights are not in the DXF but presets fill them, tagged
    codes = {i["code"]: i["severity"] for i in body["issues"]}
    assert codes["wall_height_defaulted"] == codes["ceiling_height_defaulted"] == "warning"
    assert "wall_height_missing" not in codes
    assert [p.name for p in _stored(tmp_path)] == [f"{body['upload_id']}.dxf"]


def test_unitless_upload_needs_units(client):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 0
    buf = io.StringIO()
    doc.write(buf)
    r = client.post(URL, content=buf.getvalue().encode())
    assert r.status_code == 201 and r.json()["needs"] == ["units"]


@pytest.mark.parametrize(
    "payload", [b"hello, not a dxf", FIXTURE_A.read_bytes()[:300], b""]
)
def test_invalid_upload_rejected_422_and_cleaned_up(client, tmp_path, payload):
    r = client.post(URL, content=payload)
    assert r.status_code == 422 and r.json()["detail"]
    assert "Traceback" not in r.text
    assert _stored(tmp_path) == []


def test_oversized_upload_rejected_413_and_cleaned_up(client, tmp_path, monkeypatch):
    monkeypatch.setattr("api.uploads.DEFAULTS", DEFAULTS.__class__(max_dxf_bytes=1000))
    r = client.post(URL, content=FIXTURE_A.read_bytes())
    assert r.status_code == 413
    assert _stored(tmp_path) == []


def test_oversized_chunked_upload_rejected_without_content_length(
    client, tmp_path, monkeypatch
):
    monkeypatch.setattr("api.uploads.DEFAULTS", DEFAULTS.__class__(max_dxf_bytes=1000))

    def gen():
        for _ in range(5):
            yield b"x" * 500

    assert client.post(URL, content=gen()).status_code == 413
    assert _stored(tmp_path) == []


def test_client_filename_never_used_as_path(client, tmp_path):
    r = client.post(
        URL,
        content=FIXTURE_A.read_bytes(),
        headers={
            "X-Filename": "../../evil.dxf",
            "Content-Disposition": "x; filename=../e",
        },
    )
    assert r.status_code == 201
    assert all(p.parent == tmp_path for p in _stored(tmp_path))


def test_error_message_does_not_leak_server_path(client, tmp_path):
    r = client.post(URL, content=b"hello, not a dxf")
    assert str(tmp_path) not in r.text and r.status_code == 422


def test_db_failure_leaves_no_orphan_blob(tmp_path, monkeypatch):
    from sqlalchemy.orm import Session

    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))

    def boom(self):
        raise RuntimeError("db down")

    monkeypatch.setattr(Session, "commit", boom)
    dxf = (Path(__file__).resolve().parents[3] / "fixtures" / "input" / "fixture_a.dxf").read_bytes()
    with pytest.raises(RuntimeError):
        TestClient(app).post("/api/v1/uploads", content=dxf)
    assert list(tmp_path.glob("*.dxf")) == []


def test_artifact_get_for_unknown_generation_creates_no_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    r = TestClient(app).get(f"/api/v1/generations/{'a' * 32}/artifacts/glb")
    assert r.status_code == 404
    assert not (tmp_path / "generations").exists()


def test_upload_count_cap_is_429_per_user(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MAX_USER_UPLOADS", "1")
    body = FIXTURE_A.read_bytes()
    assert client.post(URL, content=body).status_code == 201
    r = client.post(URL, content=body)
    assert r.status_code == 429 and "too many uploads" in r.json()["detail"]
    assert len(_stored(tmp_path)) == 1  # the refused body was never written
    assert TestClient(app).post(URL, content=body).status_code == 201  # another account is unaffected


def test_used_uploads_do_not_count_towards_the_cap(client, monkeypatch):
    monkeypatch.setenv("MAX_USER_UPLOADS", "1")
    body = FIXTURE_A.read_bytes()
    uid = client.post(URL, content=body).json()["upload_id"]
    assert client.post(URL, content=body).status_code == 429  # one unused upload fills the cap
    gen = {"upload_id": uid, "wall_height": 3000, "ceiling_height": 3000}
    assert generate(client, json=gen).status_code == 201  # now used
    assert client.post(URL, content=body).status_code == 201


@pytest.mark.parametrize("payload", [
    b"PK\x03\x04" + b"\0" * 100,  # a zip (ifcZIP, or a zip bomb)
    b'\xef\xbb\xbf<?xml version="1.0"?><!DOCTYPE a [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]><a>&b;</a>',
])
def test_zip_and_xml_uploads_are_refused_unread(client, tmp_path, payload):
    r = client.post(URL, content=payload)
    assert r.status_code == 422 and "not accepted" in r.json()["detail"]
    assert _stored(tmp_path) == []


def test_dxf_parse_honours_the_parser_timeout(client, monkeypatch):
    from dataclasses import replace

    from api.engine import isolate

    monkeypatch.setattr(isolate, "DEFAULTS", replace(DEFAULTS, parser_timeout_s=0.01))  # child start-up alone overruns
    r = client.post(URL, content=FIXTURE_A.read_bytes())
    assert r.status_code == 422 and "took longer" in r.json()["detail"]


def test_busy_server_gives_429_for_dxf_upload_and_layers(client, monkeypatch):
    import threading
    from dataclasses import replace

    from api.engine import limits

    full = threading.BoundedSemaphore(1)
    full.acquire()
    monkeypatch.setattr(limits, "_SLOTS", full)
    monkeypatch.setattr(limits, "DEFAULTS", replace(DEFAULTS, parser_wait_s=0.01))
    r = client.post(URL, content=FIXTURE_A.read_bytes())
    assert r.status_code == 429 and "busy" in r.json()["detail"]
    full.release()
    uid = client.post(URL, content=FIXTURE_A.read_bytes()).json()["upload_id"]
    full.acquire()
    r = client.post(f"{URL}/{uid}/layers", json={"preset": "aia", "mapping": {}})
    assert r.status_code == 429


PDF = FIXTURE_A.with_name("fixture_plan.pdf")


def test_pdf_over_the_dxf_cap_is_accepted(client):
    body = PDF.read_bytes()
    body += b"\n%" + b"0" * (int(8.4 * 2**20) - len(body))  # an 8.4 MB PDF: over the DXF cap, under its own
    assert len(body) > DEFAULTS.max_dxf_bytes
    assert client.post(URL, content=body).status_code == 201


def test_oversized_pdf_error_names_its_cap(client, tmp_path, monkeypatch):
    monkeypatch.setattr("api.uploads.DEFAULTS", DEFAULTS.__class__(max_pdf_bytes=2000))
    r = client.post(URL, content=PDF.read_bytes() + b"\n%" + b"0" * 3000)
    assert r.status_code == 413 and "PDF" in r.json()["detail"] and "MB" in r.json()["detail"]
    assert _stored(tmp_path) == []


def test_large_page_is_rendered_smaller_not_refused():
    from dataclasses import replace

    from api.engine.adapters.pdf.reader import render_first_page

    im = render_first_page(PDF.read_bytes(), replace(DEFAULTS, underlay_max_pixels=10_000))
    assert 0 < im.width * im.height <= 10_000 * 1.05


def test_delete_upload_frees_the_quota_slot_and_files(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MAX_USER_UPLOADS", "1")
    body = FIXTURE_A.read_bytes()
    uid = client.post(URL, content=body).json()["upload_id"]
    assert [u["id"] for u in client.get(URL).json()["uploads"]] == [uid]
    assert client.post(URL, content=body).status_code == 429
    assert client.delete(f"{URL}/{uid}").status_code == 204
    assert _stored(tmp_path) == [] or not any(uid in str(p) for p in _stored(tmp_path))
    assert client.get(URL).json() == {"uploads": []}
    assert client.delete(f"{URL}/{uid}").status_code == 404
    assert client.post(URL, content=body).status_code == 201
    assert TestClient(app).delete(f"{URL}/{uid}").status_code in (401, 404)  # another account cannot


def test_delete_of_an_upload_behind_a_built_model_is_409_and_keeps_files(client, tmp_path):
    from api.db import GenerationRow, session
    from api.storage import new_id
    uid = client.post(URL, content=FIXTURE_A.read_bytes()).json()["upload_id"]
    with session() as db, db.begin():
        db.add(GenerationRow(id=new_id(), blob_prefix="generations/x", request={"upload_id": uid}))
    assert client.delete(f"{URL}/{uid}").status_code == 409
    assert (tmp_path / f"{uid}.dxf").is_file()


def test_content_length_over_the_kind_cap_stops_streaming(client, monkeypatch):
    from api.engine.settings import DEFAULTS
    body = b"%PDF-1.4\n" + b"0" * 5000
    import dataclasses

    from api import uploads
    monkeypatch.setattr(uploads, "DEFAULTS", dataclasses.replace(DEFAULTS, max_pdf_bytes=2000))
    r = client.post(URL, content=body)
    assert r.status_code == 413 and "is limited to" in r.json()["detail"] and "this one is" not in r.json()["detail"]  # stopped while streaming
