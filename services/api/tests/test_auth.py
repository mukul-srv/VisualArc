import re
import time
from collections import deque
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from api import auth
from api.db import OAuthAccountRow, SessionRow, UserRow, session
from api.main import app

pytestmark = pytest.mark.anon  # real login flow: clients start unauthenticated

A = "/api/v1/auth"
PW = "correct horse battery"


@pytest.fixture
def client():
    return TestClient(app)


def _register(c, email="Ann@Example.com", pw=PW, **kw):
    return c.post(f"{A}/register", json={"email": email, "password": pw, "consent": True, **kw})


def test_register_logs_in_and_me_works(client):
    r = _register(client, display_name="Ann")
    assert r.status_code == 201
    assert r.json()["email"] == "ann@example.com"  # lowercased
    assert r.json()["display_name"] == "Ann"
    assert PW not in r.text and "argon2" not in r.text
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
    assert client.get(f"{A}/me").json()["email"] == "ann@example.com"


def test_cookie_secure_when_configured(client, monkeypatch):
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "true")
    assert "secure" in _register(client, "s@example.com").headers["set-cookie"].lower()


def test_password_is_argon2_hashed_and_session_stored_hashed(client):
    r = _register(client, "h@example.com")
    token = client.cookies.get(auth.COOKIE)
    with session() as db:
        u = db.scalar(select(UserRow).where(UserRow.email == "h@example.com"))
        assert u.password_hash.startswith("$argon2")
        assert db.get(SessionRow, token) is None  # raw token is never the key
        assert db.get(SessionRow, auth._digest(token)).user_id == r.json()["id"]


@pytest.mark.parametrize(
    "email,pw", [("not-an-email", PW), ("a@example.com", "short"), ("a@b", PW)]
)
def test_register_validation(client, email, pw):
    assert _register(client, email, pw).status_code == 422


def test_duplicate_email_conflict_case_insensitive(client):
    assert _register(client, "d@example.com").status_code == 201
    assert _register(client, "D@EXAMPLE.COM").status_code == 409


def test_login_ok_and_generic_failure(client):
    _register(client, "l@example.com")
    c2 = TestClient(app)
    assert c2.post(f"{A}/login", json={"email": "L@example.com", "password": PW}).status_code == 200
    assert c2.get(f"{A}/me").status_code == 200
    bad_pw = TestClient(app).post(f"{A}/login", json={"email": "l@example.com", "password": "wrong-password"})
    unknown = TestClient(app).post(f"{A}/login", json={"email": "nobody@example.com", "password": PW})
    assert bad_pw.status_code == unknown.status_code == 401
    assert bad_pw.json() == unknown.json()  # no user enumeration


def test_oauth_only_account_cannot_password_login(client):
    with session() as db:
        db.add(UserRow(id="f" * 32, email="oauth-only@example.com", password_hash=None, display_name="o"))
        db.commit()
    r = client.post(f"{A}/login", json={"email": "oauth-only@example.com", "password": PW})
    assert r.status_code == 401 and r.json() == {"detail": "Wrong email or password."}


def test_logout_revokes_session(client):
    _register(client, "x@example.com")
    token = client.cookies.get(auth.COOKIE)
    assert client.post(f"{A}/logout").status_code == 204
    assert client.get(f"{A}/me").json() is None
    stale = TestClient(app)  # replaying the old cookie must fail server-side
    stale.cookies.set(auth.COOKIE, token)
    assert stale.get(f"{A}/me").json() is None


