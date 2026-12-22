"use client";

import { useEffect, useRef, useState } from "react";
import { leaveDialog } from "../../lib/leave-dialog";
import { recentGenerations, saveAsProject } from "../../lib/projects";

/** Save an unsaved model as a project without leaving the screen: Enter saves, Esc cancels. The name starts as the
 *  model's own name when it has one. Mount it only while open. */
export function SaveModelDialog({ generationId, onSaved, onClose }: { generationId: string; onSaved: (projectId: string, name: string) => void; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [name, setName] = useState("");
  const typed = useRef(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const d = ref.current;
    const opener = document.activeElement as HTMLElement | null;
    d?.showModal();
    return () => {
      d?.close();
      leaveDialog(d);
      opener?.focus?.();
    };
  }, []);
  useEffect(() => {
    let live = true;
    void recentGenerations().then((r) => {
      const n = r.ok ? r.items.find((g) => g.generation_id === generationId)?.name?.trim() : "";
      if (live && n && !typed.current) setName(n);
    });
    return () => { live = false; };
  }, [generationId]);
  async function submit() {
    const n = name.trim();
    if (!n || pending) return;
    setPending(true);
    setError(null);
    const r = await saveAsProject(generationId, n);
    setPending(false);
    if (r.ok) onSaved(String(r.project_id), n);
    else setError(r.message ?? "failed");
  }
  return (
    <dialog ref={ref} aria-label="Save as project" onClose={() => !ref.current?.open && onClose()}>
      <form onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <p><input autoFocus aria-label="Project name" placeholder="Project name" value={name} maxLength={100} readOnly={pending}
          onChange={(e) => { typed.current = true; setName(e.target.value); }} /></p>
        {error && <p role="alert">{error}</p>}
        <button type="button" disabled={pending} onClick={onClose}>Cancel</button>{" "}
        <button type="submit" data-variant="primary" disabled={pending || !name.trim()}>{pending ? "Saving…" : "Save"}</button>
      </form>
    </dialog>
  );
}
