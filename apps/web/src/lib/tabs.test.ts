import { expect, test } from "vitest";
import { activateTab, closeKeepingWelcome, closeTab, EMPTY, hrefs, keysOfProject, neighbour, openTab, reorder, restore, retitle, serialize, setPinned, tabFromUrl, withoutMissing, type Tab, type TabState } from "./tabs";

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

test("hrefs round trip through tabFromUrl, including project sections and generations", () => {
  const back = (href: string) => {
    const [path, search = ""] = href.split("?");
    return tabFromUrl(path, search ? `?${search}` : "")?.href;
  };
  for (const h of [hrefs.project("p"), hrefs.project("p", "versions"), hrefs.plan("p", "f"), hrefs.model("p", "f", 2), hrefs.model("p"), hrefs.generation("g1"), hrefs.newFloor("p")]) {
    expect(back(h)).toBe(h);
  }
  expect(t("/app/models/g1")).toMatchObject({ kind: "model", key: "model:gen:g1" });
  expect(tabFromUrl("/app/models")).toBeNull();
  expect(t("/app/projects/p", "?section=bogus").href).toBe("/app/projects/p");
});

test("opening an open tab again updates its href in place", () => {
  let s = openTab(EMPTY, t("/app/projects/p"));
  s = openTab(s, t("/app"));
  s = openTab(s, t("/app/projects/p", "?section=sharing"));
  expect(s.tabs.map((x) => x.key)).toEqual(["project:p", "welcome"]);
  expect(s.tabs[0].href).toBe("/app/projects/p?section=sharing");
  expect(s.active).toBe("project:p");
});

test("neighbour wraps and handles home/end", () => {
  const s = ["/app", "/app/profile", "/app/new"].reduce((a, p) => openTab(a, t(p)), EMPTY);
  expect(neighbour(s, "welcome", "prev")).toBe("new");
  expect(neighbour(s, "new", "next")).toBe("welcome");
  expect(neighbour(s, "profile", "first")).toBe("welcome");
  expect(neighbour(s, "profile", "last")).toBe("new");
  expect(neighbour(s, "zzz", "next")).toBe("zzz");
  expect(neighbour(EMPTY, "x", "next")).toBe("x");
});

test("keysOfProject collects the project's own tabs only", () => {
  const s = ["/app", "/app/projects/p", "/app/projects/p/plan/f", "/app/projects/p/model", "/app/projects/q", "/app/models/g"].reduce((a, p) => openTab(a, t(p)), EMPTY);
  expect(keysOfProject(s, "p")).toEqual(["project:p", "plan:p:f", "model:p::"]);
});

test("closing the last tab leaves Welcome open", () => {
  const s = openTab(EMPTY, t("/app/profile"));
  expect(closeKeepingWelcome(s, "profile")).toMatchObject({ tabs: [{ key: "welcome" }], active: "welcome" });
  expect(closeKeepingWelcome(openTab(s, t("/app")), "profile").tabs.map((x) => x.key)).toEqual(["welcome"]);
  expect(closeKeepingWelcome(s, "nope")).toBe(s);
});

test("closing works on the latest state: tabs opened meanwhile survive", () => {
  const before = openTab(openTab(EMPTY, t("/app")), t("/app/new"));
  const later = openTab(before, t("/app/projects/p/model"));
  expect(closeKeepingWelcome(later, "new").tabs.map((x) => x.key)).toEqual(["welcome", "model:p::"]);
});

test("retitle renames a tab, survives reopening, ignores empty or unknown", () => {
  let s = openTab(EMPTY, t("/app/projects/abc12345xyz"));
  s = retitle(s, "project:abc12345xyz", "Villa");
  expect(s.tabs[0].title).toBe("Villa");
  expect(openTab(s, t("/app/projects/abc12345xyz", "?section=sharing")).tabs[0].title).toBe("Villa");
  expect(retitle(s, "project:abc12345xyz", "")).toBe(s);
  expect(retitle(s, "nope", "x")).toBe(s);
  expect(retitle(s, "project:abc12345xyz", "Villa")).toBe(s);
});

