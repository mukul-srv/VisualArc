import { expect, test } from "vitest";
import { freshLayouts, layoutsKey, loadLayouts, pruneWorkspace, putLayout } from "./layouts";
import { EMPTY, openTab, tabFromUrl, type Tab } from "./tabs";

const tab = (path: string, search = "") => tabFromUrl(path, search) as Tab;
const tabs = [tab("/app"), tab("/app/projects/gone"), tab("/app/projects/here/plan/f1"), tab("/app/new", "project=gone")].reduce(openTab, EMPTY);
const saved = { name: "a", view: {}, workspace: { tabs: { ...tabs, active: "project:gone" }, split: { right: ["project:gone"], other: "welcome" } } };
const store = (v: string) => ({ getItem: (k: string) => (k === layoutsKey("u1") ? v : null) }) as Storage;

test("layouts load per user and survive junk or blocked storage", () => {
  expect(loadLayouts("u1", store(JSON.stringify([{ name: "b" }, saved, { name: 1 }, null, { name: "c", workspace: null }]))).map((l) => l.name)).toEqual(["a"]);
  expect(loadLayouts("u2", store(JSON.stringify([saved])))).toEqual([]);
  for (const bad of ["{", "{}", "3"]) expect(loadLayouts("u1", store(bad))).toEqual([]);
  expect(loadLayouts("u1", { getItem: () => { throw new Error("blocked"); } } as unknown as Storage)).toEqual([]);
});

test("changes start from what is stored, so another browser tab's layouts are kept", () => {
  expect(freshLayouts("u1", [], store(JSON.stringify([saved]))).map((l) => l.name)).toEqual(["a"]);
  expect(freshLayouts("u1", [saved], { getItem: () => { throw new Error("blocked"); } } as unknown as Storage)).toEqual([saved]);
});

test("same name replaces; tabs of missing projects are dropped", () => {
  expect(putLayout([saved], { ...saved, view: 1 })).toEqual([{ ...saved, view: 1 }]);
  const { workspace, dropped } = pruneWorkspace(saved.workspace, new Set(["here"]));
  expect(dropped).toBe(2);
  expect(workspace.tabs.tabs.map((t) => t.key)).toEqual(["welcome", "plan:here:f1"]);
  expect(workspace.tabs.active).toBe("welcome");
  expect(workspace.split).toBeNull();
  expect(pruneWorkspace(saved.workspace, null).dropped).toBe(0);
  expect(pruneWorkspace({ tabs: openTab(EMPTY, tab("/app/projects/gone")), split: null }, new Set()).workspace.tabs.active).toBe("welcome");
});
