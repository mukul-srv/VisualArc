import { expect, test } from "vitest";
import { menuTarget } from "./menu-keys";

test("arrows wrap, Home/End jump, other keys ignored", () => {
  expect(menuTarget(0, 5, "ArrowLeft")).toBe(4);
  expect(menuTarget(4, 5, "ArrowRight")).toBe(0);
  expect(menuTarget(2, 5, "ArrowRight")).toBe(3);
  expect(menuTarget(2, 5, "Home")).toBe(0);
  expect(menuTarget(2, 5, "End")).toBe(4);
  expect(menuTarget(2, 5, "a")).toBeNull();
  expect(menuTarget(0, 0, "Home")).toBeNull();
});
