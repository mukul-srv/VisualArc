"""Generate synthetic Fixture Sheet: one plan drawn at 1:96 in paper mm, on a layer no convention names.

Run: cd services/api && uv run python ../../scripts/make_fixture_sheet.py

Real size (mm): 9000 x 7000 outer, 200 walls, one 200 partition, a 10-tread stair (275 going). Header units say
mm, so the drawing is only about 94 mm across and its scale has to be worked out (stair and wall cues).
"""

from pathlib import Path

import ezdxf

OUT = Path(__file__).resolve().parents[1] / "fixtures" / "input" / "fixture_sheet.dxf"
N = 96.0


def main() -> None:
    doc = ezdxf.new("R2018", setup=False)
    doc.units = ezdxf.units.MM
    doc.layers.add("SCAN")
    msp = doc.modelspace()

    def line(x0, y0, x1, y1):
        msp.add_line((20 + x0 / N, 20 + y0 / N), (20 + x1 / N, 20 + y1 / N), dxfattribs={"layer": "SCAN"})

    for x0, y0, x1, y1 in ((0, 0, 9000, 7000), (200, 200, 8800, 6800)):
        line(x0, y0, x1, y0), line(x1, y0, x1, y1), line(x1, y1, x0, y1), line(x0, y1, x0, y0)
    line(4500, 200, 4500, 6800), line(4700, 200, 4700, 6800)
    for i in range(10):
        line(600, 1000 + 275 * i, 1600, 1000 + 275 * i)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(OUT)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
