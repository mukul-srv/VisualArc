"""How much of each real drawing the engine understands. `uv run python scripts/scorecard.py [--scale N] [extra.dxf ...]`
A drawing with several floors is read floor by floor, as the confirmed split would; counts are summed. `--scale` gives
the user's scale for the extra files only.

`--corpus [DIR]` scores every drawing under DIR (default fixtures/local; never committed) with an outcome: full,
partial or fail, and why. DWG goes through the app's converter, vector PDF through the PDF adapter, every page at its first
scale suggested, the best page kept. `DIR/answers.json` ({file name: scale ratio}) answers the scale question for a file;
for a picture the answer is {"mm_per_px": N} (never guessed), and the picture is read and built as "Read and build" does it. "full" is
a candidate only: the owner confirms it by eye."""

import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from api.engine.adapters.dwg.convert import convert_in_place
from api.engine.adapters.dxf.reader import (
    load_doc,
    make_blank_dxf,
    read_dxf,
    read_scale,
)
from api.engine.adapters.dxf.split import FloorScope
from api.engine.adapters.pdf.reader import convert_pdf, inspect_pdf
from api.engine.adapters.pdf.scale import MM_PER_PT_AT_1
from api.engine.edits import PICTURE_AUTO_NOTE, AddWall
from api.engine.perceive.raster import detect
from api.engine.perceive.reading import floor_split
from api.engine.settings import DEFAULTS

ROOT = Path(__file__).resolve().parents[3] / "fixtures"
COLUMNS = ("file", "floors", "walls", "rooms", "openings", "blocking", "warnings", "mm_per_unit", "scale",
           "labelled", "unclosed", "outcome", "reason")
KINDS = (".dxf", ".dwg", ".pdf", ".png", ".jpg", ".jpeg")
ROOM_WORD = re.compile(r"\b(" + "|".join(DEFAULTS.room_words) + r")\b", re.IGNORECASE)


def outcome(blocking: list[str], walls: int, rooms: int, unclosed: int) -> tuple[str, str]:
    if blocking:
        return "fail", blocking[0]
    if not walls or not rooms:
        return "fail", "no rooms" if walls else "no walls"
    return ("partial", "rooms missing") if unclosed else ("full", "")


def score(path: Path, ratio: float | None = None, from_pdf: bool = False, edits: tuple = ()) -> dict:
    doc = load_doc(path)
    k, reading = read_scale(doc, scale_ratio=ratio)
    unit = None
    if reading.blocked and ratio is None:  # a suggested unit is read as a suggested PDF scale is: the user would confirm it
        unit = next((s for s in reading.blocked.suggestions if s.kind == "units"), None)
        if unit:
            ratio = float(next(s.value for s in reading.blocked.suggestions if s.kind == "scale"))
            k, reading = read_scale(doc, scale_ratio=ratio)
    split = floor_split(doc, k, DEFAULTS, reading) if k and not reading.blocked else None
    cands = split.candidates if split else []
    scopes = [FloorScope(c.handles, c.bbox[:2], tuple(split.issues)) for c in cands] if len(cands) > 1 else [None]
    # heights given so the counts measure reading the drawing, not missing user parameters
    projects = [read_dxf(path, wall_height=3000, ceiling_height=2700, scope=s, scale_ratio=ratio, doc=doc,
                         scale_from_user=from_pdf, edits=edits)
                for s in scopes]
    floors = [f for p in projects for b in p.buildings for f in b.floors]
    issues = [i for p in projects for i in p.issues]
    # shortcut: only modelspace TEXT/MTEXT with an English room word counts as a labelled room
    # A note or title outside every floor's walls names no room, so it is not counted.
    boxes = []
    for s, p in zip(scopes, projects):
        pts = [q for b in p.buildings for f in b.floors for w in f.walls for q in (w.centreline.start, w.centreline.end)]
        if pts:
            boxes.append((s.offset if s else (0.0, 0.0), min(q[0] for q in pts), min(q[1] for q in pts),
                          max(q[0] for q in pts), max(q[1] for q in pts)))
    labelled = {e.dxf.handle for e in doc.modelspace().query("TEXT MTEXT")
                if ROOM_WORD.search(e.plain_text()) and any(
                    x0 <= e.dxf.insert.x * k - ox <= x1 and y0 <= e.dxf.insert.y * k - oy <= y1
                    for (ox, oy), x0, y0, x1, y1 in boxes)}
    closed = {r.entity_handle for f in floors for room in f.rooms for r in room.label_sources}
    walls, rooms = sum(len(f.walls) for f in floors), sum(len(f.rooms) for f in floors)
    result, reason = outcome([i.code for i in issues if i.severity == "blocking"], walls, rooms,
                             len(labelled - closed))
    return {
        "file": path.name[:44],
        "floors": len(cands),
        "walls": walls,
        "rooms": rooms,
        "labelled": len(labelled),
        "unclosed": len(labelled - closed),
        "outcome": result,
        "reason": reason,
        "openings": sum(len(f.openings) for f in floors),
        "blocking": sum(i.severity == "blocking" for i in issues),
        "warnings": sum(i.severity == "warning" for i in issues),
        "mm_per_unit": k and round(k, 2),
        "scale": (f"units {unit.value} suggested" if unit else "asked" if reading.blocked else f"units {reading.units}" if reading.units
                  else f"1:{reading.factor:.4g} {reading.source}" if reading.source else ""),
    }


