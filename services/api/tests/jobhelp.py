"""Run a generation or floor through the jobs API in the calling thread, so tests can use one call."""

from types import SimpleNamespace

from api import jobs


def _run(c, url, **kw):
    real, jobs.submit = jobs.submit, lambda job_id: None  # no pool: execute below, deterministic
    try:
        r = c.post(url, **kw)
    finally:
        jobs.submit = real
    if r.status_code != 202:
        return r  # rejected before queueing (validation, access, limits)
    jid = r.json()["job_id"]
    jobs.execute(jid)
    s = c.get(f"/api/v1/jobs/{jid}").json()
    if s["status"] == "succeeded":
        body, code = s["result"], 201
    elif s["result"] and "issues" in s["result"]:
        body, code = {"detail": "blocking issues; no model generated", **s["result"]}, 409
    else:
        body, code = {"detail": s["error"]}, 422
    return SimpleNamespace(status_code=code, json=lambda: body, text=str(body), job=s)


def generate(c, **kw):
    return _run(c, "/api/v1/jobs/generations", **kw)


def add_floor(c, pid, **kw):
    return _run(c, f"/api/v1/jobs/projects/{pid}/floors", **kw)
