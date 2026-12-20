import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import layer_conventions, uploads
from api.engine.adapters.dxf import inspect, reader
from api.main import app

FIXTURE_A = Path(__file__).resolve().parents[3] / "fixtures" / "input" / "fixture_a.dxf"
URL = "/api/v1/uploads"


@pytest.fixture(autouse=True)
def _in_process(monkeypatch):
    # these tests patch the parser, so it must run in this process (the child process is covered in test_uploads)
    for mod in (uploads, layer_conventions):
        monkeypatch.setattr(mod, "isolated", lambda fn, *args, **_: fn(*args))


def test_slow_parse_does_not_block_health(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    real = uploads.read_dxf
    monkeypatch.setattr(uploads, "read_dxf", lambda *a, **k: (time.sleep(2), real(*a, **k))[1])
    with TestClient(app) as client:
        done = threading.Thread(target=lambda: client.post(URL, content=FIXTURE_A.read_bytes()))
        done.start()
        time.sleep(0.5)  # the upload is inside the sleeping parse
        t = time.perf_counter()
        assert client.get("/health").status_code == 200
        assert time.perf_counter() - t < 0.2
        done.join()


def test_dxf_upload_loads_the_document_once(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    calls = []
    real = reader.load_doc
    for mod in (uploads, reader, inspect, layer_conventions):
        monkeypatch.setattr(mod, "load_doc", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    assert TestClient(app).post(URL, content=FIXTURE_A.read_bytes()).status_code == 201
    assert len(calls) == 1


def test_upload_row_is_written_off_the_event_loop(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    real = uploads._record_upload
    threads = []
    monkeypatch.setattr(uploads, "_record_upload", lambda *a: (threads.append(threading.current_thread()), real(*a))[1])
    assert TestClient(app).post(URL, content=FIXTURE_A.read_bytes()).status_code == 201
    assert threads and all(t.name.startswith("AnyIO worker") for t in threads)


def test_layers_endpoint_loads_the_document_once(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    c = TestClient(app)
    uid = c.post(URL, content=FIXTURE_A.read_bytes()).json()["upload_id"]
    calls = []
    real = reader.load_doc
    for mod in (uploads, reader, inspect, layer_conventions):
        monkeypatch.setattr(mod, "load_doc", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    r = c.post(f"/api/v1/uploads/{uid}/layers", json={"preset": "aia", "mapping": {}})
    assert r.status_code == 200 and len(calls) == 1
