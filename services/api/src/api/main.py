import logging
import math
import os
import secrets
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.middleware.sessions import SessionMiddleware

from api import auth, logs, mail, verification
from api import building as _building  # noqa: F401  (registers its routes on the projects routers)
from api import exports as _exports  # noqa: F401
from api import plan_overlay as _plan_overlay  # noqa: F401
from api import underlays as _underlays  # noqa: F401
from api.account import router as account_router
from api.auth import router as auth_router
from api.bakes import blender
from api.bakes import public_router as bakes_public
from api.db import session
from api.engine.canonical.model import ModelTooNew
from api.engine.check import ModelMismatch
from api.engine.limits import Busy
from api.generations import public_router as generations_public
from api.generations import router as generations_router
from api.jobs import recover_jobs
from api.jobs import router as jobs_router
from api.layer_conventions import router as conventions_router
from api.projects import public_router as projects_public
from api.projects import router as projects_router
from api.sharing import router as sharing_router
from api.slot_owner import bind_slot_owner
from api.storage import data_dir
from api.uploads import router as uploads_router


def is_production() -> bool:
    return os.environ.get("ENV", "").strip().lower() == "production"


def check_secrets() -> None:
    hops = auth.proxy_hops()  # a bad TRUSTED_PROXY_HOPS stops startup, not each request
    if is_production():
        if not os.environ.get("SESSION_SECRET"):
            raise RuntimeError("SESSION_SECRET must be set (ENV=production)")
        if not auth.cookie_secure():
            raise RuntimeError("AUTH_COOKIE_SECURE must be true (ENV=production)")
        if verification.required() and not mail.configured():
            raise RuntimeError("SMTP_HOST must be set while email verification is required (ENV=production)")
        if not verification.required():
            raise RuntimeError("REQUIRE_EMAIL_VERIFICATION=0 is not allowed (ENV=production): register would answer 409 "
                               "for an existing email and reveal accounts")
        if not os.environ.get("DATABASE_URL"):
            raise RuntimeError("DATABASE_URL must be set (ENV=production): the default is a dev credential")
        if hops == 0 and os.environ.get("ALLOW_NO_PROXY") != "1":
            raise RuntimeError("TRUSTED_PROXY_HOPS must be set (ENV=production): 0 collapses every client onto the proxy's "
                               "address and breaks per-client rate limits; set ALLOW_NO_PROXY=1 only when no proxy is in front")
    if os.environ.get("SESSION_SECRET"):
        return
    if verification.required() or any(auth.configured_providers().values()):
        raise RuntimeError("SESSION_SECRET must be set (email verification or OAuth is enabled)")


log = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    check_secrets()
    stop_logging = logs.setup()
    try:
        recover_jobs()  # single runner: jobs left running by a dead process can never finish
        yield
    finally:
        stop_logging()


def _load_dotenv() -> None:
    """Fill os.environ from the repo-root .env without overriding real env vars.
    Skipped under pytest (or API_SKIP_DOTENV=1) so a dev's OAuth/DB values never leak into tests."""
    path = Path(__file__).resolve().parents[4] / ".env"
    if "pytest" in sys.modules or os.environ.get("API_SKIP_DOTENV") == "1" or not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_dotenv()
_docs = {"docs_url": None, "redoc_url": None, "openapi_url": None} if is_production() else {}
app = FastAPI(title="Edifeye API", lifespan=_lifespan, dependencies=[Depends(bind_slot_owner)], **_docs)


@app.middleware("http")
async def _auth_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/v1/auth"):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
    return response


def _allowed_origins() -> set[str]:
    return {o.strip().rstrip("/") for o in _ORIGINS.split(",") if o.strip()} | {
        os.environ.get("WEB_BASE_URL", "http://localhost:3000").rstrip("/")}


@app.middleware("http")
async def _origin_check(request: Request, call_next):
    """CSRF depth on top of SameSite=Lax: a cookie-bearing write from a foreign Origin is refused.
    shortcut: requests with no Origin (non-browser clients) pass; browsers always send it on cross-origin writes."""
    origin = request.headers.get("origin")
    if (request.method not in ("GET", "HEAD", "OPTIONS") and origin is not None
            and auth.COOKIE in request.cookies and origin.rstrip("/") not in _allowed_origins()):
        return JSONResponse({"detail": "origin not allowed"}, status_code=403)
    return await call_next(request)


@app.exception_handler(Busy)
async def _busy(_: Request, e: Busy) -> JSONResponse:
    return JSONResponse({"detail": str(e)}, status_code=429)


app.add_middleware(logs.RequestLog)  # added first = innermost: CORS and session headers still apply

# Browser origins allowed to call the API (local web dev by default).
_ORIGINS = os.environ.get(
    "API_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
)
# signed cookie that only carries OAuth state/next across the provider redirect
# shortcut: random per-process secret; set SESSION_SECRET when running several workers
app.add_middleware(
    SessionMiddleware,
    session_cookie="oauth_state",  # must differ from the auth cookie ("session") or it overwrites it
    secret_key=os.environ.get("SESSION_SECRET") or secrets.token_hex(32),
    max_age=600,
    same_site="lax",
    https_only=auth.cookie_secure(),
)
# last added = outermost, so CORS headers also land on session and error responses
app.add_middleware(
    CORSMiddleware,
    allow_origins=_ORIGINS.split(","),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)
app.include_router(auth_router)
app.include_router(account_router)
app.include_router(uploads_router)
app.include_router(generations_router)
app.include_router(projects_router)
app.include_router(projects_public)
app.include_router(generations_public)
app.include_router(bakes_public)
app.include_router(sharing_router)
app.include_router(jobs_router)
app.include_router(conventions_router)


@app.exception_handler(ModelMismatch)
async def _model_mismatch(request: Request, exc: ModelMismatch):
    log.error("model check failed: %s", exc.problems[:20])
    return JSONResponse(status_code=500, content={"detail": exc.message})


@app.exception_handler(ModelTooNew)
async def _model_too_new(request: Request, exc: ModelTooNew):
    return JSONResponse(status_code=409, content={"detail": "model is newer than this server"})


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    # NaN/inf cannot be JSON-encoded, so echo such inputs as strings ("nan", "inf")
    errors = [
        {**e, "input": str(e["input"])}
        if isinstance(e.get("input"), float) and not math.isfinite(e["input"])
        else e
        for e in exc.errors()
    ]
    for e in errors:  # pydantic prefixes validator ValueErrors; users see the plain sentence
        if isinstance(e.get("msg"), str):
            e["msg"] = e["msg"].removeprefix("Value error, ")
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})


@app.get("/health/live")
def health_live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health")
def health() -> JSONResponse:
    """Ready = database answers and the data dir is writable."""
    try:
        with session() as db:
            db.execute(text("SELECT 1"))
        with tempfile.TemporaryFile(dir=data_dir()):
            pass
    except Exception:
        log.exception("health check failed")
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return JSONResponse({"status": "ok", "bake": blender() is not None})
