"""Background generation jobs: DB job table + one in-process worker thread (no broker).

POST starts a job (access checked up front, the work runs on the single worker); the client polls
GET /jobs/{id} for status/stage/progress and the final result or error. Kinds: generation, floor, parameters (regenerate every floor), draft (review, stores nothing), edits (one floor's user edits). Stages: queued, parsing,
building-model, exporting, done (a `bake` job: queued, unwrapping, baking-day, baking-evening,
exporting, done; bakes run on their own worker so they never delay a generation). A blocking-issue outcome is a failed job whose `result` holds the
issues. shortcut: a single runner in one API process; on startup `recover_jobs` fails whatever the
previous process left queued or running. Move to a real queue before running several API workers.
"""

import contextvars
import json
import logging
import os
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, update

from api import bakes, notify
from api.access import owned, project_role
from api.auth import CurrentUser, current_user, mutation_rate_limit
from api.db import (
    GenerationRow,
    JobRow,
    ProjectRow,
    UploadRow,
    session,
)
from api.draft import DraftRequest, run_draft
from api.engine.check import ModelMismatch
from api.engine.edits import EditsRequest
from api.engine.limits import Busy
from api.generations import GenerationRequest, result, run_generation
from api.projects import (
    FloorRequest,
    ParametersRequest,
    _elevated,
    _floor,
    add_floor,
    apply_edits,
    check_regenerable,
    parameter_overrides,
    regenerate,
)
from api.storage import blob_path, new_id
from api.uploads import _save

router = APIRouter(prefix="/api/v1/jobs", dependencies=[Depends(current_user), Depends(mutation_rate_limit)])
log = logging.getLogger(__name__)

STAGES = {"queued": 0, "parsing": 10, "building-model": 50, "exporting": 75, "done": 100}
BAKE_STAGES = {"unwrapping": 5, "baking-day": 15, "baking-evening": 55, "exporting": 95}
RESTART_ERROR = "The API restarted while this job was running; start it again."
RESTART_QUEUED = "The API restarted before this job started; start it again."
HEARTBEAT_S = 30  # a running job touches updated_at this often; recovery spares jobs touched within 2x

# created at import: the single-runner invariant must not depend on a lazy-init race
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="job")
_bake_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bake")
# bake upload id -> user, still streaming: they count towards the queue limits. Per process: the caps hold because --workers 1 is enforced.
_uploading: dict[str, str] = {}


def submit(job_id: str) -> None:
    _pool.submit(contextvars.copy_context().run, execute, job_id)  # keeps the request id in the job's records


def submit_bake(job_id: str) -> None:
    _bake_pool.submit(contextvars.copy_context().run, execute, job_id)


def _beat(job_id: str, done: threading.Event) -> None:
    while not done.wait(HEARTBEAT_S):
        try:
            _set(job_id)
        except Exception:
            log.exception("job %s: heartbeat failed", job_id)


def _set(job_id: str, **fields) -> None:
    with session() as db, db.begin():
        db.execute(update(JobRow).where(JobRow.id == job_id).values(
            updated_at=datetime.now(UTC), **fields))


def _fail(job_id: str, error: str, result: dict | None = None) -> None:
    """Best effort: a DB error here is logged; recover_jobs cleans up on the next start."""
    log.error("job %s failed: %s", job_id, error)
    try:
        _set(job_id, status="failed", error=error[:2000], result=result)
    except Exception:
        log.exception("job %s: could not record failure", job_id)


def _detail(e: HTTPException) -> str:
    return e.detail if isinstance(e.detail, str) else json.dumps(e.detail)


