"use client";

import { useEffect, useState, type ReactNode } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { activateTab, closeTab, openTab, restore, serialize, tabFromUrl, tabsStorageKey, WELCOME_HREF, type TabState } from "../../lib/tabs";
import { EditorArea } from "./EditorArea";
import { MenuBar } from "./MenuBar";
import { Splitter } from "./Splitter";
import styles from "./shell.module.css";

type Layout = { side: number; sideOpen: boolean; bottom: number; bottomOpen: boolean };
const NARROW = "(max-width: 900px)";
const layoutKey = (userId: string) => `va.layout.${userId}`;

function loadLayout(userId: string): Layout {
  const d: Layout = { side: 240, sideOpen: true, bottom: 160, bottomOpen: false };
  try {
    const o = JSON.parse(localStorage.getItem(layoutKey(userId)) ?? "") as Partial<Layout>;
    return {
      side: typeof o.side === "number" ? o.side : d.side,
      sideOpen: typeof o.sideOpen === "boolean" ? o.sideOpen : d.sideOpen,
      bottom: typeof o.bottom === "number" ? o.bottom : d.bottom,
      bottomOpen: typeof o.bottomOpen === "boolean" ? o.bottomOpen : d.bottomOpen,
    };
  } catch {
    return d;
  }
}

// The URL names the active tab (back button, refresh and deep links work); the open-tab list and layout live in localStorage per user.
export function Shell({ userId, inspector }: { userId: string; inspector?: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const [tabs, setTabs] = useState<TabState>(() => restore(localStorage.getItem(tabsStorageKey(userId))));
  const [layout, setLayout] = useState<Layout>(() => {
    const l = loadLayout(userId);
    return window.matchMedia(NARROW).matches ? { ...l, sideOpen: false } : l; // the drawer starts closed on narrow screens
  });
  const [welcomeKey, setWelcomeKey] = useState(""); // a new query on /app (e.g. ?deleted=1) remounts the dashboard so it re-reads it
  const patch = (p: Partial<Layout>) => setLayout((l) => ({ ...l, ...p }));

  useEffect(() => {
    const tab = tabFromUrl(pathname, search);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the URL is the source of the active tab
    if (tab) setTabs((s) => openTab(s, tab));
    if (tab?.kind === "welcome") setWelcomeKey(search);
  }, [pathname, search]);
  useEffect(() => localStorage.setItem(tabsStorageKey(userId), serialize(tabs)), [tabs, userId]);
  useEffect(() => localStorage.setItem(layoutKey(userId), JSON.stringify(layout)), [layout, userId]);

  const go = (s: TabState) => router.push(s.tabs.find((t) => t.key === s.active)?.href ?? WELCOME_HREF);
  const select = (key: string) => {
    const next = activateTab(tabs, key);
    setTabs(next);
    go(next);
  };
  const close = (key: string) => {
    const next = closeTab(tabs, key);
    setTabs(next);
    if (tabs.active === key) go(next);
  };

  return (
    <div className={styles.shell}>
      <MenuBar onToggleSide={() => patch({ sideOpen: !layout.sideOpen })} onTogglePanel={() => patch({ bottomOpen: !layout.bottomOpen })} />
      <nav aria-label="Activity bar" className={styles.activity}>
        <button type="button" aria-expanded={layout.sideOpen} aria-controls="shell-side" onClick={() => patch({ sideOpen: !layout.sideOpen })}>
          Explorer
        </button>
      </nav>
      {layout.sideOpen && (
        <aside id="shell-side" aria-label="Explorer" className={styles.side} style={{ width: layout.side }}>
          <p>Projects will be listed here.</p>
          <Splitter label="Resize sidebar" value={layout.side} min={160} max={480} onChange={(side) => patch({ side })} />
        </aside>
      )}
      <EditorArea state={tabs} welcomeKey={welcomeKey} onSelect={select} onClose={close} />
      {inspector && (
        <aside aria-label="Inspector" className={styles.inspector}>
          {inspector}
        </aside>
      )}
      {layout.bottomOpen && (
        <section aria-label="Panel" className={styles.bottom} style={{ height: layout.bottom }}>
          <Splitter label="Resize panel" orientation="horizontal" sign={-1} value={layout.bottom} min={80} max={480} onChange={(bottom) => patch({ bottom })} />
        </section>
      )}
      <footer className={styles.status}>Ready</footer>
    </div>
  );
}
