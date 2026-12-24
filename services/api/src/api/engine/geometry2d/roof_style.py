"""House style and courtyards from room labels (data: `Settings.house_styles`, `Settings.open_to_sky_words`)."""
import re

from api.engine.canonical.model import Room, SourceRef
from api.engine.settings import DEFAULTS, Settings


def _word(words: tuple[str, ...], text: str) -> str | None:
    """The first of `words` that stands in `text` as a whole word, in any case."""
    return next((w for w in words if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text, re.IGNORECASE)), None)


def house_style_of(rooms: list[Room], settings: Settings = DEFAULTS) -> tuple[str, str, list[SourceRef]] | None:
    """(style, label, its text refs) of the first style a drawn room label tells: by one strong word, else by
    two different hint words."""
    drawn = [r for r in rooms if r.name_source == "source_extracted"]
    for name, style in settings.house_styles:
        for r in drawn:
            if _word(style.words, r.name):
                return name, " ".join(r.name.split()), r.label_sources
    for name, style in settings.house_styles:
        found = {w: r for r in reversed(drawn) if (w := _word(style.hints, r.name))}
        if len(found) > 1:
            two = list(found.values())[-2:][::-1]
            return name, " and ".join(" ".join(r.name.split()) for r in two), [ref for r in two for ref in r.label_sources]
    return None


def open_to_sky(rooms: list[Room], settings: Settings = DEFAULTS) -> list[Room]:
    """Rooms whose drawn label says they have no roof."""
    return [r for r in rooms if r.name_source == "source_extracted" and _word(settings.open_to_sky_words, r.name)]
