import { expect, test, vi } from "vitest";
import { discardEmptyProject } from "./discard-project";

test("deletes a project the dialog created when no floor was added", async () => {
  const remove = vi.fn(async () => ({ ok: true }));
  expect(await discardEmptyProject("p1", false, remove)).toBe(true);
  expect(remove).toHaveBeenCalledWith("p1");
});

test("keeps an existing project, and a project that got its floor", async () => {
  const remove = vi.fn(async () => ({ ok: true }));
  expect(await discardEmptyProject(null, false, remove)).toBe(false);
  expect(await discardEmptyProject("p1", true, remove)).toBe(false);
  expect(remove).not.toHaveBeenCalled();
});

test("reports a failed delete", async () => {
  expect(await discardEmptyProject("p1", false, async () => ({ ok: false }))).toBe(false);
});
