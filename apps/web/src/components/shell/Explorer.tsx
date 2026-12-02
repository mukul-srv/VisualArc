"use client";

import { useCallback, useEffect, useState, type KeyboardEvent } from "react";
import { getProject } from "../../lib/api";
import { buildRows, INITIAL_EXPANDED, keyAction, type ExplorerData, type Row } from "../../lib/explorer";
import { parseManifest } from "../../lib/project";
import { deleteProject, listProjects, recentGenerations, renameProject } from "../../lib/projects";
import { emitProjectsChanged, onProjectsChanged } from "../../lib/shell-events";
import { hrefs } from "../../lib/tabs";
import { ConfirmDialog } from "../ConfirmDialog";
import { MoreMenu } from "../MoreMenu";
import { can } from "../ProjectParts";
import type { Role } from "../../lib/project";

const rowId = (id: string) => `explorer-${id}`;

/** Project tree: projects > floors (2D plan / 3D model) and sections, plus unsaved models. Floors load when a project is expanded. */
export function Explorer({ onOpen, onProjectDeleted }: { onOpen: (href: string) => void; onProjectDeleted: (id: string) => void }) {
  const [data, setData] = useState<ExplorerData>({ projects: null, floors: {}, unsaved: [] });
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set(INITIAL_EXPANDED));
  const [focus, setFocus] = useState<string>("g:projects");
  const [selected, setSelected] = useState<string | null>(null); // the project the row actions apply to
  const [renaming, setRenaming] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [listFailed, setListFailed] = useState(false);

  const loadFloors = useCallback((id: string) => {
    setData((d) => ({ ...d, floors: { ...d.floors, [id]: d.floors[id] ?? "loading" } }));
    getProject(id).then((r) => {
      const m = r.ok ? parseManifest(r.manifest) : null;
      setData((d) => ({ ...d, floors: { ...d.floors, [id]: m ? m.floors : "error" } }));
    });
  }, []);
  const reload = useCallback(() => {
    listProjects().then((r) => (r.ok ? (setListFailed(false), setData((d) => ({ ...d, projects: r.items }))) : setListFailed(true)));
    recentGenerations().then((r) => r.ok && setData((d) => ({ ...d, unsaved: r.items })));
    setData((d) => (Object.keys(d.floors).forEach(loadFloors), d)); // refresh the floors already loaded
  }, [loadFloors]);
  useEffect(() => {
    queueMicrotask(reload);
    return onProjectsChanged(reload);
  }, [reload]);

  const rows = buildRows(data, expanded);
  const project = data.projects?.find((p) => p.id === selected) ?? null;
  const toggle = (r: Row, open: boolean) => {
    setExpanded((s) => {
      const n = new Set(s);
      if (open) n.add(r.id);
      else n.delete(r.id);
      return n;
    });
    if (open && r.project && r.id === `p:${r.project}` && data.floors[r.project] === undefined) loadFloors(r.project);
  };
  const activate = (r: Row) => {
    setFocus(r.id);
    if (r.project) setSelected(r.project);
    if (r.expandable) toggle(r, !r.expanded);
    if (r.href) onOpen(r.href);
  };
  const onKeyDown = (e: KeyboardEvent, r: Row) => {
    const a = keyAction(rows, r.id, e.key);
    if (!a) return;
    e.preventDefault();
    if (a.type === "focus") {
      setFocus(a.id);
      const next = rows.find((x) => x.id === a.id);
      if (next?.project) setSelected(next.project);
      document.getElementById(rowId(a.id))?.focus();
    } else if (a.type === "activate") activate(r);
    else toggle(r, a.type === "expand");
  };

  async function run(call: () => Promise<{ ok: boolean; message?: string }>, then: () => void) {
    setBusy(true);
    setError(null);
    const r = await call();
    setBusy(false);
    if (r.ok) {
      emitProjectsChanged();
      then();
    } else setError(r.message ?? "failed");
  }
  const role = (project?.role ?? "owner") as Role;
  const { edit, manage } = can(role);
  return (
    <div>
      {listFailed && (
        <div role="alert">
          <p>Could not load projects.</p>
          <button type="button" onClick={reload}>Reload the project list</button>
        </div>
      )}
      <div role="tree" aria-label="Projects and models">
        {rows.map((r) => (
          <div
            key={r.id}
            id={rowId(r.id)}
            role="treeitem"
            tabIndex={focus === r.id ? 0 : -1}
            aria-selected={focus === r.id}
            aria-level={r.level}
            aria-posinset={r.posinset}
            aria-setsize={r.setsize}
            aria-expanded={r.expandable ? r.expanded : undefined}
            style={{ paddingLeft: (r.level - 1) * 12, cursor: r.href || r.expandable ? "pointer" : "default" }}
            onClick={() => activate(r)}
            onFocus={() => setFocus(r.id)}
            onKeyDown={(e) => onKeyDown(e, r)}
          >
            {r.label}
          </div>
        ))}
      </div>
      {project && (
        <div role="group" aria-label="Project actions">
          <MoreMenu label={`Actions for ${project.name}`}>
            {edit && <button type="button" disabled={busy} onClick={() => setRenaming(project.name)}>Rename</button>}
            {edit && <button type="button" onClick={() => onOpen(hrefs.newFloor(project.id))}>Add floor</button>}
            {manage && <button type="button" disabled={busy} onClick={() => setConfirming(true)}>Delete</button>}
          </MoreMenu>
          {renaming !== null && (
            <form onSubmit={(e) => { e.preventDefault(); run(() => renameProject(project.id, renaming.trim()), () => setRenaming(null)); }}>
              <label>Project name <input value={renaming} maxLength={100} onChange={(e) => setRenaming(e.target.value)} /></label>
              <button disabled={busy || !renaming.trim() || renaming.trim() === project.name}>Save name</button>
              <button type="button" onClick={() => setRenaming(null)}>Cancel</button>
            </form>
          )}
        </div>
      )}
      {error && <p role="alert">Error: {error}</p>}
      {confirming && project && (
        <ConfirmDialog label="Confirm delete" confirmLabel="Confirm delete" busy={busy} onCancel={() => setConfirming(false)}
          onConfirm={() => run(() => deleteProject(project.id), () => { setConfirming(false); setSelected(null); onProjectDeleted(project.id); })}>
          Delete &quot;{project.name}&quot;? It disappears from every list (collaborators lose access); stored files are kept.
        </ConfirmDialog>
      )}
    </div>
  );
}
