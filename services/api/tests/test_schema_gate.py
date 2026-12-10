import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.engine.canonical.model import ModelTooNew, load_project
from api.main import _model_too_new, app  # noqa: F401

FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "expected" / "fixture_a.canonical.json"


def test_newer_schema_is_refused_with_a_clear_error():
    with pytest.raises(ModelTooNew, match="newer than this server"):
        load_project(json.dumps({"schema_version": "9.0.0"}))


def test_current_schema_loads():
    p = load_project((FIXTURE).read_text("utf-8"))
    assert p.buildings


def test_newer_schema_maps_to_409():
    @app.get("/_too_new")
    def _boom():
        raise ModelTooNew("x")

    r = TestClient(app, raise_server_exceptions=False).get("/_too_new")
    assert r.status_code == 409 and "newer" in r.json()["detail"]


def test_dict_loader_has_the_same_gate():
    from api.engine.canonical.model import load_canonical_dict

    with pytest.raises(ModelTooNew):
        load_canonical_dict(json.dumps({"schema_version": "9.0.0"}))
    assert load_canonical_dict(FIXTURE.read_text("utf-8"))["buildings"]
