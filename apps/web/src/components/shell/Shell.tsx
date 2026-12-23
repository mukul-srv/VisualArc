"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { SaveModelDialog } from "./SaveModelDialog";
import { change, closeInGroup, dropTab, openToSide, promoteGeneration, sideHref, layoutKey, loadWorkspace, type Workspace } from "../../lib/panes";
import { activateTab, closeKeepingWelcome, hrefs, keysOfProject, openTab, projectOfTab, retitle, serialize, tabFromUrl, tabsStorageKey, WELCOME_HREF, withoutMissing, type TabState } from "../../lib/tabs";
import type { Issue } from "../../lib/api";
import type { Crumb } from "../../lib/crumbs";
import type { Anchor } from "../../lib/comments";
import type { Panel } from "../../lib/selection";
import { clearCanonical } from "../../lib/canonical";
import { claimJobs, useJobs } from "../../lib/job-store";
import { logout } from "../../lib/auth";
import { applyTheme, nextTheme, storedTheme } from "../../lib/theme";
import { commandForKey, type CmdCtx } from "../../lib/commands";
import { emitEditCommand, emitProjectsChanged, onOpenInspector, onProjectsChanged, onShare } from "../../lib/shell-events";
import { applyOverrides, cleanOverrides, keysKey, mergeOverrides, type Overrides } from "../../lib/keys";
import { freshLayouts, loadLayouts, layoutsKey, pruneWorkspace, putLayout, type SavedLayout } from "../../lib/layouts";
import { listProjects } from "../../lib/projects";
import { ShareDialog } from "../ShareDialog";
import { LayoutDialog } from "./LayoutDialog";
import { createSearchIndex } from "../../lib/search";
import { fresh, loadStars, loadVisits, recentKey, save, starsKey, toggleStar, visit } from "../../lib/stars";
import { ConfirmDialog } from "../ConfirmDialog";
import { BottomPanel, jobStatus, type PanelTab } from "./BottomPanel";
import { JobToasts } from "./JobToasts";
import { CommandPalette } from "./CommandPalette";
import { Mascot } from "./Mascot";
import { EditorArea } from "./EditorArea";
import { Explorer } from "./Explorer";
import { Inspector, inspectorTabOf, type InspectorTab } from "./Inspector";
import { MenuBar } from "./MenuBar";
import { ShellContext, type ShellSlots } from "./slots";
import { Splitter } from "./Splitter";
import { LegalLinks } from "../LegalLinks";
import styles from "./shell.module.css";
import Icon from "../Icon";
import { useExit } from "../../lib/use-exit";

type Layout = { side: number; sideOpen: boolean; bottom: number; bottomOpen: boolean; inspectorOpen: boolean; inspectorTab: InspectorTab };
const NARROW = "(max-width: 900px)";
const NO_ISSUES: Issue[] = [];
const watchNarrow = (cb: () => void) => {
  const m = window.matchMedia(NARROW);
  m.addEventListener("change", cb);
  return () => m.removeEventListener("change", cb);
};

function loadLayout(userId: string): Layout {
  try {
    return parseLayout(JSON.parse(localStorage.getItem(layoutKey(userId)) ?? ""));
  } catch {
    return parseLayout(null);
  }
}

function loadKeys(userId: string) {
  try {
    return cleanOverrides(JSON.parse(localStorage.getItem(keysKey(userId)) ?? "{}"));
  } catch {
    return {};
  }
}

/** Tolerant: for the saved workspace and for named layouts. */
function parseLayout(raw: unknown): Layout {
  const d: Layout = { side: 240, sideOpen: true, bottom: 160, bottomOpen: false, inspectorOpen: true, inspectorTab: "Properties" };
  const o = (raw ?? {}) as Partial<Layout>;
  return {
      side: typeof o.side === "number" ? o.side : d.side,
      sideOpen: typeof o.sideOpen === "boolean" ? o.sideOpen : d.sideOpen,
      bottom: typeof o.bottom === "number" ? o.bottom : d.bottom,
      bottomOpen: typeof o.bottomOpen === "boolean" ? o.bottomOpen : d.bottomOpen,
      inspectorOpen: typeof o.inspectorOpen === "boolean" ? o.inspectorOpen : d.inspectorOpen,
      inspectorTab: inspectorTabOf(o.inspectorTab),
  };
}

