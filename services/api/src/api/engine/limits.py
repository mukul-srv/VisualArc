"""One shared cap on heavy parsers running at once (they are CPU-bound threads or child processes), and a
per-user share of it."""

import contextlib
import contextvars
import functools
import threading
from collections.abc import Callable

from api.engine.settings import DEFAULTS

_SLOTS = threading.BoundedSemaphore(DEFAULTS.max_parsers)
_held = threading.local()
# Who the request runs for: a callable that returns the user id (looked up only when a parser actually starts),
# or None for the CLI, tests and anything not tied to a signed-in user (no per-user share then).
slot_owner: contextvars.ContextVar[Callable[[], str | None] | None] = contextvars.ContextVar("slot_owner", default=None)
_users: dict[str, list] = {}  # user id -> [semaphore, waiting or holding]
_users_lock = threading.Lock()


class Busy(Exception):
    """No parser slot became free in time; the caller should say so (HTTP 429), not treat the file as bad."""


@contextlib.contextmanager
def _user_share(user: str | None):
    """Hold this user's share while the parser runs; Busy when too many of their own are waiting, or for too long."""
    if not user:
        yield
        return
    with _users_lock:
        gate = _users.setdefault(user, [threading.BoundedSemaphore(DEFAULTS.max_parsers_per_user), 0])
        gate[1] += 1
        queued = [max(0, g[1] - DEFAULTS.max_parsers_per_user) for g in _users.values()]
        behind = gate[1] - DEFAULTS.max_parsers_per_user
        full = behind > 0 and (behind > DEFAULTS.parser_own_queue or sum(queued) > DEFAULTS.parser_queue_total)
    held = False
    try:
        held = not full and gate[0].acquire(timeout=DEFAULTS.parser_own_wait_s)
        if not held:
            raise Busy("you already have a file being read; wait for it to finish")
        yield
    finally:
        if held:
            gate[0].release()
        with _users_lock:
            gate[1] -= 1
            if gate[1] == 0:
                del _users[user]


def parser_slot(fn):
    """Run `fn` in a parser slot. Re-entrant per thread, so a guarded function may call another. A signed-in user
    holds at most `max_parsers_per_user` slots, so one user cannot take them all."""
    @functools.wraps(fn)
    def run(*a, **kw):
        if getattr(_held, "on", False):
            return fn(*a, **kw)
        owner = slot_owner.get()
        with _user_share(owner() if owner else None):
            if not _SLOTS.acquire(timeout=DEFAULTS.parser_wait_s):
                raise Busy("the server is busy; try again in a minute")
            _held.on = True
            try:
                return fn(*a, **kw)
            finally:
                _held.on = False
                _SLOTS.release()
    return run
