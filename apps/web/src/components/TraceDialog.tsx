"use client";

import { useEffect, useRef, useState } from "react";
import { createProject } from "../lib/api";
import { discardEmptyProject } from "../lib/discard-project";
import { emitProjectsChanged } from "../lib/shell-events";
import { leaveDialog } from "../lib/leave-dialog";
import { TraceFloorForm } from "./TraceFloorForm";

/** Trace a picture (or a scanned PDF) where the person already is: pick or name the project, then the trace form, in one dialog. */
export function TraceDialog({ file, projectId, onCreated, onClose }: { file: File; projectId: string | null; onCreated: (projectId: string, floorId: string) => void; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [pid, setPid] = useState(projectId);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const made = useRef<string | null>(null); // the project this dialog created, if any
  const floorAdded = useRef(false);
  const [floorBusy, setFloorBusy] = useState(false); // no close while the floor uploads: the discard would delete it
  useEffect(() => {
    const d = ref.current;
    d?.showModal();
    return () => {
      d?.close();
      leaveDialog(d);
    };
  }, []);
  async function start() {
    if (!name.trim()) return setError("Project name is required.");
    setError(null);
    setBusy(true);
    const r = await createProject(name.trim());
    setBusy(false);
    if (!r.ok) return setError(r.message);
    emitProjectsChanged();
    made.current = r.project_id;
    setPid(r.project_id);
  }
  function closed() {
    if (ref.current?.open) return;
    void discardEmptyProject(made.current, floorAdded.current).then((gone) => gone && emitProjectsChanged());
    onClose();
  }
  return (
    <dialog ref={ref} aria-label="Trace a floor" style={{ width: "min(520px, calc(100vw - 24px))" }} onCancel={(e) => (busy || floorBusy) && e.preventDefault()} onClose={closed}>
      {pid ? (
        <TraceFloorForm projectId={pid} initialFile={file} onCreated={(f) => { floorAdded.current = true; onCreated(pid, f); }} onBusy={setFloorBusy} />
      ) : (
        <form onSubmit={(e) => { e.preventDefault(); void start(); }} aria-label="New project">
          <label>Project name <input value={name} maxLength={100} disabled={busy} autoFocus /* NOSONAR S9379: the dialog just opened */ onChange={(e) => setName(e.target.value)} /></label>{" "}
          <button type="submit" disabled={busy} data-variant="primary">Next</button>
          {error && <p role="alert" className="error-text">{error}</p>}
        </form>
      )}
      <p><button type="button" data-variant="ghost" disabled={busy || floorBusy} onClick={() => ref.current?.close()}>Cancel</button></p>
    </dialog>
  );
}
