import { expect, test } from "vitest";
import { change, closeInGroup, dropTab, groupTabs, moveToOther, openToSide, restoreSplit, sideHref, stepTab, type Workspace } from "./panes";
import { activateTab, EMPTY, openTab, tabFromUrl, type Tab } from "./tabs";

const t = (path: string, search = "") => tabFromUrl(path, search) as Tab;
const keys = (w: Workspace, g: 0 | 1) => groupTabs(w.tabs.tabs, w.split, g).map((x) => x.key);
// welcome | profile | new, "new" active
const three = (): Workspace => ({ tabs: ["/app", "/app/profile", "/app/new"].reduce((s, p) => openTab(s, t(p)), EMPTY), split: null });
const open = (w: Workspace, tab: Tab) => change(w, (s) => openTab(s, tab));
const focus = (w: Workspace, key: string) => change(w, (s) => activateTab(s, key));

test("move to other group splits, keeps focus on the moved tab, and ends the split when a group empties", () => {
  const w = moveToOther(three());
  expect(keys(w, 0)).toEqual(["welcome", "profile"]);
  expect(keys(w, 1)).toEqual(["new"]);
  expect(w.tabs.active).toBe("new");
  expect(w.split?.other).toBe("profile");
  expect(moveToOther(w).split).toBeNull();
  const single: Workspace = { tabs: openTab(EMPTY, t("/app")), split: null };
  expect(moveToOther(single)).toBe(single);
});

test("focus crossing groups leaves the previous tab on show; new tabs join the focused group", () => {
  let w = focus(moveToOther(three()), "welcome");
  expect(w.split?.other).toBe("new");
  w = focus(w, "new");
  expect(w.split?.other).toBe("welcome");
  w = open(w, t("/app/projects/p"));
  expect(keys(w, 1)).toEqual(["new", "project:p"]);
  expect(w.split?.other).toBe("welcome");
});

test("a tab key is never open twice: opening one from the other group just focuses it there", () => {
  const w = open(moveToOther(three()), t("/app"));
  expect(w.tabs.tabs).toHaveLength(3);
  expect(keys(w, 0)).toContain("welcome");
  expect(w.tabs.active).toBe("welcome");
  expect(w.split?.other).toBe("new");
});

test("open to the side puts the tab in the unfocused group and moves it if it was in this one", () => {
  let w = openToSide(three(), t("/app/projects/p"));
  expect(keys(w, 1)).toEqual(["project:p"]);
  expect(w).toMatchObject({ tabs: { active: "project:p" }, split: { other: "new" } });
  w = openToSide(w, t("/app")); // from the right group, back to the left one
  expect(keys(w, 0)).toContain("welcome");
  expect(w).toMatchObject({ tabs: { active: "welcome" }, split: { other: "project:p" } });
  expect(openToSide(three(), t("/app/profile"))).toMatchObject({ split: { right: ["profile"], other: "new" } });
});

test("closing picks the replacement from the same group; emptying a group ends the split", () => {
  const w = focus(moveToOther(three()), "profile"); // left: welcome, [profile]; right: [new]
  expect(closeInGroup(w, "profile")).toMatchObject({ tabs: { active: "welcome" }, split: { other: "new" } });
  expect(closeInGroup(focus(w, "new"), "profile")).toMatchObject({ tabs: { active: "new" }, split: { other: "welcome" } });
  expect(closeInGroup(w, "new").split).toBeNull();
  expect(closeInGroup(w, "nope")).toBe(w);
});

test("stepTab and dropTab work within and across groups", () => {
  const w = moveToOther(three());
  expect(stepTab(w.tabs, w.split, "welcome", 1).tabs.map((x) => x.key)).toEqual(["profile", "welcome", "new"]);
  expect(stepTab(w.tabs, w.split, "profile", 1)).toBe(w.tabs); // last of its group
  expect(stepTab(w.tabs, w.split, "new", -1)).toBe(w.tabs);
  const moved = dropTab(w, "welcome", "new");
  expect(keys(moved, 1)).toEqual(["new", "welcome"]);
  expect(moved.tabs.active).toBe("welcome");
  expect(keys(dropTab(w, "profile", "welcome"), 0)).toEqual(["profile", "welcome"]);
});

test("sideHref pairs a floor's plan and 3D view", () => {
  expect(sideHref(t("/app/projects/p/plan/f"), undefined)).toBe("/app/projects/p/model?floor=f");
  expect(sideHref(t("/app/projects/p/model"), "/app/projects/p/plan/f")).toBe("/app/projects/p/plan/f");
  expect(sideHref(t("/app/projects/p/model"), undefined)).toBeNull();
  expect(sideHref(t("/app"), "/app/projects/p/plan/f")).toBeNull();
});

test("restoring a saved split tolerates old and bad layouts", () => {
  const { tabs } = three();
  for (const bad of [undefined, null, 5, {}, { right: "new" }, { right: ["gone"] }, { right: ["welcome", "profile", "new"] }]) expect(restoreSplit(bad, tabs)).toBeNull();
  expect(restoreSplit({ right: ["new", "gone", 7], other: "gone", size: "wide" }, tabs)).toEqual({ right: ["new"], other: "welcome" });
  expect(restoreSplit({ right: ["new"], other: "profile", size: 400 }, tabs)).toEqual({ right: ["new"], other: "profile", size: 400 });
});
