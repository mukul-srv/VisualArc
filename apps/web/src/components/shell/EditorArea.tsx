"use client";

import { useEffect, useRef, useState, type DragEvent, type KeyboardEvent } from "react";
import { flushSync } from "react-dom";
import { ModelViewer } from "../ModelViewer";
import { Dashboard } from "../Dashboard";
import { ProfileForm } from "../ProfileForm";
import { ProjectView } from "../ProjectView";
import { UploadFlow } from "../UploadFlow";
import { TabContext } from "./slots";
import { PlanTab } from "./PlanTab";
import type { Crumb } from "../../lib/crumbs";
import { hrefs, neighbour, reorder, SECTIONS, setPinned, tabFromUrl, type Section, type Tab, type TabState } from "../../lib/tabs";
import styles from "./shell.module.css";

const tabId = (key: string) => `tab-${key}`;
const panelId = (key: string) => `panel-${key}`;
const DRAG_TYPE = "application/x-va-tab"; // our own type, so dropped files or text are left alone

export type TabActions = {
  open: (href: string) => void;
  close: (key: string) => void; // closes without asking (the caller has already confirmed or nothing is unsaved)
  closeProject: (id: string) => void;
  unsavedPlans: (projectId: string) => number; // plan tabs of the project holding unsaved edits
  setDirty: (key: string, dirty: boolean) => void;
};

function Body({ tab, active, welcomeKey, actions, focusTabOf }: { tab: Tab; active: boolean; welcomeKey: string; actions: TabActions; focusTabOf: (href: string) => void }) {
  const u = new URL(tab.href, "http://shell.local");
  const parts = u.pathname.split("/").map(decodeURIComponent); // ["", "app", "projects", id, "plan", floor] | ["", "app", "models", gid]
  const id = parts[3] ?? "";
  switch (tab.kind) {
    case "welcome":
      return (
        <Dashboard
          key={welcomeKey}
          onSaved={(gid, pid) => {
            focusTabOf(hrefs.project(pid));
            actions.close(`model:gen:${gid}`);
            actions.open(hrefs.project(pid));
          }}
        />
      );
    case "profile":
      return <ProfileForm />;
    case "project": {
      const s = u.searchParams.get("section") as Section | null;
      const nav = {
        openPlan: (f: string) => actions.open(hrefs.plan(id, f)),
        openModel: (f?: string) => actions.open(hrefs.model(id, f)),
        deleted: () => actions.closeProject(id),
        unsavedPlans: () => actions.unsavedPlans(id),
      };
      return <ProjectView key={id} id={id} section={s && SECTIONS.includes(s) ? s : undefined} nav={nav} />;
    }
    case "plan":
      return <PlanTab projectId={id} floorId={parts[5] ?? ""} onDirtyChange={(d) => actions.setDirty(tab.key, d)} onClose={() => actions.close(tab.key)} />;
    case "model": {
      const gen = parts[2] === "models";
      const params = { project: gen ? null : id, floor: u.searchParams.get("floor"), version: u.searchParams.get("version"), generation: gen ? parts[3] : null, model: null, share: null };
      return <ModelViewer embedded active={active} params={params} />;
    }
    case "new":
      return (
        <UploadFlow
          shell={{
            project: u.searchParams.get("project"),
            openModel: (m) => {
              const href = "generation" in m ? hrefs.generation(m.generation) : hrefs.model(m.project, m.floor);
              focusTabOf(href);
              actions.close(tab.key);
              actions.open(href);
            },
          }}
        />
      );
  }
}

