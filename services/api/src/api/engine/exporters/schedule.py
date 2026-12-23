"""Room schedule: one CSV row per room with its floor, area and where the name and area come from."""

import csv
import io

from api.engine.canonical.model import Project

SOURCES = {"source_extracted": "drawing", "user_provided": "entered", "user_modified": "edited",
           "defaulted": "assumed", "inferred": "calculated"}


def _cell(text: str) -> str:
    """Names come from untrusted drawings: a spreadsheet must show them, never run them as a formula."""
    return f"'{text}" if text.lstrip()[:1] in ("=", "+", "-", "@") else text


def build_schedule(floors: list[tuple[Project, tuple[float, float]]], names: list[str | None]) -> str:
    """`names`: the project's own floor names, in the order of `floors`; None keeps the model's name."""
    out = io.StringIO()
    rows = csv.writer(out)
    rows.writerow(["Floor", "Room", "Area (m²)", "Name from", "Area from"])
    for (project, _), name in zip(floors, names, strict=True):
        for floor in (f for b in project.buildings for f in b.floors):
            for r in floor.rooms:
                rows.writerow([_cell(name or floor.name), _cell(r.name), f"{r.area.value / 1e6:.2f}",
                               SOURCES.get(r.name_source, r.name_source), SOURCES.get(r.area.source, r.area.source)])
    return "\ufeff" + out.getvalue()  # the mark makes Excel read UTF-8
