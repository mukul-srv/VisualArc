import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from api.main import app, check_secrets

pytestmark = pytest.mark.anon


def _prod(monkeypatch, **env):
    base = {"ENV": "production", "SESSION_SECRET": "s", "AUTH_COOKIE_SECURE": "true",
            "SMTP_HOST": "smtp.example", "REQUIRE_EMAIL_VERIFICATION": "1",
            "TRUSTED_PROXY_HOPS": "1", "DATABASE_URL": "postgresql+psycopg://u:p@db/x"}
    for k, v in {**base, **env}.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)


def test_production_with_full_config_starts(monkeypatch):
    _prod(monkeypatch)
    check_secrets()


def test_production_refuses_insecure_cookie(monkeypatch):
    _prod(monkeypatch, AUTH_COOKIE_SECURE="false")
    with pytest.raises(RuntimeError, match="AUTH_COOKIE_SECURE"):
        check_secrets()


def test_production_refuses_verification_without_smtp(monkeypatch):
    _prod(monkeypatch, SMTP_HOST=None)
    with pytest.raises(RuntimeError, match="SMTP_HOST"):
        check_secrets()


def test_production_refuses_verification_off(monkeypatch):
    _prod(monkeypatch, REQUIRE_EMAIL_VERIFICATION="0")
    with pytest.raises(RuntimeError, match="REQUIRE_EMAIL_VERIFICATION"):
        check_secrets()


def test_production_refuses_missing_database_url(monkeypatch):
    _prod(monkeypatch, DATABASE_URL=None)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        check_secrets()


def test_auth_responses_are_nosniff_and_no_store():
    r = TestClient(app).get("/api/v1/auth/me")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"


def test_docs_are_404_in_production_and_open_in_dev():
    code = (
        "from fastapi.testclient import TestClient\n"
        "from api.main import app\n"
        "c = TestClient(app)\n"
        "print([c.get(p).status_code for p in ('/docs', '/redoc', '/openapi.json')])\n"
    )
    def run(env):
        import os
        return subprocess.run([sys.executable, "-c", code], check=False, capture_output=True, text=True,
                              env={**os.environ, "API_SKIP_DOTENV": "1", **env}).stdout.strip()
    assert run({"ENV": "production"}) == "[404, 404, 404]"
    assert run({"ENV": ""}) == "[200, 200, 200]"