// Keep-alive: a tab mounts the first time it is shown and then stays mounted (hidden when inactive), so edits, forms and scenes
// survive tab switches. Tabs restored from a previous visit mount only when first opened, so no hidden 3D scenes are created.
export function EditorArea({ state, dirty, welcomeKey, actions, onSelect, onClose, onChange, crumbs }: { state: TabState; dirty: ReadonlySet<string>; welcomeKey: string; actions: TabActions; onSelect: (key: string) => void; onClose: (key: string) => void; onChange: (change: (s: TabState) => TabState) => void; crumbs: Crumb[] | null }) {
  const [seen, setSeen] = useState<ReadonlySet<string>>(new Set());
  if (state.active && !seen.has(state.active)) setSeen(new Set(seen).add(state.active));
  // after a save or an upload the focused button is gone: put keyboard focus on the tab it led to once that is active
  const focusNext = useRef<string | null>(null);
  useEffect(() => {
    if (!state.active || focusNext.current !== state.active) return;
    focusNext.current = null;
    document.getElementById(tabId(state.active))?.focus();
  }, [state.active]);
  const focusTabOf = (href: string) => {
    const u = new URL(href, "http://shell.local");
    focusNext.current = tabFromUrl(u.pathname, u.search)?.key ?? null;
  };
  const move = (key: string, toIndex: number) => onChange((s) => reorder(s, key, toIndex));
  // tab i and its × (or unpin) button are separate elements in one grid cell: both accept the drop
  const dropTarget = (i: number) => ({
    onDragOver: (e: DragEvent) => {
      if (e.dataTransfer.types.includes(DRAG_TYPE)) e.preventDefault();
    },
    onDrop: (e: DragEvent) => {
      const key = e.dataTransfer.getData(DRAG_TYPE);
      if (!key) return;
      e.preventDefault();
      move(key, i);
    },
  });
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.altKey && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
      e.preventDefault(); // also keeps the browser from going back/forward
      const key = state.tabs.find((t) => tabId(t.key) === (e.target as HTMLElement).id)?.key;
      if (!key) return;
      const i = state.tabs.findIndex((t) => t.key === key);
      flushSync(() => move(key, i + (e.key === "ArrowLeft" ? -1 : 1)));
      document.getElementById(tabId(key))?.focus(); // moving the DOM node drops focus
      return;
    }
    const to = ({ ArrowLeft: "prev", ArrowRight: "next", Home: "first", End: "last" } as const)[e.key as "ArrowLeft"];
    if (!to || !state.active) return;
    e.preventDefault();
    const key = neighbour(state, state.active, to);
    onSelect(key);
    document.getElementById(tabId(key))?.focus();
  };
  return (
    <div className={styles.editor}>
      <div className={styles.strip}>
        <div role="tablist" aria-label="Open tabs" className={styles.tabs} onKeyDown={onKeyDown}>
          {state.tabs.map((t, i) => (
            <button key={t.key} type="button" role="tab" style={{ gridColumn: i + 1, gridRow: 1, paddingRight: 28 }} id={tabId(t.key)} tabIndex={t.key === state.active ? 0 : -1} aria-selected={t.key === state.active} aria-controls={panelId(t.key)}
              aria-label={dirty.has(t.key) ? `${t.title} (unsaved changes)` : undefined} title={t.pinned ? "Pinned" : undefined} aria-keyshortcuts="Alt+ArrowLeft Alt+ArrowRight" onClick={() => onSelect(t.key)}
              draggable onDragStart={(e) => e.dataTransfer.setData(DRAG_TYPE, t.key)} {...dropTarget(i)}>
              {t.title}
              {dirty.has(t.key) && <span aria-hidden="true"> ●</span>}
            </button>
          ))}
        </div>
        {/* a tablist may only hold tabs, so the close buttons sit beside it; a pinned tab gets unpin there instead */}
        <div role="group" aria-label="Close tabs" className={styles.tabs}>
          {state.tabs.map((t, i) => (
            <button key={t.key} type="button" style={{ gridColumn: i + 1, gridRow: 1, justifySelf: "end", zIndex: 1 }} aria-label={`${t.pinned ? "Unpin" : "Close"} ${t.title}`}
              title={t.pinned ? "Unpin" : "Close"} onClick={() => (t.pinned ? onChange((s) => setPinned(s, t.key, false)) : onClose(t.key))} {...dropTarget(i)}>
              {t.pinned ? "\u26b2" : "\u00d7"}
            </button>
          ))}
        </div>
      </div>
      {crumbs && (
        <nav aria-label="Breadcrumb" className={styles.crumbs}>
          <ol>
            {crumbs.map(({ label, href }, i) => (
              <li key={i} aria-current={i === crumbs.length - 1 ? "page" : undefined}>
                {href ? <button type="button" onClick={() => actions.open(href)}>{label}</button> : <span>{label}</span>}
              </li>
            ))}
          </ol>
        </nav>
      )}
      {/* panels keep one order whatever the tab order: moving a live panel in the DOM would reset its scroll positions */}
      {[...state.tabs].sort((a, b) => a.key.localeCompare(b.key)).map((t) => (
        <div key={t.key} role="tabpanel" id={panelId(t.key)} aria-labelledby={tabId(t.key)} hidden={t.key !== state.active} className={styles.panel}>
          {(seen.has(t.key) || t.key === state.active) && (
            <TabContext.Provider value={{ key: t.key, active: t.key === state.active }}>
              <Body tab={t} active={t.key === state.active} welcomeKey={welcomeKey} actions={actions} focusTabOf={focusTabOf} />
            </TabContext.Provider>
          )}
        </div>
      ))}
    </div>
  );
}
