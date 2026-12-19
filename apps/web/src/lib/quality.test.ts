import { expect, test } from "vitest";
import { createFrameBudget, stepDown, DEFAULT_QUALITY, QUALITY, QUALITY_IDS, shadowFrustum, startQuality } from "./quality";

test("presets get heavier from low to high; accuracy is flat", () => {
  expect(QUALITY_IDS).toEqual(["low", "medium", "high", "accuracy"]);
  expect(QUALITY.low.shadowMap).toBe(0);
  expect(QUALITY.medium.shadowMap).toBeGreaterThan(0);
  expect(QUALITY.high.shadowMap).toBeGreaterThan(QUALITY.medium.shadowMap);
  expect(QUALITY.high.ssao && !QUALITY.medium.ssao).toBe(true);
  const a = QUALITY.accuracy;
  expect([a.shadowMap, a.ssao, a.env, a.textures, a.artificial]).toEqual([0, false, false, false, false]);
  expect(QUALITY[DEFAULT_QUALITY]).toBeDefined();
});

test("shadow frustum encloses the bounds from any direction", () => {
  const { centre, radius } = shadowFrustum([0, 0, -4], [10, 6, 0]);
  expect(centre).toEqual([5, 3, -2]);
  expect(radius).toBeCloseTo(Math.hypot(10, 6, 4) / 2);
  expect(shadowFrustum([0, 0, 0], [0, 0, 0]).radius).toBe(1);
});

test("touch devices start on low, others on the default", () => {
  expect(startQuality(true)).toBe("low");
  expect(startQuality(false, 2)).toBe("high");
  expect(startQuality(false, 3)).toBe(DEFAULT_QUALITY);
});

test("downgrade ladder and frame budget", () => {
  expect([stepDown("high"), stepDown("medium"), stepDown("low"), stepDown("accuracy")]).toEqual(["medium", "low", "low", "accuracy"]);
  const slow = createFrameBudget();
  const hits = Array.from({ length: 200 }, () => slow(40)).filter(Boolean);
  expect(hits).toHaveLength(1);
  const fast = createFrameBudget();
  expect(Array.from({ length: 400 }, () => fast(16)).some(Boolean)).toBe(false);
  const idle = createFrameBudget(); // long idle gaps do not count
  expect(Array.from({ length: 50 }, () => idle(2000)).some(Boolean)).toBe(false);
});