def execute(job_id: str) -> None:
    """Run one job to a terminal state; never raises. Engine input errors (HTTPException, written
    for the user) are stored as is; anything else is stored generically and logged in full."""
    stage = "queued"
    kind = None

    def progress(new: str) -> None:
        nonlocal stage
        if new not in (BAKE_STAGES if kind == "bake" else STAGES):  # a stage nobody knows: ignore, never fail the job
            return
        _set(job_id, stage=new, progress=(BAKE_STAGES if new in BAKE_STAGES and kind == "bake" else STAGES)[new])
        stage = new

    beat_done = threading.Event()
    try:
        with session() as db, db.begin():  # atomic claim: a second process cannot run the same job
            claimed = db.execute(update(JobRow).where(JobRow.id == job_id, JobRow.status == "queued").values(
                status="running", updated_at=datetime.now(UTC)
            ).returning(JobRow.kind, JobRow.owner_id, JobRow.project_id, JobRow.request)).first()
        if claimed is None:
            return
        kind, owner, pid, request = claimed
        threading.Thread(target=_beat, args=(job_id, beat_done), daemon=True).start()
        if kind == "bake":
            out = bakes.run_bake(job_id, request, progress)
        elif kind == "floor":
            out = add_floor(pid, FloorRequest(**request), None, owner, progress=progress)
        elif kind == "draft":  # stores nothing; blocking issues are part of the result
            out = run_draft(DraftRequest(**request), owner, progress=progress)
        elif kind == "edits":
            out = apply_edits(pid, request["floor_id"], request["edits"], owner, progress=progress, base=request.get("base"))
        elif kind == "parameters":
            out = regenerate(pid, request, owner, progress=progress)
        else:
            gid, issues = run_generation(GenerationRequest(**request), owner, progress=progress)
            out = (JSONResponse(status_code=409, content={"issues": issues}) if gid is None
                   else result(gid, issues))
        if isinstance(out, JSONResponse):  # blocking issues: nothing stored
            _fail(job_id, "Blocking issues; no model generated.",
                  {"issues": json.loads(out.body)["issues"]})
        else:
            _set(job_id, status="succeeded", stage="done", progress=100, result=out)
    except HTTPException as e:
        _fail(job_id, _detail(e))
    except ModelMismatch as e:
        log.error("job %s: model check failed: %s", job_id, e.problems[:20])
        _fail(job_id, e.message)
    except Busy as e:
        _fail(job_id, str(e))
    except Exception:
        log.exception("job %s failed during %s", job_id, stage)
        what = "Lighting bake" if kind == "bake" else "Generation"
        _fail(job_id, f"{what} failed during {stage}. Try again; if it keeps failing, contact the operator.")
    finally:
        beat_done.set()
    notify.job_finished(job_id)


def recover_jobs() -> int:
    """Fail jobs a previous process left behind: queued ones, and running ones whose heartbeat stopped
    (a live process of an overlapping deploy keeps its running jobs). Returns how many."""
    now = datetime.now(UTC)
    stale = now - timedelta(seconds=2 * HEARTBEAT_S)
    n = 0
    with session() as db, db.begin():
        for status, error, cond in (("queued", RESTART_QUEUED, True), ("running", RESTART_ERROR, JobRow.updated_at < stale)):
            rows = db.execute(update(JobRow).where(JobRow.status == status, cond).values(
                status="failed", error=error, updated_at=now).returning(JobRow.id, JobRow.kind)).all()
            n += len(rows)
            for jid, kind in rows:
                if kind == "bake":  # its upload can no longer be used
                    shutil.rmtree(bakes.work_dir(jid), ignore_errors=True)
    with suppress(OSError):
        blob_path("bake-work").rmdir()  # only when empty
    return n


def _create(db, user, kind: str, pid: str | None, request: dict) -> JobRow:
    # bakes are not created here (they have their own MAX_PENDING)
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(user.id))))  # one creator per user at a time
    busy = db.scalar(select(func.count()).select_from(JobRow).where(
        JobRow.owner_id == user.id, JobRow.status.in_(("queued", "running"))))
    if busy >= int(os.environ.get("MAX_USER_JOBS", "3")):
        raise HTTPException(429, "too many jobs in progress; wait for one to finish")
    job = JobRow(id=new_id(), owner_id=user.id, project_id=pid, kind=kind, status="queued",
                 stage="queued", progress=0, request=request)
    db.add(job)
    return job


def _start(user, kind: str, pid: str | None, req) -> JSONResponse:
    with session() as db, db.begin():
        owned(db, UploadRow, req.upload_id, user.id, "unknown upload_id", lock=True)  # pairs with delete_upload
        if pid is not None:
            owned(db, ProjectRow, pid, user.id, "unknown project", need="editor")
        # exclude_unset: which fields the caller set matters (project parameters fill the rest)
        job = _create(db, user, kind, pid, req.model_dump(mode="json", exclude_unset=True))
        jid = job.id
    submit(jid)
    return JSONResponse(status_code=202, content={"job_id": jid})


@router.post("/generations", status_code=202)
def start_generation(req: GenerationRequest, user: CurrentUser):
    return _start(user, "generation", None, req)


@router.post("/uploads/{upload_id}/draft", status_code=202)
def start_draft(upload_id: str, req: DraftRequest, user: CurrentUser):
    """Guided review before saving: per floor issues, stats and plan overlay; nothing is stored."""
    req.upload_id = upload_id
    return _start(user, "draft", None, req)


@router.post("/projects/{pid}/floors", status_code=202)
def start_floor(pid: str, req: FloorRequest, user: CurrentUser):
    return _start(user, "floor", pid, req)


