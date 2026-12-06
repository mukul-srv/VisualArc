import { expect, test } from "vitest";
import type { OverlayData } from "./overlay";
import { limiter, previewOf } from "./preview";

const data = (walls: OverlayData["model"]["walls"]): OverlayData => ({
  floor_id: "floor-0",
  unit: "mm",
  source: { segments: [], total: 0, truncated: false },
  model: { walls, junctions: [], openings: [], boundaries: [] },
});

test("walls become flipped path data; no walls means no preview", () => {
  const p = previewOf(data([{ id: "w", start: [0, 0], end: [1000, 0], thickness: 200 }]))!;
  expect(p.walls).toBe("M0 100L1000 100L1000 -100L0 -100Z");
  expect(previewOf(data([]))).toBeNull();
});

test("junction polygons close the corners walls stop short of, all wound the same way", () => {
  const d = data([{ id: "w", start: [200, 100], end: [1000, 100], thickness: 200 }]);
  d.model.junctions = [[[0, 0], [0, 200], [200, 200], [200, 0]]]; // clockwise on purpose
  const p = previewOf(d)!;
  expect(p.walls).toBe("M200 0L1000 0L1000 -200L200 -200Z" + "M200 0L200 -200L0 -200L0 0Z");
  expect(p.viewBox.split(" ")[2]).toBe("1120"); // 1000 mm out to the junction corner, plus 6% padding each side
});

test("the limiter never runs more than its maximum", async () => {
  const run = limiter(2);
  let now = 0, peak = 0;
  await Promise.all(
    Array.from({ length: 7 }, () =>
      run(async () => {
        peak = Math.max(peak, ++now);
        await new Promise((r) => setTimeout(r, 2));
        now--;
      }),
    ),
  );
  expect(peak).toBe(2);
});
