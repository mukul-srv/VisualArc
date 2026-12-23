"""How well models match the reference answers. `uv run python scripts/reference_score.py [--out F] [--base F] [name ...]`

The answers (`fixtures/local/reference/*.json`, never committed) were read from pictures of the drawings, not from the
engine's output, so they can say the engine is wrong. An opening is found when a model opening lies on it; its kind and
width are then compared. A room is found when its point lies in a model room that holds no other room's point. What the
model has and the answers do not is listed as extra. `--base` is an earlier `--out`: exit 1 if any drawing got worse.
A drawing that differs from its answers while its model says "checked" always fails the run."""

import argparse
import json
import math
from collections import Counter
from pathlib import Path

from shapely.geometry import Point, Polygon

from api.engine.adapters.dxf.reader import load_doc, read_dxf, read_scale
from api.engine.adapters.dxf.split import FloorScope
from api.engine.perceive.reading import floor_split
from api.engine.settings import DEFAULTS

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
NEAR_MM, WIDTH_MM = 350.0, 60.0  # centre to centre (a wall's thickness: answers may sit on a face); clear width
GOOD, BAD = ("found", "kind", "width", "rooms"), ("extra", "extra_rooms")


def models(path: Path):
    """(mm per drawing unit, [(offset, project)]) as an upload with the suggested scale and split would build them."""
    doc, ratio = load_doc(path), None
    k, reading = read_scale(doc)
    if reading.blocked and (hint := next((s for s in reading.blocked.suggestions if s.kind == "scale"), None)):
        ratio = float(hint.value)
        k, reading = read_scale(doc, scale_ratio=ratio)
    split = floor_split(doc, k, DEFAULTS, reading) if k and not reading.blocked else None
    cands = split.candidates if split else []
    scopes = [FloorScope(c.handles, c.bbox[:2], tuple(split.issues)) for c in cands] if len(cands) > 1 else [None]
    return k or 1.0, [(s.offset if s else (0.0, 0.0),
                       read_dxf(path, 2700, ceiling_height=2700, scope=s, scale_ratio=ratio, doc=doc)) for s in scopes]


def score(answer: dict, path: Path) -> dict:
    k, built = models(path)
    openings, rooms = [], []
    for (ox, oy), project in built:
        for f in (f for b in project.buildings for f in b.floors):
            for o in f.openings:
                (x0, y0), (x1, y1) = o.span.start, o.span.end
                openings.append((o.kind, (x0 + x1) / 2 + ox, (y0 + y1) / 2 + oy, o.width.value))
            rooms += [Polygon([(x + ox, y + oy) for x, y in r.polygon], [[(x + ox, y + oy) for x, y in h] for h in r.holes])
                      for r in f.rooms]
            rooms += [Polygon([(x + ox, y + oy) for x, y in b.polygon]) for b in f.balconies if b.name]  # named outdoor areas
    items = [i for f in answer["floors"] for i in f["items"]]
    at = {i["id"] + f"@{n}": (i, i["centre"][0] * k, i["centre"][1] * k) for n, i in enumerate(items)}
    wanted = {n: v for n, v in at.items() if v[0]["type"] != "room"}
    points = {n: Point(x, y) for n, (i, x, y) in at.items() if i["type"] == "room"}

    pairs = sorted((d, n, j) for n, (_, x, y) in wanted.items() for j, o in enumerate(openings)
                   if (d := math.dist((x, y), o[1:3])) <= NEAR_MM)
    match: dict[str, int] = {}
    for _, n, j in pairs:
        if n not in match and j not in match.values():
            match[n] = j
    kind = {n for n, j in match.items() if wanted[n][0]["type"] in (openings[j][0], "unclear")}
    width = {n for n, j in match.items()
             if "width" not in wanted[n][0] or abs(wanted[n][0]["width"] * k - openings[j][3]) <= WIDTH_MM}
    inside = [[n for n, p in points.items() if r.covers(p)] for r in rooms]
    short = lambda names: sorted(n.split("@")[0] for n in names)
    checks = [p.check for _, p in built if p.check]
    return {
        "status": [c.status for c in checks], "findings": Counter(f.code for c in checks for f in c.findings),
        "openings": len(wanted), "found": len(match), "kind": len(kind), "width": len(width),
        "extra": len(openings) - len(match), "room_points": len(points),
        "rooms": sum(len(i) == 1 for i in inside), "extra_rooms": sum(not i for i in inside),
        "blocking": sorted({i.code for _, p in built for i in p.issues if i.severity == "blocking"}),
        "missing": short(wanted.keys() - match.keys()),
        "wrong_kind": [f"{n.split('@')[0]}={openings[match[n]][0]}" for n in sorted(match.keys() - kind)],
        "wrong_width": short(match.keys() - width),
        "extra_at": [(o[0], round(o[1] / k, 3), round(o[2] / k, 3)) for j, o in enumerate(openings) if j not in match.values()],
        "merged_rooms": [short(i) for i in inside if len(i) > 1],
        "missing_rooms": short(n for n in points if not any(n in i for i in inside)),
    }


def differs(r: dict) -> bool:
    return any(r[key] for key in ("missing", "wrong_kind", "wrong_width", "extra_at", "missing_rooms", "merged_rooms", "extra_rooms"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--fixtures", type=Path, default=FIXTURES)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--base", type=Path)
    a = ap.parse_args()
    base = json.loads(a.base.read_text("utf-8")) if a.base else {}
    out, worse, lies = {}, [], []
    for f in sorted((a.fixtures / "local" / "reference").glob("*.json")):
        if a.names and not any(n in f.stem for n in a.names):
            continue
        answer = json.loads(f.read_text("utf-8"))
        r = out[f.stem] = score(answer, a.fixtures / answer["file"])
        print(f"{f.stem[:40]:40} openings {r['found']}/{r['openings']} kind {r['kind']} width {r['width']} extra {r['extra']}"
              f" | rooms {r['rooms']}/{r['room_points']} extra {r['extra_rooms']} {r['blocking'] or ''}"
              f" | {', '.join(r['status']) or 'no check'} {dict(r['findings']) or ''}", flush=True)
        if differs(r) and "checked" in r["status"]:
            lies.append(f.stem)
        for key in ("missing", "wrong_kind", "wrong_width", "extra_at", "missing_rooms", "merged_rooms"):
            if r[key]:
                print(f"    {key}: {r[key]}")
        if b := base.get(f.stem):
            worse += [f"{f.stem} {key}: {b[key]} -> {r[key]}" for key in (*GOOD, *BAD)
                      if (r[key] < b[key] if key in GOOD else r[key] > b[key])]
    if a.out:
        a.out.write_text(json.dumps(out, indent=1), "utf-8")
    print("total", {key: sum(r[key] for r in out.values()) for key in ("openings", *GOOD[:3], "extra", "room_points", "rooms", "extra_rooms")})
    print("\n".join(["WORSE", *worse]) if worse else "nothing worse" if base else "")
    if lies:
        print("CHECKED BUT DIFFERENT FROM THE ANSWERS", *lies, sep="\n")
    return bool(worse or lies)


if __name__ == "__main__":
    raise SystemExit(main())
