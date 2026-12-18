"use client";

import { useEffect, useRef, useState } from "react";
import { createProject } from "../lib/api";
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
    setPid(r.project_id);
  }
  return (
    <dialog ref={ref} aria-label="Trace a floor" style={{ width: "min(520px, calc(100vw - 24px))" }} onCancel={(e) => busy && e.preventDefault()} onClose={() => !ref.current?.open && onClose()}>
      {pid ? (
        <TraceFloorForm projectId={pid} initialFile={file} onCreated={(f) => onCreated(pid, f)} />
      ) : (
        <form onSubmit={(e) => { e.preventDefault(); start(); }} aria-label="New project">
          <label>Project name <input value={name} maxLength={100} disabled={busy} autoFocus onChange={(e) => setName(e.target.value)} /></label>{" "}
          <button disabled={busy} data-variant="primary">Next</button>
          {error && <p role="alert" className="error-text">{error}</p>}
        </form>
      )}
      <p><button type="button" data-variant="ghost" onClick={() => ref.current?.close()}>Cancel</button></p>
    </dialog>
  );
}
