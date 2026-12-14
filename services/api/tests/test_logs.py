import json

from fastapi.testclient import TestClient

from api import jobs
from api.main import app


def test_5xx_and_job_failures_are_logged_as_json_with_the_request_id(monkeypatch, tmp_path):
    path = tmp_path / "api.log"
    monkeypatch.setenv("LOG_FILE", str(path))
    with TestClient(app) as client:
        monkeypatch.setattr("api.main.session", lambda: 1 / 0)
        r = client.get("/health", params={"share": "secret-token"})
        monkeypatch.setattr(jobs, "_set", lambda *a, **k: None)
        jobs._fail("abc", "boom")
    assert r.status_code == 503
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    served = next(x for x in rows if x["message"] == "GET /health -> 503")
    assert served["level"] == "ERROR" and served["request_id"] == r.headers["x-request-id"]
    assert any(x["message"] == "job abc failed: boom" for x in rows)
    assert "secret-token" not in "".join(x["message"] for x in rows if x["logger"].startswith("api"))
