"use client";

import { useCallback, useEffect, useState } from "react";
import { getProject } from "../../lib/api";
import { parseManifest, type Floor } from "../../lib/project";
import { emitProjectsChanged, emitShare, onProjectsChanged } from "../../lib/shell-events";
import { PlanEditor } from "../PlanEditor";
import { useTabCrumbs, useTabTitle } from "./slots";

/** One floor's plan editor as a tab body: loads the floor, reports unsaved edits, closes through the shell. */
export function PlanTab({ projectId, floorId, onDirtyChange, onClose }: { projectId: string; floorId: string; onDirtyChange: (dirty: boolean) => void; onClose: () => void }) {
  const [floor, setFloor] = useState<Floor | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [projectName, setProjectName] = useState<string | null>(null);
  const [owner, setOwner] = useState(false);
  useTabTitle(floor && projectName ? `${projectName} / ${floor.name} (plan)` : null);
  const [room, setRoom] = useState<string | null>(null);
  useTabCrumbs(floor && projectName ? { project: { id: projectId, name: projectName }, floor: { name: floor.name }, room } : null);
  const load = useCallback(async () => {
    const r = await getProject(projectId);
    const m = r.ok ? parseManifest(r.manifest) : null;
    if (!m) return setError(r.ok ? "Malformed project." : r.message);
    const f = m.floors.find((x) => x.id === floorId);
    if (!f) return setError("This floor no longer exists.");
    setError(null);
    setProjectName(m.name);
    setOwner(m.role === "owner");
    setFloor(f);
  }, [projectId, floorId]);
  useEffect(() => {
    queueMicrotask(load);
  }, [load]);
  // a save or a rebuild elsewhere (scale, parameters) makes a new generation: re-read the floor so the plan and its
  // provenance follow it (a failed read keeps the editor as it is)
  const refresh = useCallback(async () => {
    const r = await getProject(projectId);
    const f = r.ok ? parseManifest(r.manifest)?.floors.find((x) => x.id === floorId) : undefined;
    if (f) setFloor(f);
  }, [projectId, floorId]);
  useEffect(() => onProjectsChanged(refresh), [refresh]);
  if (error)
    return (
      <section aria-label="Plan editor">
        <h1>Plan editor</h1>
        <p role="alert">Could not open this plan. {error}</p>
        <button type="button" onClick={load}>Try again</button>
      </section>
    );
  if (!floor)
    return (
      <section aria-label="Plan editor">
        <h1>Plan editor</h1>
        <p role="status">Loading…</p>
      </section>
    );
  return (
    <section aria-label="Plan editor" style={{ padding: "16px 24px 32px" }}>
      <h1>Edit plan: {floor.name}{owner && <button type="button" data-size="s" style={{ marginLeft: 12, verticalAlign: "middle" }} onClick={() => emitShare(projectId)}>Share</button>}</h1>
      <PlanEditor projectId={projectId} floor={floor} onDirtyChange={onDirtyChange} onClose={onClose} onSaved={emitProjectsChanged} onRoomChange={setRoom} />
    </section>
  );
}
