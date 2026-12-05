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
