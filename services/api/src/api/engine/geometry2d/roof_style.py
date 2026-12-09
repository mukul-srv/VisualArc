"""Regional roof style from room labels (data: `Settings.flat_roof_label_words`)."""
import re

from api.engine.canonical.model import Room, SourceRef
from api.engine.settings import DEFAULTS, Settings


def flat_roof_label(rooms: list[Room], settings: Settings = DEFAULTS) -> tuple[str, list[SourceRef]] | None:
    """First drawn room label that contains a style word as a whole word: (label, its text refs)."""
    if not settings.flat_roof_label_words:
        return None
    pat = re.compile(r"\b(?:" + "|".join(map(re.escape, settings.flat_roof_label_words)) + r")\b", re.IGNORECASE)
    for r in rooms:
        if r.name_source == "source_extracted" and pat.search(r.name):
            return r.name, r.label_sources
    return None
