"""How much of each real drawing the engine understands. `uv run python scripts/scorecard.py [extra.dxf ...]`"""

import sys
from pathlib import Path

from api.engine.adapters.dxf.reader import load_doc, read_dxf, resolve_scale
from api.engine.adapters.dxf.split import detect_floors

ROOT = Path(__file__).resolve().parents[3] / "fixtures"
COLUMNS = ("file", "floors", "walls", "rooms", "openings", "blocking", "warnings", "mm_per_unit")


def score(path: Path) -> dict:
    # heights given so the counts measure reading the drawing, not missing user parameters
    project = read_dxf(path, wall_height=3000, ceiling_height=2700)
    floors = [f for b in project.buildings for f in b.floors]
    doc = load_doc(path)
    k = resolve_scale(doc)
    return {
        "file": path.name[:44],
        "floors": len(detect_floors(doc, k).candidates) if k else 0,
        "walls": sum(len(f.walls) for f in floors),
        "rooms": sum(len(f.rooms) for f in floors),
        "openings": sum(len(f.openings) for f in floors),
        "blocking": sum(i.severity == "blocking" for i in project.issues),
        "warnings": sum(i.severity == "warning" for i in project.issues),
        "mm_per_unit": k,
    }


def main(extra: list[str]) -> None:
    print("| " + " | ".join(COLUMNS) + " |\n|" + "---|" * len(COLUMNS))
    for path in [*sorted(ROOT.glob("**/*.dxf")), *map(Path, extra)]:
        try:
            row = score(path)
        except Exception as e:  # noqa: BLE001 - one unreadable file is a result, not a stop
            row = {"file": path.name[:44], "floors": f"{type(e).__name__}: {e}"[:80]}
        print("| " + " | ".join(str(row.get(c, "")) for c in COLUMNS) + " |", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
