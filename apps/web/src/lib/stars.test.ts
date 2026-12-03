import { expect, test } from "vitest";
import { loadStars, loadVisits, recent, save, starred, starsKey, toggleStar, visit } from "./stars";
import type { ProjectSummary } from "./projects";

const store = (init: Record<string, string> = {}) => {
  const m = new Map(Object.entries(init));
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v) } as Storage;
};
const blocked = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); } } as unknown as Storage;
const p = (id: string, updated_at: string) => ({ id, name: id, floor_count: 0, version: 1, updated_at, thumbnail: null }) as ProjectSummary;

test("stars are per user and survive corrupt or blocked storage", () => {
  const s = store();
  save(starsKey("u1"), toggleStar([], "a"), s);
  expect(loadStars("u1", s)).toEqual(["a"]);
  expect(loadStars("u2", s)).toEqual([]);
  expect(toggleStar(["a"], "a")).toEqual([]);
  for (const bad of ["{", '{"a":1}', "null"]) expect(loadStars("u1", store({ [starsKey("u1")]: bad }))).toEqual([]);
  expect(loadVisits("u1", store({ "va.recent.u1": "[1]" }))).toEqual({});
  expect(loadStars("u1", blocked)).toEqual([]);
  expect(() => save("k", [], blocked)).not.toThrow();
});

test("deleted projects drop out; recent uses the newer of opened and changed", () => {
  const list = [p("a", "2026-01-01T00:00:00Z"), p("b", "2026-02-01T00:00:00Z"), p("c", "2026-03-01T00:00:00Z")];
  expect(starred(list, ["gone", "b"]).map((x) => x.id)).toEqual(["b"]);
  const v = visit({ gone: 9e12 }, "a", Date.parse("2026-04-01T00:00:00Z"));
  expect(recent(list, v, 2).map((x) => x.id)).toEqual(["a", "c"]);
});
