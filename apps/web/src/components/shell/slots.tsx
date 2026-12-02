"use client";

import { createContext, useContext, useEffect, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { Issue } from "../../lib/api";

// What the shell offers to the tab bodies: the inspector element, plus ways to report issues and a title. A tab body outside
// the shell (standalone /viewer, tests) finds no context and renders its panels inline instead.
export type ShellSlots = { inspector: HTMLElement | null; setIssues: (key: string, issues: Issue[] | null) => void; setTitle: (key: string, title: string) => void };
export const ShellContext = createContext<ShellSlots | null>(null);
export const TabContext = createContext<{ key: string; active: boolean } | null>(null);

export function useInShell() {
  const shell = useContext(ShellContext);
  const tab = useContext(TabContext);
  return shell !== null && tab !== null;
}

/** True only inside the shell and only for the active tab. */
export function useTabActive() {
  return useContext(TabContext)?.active ?? false;
}

/** Renders into the shell's inspector, but only while this tab is the active one (the inspector follows the active tab;
 *  hidden keep-alive tabs render nothing there). */
export function InspectorPortal({ children }: { children: ReactNode }) {
  const shell = useContext(ShellContext);
  const tab = useContext(TabContext);
  return shell?.inspector && tab?.active ? createPortal(children, shell.inspector) : null;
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
