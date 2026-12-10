// Two editor groups over the one flat tab list. Pure. The focused group is the one holding `tabs.active` (which the URL
// names), so it is not stored; `other` is the tab showing in the other group. A group that empties ends the split.
import { closeKeepingWelcome, openTab, reorder, restore, tabFromUrl, tabsStorageKey, type Tab, type TabState } from "./tabs";

export type Split = { right: string[]; other: string; size?: number }; // size: left group width in px (unset = half)
export type Workspace = { tabs: TabState; split: Split | null };
export type Group = 0 | 1;

export const groupOf = (split: Split | null, key: string | null): Group => (key !== null && split?.right.includes(key) ? 1 : 0);

export const groupTabs = (tabs: Tab[], split: Split | null, g: Group): Tab[] => (split ? tabs.filter((t) => groupOf(split, t.key) === g) : tabs);

/** A split that fits the tabs, or null when one group would be empty. */
function fit(s: TabState, split: Split): Split | null {
  const keys = s.tabs.map((t) => t.key);
  const right = keys.filter((k) => split.right.includes(k));
  if (right.length === 0 || right.length === keys.length) return null;
  const focused = right.includes(s.active ?? "");
  const rest = keys.filter((k) => right.includes(k) !== focused);
  return { ...split, right, other: rest.includes(split.other) ? split.other : rest[0] };
}

/** The split after the tab list changed: new tabs join the focused group; when focus crosses groups, the tab left behind
 *  stays on show. */
export function settle(prev: TabState, next: TabState, split: Split | null): Split | null {
  if (!split) return null;
  const was = groupOf(split, prev.active);
  const added = was ? next.tabs.filter((t) => !prev.tabs.some((p) => p.key === t.key)).map((t) => t.key) : [];
  const right = [...split.right, ...added];
  const crossed = (next.active !== null && right.includes(next.active) ? 1 : 0) !== was;
  return fit(next, { ...split, right, other: crossed && prev.active ? prev.active : split.other });
}

export const change = (w: Workspace, f: (s: TabState) => TabState): Workspace => {
  const tabs = f(w.tabs);
  return tabs === w.tabs ? w : { tabs, split: settle(w.tabs, tabs, w.split) };
};

/** A saved unsaved-model tab becomes the project's model tab in place (same spot, group and focus), named `title`. */
export function promoteGeneration(w: Workspace, generation: string, projectId: string, title: string): Workspace {
  const from = `model:gen:${generation}`;
  const to = tabFromUrl(`/app/projects/${encodeURIComponent(projectId)}/model`);
  if (!to || !w.tabs.tabs.some((t) => t.key === from)) return w;
  const k = (key: string) => (key === from ? to.key : key);
  const active = w.tabs.active && k(w.tabs.active);
  if (w.tabs.tabs.some((t) => t.key === to.key)) { // already open: switch to it instead of duplicating
    const tabs = { tabs: w.tabs.tabs.filter((t) => t.key !== from), active };
    return { tabs, split: w.split && fit(tabs, { ...w.split, right: w.split.right.filter((x) => x !== from), other: k(w.split.other) }) };
  }
  const tabs = { tabs: w.tabs.tabs.map((t) => (t.key === from ? { ...t, ...to, title } : t)), active };
  return { tabs, split: w.split && { ...w.split, right: w.split.right.map(k), other: k(w.split.other) } };
}

const neighbourOf = (list: Tab[], key: string): string | undefined => {
  const i = list.findIndex((t) => t.key === key);
  return (list[i + 1] ?? list[i - 1])?.key;
};

/** Close a tab; what takes its place comes from the same group while that group has another tab. */
export function closeInGroup(w: Workspace, key: string): Workspace {
  let tabs = closeKeepingWelcome(w.tabs, key);
  if (tabs === w.tabs) return w;
  let split = w.split;
  const mate = split ? neighbourOf(groupTabs(w.tabs.tabs, split, groupOf(split, key)), key) : undefined;
  if (split && mate) {
    if (w.tabs.active === key) tabs = { ...tabs, active: mate };
    else if (split.other === key) split = { ...split, other: mate };
  }
  return { tabs, split: settle(w.tabs, tabs, split) };
}

