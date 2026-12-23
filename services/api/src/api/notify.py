"""Optional emails: an invitation, new comments, a long job that finished. Nothing happens without a mail
server, and a member can switch them off in the profile (`users.notify_email`).

shortcut: the limits are in-process, so a restart resets them; keep them in Postgres when running several API workers.
"""

import functools
import logging
import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select

from api import mail, verification
from api.auth import web_base
from api.db import CommentRow, JobRow, ProjectGrantRow, ProjectRow, UserRow, session

log = logging.getLogger(__name__)

DAY = 24 * 3600
INVITES_PER_DAY = 30  # per inviter: the invitation goes to any address, so it must not be a way to send bulk mail
COMMENT_WINDOW_S = 15 * 60  # one mail per project and reader in this time
LONG_JOB = timedelta(minutes=2)  # shorter ones finish while the user watches

_lock = threading.Lock()
_sent: dict[tuple[str, ...], float] = {}  # key -> when it may be sent again


def _first(key: tuple[str, ...], window: float, group_max: int | None = None) -> bool:
    """True once per key and window; with `group_max`, at most that many keys that share the first two parts."""
    now = time.monotonic()
    with _lock:
        for k in [k for k, until in _sent.items() if until <= now]:
            del _sent[k]
        if key in _sent or (group_max is not None and sum(k[:2] == key[:2] for k in _sent) >= group_max):
            return False
        _sent[key] = now + window
        return True


def _quiet(fn):
    """A failed notification never fails the work it reports."""
    @functools.wraps(fn)
    def run(*args) -> None:
        try:
            fn(*args)
        except Exception:
            log.exception("notification failed")
    return run


def _mail(to: str, subject: str, text: str, action: str, path: str, why: str) -> None:
    verification._spawn(verification._send_safely, to, subject,
                        *mail.note_email(subject, text, action, web_base() + path, why))


SWITCH = "You can switch these emails off in your Edifeye profile."


@_quiet
def invited(inviter: UserRow, email: str, pid: str, wanted: bool) -> None:
    """Same mail whether or not the address has an account. It names the inviter's verified address only: a
    project or display name is free text, and would let anyone word a mail that comes from us."""
    if mail.configured() and wanted and _first(("invite", inviter.id, email), DAY, INVITES_PER_DAY):
        _mail(email, "You are invited to a home on Edifeye", f"{inviter.email} shared a 3D home with you.",
              "Open it", f"/app/projects/{pid}",
              "Sign in or create an account with this email address. If you do not know the sender, ignore this email.")


@_quiet
def commented(pid: str, author_id: str) -> None:
    """Tell the owner and the earlier commenters who still have access. The comment itself is not mailed."""
    if not mail.configured():
        return
    with session() as db:
        project = db.get(ProjectRow, pid)
        if project is None:
            return
        name = project.data["name"]
        members = select(ProjectGrantRow.user_id).where(ProjectGrantRow.project_id == pid)
        wrote = select(CommentRow.author_id).where(CommentRow.project_id == pid)
        readers = db.execute(select(UserRow.id, UserRow.email).where(
            UserRow.id != author_id, UserRow.notify_email,
            or_(UserRow.id == project.owner_id, UserRow.id.in_(members) & UserRow.id.in_(wrote)))).all()
    for uid, email in readers:
        if _first(("comment", pid, uid), COMMENT_WINDOW_S):
            _mail(email, "New comment on Edifeye", f"There is a new comment on {name}.", "Read it", f"/app/projects/{pid}", SWITCH)


@_quiet
def job_finished(job_id: str) -> None:
    """Tell the owner of a long job that it ended. A draft stores nothing to come back to."""
    if not mail.configured():
        return
    with session() as db:
        job = db.get(JobRow, job_id)
        if job is None or job.kind == "draft" or job.status not in ("succeeded", "failed"):
            return
        user = db.get(UserRow, job.owner_id)
        if user is None or not user.notify_email or datetime.now(UTC) - job.created_at < LONG_JOB:
            return
        email, ok, pid = user.email, job.status == "succeeded", job.project_id
    _mail(email, "Your home is ready" if ok else "Your home could not be finished",
          "The work you started on Edifeye is done." if ok else "The work you started on Edifeye stopped. Open it to see why.",
          "Open it", f"/app/projects/{pid}" if pid else "/app", SWITCH)
