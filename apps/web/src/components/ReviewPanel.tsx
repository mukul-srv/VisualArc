"use client";

import { leaveDialog } from "../lib/leave-dialog";
import { useEffect, useRef, type ReactNode } from "react";
import type { DraftResult } from "../lib/jobs";
import type { FixAction } from "../lib/issues";
import { IssueList } from "./IssueList";
import { PlanOverlay } from "./PlanOverlay";
import { count } from "../lib/project";
import { m2 } from "../lib/building-view";
import { commonScale } from "../lib/scale";
import { DetectedChip } from "./DetectedChip";

/** Guided review before saving: per floor the plan drawn from the draft, stats and issues with fix
 *  actions. Accept is disabled while blocking issues remain. Nothing here is stored. */
export function ReviewPanel(p: { draft: DraftResult; stale?: boolean; busy: boolean; progress?: ReactNode; onClose: () => void; onFix: (a: FixAction) => void; onRerun: () => void; onAccept: () => void; onScale: () => void }) {
  const { draft } = p;
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  // onClose ignores the close event of an effect re-run (React strict mode reopens the dialog before it fires)
  useEffect(() => {
    const d = dialog.current;
    d?.showModal();
    heading.current?.focus();
    return () => {
      d?.close();
      leaveDialog(d);
      document.getElementById("check-plan")?.focus(); // the page button that opened this (it was disabled while checking, so activeElement is not reliable)
    };
  }, []);
  return (
    <dialog ref={dialog} className="review" aria-labelledby="review-heading" onCancel={(e) => p.busy && e.preventDefault()} onClose={() => !dialog.current?.open && p.onClose()}>
    <section aria-label="Review">
      <h2 id="review-heading" tabIndex={-1} ref={heading}>Review before saving</h2>
      <DetectedChip floors={draft.floors.length} scale={commonScale(draft.floors.map((f) => f.scale))}
        walls={draft.floors.every((f) => f.stats) ? draft.floors.reduce((n, f) => n + f.stats!.walls, 0) : undefined}
        needsScale={draft.floors.some((f) => f.issues.some((i) => i.code === "scale_unconfirmed"))} onChange={p.busy ? undefined : p.onScale} />
      {draft.floors.map((f, n) => (
        <div key={f.key ?? n} className="review-floor">
          {f.name && <h3>{f.name}</h3>}
          {f.stats && (
            <p>
              {count(f.stats.walls, "wall")},{" "}
              {f.stats.openings === 1 ? "1 door or window" : f.stats.openings > 0 ? `${f.stats.openings} doors and windows` : "No doors or windows found"},{" "}
              {f.stats.rooms > 0 ? `${count(f.stats.rooms, "room")}, ${m2(f.stats.area)} total room area` : "No rooms found yet"}
            </p>
          )}
          <div className="review-cols">
            <div>{f.overlay ? <PlanOverlay overlay={f.overlay} /> : <p>No plan to show for this floor.</p>}</div>
            <div><IssueList issues={f.issues} onFix={p.onFix} /></div>
          </div>
        </div>
      ))}
      {p.progress}
      <div className="review-actions">
        <button type="button" disabled={p.busy} onClick={() => dialog.current?.close()}>Back to settings</button>
        <button disabled={p.busy} onClick={p.onRerun}>Check again</button>
        <button disabled={p.busy || draft.blocking || p.stale} data-variant="primary" onClick={p.onAccept}>Create 3D model</button>
      </div>
      {p.stale && <p role="status">Press Check again: settings changed.</p>}
      {draft.blocking && <p role="status">Resolve the blocking issues, then check again.</p>}
    </section>
    </dialog>
  );
}
