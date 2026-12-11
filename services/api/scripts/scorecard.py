"""How much of each real drawing the engine understands. `uv run python scripts/scorecard.py [--scale N] [extra.dxf ...]`
A drawing with several floors is read floor by floor, as the confirmed split would; counts are summed. `--scale` gives
the user's scale for the extra files only."""

import sys
from pathlib import Path

from api.engine.adapters.dxf.reader import load_doc, read_dxf, read_scale
from api.engine.adapters.dxf.split import FloorScope
from api.engine.perceive.reading import floor_split
from api.engine.settings import DEFAULTS

ROOT = Path(__file__).resolve().parents[3] / "fixtures"
COLUMNS = ("file", "floors", "walls", "rooms", "openings", "blocking", "warnings", "mm_per_unit", "scale")


def score(path: Path, ratio: float | None = None) -> dict:
    doc = load_doc(path)
    k, reading = read_scale(doc, scale_ratio=ratio)
    split = floor_split(doc, k, DEFAULTS, reading) if k and not reading.blocked else None
    cands = split.candidates if split else []
    scopes = [FloorScope(c.handles, c.bbox[:2], tuple(split.issues)) for c in cands] if len(cands) > 1 else [None]
    # heights given so the counts measure reading the drawing, not missing user parameters
    projects = [read_dxf(path, wall_height=3000, ceiling_height=2700, scope=s, scale_ratio=ratio, doc=doc)
                for s in scopes]
    floors = [f for p in projects for b in p.buildings for f in b.floors]
    issues = [i for p in projects for i in p.issues]
    return {
        "file": path.name[:44],
        "floors": len(cands),
        "walls": sum(len(f.walls) for f in floors),
        "rooms": sum(len(f.rooms) for f in floors),
        "openings": sum(len(f.openings) for f in floors),
        "blocking": sum(i.severity == "blocking" for i in issues),
        "warnings": sum(i.severity == "warning" for i in issues),
        "mm_per_unit": k and round(k, 2),
        "scale": ("asked" if reading.blocked else f"units {reading.units}" if reading.units
                  else f"1:{reading.factor:.4g} {reading.source}" if reading.source else ""),
    }


def main(args: list[str]) -> None:
    ratio = None
    if args[:1] == ["--scale"]:
        ratio, args = float(args[1]), args[2:]
    print("| " + " | ".join(COLUMNS) + " |\n|" + "---|" * len(COLUMNS))
    for path, r in [*((p, None) for p in sorted(ROOT.glob("**/*.dxf"))), *((Path(a), ratio) for a in args)]:
        try:
            row = score(path, r)
        except Exception as e:  # noqa: BLE001 - one unreadable file is a result, not a stop
            row = {"file": path.name[:44], "floors": f"{type(e).__name__}: {e}"[:80]}
        print("| " + " | ".join(str(row.get(c, "")) for c in COLUMNS) + " |", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
