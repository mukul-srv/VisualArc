"use client";

import { parseCheck } from "../lib/findings";
import { CheckMark } from "./CheckMark";
import Link from "next/link";
import { useState, useRef } from "react";
import { shortDate, type ProjectSummary, type RecentGeneration, type VersionInfo } from "../lib/projects";
import { count, type Role } from "../lib/project";
import { hrefs } from "../lib/tabs";
import { can } from "./ProjectParts";
import { ConfirmDialog } from "./ConfirmDialog";
import { AddFloorDialog } from "./AddFloorDialog";
import { MoreMenu } from "./MoreMenu";
import { HELP } from "../lib/help";
import styles from "./dashboard.module.css";
import EmptyMark from "./EmptyMark";
import { PlanPreview } from "./PlanPreview";

/** My projects (and those shared with me), newest first, each sheet with its actions by role:
 *  Open (all), Add floor (editor+), Share and Delete (owner). */
export function ProjectList({ projects, onDelete, onAdded, busy }: { projects: ProjectSummary[]; onDelete?: (p: ProjectSummary) => void; onAdded?: (projectId: string, floorId?: string) => void; busy?: boolean }) {
  const [confirming, setConfirming] = useState<string | null>(null);
  const [adding, setAdding] = useState<string | null>(null);
  if (projects.length === 0)
    return (
      <div className={styles.empty}>
        <EmptyMark />
        <p>No projects yet</p>
        <span className={styles.emptyActions}>
          <Link data-button data-variant="primary" href="/app/new">Upload a floor plan</Link>
          {/* a full load keeps the demo stylesheet off app pages */}
          <a data-button href="/demo">Try the free demo</a>
        </span>
      </div>
    );
  return (
    <ul aria-label="My projects" className={styles.sheets}>
      {projects.map((p) => {
        const role = (p.role ?? "viewer") as Role;
        const { edit, manage } = can(role);
        return (
          <li key={p.id} className={styles.sheet}>
            <PlanPreview projectId={p.id} version={p.version} floors={p.floor_count} />
            <div className={styles.titleStrip}>
              <span>
                <Link href={hrefs.project(p.id)} title={p.name} className={styles.name}>{p.name}</Link>
                {role !== "owner" ? <small> (shared: {role})</small> : ""}
              </span>
              <p className={styles.facts}>
                <span>{count(p.floor_count, "floor")}</span> · <span>v{p.version}</span> · <span>{shortDate(p.updated_at)}</span>
                {p.floor_count > 0 && <> · <CheckMark check={parseCheck(p.check)} mine={edit} /></>}
              </p>
              <span className={styles.actions}>
                {p.floor_count > 0 ? <Link href={hrefs.model(p.id)}>Open</Link> : <span title="Add a floor first" aria-disabled="true">Open (no floors)</span>}
                {edit && !manage && <button type="button" onClick={() => setAdding(p.id)}>Add floor</button>}
                {manage && (
                  <MoreMenu title={HELP.more}>
                    {edit && <button type="button" onClick={() => setAdding(p.id)}>Add floor</button>}
                    {manage && <Link href={hrefs.project(p.id, "sharing")}>Share</Link>}
                    {manage && onDelete && (
                      <button type="button" disabled={busy} aria-label={`Delete ${p.name}`} onClick={() => setConfirming(p.id)}>Delete</button>
                    )}
                    {manage && onDelete && confirming === p.id && (
                      <ConfirmDialog label={`Confirm delete ${p.name}`} confirmLabel="Confirm delete" busy={busy}
                        onConfirm={() => { onDelete(p); setConfirming(null); }} onCancel={() => setConfirming(null)}>
                        Delete &quot;{p.name}&quot;?
                      </ConfirmDialog>
                    )}
                  </MoreMenu>
                )}
              </span>
            </div>
            {adding === p.id && <AddFloorDialog projectId={p.id} onClose={() => setAdding(null)} onAdded={(f) => { setAdding(null); onAdded?.(p.id, f); }} />}
          </li>
        );
      })}
    </ul>
  );
}

/** Recent models. A standalone one (generated without a project) has no project page, so it cannot
 *  be shared, versioned or extended until it is saved as a project. */
export const STANDALONE_HELP =
  "Generated from a single upload, outside any project. It cannot be shared, versioned or extended until you save it as a project; deleting it removes it from your lists.";
/** What a recent entry is called: project / floor, else its (file or renamed) name, else a short id. */
export const recentLabel = (g: RecentGeneration) =>
  g.project_name ? `${g.project_name} / ${g.floor_name}` : g.name?.trim() || `Model ${g.generation_id.slice(0, 8)}`;

