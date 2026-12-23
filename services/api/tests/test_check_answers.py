"""The drawing check's status in the list, the project and the share link, and the user's answers to its findings.
The findings are synthetic: injected where a stored model is read."""

import pytest
from fastapi.testclient import TestClient
from test_edits import P, _edit, _job, _project, client  # noqa: F401 -- client is a fixture

from api import plan_overlay, projects
from api.check_status import findings, floor_check, project_check
from api.db import ProjectRow, session
from api.engine.edits import rescale
from api.main import app


def _finding(message="Lines of 'wall-001' have no wall", code="line_without_wall", at=(4100.0, 2600.0), handles=("2A", "2B")):
    return {"code": code, "message": message, "floor_id": "floor-0", "position": at and list(at),
            "sources": [{"layer": "A-WALL", "entity_handle": h} for h in handles]}


def _canon(*found, **over):
    return {"check": {"completed": True, "findings": list(found), **over}}


def _answer(f, id="e1", **over):
    return {"op": "ignore_finding", "id": id, "code": f["code"], "message": f["message"], "position": f["position"],
            "handles": [s["entity_handle"] for s in f["sources"]], **over}


@pytest.fixture
def found(monkeypatch):
    """The check every stored model is read with; a test edits it in place."""
    check = {"completed": True, "findings": [_finding(), _finding(at=(1000.0, 100.0), handles=("2C",))]}
    real = projects.load_canonical_dict
    for mod in (projects, plan_overlay):
        monkeypatch.setattr(mod, "load_canonical_dict", lambda blob: {**real(blob), "check": {**check, "findings": list(check["findings"])}})
    return check


def _plan(c, pid, fid, **params):
    r = c.get(f"{P}/{pid}/floors/{fid}/plan", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _checks(c, pid, fid):
    """The status as the list, the project and the plan give it; they must agree."""
    listed = next(p for p in c.get(P).json() if p["id"] == pid)["check"]
    plan = _plan(c, pid, fid)["check"]
    assert listed == c.get(f"{P}/{pid}").json()["check"] == {k: plan[k] for k in ("status", "open", "confirmed")}
    return listed["status"], listed["open"], listed["confirmed"]


# --- matching ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("canon", [{}, {"check": None}, {"check": "x"}, {"check": {"completed": True, "findings": [{}]}},
                                   {"check": {"completed": False, "reason": "r"}}, {"check": {"status": "checked"}}])
def test_a_missing_or_unreadable_check_is_not_checked(canon):
    assert floor_check(canon, []) == {"status": "not_checked", "open": 0, "confirmed": 0}


def test_an_answer_fits_one_finding_and_stops_when_it_changes():
    f = _finding()
    assert floor_check(_canon(f, f), [_answer(f)]) == {"status": "to_check", "open": 1, "confirmed": 1}  # one answer, one finding
    assert floor_check(_canon(f), [_answer(f)]) == {"status": "checked", "open": 0, "confirmed": 1}
    renumbered = _finding("Lines of 'wall-007' have no wall", at=(4100.4, 2600.0), handles=("2B", "2A"))
    assert findings(_canon(renumbered), [_answer(f)])[0]["confirmed_by"] == "e1"
    for other in (_finding(at=(4110.0, 2600.0)), _finding(at=None), _finding(code="other"), _finding(handles=("2A",)),
                  _finding("Another text")):
        assert floor_check(_canon(other), [_answer(f)])["open"] == 1
    nowhere = _finding(at=None)
    assert floor_check(_canon(nowhere), [_answer(nowhere)])["confirmed"] == 1


def test_the_answer_follows_the_scale():
    f = _finding()
    assert rescale([_answer(f), _answer(f, "e2", position=None)], 2.0)[0]["position"] == [8200.0, 5200.0]
    assert "position" not in rescale([{k: v for k, v in _answer(f).items() if k != "position"}], 2.0)[0]


def test_one_unchecked_floor_makes_the_project_not_checked():
    ok, todo = {"status": "checked", "open": 0, "confirmed": 1}, {"status": "to_check", "open": 2, "confirmed": 0}
    assert project_check([]) is None
    assert project_check([ok, todo]) == {"status": "to_check", "open": 2, "confirmed": 1}
    assert project_check([ok, ok])["status"] == "checked"
    assert project_check([ok, None])["status"] == "not_checked"


# --- API -----------------------------------------------------------------------------------------------------


