import { expect, test, vi } from "vitest";
import { COMMANDS, commandForKey, filterCommands, isEnabled, matchesKey, type CmdCtx } from "./commands";
import { EMPTY, openTab, tabFromUrl, type Tab, type TabState } from "./tabs";

const ctx = (o: Partial<CmdCtx> = {}): CmdCtx => ({ commands: COMMANDS, saveLayout: vi.fn(), loadLayout: vi.fn(), activeKind: "welcome", tabs: EMPTY, updateTabs: vi.fn(), split: null, narrow: false, updateWorkspace: vi.fn(), sideHref: null, openSide: vi.fn(), go: vi.fn(), toggleSide: vi.fn(), togglePanel: vi.fn(), toggleInspector: vi.fn(), openPalette: vi.fn(), openSearch: vi.fn(), projectId: null, toggleStar: vi.fn(), edit: vi.fn(), logout: vi.fn(), cycleTheme: vi.fn(), canShare: false, share: vi.fn(), ...o });
const key = (k: string, o: Partial<KeyboardEvent> = {}) => ({ key: k, ctrlKey: false, metaKey: false, shiftKey: false, altKey: false, ...o });

test("ids are unique and every menu action has a command", () => {
  expect(new Set(COMMANDS.map((c) => c.id)).size).toBe(COMMANDS.length);
  const titles = COMMANDS.map((c) => c.title);
  for (const t of ["New project", "Profile", "Log out", "Undo", "Redo", "Toggle sidebar", "Toggle panel", "Toggle inspector", "All projects"]) expect(titles).toContain(t);
});

test("filter: every word must match group or title, case-insensitive; empty lists all enabled", () => {
  const c = ctx({ activeKind: "plan" });
  expect(filterCommands(COMMANDS, c, "").length).toBe(COMMANDS.filter((x) => !/Tab|openToSide|moveToGroup|closeSplit|project.star|file.share/.test(x.id)).length); // no tabs open
  expect(filterCommands(COMMANDS, c, "TOGGLE pan").map((x) => x.id)).toEqual(["view.panel"]);
  expect(filterCommands(COMMANDS, c, "edit undo").map((x) => x.id)).toEqual(["edit.undo"]);
  expect(filterCommands(COMMANDS, c, "zzz")).toEqual([]);
});

test("undo and redo are enabled only on a plan tab", () => {
  expect(filterCommands(COMMANDS, ctx({ activeKind: "welcome" }), "undo")).toEqual([]);
  expect(filterCommands(COMMANDS, ctx({ activeKind: "plan" }), "undo")).toHaveLength(1);
});

test("keybinding match is exact on modifiers; Cmd counts as Mod", () => {
  expect(matchesKey("Mod+K", key("k", { ctrlKey: true }))).toBe(true);
  expect(matchesKey("Mod+K", key("K", { metaKey: true }))).toBe(true);
  expect(matchesKey("Mod+K", key("k"))).toBe(false);
  expect(matchesKey("Mod+K", key("k", { ctrlKey: true, shiftKey: true }))).toBe(false);
  expect(matchesKey("Mod+Shift+P", key("P", { ctrlKey: true, shiftKey: true }))).toBe(true);
  expect(matchesKey("Mod+Z", key("z", { ctrlKey: true, shiftKey: true }))).toBe(false);
});

test("shortcuts: typing in a field only lets inInput commands through; disabled commands never fire", () => {
  const c = ctx({ activeKind: "plan" });
  expect(commandForKey(COMMANDS, c, key("k", { ctrlKey: true }), true)?.id).toBe("view.palette");
  expect(commandForKey(COMMANDS, c, key("z", { ctrlKey: true }), true)).toBeNull(); // native text undo
  expect(commandForKey(COMMANDS, c, key("b", { ctrlKey: true }), true)?.id).toBe("view.sidebar"); // layout toggles work from fields
  expect(commandForKey(COMMANDS, c, key("z", { ctrlKey: true }), false)?.id).toBe("edit.undo");
  expect(commandForKey(COMMANDS, ctx(), key("z", { ctrlKey: true }), false)).toBeNull();
});

