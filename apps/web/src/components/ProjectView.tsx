"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { getProject } from "../lib/api";
import { parseManifest, sortFloors, type Manifest } from "../lib/project";
import { deleteProject, listVersions, removeFloor, renameFloor, renameProject, restoreVersion, type VersionInfo } from "../lib/projects";
import { ConfirmDialog } from "./ConfirmDialog";
import { ConventionsPanel } from "./ConventionsPanel";
import { getProjectConventions, listConventions, putProjectConventions, type ConventionsSpec, type PresetInfo } from "../lib/conventions";
import { AccessPanel } from "./AccessPanel";
import { HELP } from "../lib/help";
import { BuildingPanel } from "./BuildingPanel";
import { AddFloorDialog } from "./AddFloorDialog";
import { TraceFloorForm } from "./TraceFloorForm";
import { PlanOverlay } from "./PlanOverlay";
import { ParametersPanel } from "./ParametersPanel";
import { ProjectDetected } from "./ProjectDetected";
import { VersionList } from "./lists";
import { can, FloorList, ProjectTabs, ProjectToolbar, tabsFor, type TabId } from "./ProjectParts";
import { useTabMissing, useTabTitle } from "./shell/slots";
import { emitProjectsChanged, emitShare, onProjectsChanged } from "../lib/shell-events";
import styles from "./dashboard.module.css";

type Outcome = { ok: boolean; message?: string };

/** What the shell supplies so floors open as tabs instead of leaving the page. Without it the view behaves as a standalone page. */
export type ProjectNav = { openPlan: (floorId: string) => void; openModel: (floorId?: string) => void; deleted: () => void; unsavedPlans: () => number };