def test_expired_session_rejected(client):
    _register(client, "e@example.com")
    with session() as db:
        db.execute(update(SessionRow).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        db.commit()
    assert client.get(f"{A}/me").json() is None


def test_session_idles_out_after_14_days_and_slides_on_use(client):
    _register(client, "t@example.com")
    sid = auth._digest(client.cookies.get(auth.COOKIE))
    with session() as db:
        row = db.get(SessionRow, sid)
        assert timedelta(days=13, hours=23) < row.expires_at - datetime.now(UTC) <= timedelta(days=14)
        row.expires_at = datetime.now(UTC) + timedelta(days=2)
        db.commit()
    assert client.get(f"{A}/me").status_code == 200
    with session() as db:
        assert db.get(SessionRow, sid).expires_at - datetime.now(UTC) > timedelta(days=13)


def test_a_session_in_use_still_ends_after_30_days(client):
    _register(client, "abs@example.com")
    sid = auth._digest(client.cookies.get(auth.COOKIE))
    for age, answer in ((29, "abs@example.com"), (31, None)):
        with session() as db:
            db.get(SessionRow, sid).created_at = datetime.now(UTC) - timedelta(days=age)
            db.commit()
        me = client.get(f"{A}/me").json()
        assert (me and me["email"]) == answer
    with session() as db:
        assert db.get(SessionRow, sid) is None


def test_delete_sessions_keeps_the_current_one(client):
    _register(client, "o@example.com")
    other = TestClient(app)
    r = client.delete(f"{A}/sessions")
    assert r.status_code == 204, r.text
    assert client.delete(f"{A}/sessions").status_code == 204
    assert other.get(f"{A}/me").json() is None
    assert client.get(f"{A}/me").status_code == 200


def test_first_password_needs_a_code_and_keeps_other_sessions(client, monkeypatch):
    from api import verification
    _register(client, "f@example.com")
    other = TestClient(app)
    other.post(f"{A}/login", json={"email": "f@example.com", "password": PW})
    with session() as db:
        db.execute(update(UserRow).where(UserRow.email == "f@example.com").values(password_hash=None))
        db.commit()
    mails = []
    monkeypatch.setattr(verification, "_spawn", lambda fn, *a: mails.append(a))
    body = {"new_password": "another long one"}
    assert client.patch(f"{A}/profile", json=body).status_code == 403
    assert client.post(f"{A}/reauth/code").status_code == 204
    code = re.search(r"\d{6}", mails[-1][2]).group()
    assert client.patch(f"{A}/profile", json={**body, "code": code}).status_code == 200
    assert other.get(f"{A}/me").status_code == 200  # not signed out


def test_profile_is_rate_limited(client):
    _register(client, "r@example.com")
    codes = [client.patch(f"{A}/profile", json={"display_name": "x"}).status_code for _ in range(6)]
    assert codes[:5] == [200] * 5 and codes[5] == 429


def test_profile_name_and_password_change(client):
    _register(client, "p@example.com")
    other = TestClient(app)
    other.post(f"{A}/login", json={"email": "p@example.com", "password": PW})
    assert client.patch(f"{A}/profile", json={"display_name": " New "}).json()["display_name"] == "New"
    new = {"new_password": "another long one"}
    assert client.patch(f"{A}/profile", json=new).status_code == 400  # current password required
    assert client.patch(f"{A}/profile", json={**new, "current_password": "nope nope nope"}).status_code == 400
    assert client.patch(f"{A}/profile", json={**new, "current_password": PW}).status_code == 200
    assert client.patch(f"{A}/profile", json={"new_password": "tiny", "current_password": "another long one"}).status_code == 422
    assert other.get(f"{A}/me").json() is None  # other devices signed out
    assert client.get(f"{A}/me").status_code == 200
    fresh = TestClient(app)
    assert fresh.post(f"{A}/login", json={"email": "p@example.com", "password": PW}).status_code == 401
    assert fresh.post(f"{A}/login", json={"email": "p@example.com", "password": "another long one"}).status_code == 200


def test_profile_requires_auth(client):
    assert client.patch(f"{A}/profile", json={"display_name": "x"}).status_code == 401


def test_rate_limit_login_and_register(client, monkeypatch):
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MIN", "3")
    codes = [client.post(f"{A}/login", json={"email": "z@example.com", "password": PW}).status_code for _ in range(4)]
    assert codes == [401, 401, 401, 429]
    assert _register(client, "r@example.com").status_code == 429  # same IP, shared window


# ---- guard ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "method,path",
    [
        ("post", "/api/v1/uploads"),
        ("post", "/api/v1/uploads/" + "a" * 32 + "/split"),
        ("post", "/api/v1/jobs/generations"),
        ("get", "/api/v1/generations/" + "a" * 32 + "/artifacts/glb"),
        ("post", "/api/v1/projects"),
        ("post", "/api/v1/jobs/projects/" + "a" * 32 + "/floors"),
        ("get", "/api/v1/projects/" + "a" * 32),
    ],
)
def test_existing_endpoints_require_login(client, method, path):
    assert getattr(client, method)(path).status_code == 401