def test_answer_undo_and_regenerate(client, tmp_path, found):  # noqa: F811
    pid, fid = _project(client, tmp_path)
    assert _checks(client, pid, fid) == ("to_check", 2, 0)
    gid = client.get(f"{P}/{pid}").json()["floors"][0]["generation_id"]
    first = _plan(client, pid, fid)["check"]["findings"][0]
    assert first.pop("confirmed_by") is None
    op = {"op": "ignore_finding", "id": "e1", **first}  # the finding as served is its own answer
    assert _edit(client, pid, fid, [op])["status"] == "succeeded"
    assert _checks(client, pid, fid) == ("to_check", 1, 1)
    m = client.get(f"{P}/{pid}").json()
    assert m["floors"][0]["generation_id"] == gid  # nothing was built again
    number = m["version"]
    assert client.get(f"{P}/{pid}/versions").json()[0]["message"] == "Answered findings on G"

    r = client.post(f"/api/v1/jobs/projects/{pid}/parameters", json={"wall_height": 3100})
    assert _job(client, r)["status"] == "succeeded"
    assert client.get(f"{P}/{pid}").json()["floors"][0]["generation_id"] != gid
    assert _checks(client, pid, fid) == ("to_check", 1, 1)  # survives a regeneration

    found["findings"][0] = _finding(at=(4200.0, 2600.0))  # the finding moved: the answer no longer fits
    r = client.post(f"/api/v1/jobs/projects/{pid}/parameters", json={"wall_height": 3000})
    assert _job(client, r)["status"] == "succeeded"
    assert _checks(client, pid, fid) == ("to_check", 2, 0)
    found["findings"][0] = _finding()

    assert client.post(f"{P}/{pid}/versions/{number}/restore").status_code == 201  # a version keeps its answers
    assert client.get(f"{P}/{pid}").json()["check"]["confirmed"] == 1
    assert _edit(client, pid, fid, [])["status"] == "succeeded"  # taken back
    assert client.get(f"{P}/{pid}").json()["check"] == {"status": "to_check", "open": 2, "confirmed": 0}


def test_a_geometry_save_keeps_the_answers_away_from_the_engine(client, tmp_path, found):  # noqa: F811
    pid, fid = _project(client, tmp_path)
    room = {"op": "rename_room", "id": "e2", "point": [1000, 1000], "name": "Study"}
    j = _edit(client, pid, fid, [_answer(found["findings"][0]), room])
    assert j["status"] == "succeeded" and "edit_target_missing" not in {i["code"] for i in j["result"]["issues"]}
    assert _checks(client, pid, fid) == ("to_check", 1, 1)
    assert "Study" in {r["name"] for r in _plan(client, pid, fid)["model"]["rooms"]}


def test_answers_are_validated_and_need_the_editor_role(client, tmp_path, found):  # noqa: F811
    pid, fid = _project(client, tmp_path)
    url = f"/api/v1/jobs/projects/{pid}/floors/{fid}/edits"
    op = _answer(found["findings"][0])
    for bad in ({"position": [1]}, {"position": [1e12, 0]}, {"code": ""}, {"message": "x" * 2001}, {"handles": ["h" * 101]},
                {"handles": ["h"] * 201}, {"extra": 1}):
        assert client.put(url, json={"edits": [{**op, **bad}]}).status_code == 422, bad
    gone = _edit(client, pid, fid, [{**op, "position": [0, 0]}])
    assert gone["status"] == "failed" and "no longer there" in gone["error"]
    assert _job(client, client.put(url, json={"edits": [op], "base": ["e9"]}))["status"] == "failed"
    assert _checks(client, pid, fid) == ("to_check", 2, 0)
    assert TestClient(app).put(url, json={"edits": [op]}).status_code == 404  # another account


def test_a_share_link_shows_the_status(client, tmp_path, found):  # noqa: F811
    pid, _ = _project(client, tmp_path)
    token = client.post(f"{P}/{pid}/link").json()["token"]
    anon = TestClient(app)
    assert anon.get(f"{P}/{pid}", params={"share": token}).json()["check"] == {"status": "to_check", "open": 2, "confirmed": 0}


def test_a_floor_saved_before_the_check_is_not_checked(client, tmp_path, monkeypatch):  # noqa: F811
    real = projects.load_canonical_dict
    for mod in (projects, plan_overlay):
        monkeypatch.setattr(mod, "load_canonical_dict", lambda blob: {k: v for k, v in real(blob).items() if k != "check"})
    pid, fid = _project(client, tmp_path)
    assert _checks(client, pid, fid) == ("not_checked", 0, 0)
    with session() as db, db.begin():
        row = db.get(ProjectRow, pid)
        row.data = {**row.data, "floors": [{k: v for k, v in f.items() if k != "check"} for f in row.data["floors"]]}
    listed = next(p for p in client.get(P).json() if p["id"] == pid)
    assert listed["check"]["status"] == "not_checked"
