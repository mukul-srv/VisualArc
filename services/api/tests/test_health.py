from fastapi.testclient import TestClient

from api.main import app


def test_health() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_cors_allows_local_web_origin_only():
    c = TestClient(app)
    ok = c.get("/health", headers={"Origin": "http://localhost:3000"})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:3000"
    bad = c.get("/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in bad.headers


def test_health_503_when_db_fails(monkeypatch):
    import api.main as m

    def broken():
        raise RuntimeError("db down")

    monkeypatch.setattr(m, "session", broken)
    c = TestClient(app)
    assert c.get("/health").status_code == 503
    assert c.get("/health/live").status_code == 200


def test_cors_preflight_allows_put():
    r = TestClient(app).options(
        "/health", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "PUT"}
    )
    assert "PUT" in r.headers["access-control-allow-methods"]


def test_health_reports_bake_only_when_blender_runs(monkeypatch):
    import sys

    monkeypatch.delenv("BAKE_BLENDER", raising=False)
    assert TestClient(app).get("/health").json()["bake"] is False
    monkeypatch.setenv("BAKE_BLENDER", "/no/such/blender")
    assert TestClient(app).get("/health").json()["bake"] is False
    monkeypatch.setenv("BAKE_BLENDER", sys.executable)
    assert TestClient(app).get("/health").json()["bake"] is True