export function ProjectView({ id, section, nav }: { id: string; section?: TabId; nav: ProjectNav }) {
  const router = useRouter();
  const [manifest, setManifest] = useState<Manifest | null>(null);
  useTabTitle(manifest?.name);
  const [versions, setVersions] = useState<VersionInfo[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null); // the project itself could not be loaded
  const [notFound, setNotFound] = useState(false);
  useTabMissing(notFound);
  const [versionsFailed, setVersionsFailed] = useState(false);
  const [convFailed, setConvFailed] = useState(false);
  const [name, setName] = useState("");
  const [renaming, setRenaming] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<TabId>("floors");
  const [convOpen, setConvOpen] = useState(false); // layer conventions fold, under Floors
  const [conv, setConv] = useState<ConventionsSpec | null>(null);
  const [convInfo, setConvInfo] = useState<{ presets: PresetInfo[]; roles: string[] } | null>(null);

  const seq = useRef(0); // only the newest load may set state (an action and onProjectsChanged both reload)
  const load = useCallback(async () => {
    const mine = ++seq.current;
    const [p, v] = await Promise.all([getProject(id), listVersions(id)]);
    if (mine !== seq.current) return;
    const m = p.ok ? parseManifest(p.manifest) : null;
    setNotFound(!p.ok && p.kind === "not_found");
    if (!p.ok && p.kind === "not_found") return;
    if (!p.ok || !m) return setLoadError(p.ok ? "Malformed project." : p.message);
    setLoadError(null);
    setManifest(m);
    setName(m.name);
    setVersionsFailed(!v.ok);
    if (v.ok) setVersions(v.items);
    const [c, info] = await Promise.all([getProjectConventions(id), listConventions()]);
    if (mine !== seq.current) return;
    setConvFailed(!c.ok || !info.ok);
    if (c.ok) setConv({ preset: c.preset, mapping: c.mapping });
    if (info.ok) setConvInfo({ presets: info.presets, roles: info.roles });
  }, [id]);
  useEffect(() => {
    queueMicrotask(load);
  }, [load]);
  useEffect(() => onProjectsChanged(load), [load]); // another tab or the Explorer changed this project
  // the shell opens the project at a section (Explorer leaves)
  useEffect(() => {
    if (section) queueMicrotask(() => setTab(section));
  }, [section]);
  // /projects/<id>#sharing (the dashboard's Share button) opens that section directly
  useEffect(() => {
    const t = window.location.hash.slice(1);
    if (t === "conventions") queueMicrotask(() => { setTab("floors"); setConvOpen(true); }); // old links: now a fold under Floors
    else if (["floors", "parameters", "versions", "sharing"].includes(t)) queueMicrotask(() => setTab(t as TabId));
  }, []);
  const retry = () => {
    setLoadError(null);
    setManifest(null);
    load();
  };
  const select = (t: TabId) => {
    setTab(t);
    window.history.replaceState(null, "", `#${t}`);
  };

  async function run(call: () => Promise<Outcome>, then: () => void | Promise<void>) {
    setBusy(true);
    setError(null);
    const r = await call();
    setBusy(false);
    if (r.ok) {
      emitProjectsChanged();
      await then();
    } else setError(r.message ?? "failed");
  }

  if (!manifest)
    return (
      <section aria-label="Project" className={styles.page}>
        {notFound ? (
          <>
            <h1>Project not found</h1>
            <p role="alert">This project could not be found.</p>
            <Link href="/app">Back to projects</Link>
          </>
        ) : loadError ? (
          <div role="alert" className={styles.error}>
            <p>Could not load this project. {loadError}</p>
            <button type="button" onClick={retry}>Try again</button>
          </div>
        ) : <p role="status">Loading…</p>}
      </section>
    );
  const role = manifest.role ?? "viewer";
  const { edit, manage } = can(role);
  // a tab the role cannot see (e.g. #sharing for an editor) falls back to Floors
  const shown: TabId = tabsFor(role).some((t) => t.id === tab) ? tab : "floors";
  return (
    <section aria-label="Project" className={styles.page}>
      <header className={styles.titleBlock}>
        <div className={styles.projectName}>
          <h1>{manifest.name}</h1>
          {edit && <button type="button" disabled={busy} onClick={() => setRenaming(true)}>Rename</button>}
        </div>
        <dl>
          <div><dt>Floors</dt><dd>{manifest.floors.length}</dd></div>
          {versions.length > 0 && <div><dt>Version</dt><dd>v{Math.max(...versions.map((v) => v.number))}</dd></div>}
          <div><dt>Your role</dt><dd>{role === "owner" ? "Owner" : role === "editor" ? "Editor" : "Viewer"}</dd></div>
        </dl>
      </header>
      {!edit && <p>You have view-only access to this project.</p>}
      <ProjectToolbar id={id} role={role} floors={manifest.floors} busy={busy} onAddFloor={() => setAdding(true)}
        onOpenModel={() => nav.openModel(sortFloors(manifest.floors)[0]?.id)}
        onShare={() => emitShare(id)} onDelete={() => setConfirming(true)} />
      {adding && edit && <AddFloorDialog projectId={id} onClose={() => setAdding(false)} onAdded={(fid) => { setAdding(false); load().then(() => { emitProjectsChanged(); if (fid) nav.openModel(fid); }); }} />}
      {error && <p role="alert" className={styles.error}>Error: {error}</p>}
      {renaming && (
        <form className={styles.row} onSubmit={(e) => { e.preventDefault(); void run(() => renameProject(id, name.trim()), () => { setRenaming(false); return load(); }); }}>
          <label>Project name <input autoFocus /* NOSONAR S9379: the field opens on the user's own action */ value={name} maxLength={100} onChange={(e) => setName(e.target.value)} /></label>
          <button type="submit" disabled={busy || !name.trim() || name.trim() === manifest.name} title={name.trim() === manifest.name ? "Change the name first" : undefined}>Save name</button>
          <button type="button" onClick={() => { setRenaming(false); setName(manifest.name); }}>Cancel</button>
        </form>
      )}
      {confirming && manage && (
        <ConfirmDialog label="Confirm delete" confirmLabel="Confirm delete" busy={busy}
          onConfirm={async () => { await run(() => deleteProject(id), () => { nav.deleted(); router.push("/app?deleted=1"); }); setConfirming(false); }} onCancel={() => setConfirming(false)}>
          Delete &quot;{manifest.name}&quot;? It disappears from every list (collaborators lose access); stored files are kept.
          {nav.unsavedPlans() > 0 && ` ${nav.unsavedPlans()} open plan tab${nav.unsavedPlans() === 1 ? " has" : "s have"} unsaved edits that will be lost.`}
        </ConfirmDialog>
      )}
      {tab === "sharing" && !manage && <p role="status">Only the project owner can share.</p>}
      <ProjectTabs role={role} tab={shown} onSelect={select} />
      <section role="tabpanel" tabIndex={-1} id={`panel-${shown}`} aria-labelledby={`tab-${shown}`}>
        {shown === "floors" && (
          <>
            <ProjectDetected projectId={id} floors={manifest.floors} canEdit={edit} unsavedPlans={nav.unsavedPlans} onChanged={load} />
            <FloorList projectId={id} floors={manifest.floors} role={role} busy={busy}
              onRename={(fid, n) => run(() => renameFloor(id, fid, n), load)}
              onRemove={(fid) => { void run(() => removeFloor(id, fid), load); }}
              onAddFloor={() => setAdding(true)} onEditPlan={nav.openPlan} onOpenModel={nav.openModel} />
            {edit && (
              <details>
                <summary>Trace a floor from an image (scan or photo)</summary>
                <TraceFloorForm projectId={id} onCreated={(fid) => { load().then(() => nav.openPlan(fid)); }} />
              </details>
            )}
            <p><small>{edit ? "Use Edit plan on a floor to change its walls, doors, windows and room names, or fix the DXF and add it as a new floor." : "To change the geometry, fix the DXF and add it as a new floor."}</small></p>
            <details>
              <summary>Plan vs model (the drawing under what was built)</summary>
              <PlanOverlay projectId={id} floors={manifest.floors} />
            </details>
            {manifest.floors.length > 1 && (
              <details>
                <summary>Building: floor offsets and stair pairs</summary>
                <BuildingPanel projectId={id} readOnly={!edit} onChanged={load} />
              </details>
            )}
            {convFailed && (
              <div role="alert" className={styles.error}>
                <p>Could not load conventions.</p>
                <button type="button" onClick={load}>Try again</button>
              </div>
            )}
            {conv && convInfo && (
              <details open={convOpen} onToggle={(e) => setConvOpen((e.target as HTMLDetailsElement).open)}>
                <summary title={HELP.conventions}>Layer conventions (advanced)</summary>
                <ConventionsPanel spec={conv} setSpec={setConv} presets={convInfo.presets} roles={convInfo.roles} layers={[]} disabled={busy} readOnly={!edit} />
                {edit ? (
                  <button type="button" disabled={busy} onClick={() => run(() => putProjectConventions(id, conv), load)}>Save conventions</button>
                ) : (
                  <p>Only editors and the owner can change conventions.</p>
                )}
                <p><small>New layers are mapped when you upload a drawing (Add floor). Changes apply to floors added from now on; existing floors are not regenerated.</small></p>
              </details>
            )}
          </>
        )}
        {shown === "parameters" && <ParametersPanel key={id} projectId={id} readOnly={!edit} onChanged={load} />}
        {shown === "versions" && versionsFailed && (
          <div role="alert" className={styles.error}>
            <p>Could not load versions.</p>
            <button type="button" onClick={load}>Try again</button>
          </div>
        )}
        {shown === "versions" && !versionsFailed && (
          <VersionList projectId={id} versions={versions} busy={busy} onRestore={(n) => run(() => restoreVersion(id, n), load)} readOnly={!edit} />
        )}
        {shown === "sharing" && manage && <AccessPanel projectId={id} />}
      </section>
    </section>
  );
}
