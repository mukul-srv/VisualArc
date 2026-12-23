"use client";

import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { getProject } from "../../lib/api";
import { buildRows, INITIAL_EXPANDED, keyAction, type ExplorerData, type Row } from "../../lib/explorer";
import { parseManifest } from "../../lib/project";
import { deleteProject, listProjects, recentGenerations, renameProject } from "../../lib/projects";
import { emitProjectsChanged, onProjectsChanged } from "../../lib/shell-events";
import { hrefs } from "../../lib/tabs";
import { recent, starred, type Visits } from "../../lib/stars";
import { ConfirmDialog } from "../ConfirmDialog";
import { AddFloorDialog } from "../AddFloorDialog";
import { MoreMenu } from "../MoreMenu";
import { can, type Role } from "../../lib/project";
import Icon from "../Icon";

const rowId = (id: string) => `explorer-${id}`;

/** Project tree: projects > floors (2D plan / 3D model) and sections, plus unsaved models. Floors load when a project is expanded. */
export function Explorer({ onOpen, onProjectDeleted, unsavedPlans, stars, visits, onToggleStar, onSaveModel }: { stars: string[]; visits: Visits; onToggleStar: (projectId: string) => void; onSaveModel: (generationId: string) => void; onOpen: (href: string) => void; onProjectDeleted: (id: string) => void; unsavedPlans: (projectId: string) => number }) {
  const [data, setData] = useState<ExplorerData>({ projects: null, floors: {}, unsaved: [] });
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set(INITIAL_EXPANDED));
  const [focus, setFocus] = useState<string>("g:projects");
  const [current, setCurrent] = useState<string | null>(null); // the row last activated (opened or expanded/collapsed), not merely focused
  const [selected, setSelected] = useState<string | null>(null); // the project the row actions apply to
  const [unsavedRow, setUnsavedRow] = useState<string | null>(null); // the unsaved model last activated
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null); // bound to the project it started on
  const [confirming, setConfirming] = useState(false);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [listFailed, setListFailed] = useState(false);

  const loaded = useRef(new Set<string>()); // projects whose floors were requested, to refresh them on change
  const loadFloors = useCallback((id: string) => {
    loaded.current.add(id);
    setData((d) => ({ ...d, floors: { ...d.floors, [id]: d.floors[id] ?? "loading" } }));
    void getProject(id).then((r) => {
      const m = r.ok ? parseManifest(r.manifest) : null;
      setData((d) => ({ ...d, floors: { ...d.floors, [id]: m ? m.floors : "error" } }));
    });
  }, []);
  const reload = useCallback(() => {
    void listProjects().then((r) => {
      if (!r.ok) return setListFailed(true);
      setListFailed(false);
      setData((d) => ({ ...d, projects: r.items }));
      const ids = new Set(r.items.map((p) => p.id));
      loaded.current.forEach((id) => (ids.has(id) ? loadFloors(id) : loaded.current.delete(id))); // refresh loaded floors; forget deleted projects
    });
    void recentGenerations().then((r) => r.ok && setData((d) => ({ ...d, unsaved: r.items })));
  }, [loadFloors]);
  useEffect(() => {
    queueMicrotask(reload);
    return onProjectsChanged(reload);
  }, [reload]);

  const rows = buildRows(data, expanded);
  const tabStop = rows.some((r) => r.id === focus) ? focus : rows[0]?.id; // roving: the focused row, or the first when it was collapsed away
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
    setCurrent(r.id);
    if (r.project) setSelected(r.project);
    setUnsavedRow(r.generation ?? null);
    if (r.expandable) toggle(r, !r.expanded);
    if (r.href) onOpen(r.href);
  };
  const onKeyDown = (e: KeyboardEvent, r: Row) => {
    const a = keyAction(rows, r.id, e.key);
    if (!a || e.target !== e.currentTarget) return; // keys inside the row's own buttons stay theirs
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
      {([["Starred", starred(data.projects ?? [], stars)], ["Recent", recent(data.projects ?? [], visits)]] as const).map(([title, list]) =>
        list.length === 0 ? null : (
          <section key={title} aria-label={title}>
            <b>{title}</b>
            <ul style={{ listStyle: "none", margin: "0 0 8px", padding: 0 }}>
              {list.map((p) => (
                <li key={p.id}>
                  <button type="button" data-variant="ghost" data-size="s" title={p.name} style={{ maxWidth: "100%", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
                    onClick={() => { setSelected(p.id); onOpen(hrefs.project(p.id)); }}>
                    {p.name}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ),
      )}
      <div role="tree" aria-label="Projects and models">
        {rows.map((r) => (
          <div
            key={r.id}
            id={rowId(r.id)}
            data-testid={rowId(r.id)}
            role="treeitem"
            tabIndex={r.id === tabStop ? 0 : -1}
            aria-selected={current === r.id}
            aria-current={current === r.id ? "true" : undefined}
            aria-level={r.level}
            aria-posinset={r.posinset}
            aria-setsize={r.setsize}
            aria-expanded={r.expandable ? r.expanded : undefined}
            title={r.label}
            style={{ paddingLeft: 12 + (r.level - 1) * 16, cursor: r.href || r.expandable ? "pointer" : "default", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", display: "flex", alignItems: "center", gap: 4 }}
            onClick={() => activate(r)}
            onFocus={() => setFocus(r.id)}
            onKeyDown={(e) => onKeyDown(e, r)}
          >
            <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis" }}>{r.label}</span>
            {project && r.id === `p:${project.id}` && (
              <span role="group" aria-label="Project actions" onClick={(e) => e.stopPropagation()}>
                <button type="button" aria-pressed={stars.includes(project.id)} aria-label={`Star ${project.name}`} onClick={() => onToggleStar(project.id)}>
                  <Icon name={stars.includes(project.id) ? "star-filled" : "star"} />
                </button>
                <MoreMenu label={<><span className="sr-only">Actions for {project.name}</span><span aria-hidden="true">⋯</span></>}>
                  {edit && <button type="button" disabled={busy} onClick={() => setRenaming({ id: project.id, name: project.name })}>Rename</button>}
                  {edit && <button type="button" onClick={() => setAdding(true)}>Add floor</button>}
                  {manage && <button type="button" disabled={busy} onClick={() => setConfirming(true)}>Delete</button>}
                </MoreMenu>
              </span>
            )}
          </div>
        ))}
      </div>
      {unsavedRow && data.unsaved.some((g) => g.generation_id === unsavedRow && !g.project_id) && (
        <button type="button" onClick={() => onSaveModel(unsavedRow)}>Save as project</button>
      )}
      {project && (
        <div>
          {adding && <AddFloorDialog projectId={project.id} onClose={() => setAdding(false)} onAdded={(f) => { setAdding(false); emitProjectsChanged(); onOpen(f ? hrefs.model(project.id, f) : hrefs.project(project.id)); }} />}
          {renaming !== null && renaming.id === project.id && (
            <form onSubmit={(e) => { e.preventDefault(); void run(() => renameProject(renaming.id, renaming.name.trim()), () => setRenaming(null)); }}>
              <label>Project name <input autoFocus /* NOSONAR S9379: the field opens on the user's own action */ value={renaming.name} maxLength={100} onChange={(e) => setRenaming({ id: renaming.id, name: e.target.value })} /></label>
              <button type="submit" disabled={busy || !renaming.name.trim() || renaming.name.trim() === project.name}>Save name</button>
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
          {unsavedPlans(project.id) > 0 && ` ${unsavedPlans(project.id)} open plan tab${unsavedPlans(project.id) === 1 ? " has" : "s have"} unsaved edits that will be lost.`}
        </ConfirmDialog>
      )}
    </div>
  );
}