test("commands run against the context", () => {
  const c = ctx();
  COMMANDS.find((x) => x.id === "file.profile")!.run(c);
  expect(c.go).toHaveBeenCalledWith("/app/profile");
  COMMANDS.find((x) => x.id === "view.panel")!.run(c);
  expect(c.togglePanel).toHaveBeenCalled();
});

test("one palette entry; both Ctrl+K and Ctrl+Shift+P trigger it", () => {
  expect(COMMANDS.filter((c) => c.title.toLowerCase().includes("palette") || c.title.toLowerCase().includes("all commands"))).toHaveLength(1);
  const c = ctx();
  expect(commandForKey(COMMANDS, c, key("k", { ctrlKey: true }), false)?.id).toBe("view.palette");
  expect(commandForKey(COMMANDS, c, key("P", { ctrlKey: true, shiftKey: true }), true)?.id).toBe("view.palette");
});

test("pin and move commands act on the active tab and are enabled only when they would change something", () => {
  let tabs: TabState = ["/app", "/app/profile"].reduce((s, p) => openTab(s, tabFromUrl(p) as Tab), EMPTY);
  const c = (): CmdCtx => ctx({ tabs, updateTabs: (f) => (tabs = f(tabs)) });
  const cmd = (id: string) => COMMANDS.find((x) => x.id === id)!;
  const on = () => ["view.pinTab", "view.unpinTab", "view.moveTabLeft", "view.moveTabRight"].filter((id) => isEnabled(cmd(id), c()));
  expect(on()).toEqual(["view.pinTab", "view.moveTabLeft"]);
  cmd("view.moveTabLeft").run(c());
  expect(tabs.tabs.map((t) => t.key)).toEqual(["profile", "welcome"]);
  expect(on()).toEqual(["view.pinTab", "view.moveTabRight"]);
  cmd("view.pinTab").run(c());
  expect(tabs.tabs[0]).toMatchObject({ key: "profile", pinned: true });
  expect(on()).toEqual(["view.unpinTab"]);
});

test("split commands are enabled only when they can act", () => {
  const two = ["/app", "/app/profile"].reduce((s, p) => openTab(s, tabFromUrl(p) as Tab), EMPTY);
  const split = { right: ["profile"], other: "welcome" };
  const on = (o: Partial<CmdCtx>) => ["view.openToSide", "view.moveToGroup", "view.closeSplit"].filter((id) => isEnabled(COMMANDS.find((x) => x.id === id)!, ctx(o)));
  expect(on({ tabs: two })).toEqual(["view.moveToGroup"]);
  expect(on({ tabs: two, split, sideHref: "/app/projects/p/model?floor=f" })).toEqual(["view.openToSide", "view.moveToGroup", "view.closeSplit"]);
  expect(on({ tabs: two, narrow: true })).toEqual([]);
});

test("File > Share… needs an active project", () => {
  expect(filterCommands(COMMANDS, ctx(), "share")).toEqual([]);
  expect(filterCommands(COMMANDS, ctx({ projectId: "p" }), "share")).toEqual([]);
  expect(filterCommands(COMMANDS, ctx({ projectId: "p", canShare: true }), "share").map((x) => x.id)).toEqual(["file.share"]);
});

test("letter bindings follow the typed key on other layouts, and the physical key when Option changes it", () => {
  expect(matchesKey("Mod+Z", { ...key("z", { ctrlKey: true }), code: "KeyW" })).toBe(true); // AZERTY: Z sits on the W position
  expect(matchesKey("Mod+Z", { ...key("w", { ctrlKey: true }), code: "KeyZ" })).toBe(false);
  expect(matchesKey("Mod+Z", { ...key("Ω", { metaKey: true }), code: "KeyZ" })).toBe(true); // Mac Option+Z
});
