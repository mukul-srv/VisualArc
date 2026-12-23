"use client";

import Link from "next/link";
import { useState } from "react";
import { can, sortFloors, viewerUrl, type Floor, type Role } from "../lib/project";
import { HELP } from "../lib/help";
import { menuTarget } from "../lib/menu-keys";
import { ConfirmDialog } from "./ConfirmDialog";
import { MoreMenu } from "./MoreMenu";
import { PlanPreview } from "./PlanPreview";
import { HelpLine, useHelp } from "./HelpLine";
import styles from "./dashboard.module.css";

export type TabId = "floors" | "parameters" | "versions" | "sharing";

export { can };

// Layer conventions are not a tab: they only matter for floors you add, so they sit under Floors.
export const tabsFor = (role: Role): { id: TabId; label: string; help: string }[] => [
  { id: "floors", label: "Floors", help: "The floors of this project and their 3D models." },
  { id: "parameters", label: "Parameters", help: HELP.parameters },
  { id: "versions", label: "Versions", help: HELP.versions },
  ...(can(role).manage ? [{ id: "sharing" as const, label: "Sharing", help: HELP.link }] : []),
];

export function ProjectToolbar(p: {
  id: string;
  role: Role;
  floors: Floor[];
  busy?: boolean;
  onAddFloor: () => void;
  onShare: () => void;
  onDelete: () => void;
  onOpenModel?: () => void; // in the shell: opens a model tab instead of leaving for the viewer page
}) {
  const { edit, manage } = can(p.role);
  const first = sortFloors(p.floors)[0];
  return (
    <div role="toolbar" aria-label="Project actions" className={styles.row}>
      {p.floors.length >= 2 ? (
        p.onOpenModel ? <button type="button" onClick={p.onOpenModel}>Open in viewer</button> : <Link href={viewerUrl(p.id, first.id)}>Open in viewer</Link>
      ) : p.floors.length === 1 ? null : ( // one floor: its row already has "View in 3D"
        <span title="Add a floor first" aria-disabled="true">Open in viewer (no floors yet)</span>
      )}
      {edit && <button type="button" data-variant="primary" onClick={p.onAddFloor}>Add floor</button>}
      {manage && <button type="button" onClick={p.onShare}>Share</button>}
      {manage && <button type="button" disabled={p.busy} onClick={p.onDelete}>Delete</button>}
    </div>
  );
}

export function ProjectTabs({ role, tab, onSelect }: { role: Role; tab: TabId; onSelect: (t: TabId) => void }) {
  const { help, about } = useHelp();
  const list = tabsFor(role);
  const onKeyDown = (e: React.KeyboardEvent) => {
    const i = menuTarget(list.findIndex((t) => t.id === tab), list.length, e.key);
    if (i === null || e.altKey) return;
    e.preventDefault();
    onSelect(list[i].id);
    document.getElementById(`tab-${list[i].id}`)?.focus();
  };
  return (
    <>
      <div role="tablist" tabIndex={-1} aria-label="Project sections" data-segmented className={styles.row} onKeyDown={onKeyDown}>
        {tabsFor(role).map((t) => (
          <button key={t.id} role="tab" type="button" id={`tab-${t.id}`} aria-selected={tab === t.id} aria-controls={`panel-${t.id}`} tabIndex={tab === t.id ? 0 : -1}
            style={{ fontWeight: tab === t.id ? 700 : 400 }} onClick={() => onSelect(t.id)} {...about(t.help)}>
            {t.label}
          </button>
        ))}
      </div>
      <HelpLine text={help} />
    </>
  );
}

/** Floors with per-floor actions (editor and owner): rename and remove, each a new version. */
export function FloorList(p: {
  projectId: string;
  floors: Floor[];
  role: Role;
  busy?: boolean;
  onRename: (floorId: string, name: string) => void;
  onRemove: (floorId: string) => void;
  onAddFloor?: () => void; // opens the Add floor dialog in place
  onEditPlan?: (floorId: string) => void; // editors and the owner: opens the 2D plan editor
  onOpenModel?: (floorId: string) => void; // in the shell: opens a model tab instead of leaving for the viewer page
}) {
  const { edit } = can(p.role);
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  if (p.floors.length === 0)
    return <p>No floors yet.{edit && <> {p.onAddFloor ? <button type="button" data-variant="link" onClick={p.onAddFloor}>Add the first floor</button> : <Link href={`/app/new?project=${p.projectId}`}>Add the first floor</Link>}.</>}</p>;
  return (
    <ul aria-label="Floors" className={styles.floorSheets}>
      {sortFloors(p.floors).map((f) => (
        <li key={f.id} className={styles.floorSheet}>
          <PlanPreview projectId={p.projectId} version={f.generation_id} floorId={f.id} floors={1} />
          <div className={styles.row}>
          {renaming?.id === f.id ? (
            <form className={styles.row} onSubmit={(e) => { e.preventDefault(); p.onRename(f.id, renaming.name.trim()); setRenaming(null); }}>
              <input aria-label={`New name for ${f.name}`} value={renaming.name} maxLength={100} onChange={(e) => setRenaming({ id: f.id, name: e.target.value })} />
              <button type="submit" disabled={p.busy || !renaming.name.trim() || renaming.name.trim() === f.name}>Save</button>
              <button type="button" onClick={() => setRenaming(null)}>Cancel</button>
            </form>
          ) : (
            <>
              <span className={styles.floorName}>{f.name} at {f.elevation.value} mm</span>
              {p.onOpenModel ? <button type="button" onClick={() => p.onOpenModel!(f.id)}>View in 3D</button> : <Link href={viewerUrl(p.projectId, f.id)}>View in 3D</Link>}
              {edit && p.onEditPlan && <button type="button" disabled={p.busy} onClick={() => p.onEditPlan!(f.id)}>Edit plan</button>}
              {edit && (
                <MoreMenu title={HELP.more}>
                  <button type="button" disabled={p.busy} onClick={() => setRenaming({ id: f.id, name: f.name })}>Rename</button>
                  <button type="button" disabled={p.busy} onClick={() => setRemoving(f.id)}>Remove</button>
                  {removing === f.id && (
                    <ConfirmDialog label={`Confirm remove ${f.name}`} confirmLabel="Confirm remove" busy={p.busy}
                      onConfirm={() => { p.onRemove(f.id); setRemoving(null); }} onCancel={() => setRemoving(null)}>
                      Remove {f.name}? Older versions keep it; restore brings it back.
                    </ConfirmDialog>
                  )}
                </MoreMenu>
              )}
            </>
          )}
          </div>
        </li>
      ))}
    </ul>
  );
}
