"""The drawing check of a stored model next to the user's answers: open findings, confirmed findings, status.

A finding has no id that survives a regeneration, so an `ignore_finding` edit carries what it answered and is matched
again by code, place, source handles and message. When the drawing or the finding changes it no longer matches,
and the finding is open again."""

import re

from api.engine.canonical.model import Check
from api.engine.settings import DEFAULTS

_ID = re.compile(r"\b[a-z_]+-\d+\b")  # positional ids (`wall-003`) are renumbered by any edit
_HANDLES = 200  # the most an answer stores


def _check(canon: dict) -> Check | None:
    """The completed check of a model, else None: a missing or unreadable one is never shown as checked."""
    try:
        check = Check.model_validate(canon.get("check"))
    except ValueError:
        return None
    return check if check.completed else None


def _same(answer: dict, op: dict) -> bool:
    a, b = answer["position"], op.get("position")
    if (a is None) != (b is None):
        return False
    tol = DEFAULTS.edit_match_tolerance_mm
    return (answer["code"] == op["code"] and sorted(answer["handles"]) == sorted(op.get("handles", []))
            and _ID.sub("#", answer["message"]) == _ID.sub("#", op["message"])
            and (a is None or all(abs(p - q) <= tol for p, q in zip(a, b, strict=True))))


def findings(canon: dict, edits: list[dict]) -> list[dict]:
    """Each finding as the `ignore_finding` edit that would answer it, plus the id of the edit that does (or None).
    One edit answers one finding."""
    check = _check(canon)
    left = [o for o in edits if o["op"] == "ignore_finding"]
    out = []
    for f in check.findings if check else []:
        answer = {"code": f.code, "message": f.message[:2000],
                  "position": None if f.position is None else list(f.position),
                  "handles": [s.entity_handle for s in f.sources][:_HANDLES]}
        by = next((o for o in left if _same(answer, o)), None)
        if by is not None:
            left.remove(by)
        out.append({**answer, "confirmed_by": by and by["id"]})
    return out


def floor_check(canon: dict, edits: list[dict]) -> dict:
    """{status, open, confirmed} of one floor's model."""
    found = findings(canon, edits)
    confirmed = sum(f["confirmed_by"] is not None for f in found)
    n = len(found) - confirmed
    return {"status": "not_checked" if _check(canon) is None else "to_check" if n else "checked", "open": n, "confirmed": confirmed}


def project_check(floors: list[dict | None]) -> dict | None:
    """The floors' checks (None = a floor saved without one) as one; None for a project without floors.
    One floor that was not checked makes the project not checked."""
    if not floors:
        return None
    known = [f for f in floors if f]
    n = sum(f["open"] for f in known)
    unchecked = len(known) < len(floors) or any(f["status"] == "not_checked" for f in known)
    return {"status": "not_checked" if unchecked else "to_check" if n else "checked",
            "open": n, "confirmed": sum(f["confirmed"] for f in known)}
