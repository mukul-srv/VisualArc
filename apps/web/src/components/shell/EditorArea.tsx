"use client";

import { useEffect, useRef, useState, type DragEvent, type KeyboardEvent } from "react";
import { flushSync } from "react-dom";
import dynamic from "next/dynamic";
import { Dashboard } from "../Dashboard";
import { ProfileForm } from "../ProfileForm";
import { ProjectView } from "../ProjectView";
import { UploadFlow } from "../UploadFlow";
import { TabContext } from "./slots";
import { clamp } from "../../lib/site";
import { Splitter } from "./Splitter";
import { groupOf, groupTabs, stepTab, type Group, type Split } from "../../lib/panes";
import { KeysSettings } from "./KeysSettings";
import type { Overrides } from "../../lib/keys";
import { PlanTab } from "./PlanTab";
import type { Crumb } from "../../lib/crumbs";
import { hrefs, neighbour, SECTIONS, setPinned, tabFromUrl, type Section, type Tab, type TabState } from "../../lib/tabs";
import styles from "./shell.module.css";
import Icon from "../Icon";

// three.js loads with the first 3D tab, not with the workspace
const ModelViewer = dynamic(() => import("../ModelViewer").then((m) => m.ModelViewer), { ssr: false, loading: () => <p data-loading role="status">Loading the viewer…</p> });

const tabId = (key: string) => `tab-${key}`;
const panelId = (key: string) => `panel-${key}`;
const DRAG_TYPE = "application/x-va-tab"; // our own type, so dropped files or text are left alone

export type TabActions = {
  open: (href: string) => void;
  close: (key: string) => void; // closes without asking (the caller has already confirmed or nothing is unsaved)
  closeProject: (id: string) => void;
  unsavedPlans: (projectId: string) => number; // plan tabs of the project holding unsaved edits
  setDirty: (key: string, dirty: boolean) => void;
  keys: Overrides;
  setKeys: (o: Overrides) => void;
};

