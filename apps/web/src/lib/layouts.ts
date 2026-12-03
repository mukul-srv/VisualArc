// Named layouts (panel sizes, open tabs, split), per user in localStorage. Pure but for the storage passed in.
import { restoreSplit, type Workspace } from "./panes";
import { EMPTY, openTab, projectOfTab, restore, tabFromUrl, WELCOME_HREF, type Tab } from "./tabs";

export type SavedLayout = { name: string; view: unknown; workspace: Workspace }; // view: the shell's panel sizes, parsed by the shell
export const layoutsKey = (userId: string) => `va.layouts.${userId}`;

export function loadLayouts(userId: string, storage?: Storage): SavedLayout[] {
  try {
    const list = JSON.parse((storage ?? localStorage).getItem(layoutsKey(userId)) ?? "[]") as SavedLayout[];
    return list.flatMap((l) => {
      if (typeof l?.name !== "string" || !l.name) return [];
      const tabs = restore(JSON.stringify(l.workspace?.tabs ?? null));
      return tabs.tabs.length ? [{ name: l.name, view: l.view, workspace: { tabs, split: restoreSplit(l.workspace.split, tabs) } }] : [];
    });
  } catch {
    return []; // corrupt or blocked storage
  }
}

/** What storage holds now (another browser tab may have written since), or `current` when it cannot be read. */
export function freshLayouts(userId: string, current: SavedLayout[], storage?: Storage): SavedLayout[] {
  try {
    (storage ?? localStorage).getItem(layoutsKey(userId));
  } catch {
    return current;
  }
  return loadLayouts(userId, storage);
}

export const putLayout = (list: SavedLayout[], l: SavedLayout): SavedLayout[] => [...list.filter((x) => x.name !== l.name), l].sort((a, b) => a.name.localeCompare(b.name));

const projectOf = (t: Tab) => (t.key.startsWith("new:") ? t.key.slice(4) : projectOfTab(t));

/** The saved workspace without the tabs of projects that are not in `projects` (null: unknown, keep all). */
export function pruneWorkspace(w: Workspace, projects: ReadonlySet<string> | null): { workspace: Workspace; dropped: number } {
  const kept = w.tabs.tabs.filter((t) => {
    const p = projectOf(t);
    return !projects || p === null || projects.has(p);
  });
  const dropped = w.tabs.tabs.length - kept.length;
  if (!dropped) return { workspace: w, dropped };
  const tabs = kept.length
    ? { tabs: kept, active: kept.some((t) => t.key === w.tabs.active) ? w.tabs.active : kept[0].key }
    : openTab(EMPTY, tabFromUrl(WELCOME_HREF) as Tab);
  return { workspace: { tabs, split: restoreSplit(w.split, tabs) }, dropped };
}