const four = (): TabState => ["/app", "/app/profile", "/app/new", "/app/projects/p"].reduce((a, p) => openTab(a, t(p)), EMPTY);
const keys = (s: TabState) => s.tabs.map((x) => x.key);

test("pinned tabs sort first; unpinning puts the tab at the start of the rest", () => {
  let s = setPinned(four(), "new", true);
  expect(keys(s)).toEqual(["new", "welcome", "profile", "project:p"]);
  s = setPinned(s, "project:p", true);
  expect(keys(s)).toEqual(["new", "project:p", "welcome", "profile"]);
  expect(s.active).toBe("project:p");
  expect(setPinned(s, "new", true)).toBe(s);
  expect(setPinned(s, "welcome", false)).toBe(s);
  expect(setPinned(s, "nope", true)).toBe(s);
  s = setPinned(s, "new", false);
  expect(keys(s)).toEqual(["project:p", "new", "welcome", "profile"]);
  expect(s.tabs[1]).not.toHaveProperty("pinned");
});

test("reopening a pinned tab keeps the pin", () => {
  const s = openTab(setPinned(four(), "project:p", true), t("/app/projects/p", "?section=sharing"));
  expect(s.tabs[0]).toMatchObject({ pinned: true, href: "/app/projects/p?section=sharing" });
});

test("reorder moves a tab but never across the pinned boundary", () => {
  const s = setPinned(setPinned(four(), "welcome", true), "profile", true);
  expect(keys(reorder(s, "project:p", 2))).toEqual(["welcome", "profile", "project:p", "new"]);
  expect(keys(reorder(s, "project:p", 0))).toEqual(["welcome", "profile", "project:p", "new"]);
  expect(keys(reorder(s, "welcome", 9))).toEqual(["profile", "welcome", "new", "project:p"]);
  expect(keys(reorder(s, "profile", -1))).toEqual(["profile", "welcome", "new", "project:p"]);
  expect(reorder(s, "project:p", 9)).toBe(s);
  expect(reorder(s, "welcome", 0)).toBe(s);
  expect(reorder(s, "nope", 0)).toBe(s);
  expect(reorder(s, "new", 3).active).toBe(s.active);
});

test("pins survive serialize and restore; old or bad saved state is tolerated", () => {
  const s = setPinned(four(), "new", true);
  expect(restore(serialize(s))).toEqual(s);
  const [a, b, c] = ["/app", "/app/profile", "/app/new"].map((p) => t(p));
  const raw = JSON.stringify({ tabs: [{ ...a, pinned: "yes" }, { ...b, pinned: false }, { ...c, pinned: true }], active: "gone" });
  expect(restore(raw)).toEqual({ tabs: [{ ...c, pinned: true }, a, b], active: "new" });
});

test("a malformed escape in a model id gives null, not a throw", () => {
  expect(tabFromUrl("/app/models/%E0%A4%A")).toBeNull();
});

test("unsaved model tabs are told apart by generation id", () => {
  const a = tabFromUrl("/app/models/aaaaaaaa-1")!;
  const b = tabFromUrl("/app/models/bbbbbbbb-2")!;
  expect(a.title).not.toBe(b.title);
  expect(a.title).toBe("Model aaaaaaaa");
});

test("withoutMissing drops 404 tabs from the persisted state and fixes the active key", () => {
  const s = [tabFromUrl("/app")!, tabFromUrl("/app/projects/p1")!, tabFromUrl("/app/projects/p2")!].reduce(openTab, EMPTY);
  expect(withoutMissing(s, new Set())).toBe(s);
  const r = withoutMissing(s, new Set(["project:p2"]));
  expect(r.tabs.map((t) => t.key)).toEqual(["welcome", "project:p1"]);
  expect(r.active).toBe("welcome");
});
