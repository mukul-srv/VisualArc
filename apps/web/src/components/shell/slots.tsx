"use client";

import { createContext, useContext, useEffect, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { Issue } from "../../lib/api";
import type { Anchor } from "../../lib/comments";
import type { Panel } from "../../lib/selection";
import { crumbTrail, type Crumb, type CrumbInfo } from "../../lib/crumbs";

// What the shell offers to the tab bodies: the inspector element, plus ways to report issues and a title. A tab body outside
// the shell (standalone /viewer, tests) finds no context and renders its panels inline instead.
export type ShellSlots = { inspector: HTMLElement | null; provenance: HTMLElement | null; setIssues: (key: string, issues: Issue[] | null) => void; setTitle: (key: string, title: string) => void; setCrumbs: (key: string, crumbs: Crumb[] | null) => void; setAnchor: (key: string, anchor: Anchor | null) => void; setElement: (key: string, element: Panel | null) => void; saveModel: (generationId: string) => void; markMissing: (key: string, missing: boolean) => void };
export const ShellContext = createContext<ShellSlots | null>(null);
// `active`: on screen (two tabs can be when the editor is split). `focused`: the one in the focused group, which owns the
// inspector, issues, breadcrumbs, undo and window keys.
export const TabContext = createContext<{ key: string; active: boolean; focused: boolean } | null>(null);

export function useInShell() {
  const shell = useContext(ShellContext);
  const tab = useContext(TabContext);
  return shell !== null && tab !== null;
}

/** Opens the shell's save-as-project dialog; undefined outside the shell. */
export function useSaveModel() {
  return useContext(ShellContext)?.saveModel;
}

/** True only inside the shell and only for the focused group's tab. */
export function useTabFocused() {
  return useContext(TabContext)?.focused ?? false;
}

/** Renders into the shell's inspector, but only while this tab has focus (the inspector follows the focused group;
 *  other tabs render nothing there). */
export function InspectorPortal({ children, slot = "inspector" }: { children: ReactNode; slot?: "inspector" | "provenance" }) {
  const shell = useContext(ShellContext);
  const tab = useContext(TabContext);
  const el = shell?.[slot];
  return el && tab?.focused ? createPortal(children, el) : null;
}

/** Children only while this tab is active (always outside the shell): a modal of a hidden keep-alive tab must not cover the workspace. */
export function ActiveOnly({ children }: { children: ReactNode }) {
  const tab = useContext(TabContext);
  return !tab || tab.active ? <>{children}</> : null;
}

/** Publishes this tab's issues to the shell's Issues panel (shown while the tab is active). */
export function useReportIssues(issues: Issue[] | null) {
  const shell = useContext(ShellContext);
  const tab = useContext(TabContext);
  const set = shell?.setIssues;
  const key = tab?.key;
  useEffect(() => {
    if (!set || !key) return;
    set(key, issues);
    return () => set(key, null);
  }, [set, key, issues]);
}

/** Names this tab (project or floor name once loaded). */
export function useTabTitle(title: string | null | undefined) {
  const shell = useContext(ShellContext);
  const tab = useContext(TabContext);
  const set = shell?.setTitle;
  const key = tab?.key;
  useEffect(() => {
    if (set && key && title) set(key, title);
  }, [set, key, title]);
}

/** Flags this tab's content as gone (404): the shell stops saving the tab, so it is not restored on reload. */
export function useTabMissing(missing: boolean) {
  const shell = useContext(ShellContext);
  const tab = useContext(TabContext);
  const mark = shell?.markMissing;
  const key = tab?.key;
  useEffect(() => {
    if (!mark || !key || !missing) return;
    mark(key, true);
    return () => mark(key, false);
  }, [mark, key, missing]);
}

/** Publishes this tab's breadcrumb trail (shown above the editor while the tab is active). */
export function useTabCrumbs(info: CrumbInfo | null) {
  const shell = useContext(ShellContext);
  const tab = useContext(TabContext);
  const set = shell?.setCrumbs;
  const key = tab?.key;
  const trail = info ? JSON.stringify(crumbTrail(info)) : null; // a string, so an equal trail from a new render does not publish again
  useEffect(() => {
    if (!set || !key || !trail) return;
    set(key, JSON.parse(trail) as Crumb[]);
    return () => set(key, null);
  }, [set, key, trail]);
}

/** Publishes what a comment made from this tab could be attached to (floor, selected element). */
export function useTabAnchor(anchor: Anchor | null) {
  const shell = useContext(ShellContext);
  const tab = useContext(TabContext);
  const set = shell?.setAnchor;
  const key = tab?.key;
  const json = anchor ? JSON.stringify(anchor) : null; // as for crumbs: publish only real changes
  useEffect(() => {
    if (!set || !key || !json) return;
    set(key, JSON.parse(json) as Anchor);
    return () => set(key, null);
  }, [set, key, json]);
}

/** Publishes the selected element's record (what the Provenance tab shows), for the mascot's answers. */
export function useTabElement(element: Panel | null) {
  const shell = useContext(ShellContext);
  const tab = useContext(TabContext);
  const set = shell?.setElement;
  const key = tab?.key;
  const json = element ? JSON.stringify(element) : null; // as for crumbs: publish only real changes
  useEffect(() => {
    if (!set || !key || !json) return;
    set(key, JSON.parse(json) as Panel);
    return () => set(key, null);
  }, [set, key, json]);
}
