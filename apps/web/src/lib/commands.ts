// Command registry for the workspace shell: one list feeds the menu bar, the command palette and the global shortcuts.
// Pure (no React); the shell builds the context the commands run against.
import { moveToOther, stepTab, type Split, type Workspace } from "./panes";
import { hrefs, setPinned, type TabKind, type TabState } from "./tabs";

export type CmdCtx = {
  commands: Command[]; // the registry with the user's shortcuts applied
  saveLayout: () => void;
  loadLayout: () => void;
  activeKind: TabKind | null;
  tabs: TabState;
  updateTabs: (change: (s: TabState) => TabState) => void;
  split: Split | null; // the split on screen (null on narrow screens)
  narrow: boolean;
  updateWorkspace: (change: (w: Workspace) => Workspace) => void; // also follows a change of the active tab with the URL
  sideHref: string | null; // the active tab's 2D or 3D counterpart
  openSide: () => void;
  go: (href: string) => void;
  toggleSide: () => void;
  togglePanel: () => void;
  toggleInspector: () => void;
  openPalette: () => void;
  openSearch: () => void;
  projectId: string | null; // the active tab's project
  toggleStar: (projectId: string) => void;
  edit: (kind: "undo" | "redo") => void; // dispatched to the active plan editor
  logout: () => void;
  cycleTheme: () => void;
  canShare: boolean; // the active project is the user's own (only owners share)
  share: () => void; // opens the share dialog for the active project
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
function tabCommand(id: string, title: string, change: (s: TabState, key: string, split: Split | null) => TabState): Command {
  const apply = (split: Split | null) => (s: TabState) => (s.active ? change(s, s.active, split) : s);
  return { id, title, group: "View", enabled: (c) => apply(c.split)(c.tabs) !== c.tabs, run: (c) => c.updateTabs(apply(c.split)) };
}
const moveBy = (step: -1 | 1) => (s: TabState, key: string, split: Split | null) => stepTab(s, split, key, step);

export const COMMANDS: Command[] = [
  { id: "file.newProject", title: "New project", group: "File", run: (c) => c.go(hrefs.newProject) },
  { id: "file.share", title: "Share…", group: "File", enabled: (c) => c.canShare, run: (c) => c.share() },
  { id: "file.profile", title: "Profile", group: "File", run: (c) => c.go(hrefs.profile) },
  { id: "file.keys", title: "Keyboard shortcuts", group: "File", run: (c) => c.go(hrefs.keys) },
  { id: "file.logout", title: "Log out", group: "File", run: (c) => c.logout() },
  { id: "edit.undo", title: "Undo", group: "Edit", keybinding: "Mod+Z", enabled: inPlan, run: (c) => c.edit("undo") },
  { id: "edit.redo", title: "Redo", group: "Edit", keybinding: "Mod+Shift+Z", alsoKeys: ["Mod+Y"], enabled: inPlan, run: (c) => c.edit("redo") },
  { id: "view.palette", title: "Command palette", group: "View", keybinding: "Mod+K", alsoKeys: ["Mod+Shift+P"], inInput: true, run: (c) => c.openPalette() },
  { id: "view.search", title: "Search everything", group: "View", keybinding: "Mod+Shift+F", inInput: true, run: (c) => c.openSearch() },
  { id: "view.sidebar", title: "Toggle sidebar", group: "View", keybinding: "Mod+B", inInput: true, run: (c) => c.toggleSide() },
  { id: "view.panel", title: "Toggle panel", group: "View", keybinding: "Mod+J", inInput: true, run: (c) => c.togglePanel() },
  { id: "view.inspector", title: "Toggle inspector", group: "View", keybinding: "Mod+Alt+B", inInput: true, run: (c) => c.toggleInspector() },
  tabCommand("view.pinTab", "Pin tab", (s, key) => setPinned(s, key, true)),
  tabCommand("view.unpinTab", "Unpin tab", (s, key) => setPinned(s, key, false)),
  tabCommand("view.moveTabLeft", "Move tab left", moveBy(-1)),
  tabCommand("view.moveTabRight", "Move tab right", moveBy(1)),
  { id: "view.openToSide", title: "Open to the side", group: "View", enabled: (c) => c.sideHref !== null, run: (c) => c.openSide() },
  { id: "view.moveToGroup", title: "Move to other group", group: "View", enabled: (c) => !c.narrow && c.tabs.tabs.length > 1, run: (c) => c.updateWorkspace(moveToOther) },
  { id: "view.closeSplit", title: "Close split", group: "View", enabled: (c) => c.split !== null, run: (c) => c.updateWorkspace((w) => ({ ...w, split: null })) },
  { id: "view.theme", title: "Change theme (light, dark)", group: "View", run: (c) => c.cycleTheme() },
  { id: "view.saveLayout", title: "Save layout as…", group: "View", run: (c) => c.saveLayout() },
  { id: "view.loadLayout", title: "Load layout", group: "View", run: (c) => c.loadLayout() },
  { id: "project.all", title: "All projects", group: "Project", run: (c) => c.go(hrefs.welcome) },
  { id: "project.star", title: "Star or unstar project", group: "Project", enabled: (c) => c.projectId !== null, run: (c) => c.projectId && c.toggleStar(c.projectId) },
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

export type KeyLike = Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "shiftKey" | "altKey"> & { code?: string };

/** True when the event is exactly the binding (no extra modifiers). */
export function matchesKey(binding: string, e: KeyLike): boolean {
  const parts = binding.toLowerCase().split("+");
  const key = parts[parts.length - 1];
  const mods = new Set(parts.slice(0, -1));
  return (
    // letters match e.key (AZERTY/Dvorak-proof); e.code only when e.key is no ASCII letter (Mac Option+letter)
    (/^[a-z]$/.test(key) && !/^[a-z]$/i.test(e.key) && e.code?.startsWith("Key") ? e.code === `Key${key.toUpperCase()}` : e.key.toLowerCase() === key) &&
    (e.ctrlKey || e.metaKey) === mods.has("mod") &&
    e.shiftKey === mods.has("shift") &&
    e.altKey === mods.has("alt")
  );
}

/** The command a keydown triggers: enabled, and not while typing in a field unless the command allows it. */
export function commandForKey(cmds: Command[], c: CmdCtx, e: KeyLike, typing: boolean): Command | null {
  return cmds.find((cmd) => [cmd.keybinding, ...(cmd.alsoKeys ?? [])].some((k) => k && matchesKey(k, e)) && isEnabled(cmd, c) && (!typing || cmd.inInput)) ?? null;
}

const onMac = () => typeof navigator !== "undefined" && /Mac/.test(navigator.platform);
export const keyHint = (binding: string, mac = onMac()) => binding.replace("Mod", mac ? "Cmd" : "Ctrl");
