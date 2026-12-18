"""Tests that touch the API need Postgres (docker compose up -d). A throwaway
database is created per session from DATABASE_URL (default: compose credentials),
migrated with alembic, and dropped afterwards."""

import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from alembic import command
from api.db import database_url

ROOT = Path(__file__).resolve().parents[1]
# verification is on by default; most tests sign in without a code. Tests that need it set it to 1.
os.environ["REQUIRE_EMAIL_VERIFICATION"] = "0"
os.environ.setdefault("SESSION_SECRET", "test-secret")


@pytest.fixture(scope="session")
def _db_url():
    base = make_url(database_url())
    name = f"test_{uuid.uuid4().hex[:12]}"
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT",
                          connect_args={"connect_timeout": 5})
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
    except OperationalError as e:
        pytest.fail(
            f"Postgres unreachable at {base.render_as_string(hide_password=True)}: run "
            f"`docker compose up -d` at the repo root or set DATABASE_URL. ({e.orig})",
            pytrace=False,
        )
    url = base.set(database=name).render_as_string(hide_password=False)
    old = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    yield url
    from api.db import _engine

    _engine.cache_clear()  # dispose handled by GC; drop needs no open connections
    if old is None:
        del os.environ["DATABASE_URL"]
    else:
        os.environ["DATABASE_URL"] = old
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))


@pytest.fixture(autouse=True)
def _need_db(request):
    # engine-only tests run without Postgres; modules that import TestClient need it
    if "db" in request.fixturenames or hasattr(request.module, "TestClient"):
        request.getfixturevalue("_db_url")


@pytest.fixture(autouse=True)
def _authenticated_clients(request, monkeypatch, _need_db):
    """Every TestClient built in a DB test starts logged in as a fresh user, so existing
    endpoint tests exercise the real guard. Tests marked `anon` (the auth tests) get plain
    unauthenticated clients."""
    from fastapi.testclient import TestClient

    from api import auth
    from api.db import UserRow, session
    from api.storage import new_id

    auth._hits.clear()  # rate limiter is process-global
    if not hasattr(request.module, "TestClient"):
        return
    if request.node.get_closest_marker("anon"):
        return
    orig = TestClient.__init__

    def init(self, *a, **kw):
        orig(self, *a, **kw)
        with session() as db:
            uid = new_id()
            db.add(UserRow(id=uid, email=f"{uid}@test.example", password_hash=None, display_name="t",
                          email_verified_at=datetime.now(UTC)))
            db.commit()
        self.cookies.set(auth.COOKIE, auth.create_session(uid))

    monkeypatch.setattr(TestClient, "__init__", init)


@pytest.fixture(autouse=True, scope="session")
def _scratch_data_dir(tmp_path_factory):
    # never write the repo's var/data; per-test monkeypatches still override
    old = os.environ.get("API_DATA_DIR")
    os.environ["API_DATA_DIR"] = str(tmp_path_factory.mktemp("data"))
    yield
    if old is None:
        del os.environ["API_DATA_DIR"]
    else:
        os.environ["API_DATA_DIR"] = old