/** The set with `key` added or removed; the same set when nothing changes (no re-render). */
const withKey = (s: ReadonlySet<string>, key: string, on: boolean) => (s.has(key) === on ? s : new Set(on ? [...s, key] : [...s].filter((k) => k !== key)));

// The URL names the focused group's active tab (back button, refresh and deep links work); the open-tab list, the layout and
// the second group live in localStorage per user.
export function Shell({ userId, userName }: { userId: string; userName: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const [ws, setWs] = useState<Workspace>(() => loadWorkspace(userId));
  const { tabs } = ws;
  const setTabs = useCallback((f: (s: TabState) => TabState) => setWs((w) => change(w, f)), []);
  const narrow = useSyncExternalStore(watchNarrow, () => window.matchMedia(NARROW).matches);
  const split = narrow ? null : ws.split; // a narrow screen shows one group; the saved split returns when it widens
  const [layout, setLayout] = useState<Layout>(() => {
    const l = loadLayout(userId);
    return window.matchMedia(NARROW).matches ? { ...l, sideOpen: false, inspectorOpen: false } : l; // the drawers start closed on narrow screens
  });
  const [welcomeKey, setWelcomeKey] = useState(""); // a new query on /app (e.g. ?deleted=1) remounts the dashboard so it re-reads it
  const [dirty, setDirtyKeys] = useState<ReadonlySet<string>>(new Set()); // tabs holding unsaved edits
  const [confirmClose, setConfirmClose] = useState<string | null>(null);
  const [inspectorEl, setInspectorEl] = useState<HTMLElement | null>(null);
  const [provenanceEl, setProvenanceEl] = useState<HTMLElement | null>(null);
  const [issuesByTab, setIssuesByTab] = useState<Record<string, Issue[]>>({});
  const [crumbsByTab, setCrumbsByTab] = useState<Record<string, Crumb[]>>({});
  const [anchorByTab, setAnchorByTab] = useState<Record<string, Anchor>>({});
  const [elementByTab, setElementByTab] = useState<Record<string, Panel>>({});
  const jobs = useJobs();
  useLayoutEffect(() => {
    clearCanonical();
    return claimJobs(userId);
  }, [userId]); // before paint: never show another user's jobs
  const [panelTab, setPanelTab] = useState<PanelTab>("Issues");
  const setIssues = useCallback((key: string, issues: Issue[] | null) => setIssuesByTab((m) => (issues ? { ...m, [key]: issues } : key in m ? Object.fromEntries(Object.entries(m).filter(([k]) => k !== key)) : m)), []);
  const setTitle = useCallback((key: string, title: string) => setTabs((s) => retitle(s, key, title)), [setTabs]);
  const setCrumbs = useCallback((key: string, crumbs: Crumb[] | null) => setCrumbsByTab((m) => (crumbs ? { ...m, [key]: crumbs } : key in m ? Object.fromEntries(Object.entries(m).filter(([k]) => k !== key)) : m)), []);
  const setAnchor = useCallback((key: string, anchor: Anchor | null) => setAnchorByTab((m) => (anchor ? { ...m, [key]: anchor } : key in m ? Object.fromEntries(Object.entries(m).filter(([k]) => k !== key)) : m)), []);
  const setElement = useCallback((key: string, element: Panel | null) => setElementByTab((m) => (element ? { ...m, [key]: element } : key in m ? Object.fromEntries(Object.entries(m).filter(([k]) => k !== key)) : m)), []);
  const [missingTabs, setMissingTabs] = useState<ReadonlySet<string>>(new Set());
  const markMissing = useCallback((key: string, gone: boolean) => setMissingTabs((m) => (m.has(key) === gone ? m : new Set(gone ? [...m, key] : [...m].filter((k) => k !== key)))), []);
  const [saving, setSaving] = useState<string | null>(null); // generation being saved as a project
  const slots = useMemo<ShellSlots>(() => ({ inspector: inspectorEl, provenance: provenanceEl, setIssues, setTitle, setCrumbs, setAnchor, setElement, saveModel: setSaving, markMissing }), [inspectorEl, provenanceEl, setIssues, markMissing, setTitle, setCrumbs, setAnchor, setElement]);
  const patch = (p: Partial<Layout>) => setLayout((l) => ({ ...l, ...p }));

  useEffect(() => {
    const tab = tabFromUrl(pathname, search);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the URL is the source of the active tab
    if (tab) setTabs((s) => openTab(s, tab));
    if (tab?.kind === "welcome") setWelcomeKey(search);
  }, [pathname, search, setTabs]);
  useEffect(() => {
    try {
      localStorage.setItem(tabsStorageKey(userId), serialize(withoutMissing(tabs, missingTabs)));
    } catch {
      /* full or blocked: the tabs last until the page closes */
    }
  }, [tabs, userId, missingTabs]);
  useEffect(() => void save(layoutKey(userId), { ...layout, split: ws.split }), [layout, ws.split, userId]);

  useEffect(() => {
    if (dirty.size === 0) return;
    const guard = (e: BeforeUnloadEvent) => e.preventDefault(); // the browser shows its own "leave site?" prompt
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, [dirty]);

  const go = (s: TabState) => router.push(s.tabs.find((t) => t.key === s.active)?.href ?? WELCOME_HREF);
  const select = (key: string) => {
    setTabs((s) => activateTab(s, key));
    go(activateTab(tabs, key));
  };
  // focus moving between the two groups: the URL follows, without a history entry per click
  const focusPane = (key: string) => {
    const t = tabs.tabs.find((x) => x.key === key);
    if (!t || tabs.active === key) return;
    setTabs((s) => activateTab(s, key));
    router.replace(t.href, { scroll: false });
  };
  const apply = (f: (w: Workspace) => Workspace) => {
    const next = f(ws);
    setWs(f);
    if (next.tabs.active !== tabs.active) go(next.tabs);
  };
  // Callers can be stale (an upload finishing minutes later closes its tab): update from the latest state, never from a captured copy.
  const latest = useRef({ ws, narrow, dirty });
  useEffect(() => {
    latest.current = { ws, narrow, dirty };
  });
  const close = (key: string) => {
    const { ws: cur, narrow: one } = latest.current;
    const next = one ? change(cur, (s) => closeKeepingWelcome(s, key)) : closeInGroup(cur, key);
    latest.current = { ...latest.current, ws: next }; // synchronously, so a second close before the next render builds on this one
    setWs(next);
    setDirtyKeys((d) => withKey(d, key, false));
    if (cur.tabs.active === key) go(next.tabs);
  };
  const requestClose = (key: string) => (dirty.has(key) ? setConfirmClose(key) : close(key));
  const [keys, setKeyState] = useState(() => loadKeys(userId));
  const setKeys = (wanted: Overrides) => {
    const next = mergeOverrides(fresh(keysKey(userId), keys, () => loadKeys(userId)), keys, wanted);
    setKeyState(next);
    persist(keysKey(userId), next, "shortcuts");
  };
  const commands = useMemo(() => applyOverrides(keys), [keys]);
  const [layouts, setLayouts] = useState(() => loadLayouts(userId));
  const changeLayouts = (f: (list: SavedLayout[]) => SavedLayout[]) => {
    const next = f(freshLayouts(userId, layouts));
    setLayouts(next);
    persist(layoutsKey(userId), next, "layouts");
  };
  const openLayouts = (mode: "save" | "load") => {
    setLayouts((list) => freshLayouts(userId, list));
    setLayoutDialog(mode);
  };
  const [sharing, setSharing] = useState<string | null>(null); // project whose share dialog is open
  useEffect(() => onShare(setSharing), []);
  useEffect(() => onOpenInspector(() => setLayout((l) => ({ ...l, inspectorOpen: true }))), []);
  const [owned, setOwned] = useState<Set<string>>(new Set()); // ids of the user's own projects (they alone share)
  useEffect(() => {
    const load = () => void listProjects().then((r) => r.ok && setOwned(new Set(r.items.filter((p) => (p.role ?? "owner") === "owner").map((p) => p.id))));
    load();
    return onProjectsChanged(load);
  }, []);
  const [layoutDialog, setLayoutDialog] = useState<"save" | "load" | null>(null);
  const layoutRun = useRef(0); // closing the dialog drops a load still waiting for the project list
  const [pending, setPending] = useState<{ view: unknown; workspace: Workspace; note: string | null } | null>(null); // a load that would lose unsaved edits
  const closeLayouts = () => {
    layoutRun.current++;
    setLayoutDialog(null);
  };
  const lostBy = (w: Workspace, unsaved: ReadonlySet<string>) => [...unsaved].filter((k) => !w.tabs.tabs.some((t) => t.key === k));
  const applyLayout = ({ view, workspace, note }: NonNullable<typeof pending>) => {
    const l = parseLayout(view);
    setLayout(latest.current.narrow ? { ...l, sideOpen: false, inspectorOpen: false } : l);
    setWs(workspace);
    setDirtyKeys((d) => new Set([...d].filter((k) => workspace.tabs.tabs.some((t) => t.key === k))));
    setNotice(note);
    setPending(null);
    go(workspace.tabs);
  };
  const loadSaved = async (saved: SavedLayout) => {
    const run = ++layoutRun.current;
    const r = await listProjects();
    if (run !== layoutRun.current) return;
    const { workspace, dropped } = pruneWorkspace(saved.workspace, r.ok ? new Set(r.items.map((p) => p.id)) : null);
    const note = !r.ok
      ? `Layout loaded; could not check which projects still exist (${r.message})`
      : dropped ? `Layout loaded without ${dropped} tab${dropped === 1 ? "" : "s"} of projects no longer available` : null;
    const next = { view: saved.view, workspace, note };
    setLayoutDialog(null);
    if (lostBy(workspace, latest.current.dirty).length) setPending(next);
    else applyLayout(next);
  };
  const actions = {
    keys,
    setKeys,
    open: (href: string) => router.push(href),
    close,
    // tabs of a deleted project go; the caller navigates (to Welcome)
    unsavedPlans: (id: string) => keysOfProject(tabs, id).filter((k) => dirty.has(k)).length,
    closeProject: (id: string) => setTabs((s) => keysOfProject(s, id).reduce((t, k) => closeKeepingWelcome(t, k), s)),
    setDirty: (key: string, d: boolean) => setDirtyKeys((s) => withKey(s, key, d)),
  };
  const [stars, setStars] = useState(() => loadStars(userId));
  const [visits, setVisits] = useState(() => loadVisits(userId));
  const [notice, setNotice] = useState<string | null>(null);
  useEffect(() => {
    if (!notice) return;
    const t = setTimeout(() => setNotice(null), 8000);
    return () => clearTimeout(t);
  }, [notice]);
  // written when the user changes something, never from an effect, so merely loading cannot overwrite what is stored
  const persist = (key: string, value: unknown, what: string) => {
    if (!save(key, value)) setNotice(`Could not save ${what} in this browser; the change lasts until the page closes`);
  };
  const activeProject = projectOfTab(tabs.tabs.find((t) => t.key === tabs.active));
  useEffect(() => {
    if (!activeProject) return;
    const key = recentKey(userId);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- records when a project is opened
    setVisits((v) => {
      const next = visit(fresh(key, v, () => loadVisits(userId)), activeProject, Date.now());
      save(key, next); // only an ordering hint: a refused write is not worth a notice
      return next;
    });
  }, [activeProject, userId]);
  const star = (id: string) => {
    const stored = fresh(starsKey(userId), stars, () => loadStars(userId));
    // the button showed this tab's state: do what it said, even if another tab already did
    const next = stored.includes(id) === stars.includes(id) ? toggleStar(stored, id) : stored;
    setStars(next);
    persist(starsKey(userId), next, "stars");
  };
  const [searchIndex] = useState(() => createSearchIndex());
  useEffect(() => onProjectsChanged(searchIndex.clear), [searchIndex]);
  const [paletteMode, setPaletteMode] = useState<"commands" | "search">("commands");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [paletteKey, setPaletteKey] = useState(0); // new key = fresh palette (empty query) even when re-opened from inside it
  const crumbs = (tabs.active && crumbsByTab[tabs.active]) || null;
  const side = !narrow ? sideHref(tabs.tabs.find((t) => t.key === tabs.active), crumbs?.[1]?.href) : null;
  const activeKind = tabs.tabs.find((t) => t.key === tabs.active)?.kind ?? null;
  const inspectable = activeKind === "project" || activeKind === "plan" || activeKind === "model"; // elsewhere there is nothing to inspect
  // narrow: drawers cover the editor, so both close on becoming narrow and the inspector also on every tab change
  const drawerFor = narrow ? tabs.active : null;
  const [closedFor, setClosedFor] = useState(drawerFor);
  if (closedFor !== drawerFor) {
    setClosedFor(drawerFor);
    if (drawerFor) patch({ inspectorOpen: false, ...(closedFor === null && { sideOpen: false }) });
  }
  // a project page has nothing to inspect at first: its inspector starts collapsed each time that tab is activated
  const projectTab = activeKind === "project" ? tabs.active : null;
  const [collapsedFor, setCollapsedFor] = useState(projectTab);
  if (collapsedFor !== projectTab) {
    setCollapsedFor(projectTab);
    if (projectTab) patch({ inspectorOpen: false });
  }
  const activeIssues = (tabs.active && issuesByTab[tabs.active]) || NO_ISSUES; // one source for the Issues panel and the mascot
  const showPalette = (mode: "commands" | "search") => {
    setPaletteMode(mode);
    setPaletteKey((k) => k + 1);
    setPaletteOpen(true);
  };
  const ctx: CmdCtx = {
    commands,
    saveLayout: () => openLayouts("save"),
    loadLayout: () => openLayouts("load"),
    activeKind,
    tabs,
    updateTabs: setTabs,
    split,
    narrow,
    updateWorkspace: apply,
    sideHref: side,
    openSide: () => {
      const u = side ? new URL(side, "http://shell.local") /* NOSONAR S5332: base for URL parsing only, never fetched */ : null;
      const tab = u && tabFromUrl(u.pathname, u.search);
      if (tab) apply((w) => openToSide(w, tab));
    },
    go: (href) => router.push(href),
    toggleSide: () => patch({ sideOpen: !layout.sideOpen }),
    togglePanel: () => patch({ bottomOpen: !layout.bottomOpen }),
    toggleInspector: () => patch({ inspectorOpen: !layout.inspectorOpen }),
    openPalette: () => showPalette("commands"),
    openSearch: () => showPalette("search"),
    projectId: activeProject,
    toggleStar: star,
    edit: emitEditCommand,
    canShare: !!activeProject && owned.has(activeProject),
    share: () => activeProject && setSharing(activeProject),
    cycleTheme: () => applyTheme(nextTheme(storedTheme())),
    logout: async () => {
      await logout();
      router.replace("/login");
    },
  };
  const latestCtx = useRef(ctx);
  useEffect(() => {
    latestCtx.current = ctx;
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || layoutDialog || pending) return;
      if (paletteOpen) {
        // the palette handles its own keys, but its own shortcuts must not fall through to the browser (Ctrl+K: search bar)
        const id = commandForKey(latestCtx.current.commands, latestCtx.current, e, true)?.id;
        if (id === "view.palette" || id === "view.search") e.preventDefault();
        return;
      }
      const t = e.target as HTMLElement | null;
      const typing = !!t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName));
      const cmd = commandForKey(latestCtx.current.commands, latestCtx.current, e, typing);
      if (!cmd) return;
      e.preventDefault();
      cmd.run(latestCtx.current);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [paletteOpen, layoutDialog, pending]);
  const openFromExplorer = (href: string) => {
    router.push(href);
    if (window.matchMedia(NARROW).matches) patch({ sideOpen: false }); // the drawer gets out of the way
  };

  // narrow screens: the side panels are drawers over the editor
  const drawer = useExit(layout.sideOpen, narrow ? 200 : 0);
  const sideBtn = useRef<HTMLButtonElement>(null);
  const inspectorBtn = useRef<HTMLButtonElement>(null);
  const closeDrawers = () => {
    (layout.sideOpen ? sideBtn : inspectorBtn).current?.focus();
    patch({ sideOpen: false, inspectorOpen: false });
  };
  const drawerKeys = (e: React.KeyboardEvent) => {
    if (!narrow || e.key !== "Escape" || e.defaultPrevented || (e.target as Element).closest("dialog")) return;
    e.preventDefault();
    closeDrawers();
  };

  return (
    <ShellContext.Provider value={slots}>
    <div className={styles.shell}>
      <MenuBar ctx={ctx} project={crumbs?.[0]?.label} userName={userName} />
      <nav aria-label="Activity bar" className={styles.activity}>
        <button ref={sideBtn} type="button" aria-expanded={layout.sideOpen} aria-controls="shell-side" title="Explorer" data-variant="ghost" data-on={layout.sideOpen || undefined} onClick={() => patch({ sideOpen: !layout.sideOpen })}>
          <Icon name="explorer" />
          <span className={styles.activityLabel}>Explorer</span>
        </button>
        <button ref={inspectorBtn} type="button" aria-expanded={layout.inspectorOpen} aria-controls="shell-inspector" title="Inspector" data-variant="ghost" data-on={layout.inspectorOpen || undefined} onClick={() => patch({ inspectorOpen: !layout.inspectorOpen })}>
          <Icon name="inspector" />
          <span className={styles.activityLabel}>Inspector</span>
        </button>
      </nav>
      {narrow && (layout.sideOpen || (layout.inspectorOpen && inspectable)) && <div className={styles.backdrop} aria-hidden="true" onClick={closeDrawers} />}
      {drawer.mounted && (
        <aside id="shell-side" aria-label="Explorer" className={`${styles.side} scroll-shadow`} style={{ width: layout.side }} onKeyDown={drawerKeys}
          data-closing={drawer.closing || undefined} inert={drawer.closing} aria-hidden={drawer.closing || undefined}>
          {narrow && (
            <button type="button" data-variant="icon" aria-label="Close Explorer" className={styles.drawerClose} onClick={closeDrawers}>
              <Icon name="close" />
            </button>
          )}
          <h2 className={styles.sideTitle}>Explorer</h2>
          <Explorer
            onOpen={openFromExplorer}
            stars={stars}
            visits={visits}
            onToggleStar={star}
            onSaveModel={setSaving}
            unsavedPlans={actions.unsavedPlans}
            onProjectDeleted={(id) => {
              actions.closeProject(id);
              router.push("/app?deleted=1");
            }}
          />
          <Splitter label="Resize sidebar" value={layout.side} min={160} max={480} onChange={(side) => patch({ side })} />
        </aside>
      )}
      <EditorArea state={tabs} dirty={dirty} welcomeKey={welcomeKey} actions={actions} onSelect={select} onClose={requestClose} onChange={setTabs} crumbs={crumbs}
        split={split} onFocusPane={focusPane} onDropTab={(key, onto) => apply((w) => (split ? dropTab(w, key, onto) : { ...w, tabs: dropTab({ tabs: w.tabs, split: null }, key, onto).tabs }))} onResize={(size) => setWs((w) => (w.split ? { ...w, split: { ...w.split, size } } : w))} />
      {/* always mounted so the portal target exists; the element is hidden (not removed) when closed */}
      <aside id="shell-inspector" aria-label="Inspector" className={`${styles.inspector} scroll-shadow`} hidden={!layout.inspectorOpen || !inspectable} onKeyDown={drawerKeys}>
        {narrow && (
          <button type="button" data-variant="icon" aria-label="Close inspector" className={styles.drawerClose} onClick={closeDrawers}>
            <Icon name="close" />
          </button>
        )}
        <Inspector projectId={layout.inspectorOpen && inspectable ? projectOfTab(tabs.tabs.find((t) => t.key === tabs.active)) : null} anchor={(tabs.active && anchorByTab[tabs.active]) || null} tab={layout.inspectorTab} onTab={(inspectorTab) => patch({ inspectorTab })} rootRef={setInspectorEl} provenanceRef={setProvenanceEl} />
      </aside>
      {layout.bottomOpen && (
        <section aria-label="Panel" className={styles.bottom} style={{ height: layout.bottom }}>
          <Splitter label="Resize panel" orientation="horizontal" sign={-1} value={layout.bottom} min={80} max={480} onChange={(bottom) => patch({ bottom })} />
          <BottomPanel tab={panelTab} onTab={setPanelTab} issues={activeIssues} />
        </section>
      )}
      <JobToasts
        onShow={() => {
          setPanelTab("Jobs");
          patch({ bottomOpen: true, ...(narrow ? { sideOpen: false, inspectorOpen: false } : {}) }); // drawers would hide it
          setTimeout(() => document.getElementById("bottom-tab-Jobs")?.focus()); // the pressed button is gone
        }}
      />
      <footer className={styles.status}>
        <span role="status">{jobStatus(jobs) ?? notice ?? "Ready"}</span>
        <LegalLinks newTab className={styles.legal} />
      </footer>
      {paletteOpen && <CommandPalette key={paletteKey} ctx={ctx} search={paletteMode === "search" ? searchIndex : null} onClose={() => setPaletteOpen(false)} />}
      <Mascot ctx={ctx} issues={activeIssues} element={(tabs.active && elementByTab[tabs.active]) || null} />
      {saving && (
        <SaveModelDialog generationId={saving} onClose={() => setSaving(null)}
          onSaved={(pid, name) => {
            const wasActive = latest.current.ws.tabs.active === `model:gen:${saving}`;
            setWs((w) => promoteGeneration(w, saving, pid, name));
            emitProjectsChanged();
            setSaving(null);
            if (wasActive) router.replace(hrefs.model(pid));
            setTimeout(() => document.getElementById(`tab-model:${pid}::`)?.focus()); // the opener is gone: focus the tab it became
          }} />
      )}
      {sharing && <ShareDialog key={sharing} projectId={sharing} onClose={() => setSharing(null)} />}
      {layoutDialog && (
        <LayoutDialog
          mode={layoutDialog}
          layouts={layouts}
          exists={(name) => freshLayouts(userId, layouts).some((l) => l.name === name)}
          onSave={(name) => {
            changeLayouts((list) => putLayout(list, { name, view: layout, workspace: ws }));
            closeLayouts();
          }}
          onLoad={loadSaved}
          onDelete={(name) => changeLayouts((list) => list.filter((l) => l.name !== name))}
          onClose={closeLayouts}
        />
      )}
      {pending && (
        <ConfirmDialog label="Confirm load layout" confirmLabel="Discard changes and load" onCancel={() => setPending(null)} onConfirm={() => applyLayout(pending)}>
          {lostBy(pending.workspace, dirty).map((k) => tabs.tabs.find((t) => t.key === k)?.title ?? "A tab").join(", ")}: unsaved changes. Load the layout and lose them?
        </ConfirmDialog>
      )}
      {confirmClose && (
        <ConfirmDialog label="Confirm close" confirmLabel="Discard changes and close" onCancel={() => setConfirmClose(null)} onConfirm={() => { close(confirmClose); setConfirmClose(null); }}>
          {tabs.tabs.find((t) => t.key === confirmClose)?.title ?? "This tab"} has unsaved changes. Close it and lose them?
        </ConfirmDialog>
      )}
    </div>
    </ShellContext.Provider>
  );
}