def test_health_and_auth_endpoints_stay_public(client):
    assert client.get("/health").status_code == 200
    assert client.get(f"{A}/providers").status_code == 200


def test_created_rows_record_owner(client):
    uid = _register(client, "own@example.com").json()["id"]
    pid = client.post("/api/v1/projects", json={"name": "House"}).json()["project_id"]
    from api.db import ProjectRow

    with session() as db:
        assert db.get(ProjectRow, pid).owner_id == uid


# ---- OAuth (provider exchange mocked; no network) ----------------------------------------


@pytest.fixture
def providers(monkeypatch):
    for p in ("GITHUB", "GOOGLE"):
        monkeypatch.setenv(f"{p}_CLIENT_ID", "id")
        monkeypatch.setenv(f"{p}_CLIENT_SECRET", "secret")


def _profile(monkeypatch, **kw):
    prof = auth.OAuthProfile(**{"provider_user_id": "123", "email": "g@example.com", "email_verified": True, "name": "Gee", **kw})

    async def fake(provider, request):
        return prof

    monkeypatch.setattr(auth, "fetch_profile", fake)


@pytest.mark.parametrize("provider", ["github", "google"])
def test_missing_provider_config_is_503(client, monkeypatch, provider):
    monkeypatch.delenv(f"{provider.upper()}_CLIENT_ID", raising=False)
    for path in (f"{A}/oauth/{provider}/login", f"{A}/oauth/{provider}/callback"):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 503
        assert f"{provider.upper()}_CLIENT_ID" in r.json()["detail"]
    assert client.get(f"{A}/providers").json()[provider] is False


def test_unknown_provider_404(client):
    assert client.get(f"{A}/oauth/facebook/login", follow_redirects=False).status_code == 404


def test_providers_reports_configured(client, providers):
    assert client.get(f"{A}/providers").json() == {"github": True, "google": True}


def test_oauth_login_redirects_to_provider(client, providers, monkeypatch):
    monkeypatch.setenv("WEB_BASE_URL", "http://localhost:3000")
    r = client.get(f"{A}/oauth/github/login?next=/viewer", follow_redirects=False)
    assert r.status_code == 302
    loc = r.headers["location"]
    assert loc.startswith("https://github.com/login/oauth/authorize")
    assert "client_id=id" in loc
    assert "redirect_uri=http%3A%2F%2Flocalhost%3A3000%2Fapi%2Fv1%2Fauth%2Foauth%2Fgithub%2Fcallback" in loc