@router.post("/projects/{pid}/parameters", status_code=202)
def start_parameters(pid: str, req: ParametersRequest, user: CurrentUser):
    """Set (value) or reset (null) project parameters and regenerate every floor, as a job."""
    overrides = parameter_overrides(req)
    if not overrides:
        raise HTTPException(422, "no parameters given")
    with session() as db, db.begin():
        check_regenerable(db, pid, user.id)
        if overrides.get("elevations"):  # unknown floor or clashing elevations fail now, not in the job
            _elevated(owned(db, ProjectRow, pid, user.id, "unknown project", need="editor").data["floors"],
                      overrides["elevations"])
        jid = _create(db, user, "parameters", pid, overrides).id
    submit(jid)
    return JSONResponse(status_code=202, content={"job_id": jid})


@router.put("/projects/{pid}/floors/{floor_id}/edits", status_code=202)
def start_edits(pid: str, floor_id: str, req: EditsRequest, user: CurrentUser):
    """Replace the floor's edits (the full ordered list) and regenerate that floor, as a job."""
    with session() as db, db.begin():
        check_regenerable(db, pid, user.id)
        _floor(owned(db, ProjectRow, pid, user.id, "unknown project", need="editor"), floor_id)
        jid = _create(db, user, "edits", pid, {"floor_id": floor_id, **req.model_dump(mode="json", exclude_none=True)}).id
    submit(jid)
    return JSONResponse(status_code=202, content={"job_id": jid})


def _bake_state(generation_id: str, user_id: str):
    with session() as db:
        owned(db, GenerationRow, generation_id, user_id, "unknown generation", need="editor")
        pid = next((p for p, deleted in bakes.projects_of(db, generation_id) if deleted is None), None)
        pending = db.scalars(select(JobRow).where(
            JobRow.kind == "bake", JobRow.status.in_(("queued", "running")))).all()
        return pid, pending


def _add_bake_job(jid: str, user_id: str, pid: str | None, wanted: dict) -> None:
    with session() as db, db.begin():
        db.add(JobRow(id=jid, owner_id=user_id, project_id=pid, kind="bake", status="queued",
                      stage="queued", progress=0, request=wanted))


@router.post("/generations/{generation_id}/bake", status_code=202)
async def start_bake(generation_id: str, key: str, request: Request, user: CurrentUser):
    """Bake the furnished scene in the body (binary glTF) for the scene `key` (editor+)."""
    if bakes.blender() is None:
        raise HTTPException(503, "Lighting bake is not set up on this server.")
    if not bakes.KEY.fullmatch(key):
        raise HTTPException(422, "invalid scene key")
    wanted = {"generation_id": generation_id, "key": key}
    pid, pending = await run_in_threadpool(_bake_state, generation_id, user.id)
    same = next((j for j in pending if j.request == wanted), None)
    if same:  # a second press or a second editor: the one bake serves both
        return JSONResponse(status_code=202, content={"job_id": same.id})
    mine = sum(j.owner_id == user.id for j in pending) + sum(u == user.id for u in _uploading.values())
    if mine >= int(os.environ.get("MAX_USER_JOBS", "3")):
        raise HTTPException(429, "You have too many lighting bakes in progress; wait for one to finish.")
    if len(pending) + len(_uploading) >= bakes.MAX_PENDING:  # no await between this and the add below
        raise HTTPException(429, "The server is busy baking other models. Try again in a few minutes.")
    jid = new_id()
    work = bakes.work_dir(jid)
    work.mkdir(parents=True)
    request.state.path = work / "input.glb"
    _uploading[jid] = user.id
    try:
        await _save(request, bakes.max_upload_bytes())
        await run_in_threadpool(bakes.check_glb, request.state.path)
        await run_in_threadpool(_add_bake_job, jid, user.id, pid, wanted)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    finally:
        _uploading.pop(jid, None)
    submit_bake(jid)
    return JSONResponse(status_code=202, content={"job_id": jid})


@router.get("/{job_id}")
def get_job(job_id: str, user: CurrentUser):
    """Starter, or anyone with viewer access to the job's project."""
    with session() as db:
        job = db.get(JobRow, job_id) if len(job_id) == 32 else None
        ok = job is not None and (job.owner_id == user.id or (
            job.project_id is not None
            and (p := db.get(ProjectRow, job.project_id)) is not None
            and project_role(db, p, user.id) is not None))
        if not ok:
            raise HTTPException(404, "unknown job")
        ahead = db.scalar(select(func.count()).select_from(JobRow).where(
            JobRow.status.in_(("queued", "running")), JobRow.created_at < job.created_at,
            (JobRow.kind == "bake") if job.kind == "bake" else (JobRow.kind != "bake"))) if job.status == "queued" else None
        return {"id": job.id, "kind": job.kind, "project_id": job.project_id, "status": job.status, "ahead": ahead,
                "stage": job.stage, "progress": job.progress, "error": job.error,
                "result": job.result, "created_at": job.created_at.isoformat(),
                "updated_at": job.updated_at.isoformat()}
