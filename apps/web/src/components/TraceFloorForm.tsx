"use client";

import { useState } from "react";
import { emitProjectsChanged } from "../lib/shell-events";
import { createTraceFloor } from "../lib/underlay";
import DropZone from "./DropZone";
import { Hint } from "./Hint";

/** Add an empty floor with a picture (PNG, JPEG or a PDF scan) to trace over. Walls found in it are only suggested. */
export function TraceFloorForm({ projectId, initialFile, onCreated, onBusy }: { projectId: string; initialFile?: File; onCreated: (floorId: string) => void; onBusy?: (busy: boolean) => void }) {
  const [file, setFile] = useState<File | null>(initialFile ?? null);
  const [name, setName] = useState("");
  const [elevation, setElevation] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function submit() {
    const el = elevation.trim() === "" ? undefined : Number(elevation);
    if (!file) return setError("Choose a PNG, JPEG or PDF file.");
    if (!name.trim()) return setError("Floor name is required.");
    if (el !== undefined && !Number.isFinite(el)) return setError("Elevation (mm) must be a number, or empty for the default.");
    setError(null);
    setBusy(true);
    onBusy?.(true);
    const r = await createTraceFloor(file, { projectId, floorName: name.trim(), elevation: el });
    setBusy(false);
    onBusy?.(false);
    if (r.ok) {
      setFile(null);
      setName("");
      setElevation("");
      emitProjectsChanged(); // the Explorer lists the floor
      onCreated(r.floor.id);
    } else setError(r.message);
  }
  return (
    <form onSubmit={(e) => { e.preventDefault(); void submit(); }} aria-label="Trace a floor from an image">
      <p><Hint text="For a scan or photo of a plan: it becomes a picture under an empty floor. You set its scale with two points, then accept the walls suggested from the picture or trace them by hand. Nothing is built until you confirm it." /></p>
      <DropZone accept="image/png,image/jpeg,application/pdf" disabled={busy} file={file?.name} onFile={(f) => setFile(f ?? null)} />
      <label>Floor name <input value={name} maxLength={100} disabled={busy} onChange={(e) => setName(e.target.value)} /></label>{" "}
      <label>Elevation (mm) <input inputMode="decimal" size={8} placeholder="default" value={elevation} disabled={busy} onChange={(e) => setElevation(e.target.value)} /></label>{" "}
      <button type="submit" disabled={busy}>{busy ? "Adding…" : "Add traced floor"}</button>
      {error && <p role="alert" className="error-text">{error}</p>}
    </form>
  );
}