def test_oauth_callback_creates_user_and_session(client, providers, monkeypatch):
    _profile(monkeypatch)
    r = client.get(f"{A}/oauth/google/callback", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/"
    me = client.get(f"{A}/me").json()
    assert me["email"] == "g@example.com" and me["has_password"] is False
    # same identity again -> same user, no duplicate
    c2 = TestClient(app)
    c2.get(f"{A}/oauth/google/callback", follow_redirects=False)
    assert c2.get(f"{A}/me").json()["id"] == me["id"]


def test_oauth_flow_keeps_auth_cookie(providers, monkeypatch):
    # regression: the OAuth-state middleware cookie once shared the name "session" and overwrote the login cookie
    _profile(monkeypatch)
    c = TestClient(app)
    c.get(f"{A}/oauth/google/login?next=/viewer", follow_redirects=False)  # puts "next" in the OAuth state
    r = c.get(f"{A}/oauth/google/callback", follow_redirects=False)
    names = [h.split("=")[0] for h in r.headers.get_list("set-cookie")]
    assert names.count(auth.COOKIE) == 1
    assert c.get(f"{A}/me").status_code == 200


def test_oauth_links_existing_oauth_only_user_by_verified_email(client, providers, monkeypatch):
    with session() as db:
        db.add(UserRow(id="a" * 32, email="link@example.com", password_hash=None, display_name="l"))
        db.commit()
    _profile(monkeypatch, provider_user_id="link-1", email="link@example.com")
    c2 = TestClient(app)
    c2.get(f"{A}/oauth/github/callback", follow_redirects=False)
    assert c2.get(f"{A}/me").json()["id"] == "a" * 32
    with session() as db:
        link = db.scalar(select(OAuthAccountRow).where(OAuthAccountRow.user_id == "a" * 32))
        assert (link.provider, link.provider_user_id) == ("github", "link-1")


def test_oauth_never_links_to_password_account(client, providers, monkeypatch):
    # register does not verify email, so linking would allow pre-account takeover
    uid = _register(client, "pw@example.com").json()["id"]
    _profile(monkeypatch, provider_user_id="pw-1", email="pw@example.com")
    c2 = TestClient(app)
    r = c2.get(f"{A}/oauth/github/callback", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/login?error=email_exists"
    assert c2.get(f"{A}/me").json() is None
    with session() as db:
        assert db.scalar(select(OAuthAccountRow).where(OAuthAccountRow.user_id == uid)) is None
        assert len(db.scalars(select(UserRow).where(UserRow.email == "pw@example.com")).all()) == 1


def test_oauth_callback_with_bad_state_is_rejected(client, providers):
    with session() as db:
        before = len(db.scalars(select(UserRow)).all())
    # no login step first (no state in the session) and a forged state; no network is reached
    for qs in ("code=x&state=forged", "code=x"):
        r = client.get(f"{A}/oauth/github/callback?{qs}", follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"].startswith("/login?error=")
    assert client.get(f"{A}/me").json() is None
    with session() as db:
        assert len(db.scalars(select(UserRow)).all()) == before


def test_oauth_callback_is_rate_limited(client, providers, monkeypatch):
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MIN", "2")
    codes = [client.get(f"{A}/oauth/github/callback?code=x", follow_redirects=False).status_code for _ in range(3)]
    assert codes == [302, 302, 429]


def test_oauth_unverified_email_never_links(client, providers, monkeypatch):
    _register(client, "unv@example.com")
    _profile(monkeypatch, provider_user_id="unv-1", email="unv@example.com", email_verified=False)
    c2 = TestClient(app)
    r = c2.get(f"{A}/oauth/github/callback", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith("/login?error=")
    assert c2.get(f"{A}/me").json() is None


def test_oauth_provider_failure_redirects_to_login(client, providers, monkeypatch):
    async def boom(provider, request):
        raise RuntimeError("bad code")

    monkeypatch.setattr(auth, "fetch_profile", boom)
    r = client.get(f"{A}/oauth/github/callback", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith("/login?error=")


def test_safe_next_blocks_open_redirect():
    assert auth._safe_next("/viewer?x=1") == "/viewer?x=1"
    assert auth._safe_next("//evil.example") == "/"
    assert auth._safe_next("https://evil.example") == "/"
    assert auth._safe_next(None) == "/"
    assert auth._safe_next(r"/\evil.example") == "/"
    assert auth._safe_next("/%5Cevil.example") == "/"


def test_hits_hold_no_key_after_the_window(monkeypatch):
    from api import auth

    t = [1000.0]
    monkeypatch.setattr(auth.time, "monotonic", lambda: t[0])
    monkeypatch.setattr(auth, "_last_sweep", 0.0)
    auth._hit("auth:1.2.3.4", 10, "x")
    assert "auth:1.2.3.4" in auth._hits
    t[0] += 120
    auth._hit("auth:other", 10, "x")  # any later call sweeps expired keys
    assert "auth:1.2.3.4" not in auth._hits


def test_client_ip_uses_trusted_proxy_hops(monkeypatch):
    from starlette.requests import Request

    from api.auth import _client_ip

    def req(xff):
        return Request({"type": "http", "headers": [(b"x-forwarded-for", xff.encode())], "client": ("9.9.9.9", 1)})

    r = req("6.6.6.6, 1.1.1.1, 2.2.2.2")
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    assert _client_ip(r) == "9.9.9.9"  # default 0: header ignored
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    assert _client_ip(r) == "2.2.2.2"  # last entry
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    assert _client_ip(r) == "1.1.1.1"  # second to last
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "0")
    assert _client_ip(r) == "9.9.9.9"  # header ignored


def test_rate_limit_keys_on_trusted_xff_not_spoofed_prefix(monkeypatch):
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MIN", "2")
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    c = TestClient(app)
    body = {"email": "nobody@rl.example", "password": "x" * 12}
    codes = [c.post(f"{A}/login", json=body, headers={"X-Forwarded-For": f"spoof{i}, 5.5.5.5"}).status_code for i in range(3)]
    assert codes[-1] == 429


def test_client_ip_never_trusts_the_leftmost_entry(monkeypatch):
    from starlette.requests import Request

    from api.auth import _client_ip

    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    r = Request({"type": "http", "headers": [(b"x-forwarded-for", b"6.6.6.6")], "client": ("9.9.9.9", 1)})
    assert _client_ip(r) == "9.9.9.9"  # one entry, two proxies: the client-controlled value is not used


def test_bad_proxy_hops_stops_startup(monkeypatch):
    from api.main import check_secrets

    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "two")
    with pytest.raises(RuntimeError, match="TRUSTED_PROXY_HOPS"):
        check_secrets()


def test_client_ip_ignores_empty_entries_and_bad_hops_text(monkeypatch):
    from starlette.requests import Request

    from api.auth import _client_ip, proxy_hops

    r = Request({"type": "http", "headers": [(b"x-forwarded-for", b"1.2.3.4,")], "client": ("9.9.9.9", 1)})
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    assert _client_ip(r) == "1.2.3.4"
    for bad in ("-1", "1.5", "\u00b2", ""):
        monkeypatch.setenv("TRUSTED_PROXY_HOPS", bad)
        with pytest.raises(RuntimeError, match="TRUSTED_PROXY_HOPS"):
            proxy_hops()


def test_production_refuses_to_start_without_a_secret(monkeypatch):
    from api.main import check_secrets

    monkeypatch.delenv("SESSION_SECRET", raising=False)
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "0")
    for var in ("GITHUB_CLIENT_ID", "GOOGLE_CLIENT_ID"):
        monkeypatch.delenv(var, raising=False)
    check_secrets()  # development: a per-process secret is fine
    monkeypatch.setenv("ENV", "production")
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        check_secrets()


def test_rotating_xff_cannot_evade_rate_limit_with_hops_0(monkeypatch):
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MIN", "10")
    c = TestClient(app)
    codes = [
        c.post(f"{A}/login", json={"email": f"rot{i}@rl.example", "password": "x" * 12},
               headers={"X-Forwarded-For": f"10.0.0.{i}"}).status_code
        for i in range(11)
    ]
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_login_locks_email_after_10_failures(monkeypatch):
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MIN", "1000")
    auth._fails.clear()
    c = TestClient(app)
    _register(c, "lock@example.com")
    bad = {"email": "lock@example.com", "password": "wrong password!"}
    assert [c.post(f"{A}/login", json=bad).status_code for _ in range(10)] == [401] * 10
    assert c.post(f"{A}/login", json=bad).status_code == 429
    good = {"email": "lock@example.com", "password": PW}
    assert c.post(f"{A}/login", json=good).status_code == 429  # locked even for the right password
    assert c.post(f"{A}/login", json={"email": "other@example.com", "password": PW}).status_code == 401
    # the owner on another IP is not locked by the attacker's failures
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    assert c.post(f"{A}/login", json=good, headers={"X-Forwarded-For": "8.8.8.8"}).status_code == 200
    auth._fails.clear()


def test_fails_dict_is_bounded(monkeypatch):
    auth._fails.clear()
    monkeypatch.setattr(auth, "_FAILS_MAX", 50)
    for i in range(200):
        auth._record_fail(f"u{i}@x.example", "1.1.1.1")
    assert len(auth._fails) <= 50
    auth._fails.clear()


def test_foreign_origin_cannot_write_with_a_session_cookie(client):
    _register(client, "csrf@example.com")
    evil = {"Origin": "https://evil.example"}
    assert client.post(f"{A}/logout", headers=evil).status_code == 403
    assert client.get(f"{A}/me").status_code == 200  # not signed out
    assert client.get(f"{A}/me", headers=evil).status_code == 200  # reads are unaffected
    assert client.post(f"{A}/logout", headers={"Origin": "http://localhost:3000"}).status_code == 204


def test_display_name_rejects_direction_and_control_characters(client):
    for bad in ("Ann\u202e", "A\x00nn"):
        assert _register(client, "dn@example.com", display_name=bad).status_code == 422
    _register(client, "dn@example.com")
    assert client.patch(f"{A}/profile", json={"display_name": "x\u202ey"}).status_code == 422
    assert client.patch(f"{A}/profile", json={"display_name": "<b>Ann</b>"}).status_code == 200


@pytest.mark.parametrize("pw", ["aaaaaaaaaa", "1234567890", "QWERTYUIOP"])
def test_common_and_repeated_passwords_are_refused(client, pw):
    email = f"cp-{pw.lower()}@example.com"  # the DB is shared across tests: one email per case
    assert _register(client, email, pw).status_code == 422
    _register(client, email)
    assert client.patch(f"{A}/profile", json={"current_password": PW, "new_password": pw}).status_code == 422


def test_login_rehashes_an_outdated_hash(client, monkeypatch):
    from argon2 import PasswordHasher
    _register(client, "rh@example.com")
    old = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(PW)
    with session() as db:
        db.execute(update(UserRow).where(UserRow.email == "rh@example.com").values(password_hash=old))
        db.commit()
    assert TestClient(app).post(f"{A}/login", json={"email": "rh@example.com", "password": PW}).status_code == 200
    with session() as db:
        new = db.scalar(select(UserRow.password_hash).where(UserRow.email == "rh@example.com"))
    assert new != old and not auth._hasher.check_needs_rehash(new)


def test_email_backstop_lets_the_right_password_through_from_a_clean_ip(monkeypatch):
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MIN", "1000")
    auth._fails.clear()
    c = TestClient(app)
    _register(c, "bs@example.com")
    auth._fails["bs@example.com"] = deque([time.monotonic()] * auth._FAIL_LIMIT_EMAIL)
    assert c.post(f"{A}/login", json={"email": "bs@example.com", "password": PW}).status_code == 200
    assert c.post(f"{A}/login", json={"email": "bs@example.com", "password": "wrong password!"}).status_code == 429
    auth._fails.clear()


def test_register_over_a_verified_account_looks_like_a_new_one_and_notifies_the_owner(monkeypatch):
    from api import verification
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "0")
    c = TestClient(app)
    _register(c, "owned@example.com")
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "1")
    notices = []
    monkeypatch.setattr(verification, "send_notice", notices.append)
    monkeypatch.setattr(verification, "send_code", lambda *a, **k: True)
    r = _register(TestClient(app), "owned@example.com")
    assert r.status_code == 202 and r.json()["verify"] is True
    assert notices == ["owned@example.com"]


