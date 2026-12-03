import { expect, test } from "vitest";
import { COMMANDS, commandForKey, keyHint, type CmdCtx } from "./commands";
import { applyOverrides, bindingProblem, cleanOverrides, mergeOverrides, resetBinding, toBinding } from "./keys";

const ev = (key: string, o: Partial<KeyboardEvent> = {}) => ({ key, ctrlKey: false, metaKey: false, shiftKey: false, altKey: false, ...o });

test("the defaults are all allowed", () => {
  for (const c of COMMANDS) if (c.keybinding) expect(bindingProblem(c.id, c.keybinding, {})).toBeNull();
});

test("captured keys, rejected combos and conflicts", () => {
  expect(toBinding(ev("Shift", { shiftKey: true }))).toBeNull();
  expect(toBinding(ev("k", { metaKey: true, shiftKey: true }))).toBe("Mod+Shift+K");
  for (const b of ["K", "Shift+K", "Alt+ArrowLeft", "Mod+Enter", "Mod+ ", "Mod++", "Mod+W", "Mod+C", "Mod+Z"]) expect(bindingProblem("view.panel", b, {})).not.toBeNull();
  expect(bindingProblem("view.panel", "Mod+B", {})).toContain("Toggle sidebar");
  expect(bindingProblem("view.panel", "Mod+Shift+P", {})).toContain("Command palette"); // an extra key counts too
  expect(bindingProblem("view.panel", "Mod+B", { "view.sidebar": "Mod+Alt+S" })).toBeNull();
});

test("overrides replace the binding that runs; reset refuses a taken default", () => {
  const o = { "view.sidebar": "Mod+Alt+S", "view.panel": "Mod+B" };
  const cmds = applyOverrides(o);
  const run = (k: string, mods: Partial<KeyboardEvent>) => commandForKey(cmds, {} as CmdCtx, ev(k, mods), false)?.id;
  expect(run("b", { ctrlKey: true })).toBe("view.panel");
  expect(run("j", { ctrlKey: true })).toBeUndefined();
  expect(resetBinding("view.sidebar", o).problem).toContain("Toggle panel");
  expect(resetBinding("view.panel", o).overrides).toEqual({ "view.sidebar": "Mod+Alt+S" });
});

test("stored junk is ignored; hints say Cmd on a Mac", () => {
  expect(cleanOverrides("x")).toEqual({});
  expect(cleanOverrides({ nope: "Mod+Alt+K", "view.panel": 3, "view.sidebar": "K", "view.inspector": "Mod+Alt+I" })).toEqual({ "view.inspector": "Mod+Alt+I" });
  expect(Object.keys(cleanOverrides({ "view.panel": "Mod+Alt+K", "view.sidebar": "Mod+Alt+K" }))).toHaveLength(1);
  expect(keyHint("Mod+K", true)).toBe("Cmd+K");
  expect(keyHint("Mod+K", false)).toBe("Ctrl+K");
});

test("a change is applied to what is stored, keeping the other tab's rebinds", () => {
  const stored = { "view.sidebar": "Mod+Alt+S" };
  expect(mergeOverrides(stored, {}, { "view.panel": "Mod+Alt+K" })).toEqual({ ...stored, "view.panel": "Mod+Alt+K" });
  expect(mergeOverrides({ ...stored, "view.panel": "Mod+Alt+K" }, { "view.panel": "Mod+Alt+K" }, { "view.inspector": "Mod+Alt+I" })).toEqual({ ...stored, "view.inspector": "Mod+Alt+I" });
  expect(mergeOverrides(stored, { "view.panel": "Mod+Alt+K" }, {})).toEqual({});
});
