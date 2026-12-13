import { expect, test } from "vitest";
import { clamp } from "../../lib/site";
import { sizeForKey, STEP } from "./Splitter";

test("clamp keeps size in range", () => {
  expect(clamp(5, 10, 20)).toBe(10);
  expect(clamp(50, 10, 20)).toBe(20);
  expect(clamp(15, 10, 20)).toBe(15);
});

test("arrow keys step, clamp, and ignore other keys", () => {
  expect(sizeForKey("ArrowRight", 100, 50, 300, "vertical")).toBe(100 + STEP);
  expect(sizeForKey("ArrowLeft", 55, 50, 300, "vertical")).toBe(50);
  expect(sizeForKey("ArrowDown", 100, 50, 300, "horizontal")).toBe(100 + STEP);
  expect(sizeForKey("ArrowRight", 100, 50, 300, "horizontal")).toBeNull();
  expect(sizeForKey("Home", 100, 50, 300, "vertical")).toBe(50);
  expect(sizeForKey("End", 100, 50, 300, "vertical")).toBe(300);
  expect(sizeForKey("a", 100, 50, 300, "vertical")).toBeNull();
});

test("sign -1 (pane after the separator) reverses the arrows; Home and End stay min and max", () => {
  expect(sizeForKey("ArrowUp", 100, 50, 300, "horizontal", -1)).toBe(100 + STEP);
  expect(sizeForKey("ArrowDown", 100, 50, 300, "horizontal", -1)).toBe(100 - STEP);
  expect(sizeForKey("ArrowDown", 55, 50, 300, "horizontal", -1)).toBe(50);
  expect(sizeForKey("ArrowRight", 100, 50, 300, "vertical", -1)).toBe(100 - STEP);
  expect(sizeForKey("Home", 100, 50, 300, "horizontal", -1)).toBe(50);
});
