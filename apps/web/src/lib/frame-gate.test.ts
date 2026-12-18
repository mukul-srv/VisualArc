import { expect, test } from "vitest";
import { needsFrame } from "./frame-gate";

const still = { now: 10_000, lastInput: 0, walking: false, rendering: false, doorsMoving: false };

test("a still scene draws nothing once the grace period is over", () => {
  expect(needsFrame(still)).toBe(false);
  expect(needsFrame({ ...still, lastInput: 9_000 })).toBe(true);
});

test("walking, a bake render and moving doors keep drawing", () => {
  expect(needsFrame({ ...still, walking: true })).toBe(true);
  expect(needsFrame({ ...still, rendering: true })).toBe(true);
  expect(needsFrame({ ...still, doorsMoving: true })).toBe(true);
});
