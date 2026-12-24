"""Draws the viewer's sloped-roof coverings (clay tile, slate, shingle) as seamless colour, normal and
roughness maps, true to size. Run from services/api: `uv run python scripts/roof_textures.py [set ...]`.
The bottom row of a picture is the eave side: courses step up the picture, as they do up the slope."""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

OUT = Path(__file__).resolve().parents[3] / "apps/web/public/materials"
N = 1024


def smooth(e0: float, e1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def cloud(rng, cells: int) -> np.ndarray:
    """Seamless soft noise around 0, about +-1."""
    f = np.fft.fft2(rng.standard_normal((N, N)))
    r = np.hypot(np.fft.fftfreq(N)[:, None], np.fft.fftfreq(N)[None]) * N
    g = np.fft.ifft2(f * np.exp(-((r / cells) ** 2))).real
    return g / (2.5 * g.std())


def save(name: str, size: float, colour: np.ndarray, height_mm: np.ndarray, rough: np.ndarray) -> None:
    """`colour` linear 0..1 and `height_mm`, both with row 0 at the eave."""
    px = size * 1000 / N
    dx = (np.roll(height_mm, -1, 1) - np.roll(height_mm, 1, 1)) / (2 * px)
    dy = (np.roll(height_mm, -1, 0) - np.roll(height_mm, 1, 0)) / (2 * px)
    n = np.stack([-np.clip(dx, -1.2, 1.2), -np.clip(dy, -1.2, 1.2), np.ones_like(dx)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    c = np.clip(colour, 0, 1)
    to_srgb = lambda v: np.where(v < 0.0031308, v * 12.92, 1.055 * np.maximum(v, 1e-9) ** (1 / 2.4) - 0.055)

    def put(a: np.ndarray, f: str) -> None:
        img = Image.fromarray((np.clip(a, 0, 1)[::-1] * 255 + 0.5).astype(np.uint8))
        for quality in range(88, 30, -4):
            img.save(OUT / name / f, quality=quality, optimize=True)
            if (OUT / name / f).stat().st_size < 195_000:  # materials.test.ts allows 200 KB
                return
        raise SystemExit(f"{name}/{f} does not fit in 195 KB")

    put(to_srgb(c), "color.jpg")
    put(n * 0.5 + 0.5, "normal.jpg")
    put(np.repeat(rough[..., None], 3, -1), "roughness.jpg")
    mean = "#" + "".join(f"{round(float(v) * 255):02x}" for v in to_srgb(c.mean((0, 1))))
    index = OUT / "index.json"
    sets = json.loads(index.read_text(encoding="utf-8"))
    next(s for s in sets if s["id"] == name).update(tile_m=size, mean=mean)
    index.write_text(json.dumps(sets, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(name, size, mean)


def grid(rows: int):
    y = (np.arange(N) + 0.5) / N * rows
    row = y.astype(int)
    return np.repeat(row[:, None], N, 1), np.repeat((y - row)[:, None], N, 1)  # t: 0 at a course's lower edge


def tile() -> None:
    """Clay pantiles, 300 x 343 mm to the weather: a roll and a pan, each course lapping the one below."""
    rng, size, cols, rows = np.random.default_rng(7), 2.4, 8, 7
    row, t = grid(rows)
    x = np.broadcast_to((np.arange(N) + 0.5) / N * cols, (N, N))
    col, u = x.astype(int), x % 1
    roll = np.where(u < 0.42, np.abs(np.sin(np.pi * u / 0.42)) ** 0.8, 0)  # half-round, over the joint with the next tile
    pan = np.where(u >= 0.42, -np.sin(np.pi * (u - 0.42) / 0.58) * 0.22, 0)
    lift = (1 - t) * 18  # the lower edge rides on the course below
    height = 42 * (roll + pan) + lift + 0.5 * cloud(rng, 200)
    each = lambda s: rng.normal(0, s, (rows, cols))[row, col]
    base = np.array([0.50, 0.185, 0.095])
    c = base * np.exp(each(0.13))[..., None] * np.stack([1 + 0 * t, 1 + each(0.03), 1 + each(0.05)], -1)
    under = 1 - 0.72 * smooth(0.86, 0.985, t) * (1 - 0.35 * roll)  # shadow of the course above
    lip = 1 + 0.10 * (1 - smooth(0.0, 0.05, t))
    side = 1 - 0.42 * np.exp(-(((u - 0.46) / 0.05) ** 2)) - 0.35 * np.exp(-((np.minimum(u, 1 - u) / 0.035) ** 2))
    stain = 1 + 0.10 * cloud(rng, 6) + 0.05 * cloud(rng, 120)
    save("roof-tile", size, c * (under * lip * side * stain)[..., None], height, 0.78 + 0.08 * cloud(rng, 30))


def staggered(rng, rows: int, cols: int, jitter: float):
    """Rows of pieces with joints offset by about half a piece: (row, t, piece number, distance to a joint 0..0.5)."""
    row, t = grid(rows)
    x = (np.arange(N) + 0.5) / N
    piece, near, width = (np.zeros((N, N)) for _ in range(3))
    for r in range(rows):
        cuts = np.sort((np.arange(cols) + 0.5 * (r % 2) + rng.uniform(-jitter, jitter, cols)) / cols % 1)
        i = np.searchsorted(cuts, x) % cols
        lo, hi = cuts[i - 1], cuts[i]
        a, w = (x - lo) % 1, (hi - lo) % 1
        sel = row[:, 0] == r
        piece[sel], near[sel], width[sel] = i, np.minimum(a, w - a), w
    return row, t, piece.astype(int), near


def slate() -> None:
    """Natural slates, 300 mm wide, 240 mm to the weather, thin with a riven face."""
    rng, size, rows, cols = np.random.default_rng(3), 2.4, 10, 8
    row, t, piece, near = staggered(rng, rows, cols, 0.04)
    each = lambda s: rng.normal(0, s, (rows, cols))[row, piece]
    gap = np.exp(-((near * size * 1000 / 4) ** 2))
    height = (1 - t) * 9 - 7 * gap + 1.1 * cloud(rng, 40)
    tone = 0.46 * np.exp(each(0.17)) * (1 - 0.6 * smooth(0.93, 0.995, t)) * (1 - 0.6 * gap) * (1 + 0.07 * cloud(rng, 60))
    c = tone[..., None] * np.stack([1 + each(0.01), 1 + 0 * t, 1 + each(0.015)], -1)
    save("roof-slate", size, c, height, 0.62 + 0.12 * cloud(rng, 40))


def shingle() -> None:
    """Laminated asphalt shingles: 143 mm courses, tabs of uneven width, some doubled, mineral granules."""
    rng, size, rows, cols = np.random.default_rng(5), 2.0, 14, 11
    row, t, piece, near = staggered(rng, rows, cols, 0.3)
    each = lambda s: rng.normal(0, s, (rows, cols))[row, piece]
    thick = (rng.random((rows, cols)) < 0.5)[row, piece]
    edge = np.exp(-((near * size * 1000 / 5) ** 2))
    grain = rng.normal(0, 1, (N, N))
    height = (1 - t) * 6 + 4 * thick - 3 * edge + 0.25 * grain
    tone = 0.42 * np.exp(each(0.14)) * np.where(thick, 1.06, 0.88) * (1 + 0.13 * grain)
    tone = tone * (1 - 0.7 * smooth(0.84, 0.98, t)) * (1 - 0.3 * edge) * (1 + 0.06 * cloud(rng, 5))
    save("roof-shingle", size, np.repeat(tone[..., None], 3, -1), height, np.full((N, N), 0.93))


SETS = {"roof-tile": tile, "roof-slate": slate, "roof-shingle": shingle}
if __name__ == "__main__":
    for which in sys.argv[1:] or SETS:
        SETS[which]()
