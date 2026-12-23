"""Sharing: role matrix, collaborator cap, pending-invite conversion, revocable view-only link."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jobhelp import add_floor

from api.access import MAX_COLLABORATORS, claim_invites
from api.db import ProjectGrantRow, UserRow, session
from api.main import app
from api.storage import new_id

INPUT = Path(__file__).resolve().parents[3] / "fixtures" / "input"
P = "/api/v1/projects"
H = {"wall_height": 3000, "ceiling_height": 3000}


def _client(tmp_path, monkeypatch):
    monkeypatch.setenv("API_DATA_DIR", str(tmp_path))
    return TestClient(app)


@pytest.fixture
def owner(tmp_path, monkeypatch):
    return _client(tmp_path, monkeypatch)


def _user(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    return c, c.get("/api/v1/auth/me").json()["email"]


def _anon(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    c.cookies.clear()
    return c


def _floor(c, pid, name, elev):
    up = c.post("/api/v1/uploads", content=(INPUT / "fixture_a.dxf").read_bytes()).json()["upload_id"]
    return add_floor(c, pid, json={"upload_id": up, "floor_name": name, "elevation": elev, **H})


@pytest.fixture
def proj(owner):
    pid = owner.post(P, json={"name": "House"}).json()["project_id"]
    assert _floor(owner, pid, "Ground", 0).status_code == 201
    return pid


def _gid(c, pid):
    return c.get(f"{P}/{pid}").json()["floors"][0]["generation_id"]


def _grant(owner, pid, email, role):
    return owner.put(f"{P}/{pid}/access", json={"email": email, "role": role})


def test_role_matrix(proj, owner, tmp_path, monkeypatch):
    viewer, ve = _user(tmp_path, monkeypatch)
    editor, ee = _user(tmp_path, monkeypatch)
    stranger, _ = _user(tmp_path, monkeypatch)
    anon = _anon(tmp_path, monkeypatch)
    assert _grant(owner, proj, ve, "viewer").status_code == 200
    assert _grant(owner, proj, ee, "editor").status_code == 200
    gid = _gid(owner, proj)
    art = f"/api/v1/generations/{gid}/artifacts/glb"

    for c, role in ((owner, "owner"), (editor, "editor"), (viewer, "viewer")):
        r = c.get(f"{P}/{proj}")
        assert r.status_code == 200 and r.json()["role"] == role
        assert c.get(art).status_code == 200
        assert c.get(f"{P}/{proj}/versions").status_code == 200
        assert any(p["id"] == proj and p["role"] == role for p in c.get(P).json())
    for c in (stranger, anon):
        assert c.get(f"{P}/{proj}").status_code in (401, 404)
        assert c.get(art).status_code in (401, 404)
    assert stranger.get(f"{P}/{proj}").status_code == 404 and anon.get(f"{P}/{proj}").status_code == 401

    # mutations: editor yes, viewer no
    assert viewer.patch(f"{P}/{proj}", json={"name": "X"}).status_code == 404
    assert _floor(viewer, proj, "Up", 3000).status_code == 404
    assert viewer.post(f"{P}/{proj}/versions/1/restore").status_code == 404
    assert editor.patch(f"{P}/{proj}", json={"name": "Renamed"}).status_code == 200
    assert _floor(editor, proj, "Up", 3000).status_code == 201
    assert editor.post(f"{P}/{proj}/versions/1/restore").status_code == 201
    # owner only: delete, sharing
    for c in (editor, viewer, stranger):
        assert c.delete(f"{P}/{proj}").status_code == 404
        assert c.get(f"{P}/{proj}/access").status_code == 404
        assert _grant(c, proj, "x@example.com", "viewer").status_code == 404
        assert c.post(f"{P}/{proj}/link").status_code == 404
    assert owner.delete(f"{P}/{proj}").status_code == 204
    assert viewer.get(f"{P}/{proj}").status_code == 404


def test_link_read_only_and_revoke(proj, owner, tmp_path, monkeypatch):
    anon = _anon(tmp_path, monkeypatch)
    other = _client(tmp_path, monkeypatch)  # signed in, no grant
    pid2 = owner.post(P, json={"name": "Other"}).json()["project_id"]
    tok = owner.post(f"{P}/{proj}/link").json()["token"]
    assert owner.post(f"{P}/{proj}/link").json()["token"] == tok
    gid = _gid(owner, proj)
    for c in (anon, other):
        r = c.get(f"{P}/{proj}", params={"share": tok})
        assert r.status_code == 200 and r.json()["role"] == "viewer"
        assert c.get(f"/api/v1/generations/{gid}/artifacts/glb", params={"share": tok}).status_code == 200
        assert c.get(f"/api/v1/generations/{gid}/artifacts/meta", params={"share": tok}).status_code == 200
        assert c.get(f"{P}/{pid2}", params={"share": tok}).status_code in (401, 404)  # other project
    # no mutation or sharing management through the link
    assert anon.patch(f"{P}/{proj}", json={"name": "X"}, params={"share": tok}).status_code == 401
    assert other.patch(f"{P}/{proj}", json={"name": "X"}, params={"share": tok}).status_code == 404
    assert other.get(f"{P}/{proj}/access", params={"share": tok}).status_code == 404
    assert anon.get(f"{P}/{proj}", params={"share": "bogus"}).status_code == 404

    assert owner.delete(f"{P}/{proj}/link").status_code == 204
    for c in (anon, other):
        assert c.get(f"{P}/{proj}", params={"share": tok}).status_code == 404
        assert c.get(f"/api/v1/generations/{gid}/artifacts/glb", params={"share": tok}).status_code == 404


def test_role_change_and_remove(proj, owner, tmp_path, monkeypatch):
    c, email = _user(tmp_path, monkeypatch)
    _grant(owner, proj, email, "viewer")
    assert c.patch(f"{P}/{proj}", json={"name": "X"}).status_code == 404
    v = _grant(owner, proj, email.upper(), "editor").json()
    assert [x["role"] for x in v["collaborators"]] == ["editor"]
    assert c.patch(f"{P}/{proj}", json={"name": "X"}).status_code == 200
    assert owner.delete(f"{P}/{proj}/access", params={"email": email}).json()["collaborators"] == []
    assert c.get(f"{P}/{proj}").status_code == 404
    assert owner.delete(f"{P}/{proj}/access", params={"email": email}).status_code == 404
    assert _grant(owner, proj, "owner-self@example.com", "viewer").status_code == 200
    me = owner.get("/api/v1/auth/me").json()["email"]
    assert _grant(owner, proj, me, "viewer").status_code == 422


def test_cap_counts_grants_and_invites(proj, owner, tmp_path, monkeypatch):
    _, real = _user(tmp_path, monkeypatch)
    _grant(owner, proj, real, "viewer")
    for i in range(MAX_COLLABORATORS - 1):
        assert _grant(owner, proj, f"p{i}@example.com", "viewer").status_code == 200
    r = _grant(owner, proj, "one-too-many@example.com", "viewer")
    assert r.status_code == 422 and str(MAX_COLLABORATORS) in r.json()["detail"]
    # changing an existing role is not a new slot
    assert _grant(owner, proj, "p0@example.com", "editor").status_code == 200
    owner.delete(f"{P}/{proj}/access", params={"email": "p0@example.com"})
    assert _grant(owner, proj, "one-too-many@example.com", "viewer").status_code == 200


def test_password_register_does_not_claim_invite(proj, owner, tmp_path, monkeypatch):
    email = "newcomer@example.com"
    _grant(owner, proj, email, "editor")
    c = _anon(tmp_path, monkeypatch)
    assert c.post("/api/v1/auth/register", json={"email": email, "password": "correct horse 1", "consent": True}).status_code == 201
    assert c.get(f"{P}/{proj}").status_code == 404  # unverified email: no access
    v = owner.get(f"{P}/{proj}/access").json()
    assert v["collaborators"] == [{"email": email, "role": "editor", "can_comment": True}]
    # owner invites again after registration: real grant, stale invite gone
    v = _grant(owner, proj, email, "viewer").json()
    assert [x["email"] for x in v["collaborators"]] == [email]
    assert c.get(f"{P}/{proj}").json()["role"] == "viewer"


def test_removed_editor_loses_artifacts_of_own_floors(proj, owner, tmp_path, monkeypatch):
    editor, ee = _user(tmp_path, monkeypatch)
    _grant(owner, proj, ee, "editor")
    assert _floor(editor, proj, "Up", 3000).status_code == 201
    mine = next(f for f in editor.get(f"{P}/{proj}").json()["floors"] if f["name"] == "Up")["generation_id"]
    art = f"/api/v1/generations/{mine}/artifacts/glb"
    assert editor.get(art).status_code == 200
    owner.delete(f"{P}/{proj}/access", params={"email": ee})
    assert editor.get(art).status_code == 404 and owner.get(art).status_code == 200


def test_pending_invite_converts_on_oauth_first_login(proj, owner):
    from api.auth import OAuthProfile, user_for_profile

    email = "oauth-new@example.com"
    _grant(owner, proj, email, "viewer")
    user = user_for_profile("github", OAuthProfile("gh-1", email, True, "N"))
    assert not isinstance(user, str)
    v = owner.get(f"{P}/{proj}/access").json()
    assert [c["email"] for c in v["collaborators"]] == [user.email]


def test_an_expired_invite_is_not_claimed(proj, owner):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select, update

    from api.auth import OAuthProfile, user_for_profile
    from api.db import ProjectGrantRow, ProjectInviteRow

    email = "oauth-late@example.com"
    _grant(owner, proj, email, "viewer")
    with session() as db:
        db.execute(update(ProjectInviteRow).where(ProjectInviteRow.email == email)
                   .values(created_at=datetime.now(UTC) - timedelta(days=31)))
        db.commit()
    user = user_for_profile("github", OAuthProfile("gh-late", email, True, "N"))
    assert not isinstance(user, str)
    with session() as db:
        assert db.scalar(select(ProjectGrantRow).where(ProjectGrantRow.user_id == user.id)) is None
    # still listed, as the pending invite it is
    assert owner.get(f"{P}/{proj}/access").json()["collaborators"] == [{"email": email, "role": "viewer", "can_comment": True}]



def test_no_per_user_project_share_limit(owner, tmp_path, monkeypatch):
    """The cap is per project; an owner can share any number of projects, each with its own link."""
    _, email = _user(tmp_path, monkeypatch)
    tokens = set()
    for n in range(3):
        pid = owner.post(P, json={"name": f"P{n}"}).json()["project_id"]
        assert _grant(owner, pid, email, "viewer").status_code == 200
        tokens.add(owner.post(f"{P}/{pid}/link").json()["token"])
    assert len(tokens) == 3


def test_export_access_roles_link_and_missing_models(proj, owner, tmp_path, monkeypatch):
    from api.db import GenerationRow, session
    from api.storage import blob_path

    viewer, ve = _user(tmp_path, monkeypatch)
    stranger, _ = _user(tmp_path, monkeypatch)
    anon = _anon(tmp_path, monkeypatch)
    assert _grant(owner, proj, ve, "viewer").status_code == 200
    gid = _gid(owner, proj)
    tok = owner.post(f"{P}/{proj}/link").json()["token"]
    for fmt in ("obj", "ifc"):
        assert viewer.get(f"{P}/{proj}/export/{fmt}").status_code == 200
        assert anon.get(f"{P}/{proj}/export/{fmt}", params={"share": tok}).status_code == 200
        assert anon.get(f"/api/v1/generations/{gid}/export/{fmt}", params={"share": tok}).status_code == 200
        assert stranger.get(f"{P}/{proj}/export/{fmt}").status_code == 404
        assert stranger.get(f"{P}/{proj}/export/{fmt}", params={"share": tok}).status_code == 200  # the link is the access
        assert anon.get(f"{P}/{proj}/export/{fmt}").status_code in (401, 404)
    # a blocked generation stores nothing: unknown id; a generation whose model file is gone: 404
    assert owner.get(f"/api/v1/generations/{'0' * 32}/export/obj").status_code == 404
    with session() as db:
        prefix = db.get(GenerationRow, gid).blob_prefix
    blob_path(f"{prefix}/model.canonical.json").unlink()
    assert owner.get(f"/api/v1/generations/{gid}/export/ifc").status_code == 404
    assert owner.get(f"{P}/{proj}/export/ifc").status_code == 404


# Comments: anchors, the three switches (project, at add time, per member), no link or cross-project access.

def _post(c, pid, body="hi", **anchor):
    return c.post(f"{P}/{pid}/comments", json={"body": body, **anchor})


def _list(c, pid):
    return c.get(f"{P}/{pid}/comments").json()


def test_members_comment_and_authors_have_no_email(proj, owner, tmp_path, monkeypatch):
    viewer, ve = _user(tmp_path, monkeypatch)
    _grant(owner, proj, ve, "viewer")
    floor = owner.get(f"{P}/{proj}").json()["floors"][0]
    anchor = {"floor_id": floor["id"], "generation_id": floor["generation_id"]}
    assert _post(viewer, proj, "  on the project  ").status_code == 201
    assert _post(viewer, proj, floor_id=floor["id"]).status_code == 201
    r = _post(owner, proj, element_id="wall-001", **anchor)
    assert r.status_code == 201, r.text
    got = _list(viewer, proj)
    assert [(c["body"], c["floor_id"], c["element_id"], c["anchor_state"]) for c in got["comments"]] == [
        ("on the project", None, None, "current"), ("hi", floor["id"], None, "current"),
        ("hi", floor["id"], "wall-001", "current")]
    assert got["comments"][0]["author"] == "t" and ve not in str(got)
    assert got["blocked_reason"] is None and got["can_manage"] is False and _list(owner, proj)["can_manage"]

    assert owner.delete(f"{P}/{proj}/floors/{floor['id']}").status_code == 200
    assert [c["anchor_state"] for c in _list(owner, proj)["comments"]] == ["current", "floor_removed", "floor_removed"]
    assert _floor(owner, proj, "New", 0).status_code == 201  # may reuse the id: never reported as current
    assert _list(owner, proj)["comments"][2]["anchor_state"] != "current"


@pytest.mark.parametrize("payload,status", [
    ({"body": "   "}, 422), ({"body": "x" * 2001}, 422), ({"body": "a\x00b"}, 422),
    ({"body": "x", "element_id": "wall-001"}, 422), ({"body": "x", "floor_id": "floor-9"}, 404),
    ({"body": "x", "floor_id": "floor-0", "element_id": "nope"}, 422),
    ({"body": "x", "floor_id": "floor-0", "generation_id": "0" * 32}, 409),
])
def test_bad_comment_is_refused_and_not_stored(proj, owner, payload, status):
    assert owner.post(f"{P}/{proj}/comments", json=payload).status_code == status
    assert _list(owner, proj)["comments"] == []


def test_project_switch_blocks_everyone_but_keeps_comments(proj, owner, tmp_path, monkeypatch):
    editor, ee = _user(tmp_path, monkeypatch)
    _grant(owner, proj, ee, "editor")
    _post(editor, proj, "kept")
    url = f"{P}/{proj}/comment-settings"
    assert editor.put(url, json={"enabled": False}).status_code == 404  # owner only
    assert owner.put(url, json={"enabled": False}).json()["comments_enabled"] is False
    for c in (owner, editor):
        assert _post(c, proj).status_code == 403
        got = _list(c, proj)
        assert got["blocked_reason"] == "project_off" and [x["body"] for x in got["comments"]] == ["kept"]
    owner.put(url, json={"enabled": True})
    assert _post(editor, proj).status_code == 201


def test_member_switch_restricts_viewers_only_and_sticks(proj, owner, tmp_path, monkeypatch):
    viewer, ve = _user(tmp_path, monkeypatch)
    put = lambda **kw: owner.put(f"{P}/{proj}/access", json={"email": ve, **kw})
    r = put(role="viewer", can_comment=False)  # off at the moment of adding
    assert r.json()["collaborators"][0]["can_comment"] is False
    assert _post(viewer, proj).status_code == 403
    assert _list(viewer, proj)["blocked_reason"] == "user_off"
    put(role="editor")  # editors are never restricted
    assert _post(viewer, proj).status_code == 201
    put(role="viewer")  # the stored switch survives role changes made without it
    assert _post(viewer, proj).status_code == 403
    put(role="viewer", can_comment=True)
    assert _post(viewer, proj).status_code == 201


def test_switch_survives_invites(proj, owner, tmp_path, monkeypatch):
    emails = [f"{new_id()}@test.example" for _ in range(2)]
    for e in emails:
        r = owner.put(f"{P}/{proj}/access", json={"email": e, "role": "viewer", "can_comment": False})
    assert [i["can_comment"] for i in r.json()["collaborators"]] == [False, False]
    uids = [new_id(), new_id()]
    with session() as db, db.begin():
        users = [UserRow(id=u, email=e, display_name="n", email_verified_at=datetime.now(UTC)) for u, e in zip(uids, emails, strict=True)]
        db.add_all(users)
        db.flush()
        claim_invites(db, users[0])  # verified OAuth login
    # registered with a password (invite never claimed), then added again without saying
    _grant(owner, proj, emails[1], "viewer")
    with session() as db:
        assert [db.get(ProjectGrantRow, (proj, u)).can_comment for u in uids] == [False, False]


def test_no_link_stranger_or_cross_project_access(proj, owner, tmp_path, monkeypatch):
    _post(owner, proj, "secret")
    token = owner.post(f"{P}/{proj}/link").json()["token"]
    anon = _anon(tmp_path, monkeypatch)
    stranger, _ = _user(tmp_path, monkeypatch)
    url = f"{P}/{proj}/comments?share={token}"
    assert anon.get(url).status_code == 401 and anon.post(url, json={"body": "x"}).status_code == 401
    assert stranger.get(url).status_code == 404 and stranger.post(url, json={"body": "x"}).status_code == 404
    mine = stranger.post(P, json={"name": "mine"}).json()["project_id"]
    assert _list(stranger, mine)["comments"] == []
    assert _post(stranger, mine, floor_id="floor-0").status_code == 404  # another project's floor id
    assert stranger.put(f"{P}/{proj}/comment-settings", json={"enabled": False}).status_code == 404


def test_link_sees_only_the_latest_version(proj, owner, tmp_path, monkeypatch):
    anon = _anon(tmp_path, monkeypatch)
    old_gid = _gid(owner, proj)
    assert _floor(owner, proj, "Upper", 3000).status_code == 201
    first = owner.get(f"{P}/{proj}").json()["floors"][0]["id"]
    assert owner.delete(f"{P}/{proj}/floors/{first}").status_code == 200  # Ground now only in old versions
    tok = owner.post(f"{P}/{proj}/link").json()["token"]
    latest = owner.get(f"{P}/{proj}").json()
    assert [f["name"] for f in latest["floors"]] == ["Upper"]
    # the owner still reads history and the removed floor's model
    assert [f["name"] for f in owner.get(f"{P}/{proj}", params={"version": 2}).json()["floors"]] == ["Ground"]
    assert owner.get(f"/api/v1/generations/{old_gid}/artifacts/glb").status_code == 200
    # the link ignores ?version= and cannot open the removed floor's model
    seen = anon.get(f"{P}/{proj}", params={"share": tok, "version": 2}).json()
    assert [f["name"] for f in seen["floors"]] == ["Upper"] and seen["version"] == latest["version"]
    assert anon.get(f"/api/v1/generations/{old_gid}/artifacts/glb", params={"share": tok}).status_code == 404
    new_gid = latest["floors"][0]["generation_id"]
    assert anon.get(f"/api/v1/generations/{new_gid}/artifacts/glb", params={"share": tok}).status_code == 200


def test_member_with_a_link_is_not_downgraded_and_link_only_is_denied_old_models(proj, owner, tmp_path, monkeypatch):
    editor, email = _user(tmp_path, monkeypatch)
    assert _grant(owner, proj, email, "editor").status_code in (200, 201, 204)
    old_gid = _gid(owner, proj)
    first = owner.get(f"{P}/{proj}").json()["floors"][0]["id"]
    assert _floor(owner, proj, "Upper", 3000).status_code == 201
    assert owner.delete(f"{P}/{proj}/floors/{first}").status_code == 200
    tok = owner.post(f"{P}/{proj}/link").json()["token"]
    assert editor.get(f"{P}/{proj}", params={"share": tok}).json()["role"] == "editor"  # the grant wins over the link
    assert editor.get(f"/api/v1/generations/{old_gid}/artifacts/glb", params={"share": tok}).status_code == 200
    anon = _anon(tmp_path, monkeypatch)
    key = "0" * 64
    for url in (f"/api/v1/generations/{old_gid}/artifacts/glb", f"/api/v1/generations/{old_gid}/export/obj",
                f"/api/v1/generations/{old_gid}/bakes/{key}", f"{P}/{proj}/floors/{first}/plan"):
        assert anon.get(url, params={"share": tok}).status_code in (403, 404), url


def test_sharing_with_an_unverified_account_makes_an_invite(proj, owner, tmp_path, monkeypatch):
    from api import verification
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "1")
    monkeypatch.setattr(verification, "_spawn", lambda fn, *a: None)
    c = _anon(tmp_path, monkeypatch)
    email = "squat@example.com"
    r = c.post("/api/v1/auth/register", json={"email": email, "password": "correct horse 1",
                                              "display_name": "Trusted Admin", "consent": True})
    assert r.status_code == 202, r.text
    v = _grant(owner, proj, email, "editor").json()
    assert v["collaborators"] == [{"email": email, "role": "editor", "can_comment": True}]
    assert "Trusted Admin" not in str(v)
