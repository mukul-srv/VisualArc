"use client";

import { useEffect, useRef, useState } from "react";
import { canonicalUrl, glbUrl } from "../lib/api";
import { fetchCanonical } from "../lib/canonical";
import { changeParametersJob, saveEditsJob } from "../lib/jobs";
import { getPlanOverlay } from "../lib/overlay";
import { sortFloors, type Floor } from "../lib/project";
import { defaultedValues, renameOps, unnamedRooms, type CanonicalRoom, type ParameterValues, type RoomName } from "../lib/defaulted";
import { EDIT } from "../lib/plan-edit";
import { getParameters, type ProjectParam } from "../lib/projects";
import { commonScale, scaleLabel } from "../lib/scale";
import { emitProjectsChanged } from "../lib/shell-events";
import { DefaultedGroup } from "./DefaultedGroup";
import { DetectedChip } from "./DetectedChip";
import { ScaleDialog, type MeasurePlan } from "./ScaleDialog";

type Read = { key: string; walls?: number; ifc: Set<string>; rooms: Record<string, CanonicalRoom[]>; params: Record<string, ProjectParam> | null };

type Outcome = { ok: true } | { ok: false; message: string; issues?: { severity: string; message: string }[] };

/** What the built floors were read as; editors change the scale here and every scaled floor is rebuilt. */
export function ProjectDetected({ projectId, floors, canEdit, unsavedPlans, onChanged }: { projectId: string; floors: Floor[]; canEdit: boolean; unsavedPlans: () => number; onChanged: () => void }) {
  const key = floors.map((f) => f.generation_id).join(",");
  const [read, setRead] = useState<Read | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [listOpen, setListOpen] = useState(false); // survives the rebuild that follows a save
  const [retries, setRetries] = useState(0);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => {
    const c = new AbortController();
    abort.current = c;
    return () => c.abort();
  }, []);
  useEffect(() => {
    let live = true;
    void Promise.all([getParameters(projectId), ...floors.map((f) => fetchCanonical(canonicalUrl(glbUrl(f.generation_id))))]).then(([p, ...all]) => {
      if (!live) return;
      const walls = all.map((c) => c?.buildings?.[0]?.floors?.[0]?.walls as { sources?: { format: string }[] }[] | undefined);
      const ifc = new Set(floors.filter((_, i) => walls[i]?.some((w) => w.sources?.[0]?.format === "ifc")).map((f) => f.id));
      const params = p.ok ? (p as unknown as Record<string, ProjectParam>) : null;
      const rooms = Object.fromEntries(floors.map((f, i) => [f.id, (all[i]?.buildings?.[0]?.floors?.[0]?.rooms ?? []) as CanonicalRoom[]]));
      setRead({ key, ifc, rooms, params, walls: walls.every(Boolean) ? walls.reduce((n, w) => n + w!.length, 0) : undefined });
    }).catch(() => {}); // a failed read leaves the panel as it was; the retry control reads again
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` names the floors
  }, [key, retries]);

  if (!floors.length || read?.key !== key) return null; // never another version's numbers
  // traced floors (calibrated picture) and IFC floors carry real sizes: no drawing scale to change
  const drawn = sortFloors(floors).filter((f) => !f.underlay && !read.ifc.has(f.id));
  const scaled = drawn.filter((f) => f.scale);
  const scale = drawn.length ? commonScale((scaled.length ? scaled : drawn).map((f) => f.scale)) : null;
  const target = scaled[0] ?? drawn[0];

  const loadPlan = async (): Promise<MeasurePlan> => {
    if (!target) return "The floor is gone. Close this and open it again.";
    const r = await getPlanOverlay(projectId, target.id);
    return r.ok ? { segments: r.overlay.source.segments, ratio: target.scale?.ratio ?? 1 } : r.message;
  };
  const apply = (ratio: number | null) => change(() => rebuild({ scale_ratio: ratio }), "Could not change the scale. Try again.");
  const rebuild = (values: Parameters<typeof changeParametersJob>[1]) => changeParametersJob(projectId, values, undefined, undefined, undefined, abort.current?.signal);
  // names go through the floor's edit list, read fresh so an edit saved meanwhile is kept
  const rename = async (floorId: string, picks: RoomName[]): Promise<Outcome> => {
    const o = await getPlanOverlay(projectId, floorId);
    if (!o.ok) return o;
    const ops = renameOps(o.overlay, picks);
    if (!ops) {
      onChanged();
      return { ok: false, message: "This floor changed. Check the rooms again." };
    }
    if (ops.length > EDIT.maxEdits) return { ok: false, message: "This floor has too many edits to add more." };
    return saveEditsJob(projectId, floorId, ops, undefined, undefined, undefined, abort.current?.signal, (o.overlay.edits ?? []).map((e) => (e as { id: string }).id));
  };
  const save = (job: () => Promise<Outcome>) => {
    if (unsavedPlans() > 0) return setError("Save or discard the open plan's changes first.");
    void change(job, "Could not save. Try again.");
  };
  async function change(job: () => Promise<Outcome>, failed: string) {
    setBusy(true);
    setError(null);
    try {
      const r = await job();
      if (!r.ok) return setError([r.message, ...(r.issues ?? []).filter((i) => i.severity === "blocking").map((i) => i.message)].join(" "));
      setOpen(false);
      emitProjectsChanged();
      onChanged();
    } catch {
      setError(failed);
    } finally {
      setBusy(false);
    }
  }
  const openScale = () => { setError(null); setOpen(true); };
  return (
    <>
      {/* all traced or IFC: nothing to set a scale on */}
      {drawn.length > 0 && <DetectedChip floors={floors.length} walls={read.walls} scale={scale} onChange={canEdit && target ? openScale : undefined} />}
      {read.params ? (
        <DefaultedGroup key={key} data={defaultedValues(sortFloors(floors), read.params, read.ifc)} unnamed={unnamedRooms(sortFloors(floors), read.rooms, read.ifc)}
          scale={drawn.length && scale !== "mixed" && scale?.source !== "user_provided" ? scaleLabel(scale) : null}
          canEdit={canEdit} busy={busy} error={open ? null : error} open={listOpen} onToggle={setListOpen} onScale={openScale}
          onSave={(values: ParameterValues) => save(() => rebuild(values))} onName={(floorId, picks) => save(() => rename(floorId, picks))} />
      ) : null}
      {(!read.params || read.walls === undefined) && (
        <div className="detected" role="alert">Defaulted values could not be loaded. <button type="button" data-variant="ghost" data-size="s" onClick={() => setRetries((n) => n + 1)}>Retry</button></div>
      )}
      {open && canEdit && (
        <ScaleDialog current={scale} busy={busy} error={error} loadPlan={loadPlan} onApply={apply} onClose={() => setOpen(false)}
          note={drawn.length > 1 ? "Applies to every floor read at a scale; they are rebuilt as one new version." : undefined}
          blocked={unsavedPlans() > 0 ? "Save or discard the open plan's changes first." : null} />
      )}
    </>
  );
}