/** Move the active tab to the other group (making the split if there is none); focus goes with it. */
export function moveToOther(w: Workspace): Workspace {
  const { tabs, split } = w;
  const key = tabs.active;
  if (!key || tabs.tabs.length < 2) return w;
  const from = groupOf(split, key);
  const right = from ? split!.right.filter((k) => k !== key) : [...(split?.right ?? []), key];
  const other = neighbourOf(groupTabs(tabs.tabs, split, from), key) ?? split?.other ?? "";
  return { tabs, split: fit(tabs, { ...split, right, other }) };
}

/** Open `tab` in the group that does not have focus (moving it there if already open) and focus it; the current tab stays on show. */
export function openToSide(w: Workspace, tab: Tab): Workspace {
  const current = w.tabs.active;
  if (!current || tab.key === current) return w;
  const tabs = openTab(w.tabs, tab);
  const rest = (w.split?.right ?? []).filter((k) => k !== tab.key);
  const right = groupOf(w.split, current) === 0 ? [...rest, tab.key] : rest;
  return { tabs, split: fit(tabs, { ...w.split, right, other: current }) };
}

/** Move `key` one place left or right inside its own group; the same state object when it cannot. */
export function stepTab(s: TabState, split: Split | null, key: string, step: -1 | 1): TabState {
  const mates = groupTabs(s.tabs, split, groupOf(split, key));
  const target = mates[mates.findIndex((t) => t.key === key) + step];
  return target ? reorder(s, key, s.tabs.indexOf(target)) : s;
}

/** Drop `key` onto the tab `onto`: it takes that place, changing groups (and taking focus) when `onto` is in the other one. */
export function dropTab(w: Workspace, key: string, onto: string): Workspace {
  let next = w;
  if (groupOf(w.split, key) !== groupOf(w.split, onto)) next = moveToOther(change(w, (s) => ({ ...s, active: key })));
  return change(next, (s) => reorder(s, key, s.tabs.findIndex((t) => t.key === onto)));
}

/** The 2D|3D counterpart of a tab: a plan's 3D model, or a 3D view's floor plan (its floor crumb, which carries a link
 *  only for users who may edit). */
export function sideHref(tab: Tab | undefined, floorCrumbHref: string | undefined): string | null {
  if (tab?.kind === "model") return floorCrumbHref ?? null;
  const m = tab?.kind === "plan" ? /^\/app\/projects\/([^/]+)\/plan\/([^/?]+)$/.exec(tab.href) : null;
  return m ? `/app/projects/${m[1]}/model?floor=${m[2]}` : null;
}

/** Tolerant restore of the saved split (layouts saved before splitting have none). */
export function restoreSplit(raw: unknown, tabs: TabState): Split | null {
  const o = raw as Partial<Split> | null | undefined;
  if (!o || !Array.isArray(o.right)) return null;
  const size = typeof o.size === "number" && Number.isFinite(o.size) && o.size > 0 ? o.size : undefined;
  return fit(tabs, { right: o.right.filter((k) => typeof k === "string"), other: typeof o.other === "string" ? o.other : "", ...(size ? { size } : {}) });
}

export const layoutKey = (userId: string) => `va.layout.${userId}`;

/** The saved tabs and split of a user; blocked or corrupt storage gives the defaults. */
export function loadWorkspace(userId: string): Workspace {
  try {
    const tabs = restore(localStorage.getItem(tabsStorageKey(userId)));
    return { tabs, split: restoreSplit((JSON.parse(localStorage.getItem(layoutKey(userId)) ?? "") as { split?: unknown }).split, tabs) };
  } catch {
    return { tabs: restore(null), split: null }; // blocked or corrupt storage: start with the default tabs
  }
}
