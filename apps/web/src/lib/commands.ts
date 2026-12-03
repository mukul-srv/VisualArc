// Command registry for the workspace shell: one list feeds the menu bar, the command palette and the global shortcuts.
// Pure (no React); the shell builds the context the commands run against.
import { hrefs, reorder, setPinned, type TabKind, type TabState } from "./tabs";

export type CmdCtx = {
  activeKind: TabKind | null;
  tabs: TabState;
  updateTabs: (change: (s: TabState) => TabState) => void;
  go: (href: string) => void;
  toggleSide: () => void;
  togglePanel: () => void;
  toggleInspector: () => void;
  openPalette: () => void;
  edit: (kind: "undo" | "redo") => void; // dispatched to the active plan editor
  logout: () => void;
};

export const GROUPS = ["File", "Edit", "View", "Project"] as const;
export type Group = (typeof GROUPS)[number];

export type Command = {
  id: string;
  title: string;
  group: Group;
  /** e.g. "Mod+Shift+P": Mod is Ctrl (or Cmd on a Mac). Shown as a hint and matched by `matchesKey`. */
  keybinding?: string;
  /** Extra shortcuts that run the same command (not shown as hints). */
  alsoKeys?: string[];
  /** Fires even while typing in a text field (otherwise the shortcut is left to the field, e.g. text undo). */
  inInput?: boolean;
  enabled?: (c: CmdCtx) => boolean;
  run: (c: CmdCtx) => void;
};

const inPlan = (c: CmdCtx) => c.activeKind === "plan";

// The tab store returns the same object when nothing changes, which doubles as the enabled check.
function tabCommand(id: string, title: string, change: (s: TabState, key: string) => TabState): Command {
  const apply = (s: TabState) => (s.active ? change(s, s.active) : s);
  return { id, title, group: "View", enabled: (c) => apply(c.tabs) !== c.tabs, run: (c) => c.updateTabs(apply) };
}
const moveBy = (step: number) => (s: TabState, key: string) => reorder(s, key, s.tabs.findIndex((t) => t.key === key) + step);

export const COMMANDS: Command[] = [
  { id: "file.newProject", title: "New project", group: "File", run: (c) => c.go(hrefs.newProject) },
  { id: "file.profile", title: "Profile", group: "File", run: (c) => c.go(hrefs.profile) },
  { id: "file.logout", title: "Log out", group: "File", run: (c) => c.logout() },
  { id: "edit.undo", title: "Undo", group: "Edit", keybinding: "Mod+Z", enabled: inPlan, run: (c) => c.edit("undo") },
  { id: "edit.redo", title: "Redo", group: "Edit", keybinding: "Mod+Shift+Z", enabled: inPlan, run: (c) => c.edit("redo") },
  { id: "view.palette", title: "Command palette", group: "View", keybinding: "Mod+K", alsoKeys: ["Mod+Shift+P"], inInput: true, run: (c) => c.openPalette() },
  { id: "view.sidebar", title: "Toggle sidebar", group: "View", keybinding: "Mod+B", inInput: true, run: (c) => c.toggleSide() },
  { id: "view.panel", title: "Toggle panel", group: "View", keybinding: "Mod+J", inInput: true, run: (c) => c.togglePanel() },
  { id: "view.inspector", title: "Toggle inspector", group: "View", keybinding: "Mod+Alt+B", inInput: true, run: (c) => c.toggleInspector() },
  tabCommand("view.pinTab", "Pin tab", (s, key) => setPinned(s, key, true)),
  tabCommand("view.unpinTab", "Unpin tab", (s, key) => setPinned(s, key, false)),
  tabCommand("view.moveTabLeft", "Move tab left", moveBy(-1)),
  tabCommand("view.moveTabRight", "Move tab right", moveBy(1)),
  { id: "project.all", title: "All projects", group: "Project", run: (c) => c.go(hrefs.welcome) },
];

export const isEnabled = (cmd: Command, c: CmdCtx) => cmd.enabled?.(c) ?? true;

/** Enabled commands whose "Group: Title" contains every word of the query (case-insensitive); all of them when empty. */
export function filterCommands(cmds: Command[], c: CmdCtx, query: string): Command[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return cmds.filter((cmd) => {
    if (!isEnabled(cmd, c)) return false;
    const hay = `${cmd.group}: ${cmd.title}`.toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

type KeyLike = Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "shiftKey" | "altKey">;

/** True when the event is exactly the binding (no extra modifiers). */
export function matchesKey(binding: string, e: KeyLike): boolean {
  const parts = binding.toLowerCase().split("+");
  const key = parts[parts.length - 1];
  const mods = new Set(parts.slice(0, -1));
  return (
    e.key.toLowerCase() === key &&
    (e.ctrlKey || e.metaKey) === mods.has("mod") &&
    e.shiftKey === mods.has("shift") &&
    e.altKey === mods.has("alt")
  );
}

/** The command a keydown triggers: enabled, and not while typing in a field unless the command allows it. */
export function commandForKey(cmds: Command[], c: CmdCtx, e: KeyLike, typing: boolean): Command | null {
  return cmds.find((cmd) => [cmd.keybinding, ...(cmd.alsoKeys ?? [])].some((k) => k && matchesKey(k, e)) && isEnabled(cmd, c) && (!typing || cmd.inInput)) ?? null;
}

export const keyHint = (binding: string) => binding.replace("Mod", "Ctrl");
