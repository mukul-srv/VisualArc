"""Tell the parser slots which signed-in user a request runs for (engine/limits.py: one slot per user)."""

from fastapi import Request

from api.auth import COOKIE, _digest
from api.db import SessionRow, session
from api.engine.limits import slot_owner


async def bind_slot_owner(request: Request) -> None:
    """App-wide dependency. Async on purpose: a sync one runs in a copied context and the binding would be lost."""
    token = request.cookies.get(COOKIE)
    if token:
        def user_id() -> str | None:
            with session() as db:
                row = db.get(SessionRow, _digest(token))
                return row.user_id if row else None
        slot_owner.set(user_id)
