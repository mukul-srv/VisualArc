"use client";

import { useEffect, useRef, useState } from "react";
import { canonicalUrl, glbUrl } from "../lib/api";
import { fetchCanonical } from "../lib/canonical";
import { changeParametersJob } from "../lib/jobs";
import { getPlanOverlay } from "../lib/overlay";
import { sortFloors, type Floor } from "../lib/project";
import { commonScale } from "../lib/scale";
import { emitProjectsChanged } from "../lib/shell-events";
import { DetectedChip } from "./DetectedChip";
import { ScaleDialog, type MeasurePlan } from "./ScaleDialog";

type Read = { key: string; walls?: number; ifc: Set<string> };

/** What the built floors were read as; editors change the scale here and every scaled floor is rebuilt. */
export function ProjectDetected({ projectId, floors, canEdit, unsavedPlans, onChanged }: { projectId: string; floors: Floor[]; canEdit: boolean; unsavedPlans: () => number; onChanged: () => void }) {
  const key = floors.map((f) => f.generation_id).join(",");
  const [read, setRead] = useState<Read | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => {
    const c = new AbortController();
    abort.current = c;
    return () => c.abort();
  }, []);
  useEffect(() => {
    let live = true;
    Promise.all(floors.map((f) => fetchCanonical(canonicalUrl(glbUrl(f.generation_id))))).then((all) => {
      if (!live) return;
      const walls = all.map((c) => c?.buildings?.[0]?.floors?.[0]?.walls as { sources?: { format: string }[] }[] | undefined);
      const ifc = new Set(floors.filter((_, i) => walls[i]?.some((w) => w.sources?.[0]?.format === "ifc")).map((f) => f.id));
      setRead({ key, ifc, walls: walls.every(Boolean) ? walls.reduce((n, w) => n + w!.length, 0) : undefined });
    });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` names the floors
  }, [key]);

  if (!floors.length || read?.key !== key) return null; // never another version's numbers
  // traced floors (calibrated picture) and IFC floors carry real sizes: no drawing scale to change
  const drawn = sortFloors(floors).filter((f) => !f.underlay && !read.ifc.has(f.id));
  if (!drawn.length) return null; // all traced or IFC: nothing to set a scale on
  const scaled = drawn.filter((f) => f.scale);
  const scale = commonScale((scaled.length ? scaled : drawn).map((f) => f.scale));
  const target = scaled[0] ?? drawn[0];

  const loadPlan = async (): Promise<MeasurePlan> => {
    if (!target) return "The floor is gone. Close this and open it again.";
    const r = await getPlanOverlay(projectId, target.id);
    return r.ok ? { segments: r.overlay.source.segments, ratio: target.scale?.ratio ?? 1 } : r.message;
  };
  async function apply(ratio: number | null) {
    setBusy(true);
    setError(null);
    try {
      const r = await changeParametersJob(projectId, { scale_ratio: ratio }, undefined, undefined, undefined, abort.current?.signal);
      if (!r.ok) return setError([r.message, ...r.issues.filter((i) => i.severity === "blocking").map((i) => i.message)].join(" "));
      setOpen(false);
      emitProjectsChanged();
      onChanged();
    } catch {
      setError("Could not change the scale. Try again.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <DetectedChip floors={floors.length} walls={read.walls} scale={scale} onChange={canEdit && target ? () => { setError(null); setOpen(true); } : undefined} />
      {open && canEdit && (
        <ScaleDialog current={scale} busy={busy} error={error} loadPlan={loadPlan} onApply={apply} onClose={() => setOpen(false)}
          note={drawn.length > 1 ? "Applies to every floor read at a scale; they are rebuilt as one new version." : undefined}
          blocked={unsavedPlans() > 0 ? "Save or discard the open plan's changes first." : null} />
      )}
    </>
  );
}