def _rank(row: dict) -> tuple:
    """The floor plan among a sheet set's pages: named rooms it closes, then doors and windows, then rooms and walls."""
    return (row["outcome"] != "fail", row.get("labelled", 0) - row.get("unclosed", 0), row.get("openings", 0),
            row.get("rooms", 0), row.get("walls", 0))



def score_picture(path: Path, answer) -> dict:
    """A picture needs the user's mm per pixel; with it, detect() and the app's automatic accept (every double-line wall, as
    "Accept all" with single lines off) build the model from an empty floor."""
    mm = answer.get("mm_per_px") if isinstance(answer, dict) else None
    if not mm:
        return {"file": path.name[:44], "outcome": "fail", "reason": "picture: scale needed (answers.json mm_per_px), trace by hand only"}
    found = detect(path.read_bytes(), float(mm), ocr=False)
    ops = tuple(AddWall(op="add_wall", id=f"e{i}", start=w["start"], end=w["end"], thickness=w["thickness"], note=PICTURE_AUTO_NOTE)
                for i, w in enumerate((w for w in found["walls"] if w["kind"] != "single"), 1))
    with tempfile.TemporaryDirectory() as tmp:
        blank = Path(tmp, "blank.dxf")
        make_blank_dxf(blank)
        row = score(blank, edits=ops)
    reason = row["reason"] or ("noisy picture, longest lines only" if found["truncated"] else "")
    return {**row, "file": path.name[:44], "scale": f"{mm:g} mm/px picture", "reason": reason}


def score_corpus_file(path: Path, ratio: float | dict | None = None) -> dict:
    """Score one file of any accepted kind the way an upload would read it."""
    kind = path.suffix.lower()
    fail = {"file": path.name[:44], "outcome": "fail"}
    if kind == ".dxf":
        return score(path, ratio)
    if kind not in (".dwg", ".pdf"):
        return score_picture(path, ratio)
    with tempfile.TemporaryDirectory() as tmp:
        dxf = Path(tmp, path.stem + ".dxf")
        if kind == ".dwg":
            shutil.copyfile(path, dxf)
            convert_in_place(dxf)
            return {**score(dxf, ratio), "file": path.name[:44]}
        pages = [p for p in inspect_pdf(path)["pages"] if not p["raster_only"]]
        if not pages:
            return {**fail, "reason": "scanned PDF: trace by hand only"}
        # a sheet set holds one floor plan among details: every page with a suggested scale is read, the best one is the row
        tries = [(p, ratio or c["ratio"]) for p in pages for c in p["scale_candidates"][:1]]
        if not tries:
            return {**fail, "reason": "scale asked, none suggested"}
        best = None
        for page, r in tries:
            try:
                convert_pdf(path, dxf, page["number"], r * MM_PER_PT_AT_1)
                row = {**score(dxf, from_pdf=True), "file": path.name[:44], "scale": f"1:{r:g} pdf p{page['number']}"}
            except Exception as e:  # noqa: BLE001 - a page over a limit is a result for that page
                row = {**fail, "reason": f"{type(e).__name__}: {e}"[:80], "walls": 0, "rooms": 0}
            if best is None or _rank(row) > _rank(best):
                best = row
        return best

def main(args: list[str]) -> None:
    ratio, answers, corpus = None, {}, args[:1] == ["--corpus"]
    if corpus:
        root = Path(args[1]) if args[1:] else ROOT / "local"
        if (root / "answers.json").is_file():
            answers = json.loads((root / "answers.json").read_text("utf-8"))
        # one row per drawing: copies and a DXF converted from a DWG share its stem; the DWG is what a user uploads
        found = sorted((p for p in root.rglob("*") if p.suffix.lower() in KINDS), key=lambda p: (p.suffix.lower() == ".dwg", str(p)))
        files = [(p, answers.get(p.name)) for p in sorted({p.stem.lower(): p for p in found}.values())]
        read = score_corpus_file
    else:
        if args[:1] == ["--scale"]:
            ratio, args = float(args[1]), args[2:]
        files = [*((p, None) for p in sorted(ROOT.glob("**/*.dxf"))), *((Path(a), ratio) for a in args)]
        read = score
    print("| " + " | ".join(COLUMNS) + " |\n|" + "---|" * len(COLUMNS))
    tally = {"full": 0, "partial": 0, "fail": 0}
    for path, r in files:
        try:
            row = read(path, r)
        except Exception as e:  # noqa: BLE001 - one unreadable file is a result, not a stop
            row = {"file": path.name[:44], "outcome": "fail", "reason": f"{type(e).__name__}: {e}"[:80]}
        tally[row["outcome"]] += 1
        print("| " + " | ".join(str(row.get(c, "")) for c in COLUMNS) + " |", flush=True)
    print(f"\n{len(files)} files: " + ", ".join(f"{n} {k}" for k, n in tally.items()))

if __name__ == "__main__":
    main(sys.argv[1:])
