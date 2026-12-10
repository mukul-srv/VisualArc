"""One shared cap on heavy parsers running at once (they are CPU-bound threads or child processes)."""

import functools
import threading

from api.engine.settings import DEFAULTS

_SLOTS = threading.BoundedSemaphore(DEFAULTS.max_parsers)
_held = threading.local()


class Busy(Exception):
    """No parser slot became free in time; the caller should say so (HTTP 429), not treat the file as bad."""


def parser_slot(fn):
    """Run `fn` in a parser slot. Re-entrant per thread, so a guarded function may call another."""
    @functools.wraps(fn)
    def run(*a, **kw):
        if getattr(_held, "on", False):
            return fn(*a, **kw)
        if not _SLOTS.acquire(timeout=DEFAULTS.parser_wait_s):
            raise Busy("the server is busy; try again in a minute")
        _held.on = True
        try:
            return fn(*a, **kw)
        finally:
            _held.on = False
            _SLOTS.release()
    return run