@pytest.mark.parametrize(("verify", "status"), [("0", 409), ("1", 202)])
def test_two_sign_ups_with_one_email_at_the_same_moment(monkeypatch, verify, status):
    from api import verification
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", verify)
    sent, email, real = [], f"twin{verify}@example.com", auth._hasher
    monkeypatch.setattr(verification, "send_code", lambda *a, **k: sent.append(a))

    class Overtaken:  # the other sign-up is stored between our check and our insert
        def hash(self, pw):
            with session() as db:
                db.add(UserRow(id=f"twin{verify}", email=email, password_hash=real.hash("the first password"),
                               display_name="First"))
                db.commit()
            return real.hash(pw)

    monkeypatch.setattr(auth, "_hasher", Overtaken())
    assert _register(TestClient(app), email).status_code == status
    assert not sent
    with session() as db:
        rows = db.scalars(select(UserRow).where(UserRow.email == email)).all()
        assert [u.display_name for u in rows] == ["First"]


def test_me_reports_stale_consent_and_consent_endpoint_renews_it(client):
    _register(client, "cons@example.com")
    assert client.get(f"{A}/me").json()["consent_current"] is True
    with session() as db:
        db.execute(update(UserRow).where(UserRow.email == "cons@example.com").values(consent_version="2020-01-01"))
        db.commit()
    assert client.get(f"{A}/me").json()["consent_current"] is False
    assert client.post(f"{A}/consent", json={"consent": False}).status_code == 422
    assert client.post(f"{A}/consent", json={"consent": True}).json()["consent_current"] is True
    assert client.get(f"{A}/me").json()["consent_current"] is True


def test_production_refuses_zero_proxy_hops_unless_allowed(monkeypatch):
    from api.main import check_secrets

    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("SESSION_SECRET", "x" * 32)
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "true")
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "1")
    monkeypatch.setenv("SMTP_HOST", "smtp.example")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db/x")
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "0")
    with pytest.raises(RuntimeError, match="TRUSTED_PROXY_HOPS"):
        check_secrets()
    monkeypatch.setenv("ALLOW_NO_PROXY", "1")
    check_secrets()
    monkeypatch.delenv("ALLOW_NO_PROXY")
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    check_secrets()
