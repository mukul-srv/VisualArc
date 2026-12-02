import { expect, test } from "vitest";
import { activateTab, closeTab, EMPTY, openTab, restore, serialize, tabFromUrl, type Tab, type TabState } from "./tabs";

const t = (path: string, search = "") => tabFromUrl(path, search) as Tab;

test("url maps to tabs for every app route", () => {
  expect(t("/app")).toMatchObject({ kind: "welcome", key: "welcome", href: "/app" });
  expect(t("/app/")).toMatchObject({ kind: "welcome" });
  expect(t("/app/profile")).toMatchObject({ kind: "profile", href: "/app/profile" });
  expect(t("/app/new")).toMatchObject({ kind: "new", key: "new", href: "/app/new" });
  expect(t("/app/new", "?project=p1")).toMatchObject({ kind: "new", key: "new:p1", href: "/app/new?project=p1" });
  expect(t("/app/projects/abc12345xyz")).toMatchObject({ kind: "project", key: "project:abc12345xyz", href: "/app/projects/abc12345xyz" });
  expect(t("/app/projects/p/plan/f1")).toMatchObject({ kind: "plan", key: "plan:p:f1", href: "/app/projects/p/plan/f1" });
  expect(t("/app/projects/p/model")).toMatchObject({ kind: "model", key: "model:p::", href: "/app/projects/p/model" });
  expect(t("/app/projects/p/model", "?floor=f&version=3")).toMatchObject({ key: "model:p:f:3", href: "/app/projects/p/model?floor=f&version=3" });
});

test("non-tab urls give null", () => {
  for (const p of ["/", "/viewer", "/app/nope", "/app/projects", "/app/projects/p/plan", "/app/projects/p/other", "/app/projects/%E0%A4%A"]) {
    expect(tabFromUrl(p)).toBeNull();
  }
});

test("model tabs with different floor or version are different tabs", () => {
  expect(t("/app/projects/p/model", "?floor=a").key).not.toBe(t("/app/projects/p/model", "?floor=b").key);
  expect(t("/app/projects/p/model", "?version=1").key).not.toBe(t("/app/projects/p/model").key);
});

test("open dedupes by key and activates", () => {
  let s = openTab(EMPTY, t("/app"));
  s = openTab(s, t("/app/profile"));
  s = openTab(s, t("/app"));
  expect(s.tabs.map((x) => x.key)).toEqual(["welcome", "profile"]);
  expect(s.active).toBe("welcome");
});

test("activate ignores unknown keys", () => {
  const s = openTab(EMPTY, t("/app"));
  expect(activateTab(s, "zzz")).toBe(s);
  expect(activateTab(openTab(s, t("/app/profile")), "welcome").active).toBe("welcome");
});

test("close: active moves to right neighbour, else left, else null; inactive close keeps active", () => {
  const s: TabState = ["/app", "/app/profile", "/app/new"].reduce((a, p) => openTab(a, t(p)), EMPTY);
  expect(closeTab(activateTab(s, "profile"), "profile").active).toBe("new");
  expect(closeTab(s, "new").active).toBe("profile");
  expect(closeTab(s, "welcome")).toMatchObject({ active: "new" });
  expect(closeTab(s, "welcome").tabs).toHaveLength(2);
  expect(closeTab(closeTab(closeTab(s, "new"), "profile"), "welcome")).toEqual(EMPTY);
  expect(closeTab(s, "missing")).toBe(s);
});

test("serialize and restore round trip", () => {
  const s = openTab(openTab(EMPTY, t("/app")), t("/app/projects/p/model", "?floor=f"));
  expect(restore(serialize(s))).toEqual(s);
});

test("restore is tolerant of bad input", () => {
  expect(restore(null)).toEqual(EMPTY);
  expect(restore("not json")).toEqual(EMPTY);
  expect(restore('{"tabs":5}')).toEqual(EMPTY);
  const good = t("/app/profile");
  const raw = JSON.stringify({ tabs: [good, good, { key: 1 }, { ...good, key: "x", href: "https://evil.example" }], active: "gone" });
  expect(restore(raw)).toEqual({ tabs: [good], active: "profile" });
});
