"""JSON lines to a rotating file, and a request id on every request's records and responses.

Env: LOG_FILE (default <data>/logs/api.log), LOG_MAX_BYTES (10 MiB, 5 old files kept).
shortcut: rotation assumes one API process per file; give each worker its own LOG_FILE if there are several.
"""

import json
import logging
import os
import uuid
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from api.storage import data_dir

request_id: ContextVar[str] = ContextVar("request_id", default="-")
log = logging.getLogger(__name__)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"time": datetime.fromtimestamp(record.created, UTC).isoformat(), "level": record.levelname,
               "logger": record.name, "request_id": request_id.get(), "message": record.getMessage()}
        if record.exc_info:
            out["error"] = self.formatException(record.exc_info)
        return json.dumps(out)


def setup() -> Callable[[], None]:
    """Attach the file handler; returns the undo."""
    path = Path(os.environ.get("LOG_FILE") or data_dir() / "logs" / "api.log")
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=int(os.environ.get("LOG_MAX_BYTES") or 10 * 1024 * 1024),
                                  backupCount=5, encoding="utf-8", delay=True)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(lambda r: r.name != "api.mail")  # without SMTP it prints sign-in codes: never to disk
    root, server = logging.getLogger(), logging.getLogger("uvicorn")  # uvicorn does not propagate to root
    added = [(root, handler), (server, handler)]
    if not root.handlers:  # a root handler silences Python's stderr fallback, so keep warnings on stderr
        console = logging.StreamHandler()
        console.setLevel(logging.WARNING)
        added.append((root, console))
    for logger, h in added:
        logger.addHandler(h)
    logging.getLogger("api").setLevel(logging.INFO)

    def undo() -> None:
        for logger, h in added:
            logger.removeHandler(h)
        handler.close()

    return undo


class RequestLog:
    """ASGI middleware: X-Request-ID on each response, an error record for every 5xx and crash.
    Only the path is logged: a query string may carry a share token."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        rid = uuid.uuid4().hex
        token = request_id.set(rid)
        status = 0

        async def tagged(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = [*message.get("headers", ()), (b"x-request-id", rid.encode())]
            await send(message)

        try:
            await self.app(scope, receive, tagged)
            if status >= 500:
                log.error("%s %s -> %s", scope["method"], scope["path"], status)
        except Exception:
            log.exception("%s %s crashed", scope["method"], scope["path"])
            raise
        finally:
            request_id.reset(token)