function Body({ tab, active, focused, welcomeKey, actions, focusTabOf }: { tab: Tab; active: boolean; focused: boolean; welcomeKey: string; actions: TabActions; focusTabOf: (href: string) => void }) {
  const u = new URL(tab.href, "http://shell.local") /* NOSONAR S5332: base for URL parsing only, never fetched */;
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
    case "keys":
      return <KeysSettings overrides={actions.keys} onChange={actions.setKeys} />;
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
      return <ModelViewer embedded active={active} focused={focused} params={params} onClose={() => actions.close(tab.key)} />;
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
// Split: every panel stays a child of the one grid and only changes column, so splitting or moving a tab never remounts it.
export function EditorArea({ state, dirty, welcomeKey, actions, onSelect, onClose, onChange, crumbs, split, onFocusPane, onDropTab, onResize }: { state: TabState; dirty: ReadonlySet<string>; welcomeKey: string; actions: TabActions; onSelect: (key: string) => void; onClose: (key: string) => void; onChange: (change: (s: TabState) => TabState) => void; crumbs: Crumb[] | null; split: Split | null; onFocusPane: (key: string) => void; onDropTab: (key: string, onto: string) => void; onResize: (size: number) => void }) {
  const [seen, setSeen] = useState<ReadonlySet<string>>(new Set());
  const shown = [state.active, split?.other].filter((k): k is string => !!k); // the focused tab, then the other group's
  if (shown.some((k) => !seen.has(k))) setSeen(new Set([...seen, ...shown]));
  const [width, setWidth] = useState(0); // of the whole editor, for the splitter
  const root = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = root.current!;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const maxLeft = Math.max(200, width - 206);
  const left = clamp(split?.size ?? Math.round(width / 2), 200, maxLeft);
  const column = (key: string) => (split && groupOf(split, key) ? 3 : 1);
  // after a save or an upload the focused button is gone: put keyboard focus on the tab it led to once that is active
  const focusNext = useRef<string | null>(null);
  useEffect(() => {
    if (!state.active || focusNext.current !== state.active) return;
    focusNext.current = null;
    document.getElementById(tabId(state.active))?.focus();
  }, [state.active]);
  const focusTabOf = (href: string) => {
    const u = new URL(href, "http://shell.local") /* NOSONAR S5332: base for URL parsing only, never fetched */;
    focusNext.current = tabFromUrl(u.pathname, u.search)?.key ?? null;
  };
  // tab i and its × (or unpin) button are separate elements in one grid cell: both accept the drop
  const [over, setOver] = useState<string | null>(null);
  const dropTarget = (onto: string) => ({
    onDragOver: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes(DRAG_TYPE)) return;
      e.preventDefault();
      setOver(onto);
    },
    onDragLeave: () => setOver(null),
    onDragEnd: (e: DragEvent) => {
      setOver(null);
      delete (e.currentTarget as HTMLElement).dataset.dragging;
    },
    "data-drop": over === onto || undefined,
    onDrop: (e: DragEvent) => {
      setOver(null);
      const key = e.dataTransfer.getData(DRAG_TYPE);
      if (!key) return;
      e.preventDefault();
      onDropTab(key, onto);
    },
  });
  // keys work on the strip they are pressed in: its tabs, from its shown tab
  const onKeyDown = (g: Group) => (e: KeyboardEvent) => {
    const mates = groupTabs(state.tabs, split, g);
    const current = mates.find((t) => shown.includes(t.key))?.key;
    if (e.altKey && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
      e.preventDefault(); // also keeps the browser from going back/forward
      const key = state.tabs.find((t) => tabId(t.key) === (e.target as HTMLElement).id)?.key;
      if (!key) return;
      flushSync(() => onChange((s) => stepTab(s, split, key, e.key === "ArrowLeft" ? -1 : 1)));
      document.getElementById(tabId(key))?.focus(); // moving the DOM node drops focus
      return;
    }
    const to = ({ ArrowLeft: "prev", ArrowRight: "next", Home: "first", End: "last" } as const)[e.key as "ArrowLeft"];
    if (!to || !current) return;
    e.preventDefault();
    const key = neighbour({ tabs: mates, active: current }, current, to);
    onSelect(key);
    document.getElementById(tabId(key))?.focus();
  };
  const strip = (g: Group) => {
    const mates = groupTabs(state.tabs, split, g);
    const name = split ? (g ? "Right group" : "Left group") : null;
    return (
      <div key={g} className={styles.strip} style={{ gridColumn: g ? 3 : 1 }} data-focused={split ? groupOf(split, state.active) === g : undefined}>
        <div role="tablist" tabIndex={-1} aria-label={name ? `${name} tabs` : "Open tabs"} className={styles.tabs} onKeyDown={onKeyDown(g)}>
          {mates.map((t, i) => (
            <button key={t.key} type="button" role="tab" style={{ gridColumn: i + 1, gridRow: 1, paddingRight: 28 }} id={tabId(t.key)} tabIndex={shown.includes(t.key) ? 0 : -1} aria-selected={shown.includes(t.key)} aria-controls={panelId(t.key)}
              aria-label={dirty.has(t.key) ? `${t.title} (unsaved changes)` : undefined} title={t.pinned ? "Pinned" : undefined} aria-keyshortcuts="Alt+ArrowLeft Alt+ArrowRight" onClick={() => onSelect(t.key)}
              draggable onDragStart={(e) => { e.dataTransfer.setData(DRAG_TYPE, t.key); e.currentTarget.dataset.dragging = ""; }} {...dropTarget(t.key)}>
              {t.title}
              {dirty.has(t.key) && <span aria-hidden="true" className={styles.dirty} />}
            </button>
          ))}
        </div>
        {mates.some((t) => t.key === over) && <span role="status" className="sr-only">Move before {mates.find((t) => t.key === over)?.title}</span>}
        {/* a tablist may only hold tabs, so the close buttons sit beside it; a pinned tab gets unpin there instead */}
        <div role="group" aria-label={name ? `Close ${name.toLowerCase()} tabs` : "Close tabs"} className={styles.tabs}>
          {mates.map((t, i) => (
            <button key={t.key} type="button" data-variant="ghost" data-close style={{ gridColumn: i + 1, gridRow: 1, justifySelf: "end", zIndex: 1 }} aria-label={`${t.pinned ? "Unpin" : "Close"} ${t.title}`}
              title={t.pinned ? "Unpin" : "Close"} onClick={() => (t.pinned ? onChange((s) => setPinned(s, t.key, false)) : onClose(t.key))} {...dropTarget(t.key)}>
              <Icon name={t.pinned ? "unpin" : "close"} />
            </button>
          ))}
        </div>
      </div>
    );
  };
  return (
    <main ref={root} className={styles.editor} style={split ? { gridTemplateColumns: `minmax(0, ${left}px) 6px minmax(0, 1fr)` } : undefined}>
      {strip(0)}
      {split && strip(1)}
      {split && (
        <div className={styles.divider}>
          <Splitter label="Resize editor groups" value={left} min={200} max={maxLeft} onChange={onResize} />
        </div>
      )}
      {crumbs && (
        <nav aria-label="Breadcrumb" className={styles.crumbs}>
          <ol>
            {crumbs.map(({ label, href }, i) => (
              <li key={i} aria-current={i === crumbs.length - 1 ? "page" : undefined}>
                {href ? <button type="button" data-variant="ghost" data-size="s" onClick={() => actions.open(href)}>{label}</button> : <span>{label}</span>}
              </li>
            ))}
          </ol>
        </nav>
      )}
      {/* panels keep one order whatever the tab order: moving a live panel in the DOM would reset its scroll positions */}
      {[...state.tabs].sort((a, b) => a.key.localeCompare(b.key)).map((t) => {
        const active = shown.includes(t.key);
        const focused = t.key === state.active;
        // clicking or tabbing into the other group's panel gives that group focus
        const take = active && !focused ? () => onFocusPane(t.key) : undefined;
        return (
          <div key={t.key} role="tabpanel" id={panelId(t.key)} aria-labelledby={tabId(t.key)} hidden={!active} className={styles.panel} style={{ gridColumn: column(t.key) }}
            onPointerDownCapture={take} onFocusCapture={take}>
            {(seen.has(t.key) || active) && (
              <TabContext.Provider value={{ key: t.key, active, focused }}>
                <Body tab={t} active={active} focused={focused} welcomeKey={welcomeKey} actions={actions} focusTabOf={focusTabOf} />
              </TabContext.Provider>
            )}
          </div>
        );
      })}
    </main>
  );
}
