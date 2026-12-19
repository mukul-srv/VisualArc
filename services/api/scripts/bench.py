"""Timing workloads for the engine, each with a golden hash so a speedup can be checked for identical output.

  uv run python scripts/bench.py plans|pdf|picture [--golden out.json] [--check out.json]

The local corpus lives only in the main checkout (`fixtures/local`); missing files are skipped.
"""

import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import scorecard

from api.engine.perceive.raster import detect

FIX = scorecard.ROOT
LOCAL = FIX / "local"
PICTURE_MM_PER_PX = 20.0  # fixed guess: it measures speed and sameness, not accuracy

WORKLOADS = {
    "plans": [
        *sorted((FIX / "input").glob("*.dxf")),
        *sorted(p for p in LOCAL.glob("*.dxf")),
    ],
    "pdf": [FIX / "input/fixture_plan.pdf", *sorted(LOCAL.glob("*.pdf"))],
    "picture": [
        FIX / "input/fixture_raster.pdf",
        *sorted(p for p in LOCAL.iterdir() if p.suffix in (".jpg", ".png")),
    ]
    if LOCAL.is_dir()
    else [],
}


def digest(obj) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, default=str).encode()
    ).hexdigest()[:16]


def run_one(kind: str, path: Path) -> str:
    if kind == "picture":
        data = path.read_bytes()
        if path.suffix == ".pdf":
            import io

            from api.engine.adapters.pdf.reader import render_first_page

            buf = io.BytesIO()
            render_first_page(data).save(buf, "PNG")
            data = buf.getvalue()
        return digest(detect(data, PICTURE_MM_PER_PX, ocr=False))
    return digest(scorecard.score_corpus_file(path))


def main(args: list[str]) -> None:
    kind = args[0]
    golden = dict(zip(args[1::2], args[2::2]))
    got = {}
    for path in WORKLOADS[kind]:
        if not path.is_file():
            continue
        t = time.perf_counter()
        try:
            got[path.name] = run_one(kind, path)
        except Exception as e:  # noqa: BLE001 - a failing file is a result, hashed by its message
            got[path.name] = digest(f"{type(e).__name__}: {e}")
        print(f"{path.name}: {time.perf_counter() - t:.2f} s", file=sys.stderr)
    if "--golden" in golden:
        Path(golden["--golden"]).write_text(json.dumps(got, indent=1))
    if "--check" in golden:
        want = json.loads(Path(golden["--check"]).read_text())
        diff = sorted(k for k in set(want) | set(got) if want.get(k) != got.get(k))
        print("IDENTICAL" if not diff else f"DIFFERENT: {diff}")
        sys.exit(bool(diff))


if __name__ == "__main__":
    main(sys.argv[1:])