export function RecentList({ items, onSave, onRename, onDelete, busy }: {
  items: RecentGeneration[];
  onSave?: (generationId: string, name: string) => void | Promise<boolean>; // false = failed, keep the form
  onRename?: (generationId: string, name: string) => void;
  onDelete?: (generationId: string) => void;
  busy?: boolean;
}) {
  const [saving, setSaving] = useState<{ id: string; name: string } | null>(null);
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const inFlight = useRef(false); // a ref, so a second submit before the next render is dropped too
  const [pending, setPending] = useState(false);
  async function submitSave(generationId: string, name: string) {
    if (!onSave || inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    const ok = await onSave(generationId, name);
    inFlight.current = false;
    setPending(false);
    if (ok !== false) setSaving(null);
  }
  if (items.length === 0) return <p><EmptyMark /><br />No buildings generated yet. Choose New project, upload a DXF floor plan and generate it; it will appear here.</p>;
  return (
    <ul aria-label="Unsaved models" className={styles.unsaved}>
      {items.map((g) => (
        <li key={g.generation_id}>
          <Link href={g.project_id ? hrefs.model(g.project_id, g.floor_id ?? undefined) : hrefs.generation(g.generation_id)}>
            {recentLabel(g)}
          </Link>{" "}
          <small>{shortDate(g.created_at)}</small>
          {!g.project_id && (
            <>
              {" "}<small title={STANDALONE_HELP} style={{ cursor: "help", textDecoration: "underline dotted" }}>Standalone model</small>{" "}
              {onSave && saving?.id !== g.generation_id && (
                <button type="button" disabled={busy} onClick={() => setSaving({ id: g.generation_id, name: "" })}>Save as project</button>
              )}
              {onSave && saving?.id === g.generation_id && (
                <form style={{ display: "inline" }} onSubmit={(e) => { e.preventDefault(); void submitSave(g.generation_id, saving.name.trim()); }}>
                  <input autoFocus /* NOSONAR S9379: the field opens on the user's own action */ aria-label="Project name" placeholder="Project name" value={saving.name} maxLength={100} readOnly={pending} onChange={(e) => setSaving({ id: g.generation_id, name: e.target.value })} />{" "}
                  <button type="submit" disabled={busy || pending || !saving.name.trim()} title={saving.name.trim() ? undefined : "Enter a project name"}>{pending ? "Creating…" : "Create project"}</button>{" "}
                  <button type="button" disabled={pending} onClick={() => setSaving(null)}>Cancel</button>
                </form>
              )}
              {(onRename || onDelete) && (
                <MoreMenu title={HELP.more}>
              {onRename && renaming?.id !== g.generation_id && (
                <button type="button" disabled={busy} aria-label={`Rename ${recentLabel(g)}`} onClick={() => setRenaming({ id: g.generation_id, name: recentLabel(g) })}>Rename</button>
              )}
              {onRename && renaming?.id === g.generation_id && (
                <form style={{ display: "inline" }} onSubmit={(e) => { e.preventDefault(); onRename(g.generation_id, renaming.name.trim()); setRenaming(null); }}>
                  <input autoFocus /* NOSONAR S9379: the field opens on the user's own action */ aria-label="Model name" value={renaming.name} maxLength={100} onChange={(e) => setRenaming({ id: g.generation_id, name: e.target.value })} />{" "}
                  <button type="submit" disabled={busy || !renaming.name.trim()}>Save name</button>{" "}
                  <button type="button" onClick={() => setRenaming(null)}>Cancel</button>
                </form>
              )}
              {onDelete && (
                <button type="button" disabled={busy} aria-label={`Delete ${recentLabel(g)}`} onClick={() => setConfirming(g.generation_id)}>Delete</button>
              )}
              {onDelete && confirming === g.generation_id && (
                <ConfirmDialog label={`Confirm delete ${recentLabel(g)}`} confirmLabel="Confirm delete" busy={busy}
                  onConfirm={() => { onDelete(g.generation_id); setConfirming(null); }} onCancel={() => setConfirming(null)}>
                  Delete &quot;{recentLabel(g)}&quot;?
                </ConfirmDialog>
              )}
                </MoreMenu>
              )}
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

/** Newest first. Past versions open read-only in the viewer; restoring makes a new version. */
export function VersionList({ projectId, versions, onRestore, busy, readOnly }: { projectId: string; versions: VersionInfo[]; onRestore: (n: number) => void; busy?: boolean; readOnly?: boolean }) {
  const latest = versions[0]?.number;
  return (
    <ol reversed className={styles.versions} aria-label="Version history">
      {versions.map((v) => (
        <li key={v.number} value={v.number}>
          <strong>Version {v.number}</strong>: {v.message} ({count(v.floor_count, "floor")}, {shortDate(v.created_at)}){" "}
          <Link href={hrefs.model(projectId, undefined, v.number)}>View</Link>{" "}
          {readOnly ? null : v.number === latest ? (
            <em>current</em>
          ) : (
            <button type="button" disabled={busy} aria-label={`Restore version ${v.number}`} onClick={() => onRestore(v.number)}>
              Restore
            </button>
          )}
        </li>
      ))}
    </ol>
  );
}
