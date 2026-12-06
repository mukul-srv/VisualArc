"use client";

import { leaveDialog } from "../../lib/leave-dialog";
import { useEffect, useRef, useState } from "react";
import type { SavedLayout } from "../../lib/layouts";

/** Save the current layout under a name, or load or delete a saved one. Native modal <dialog>; mount only while open. */
export function LayoutDialog({ mode, layouts, exists, onSave, onLoad, onDelete, onClose }: { mode: "save" | "load"; layouts: SavedLayout[]; exists: (name: string) => boolean; onSave: (name: string) => void; onLoad: (l: SavedLayout) => void; onDelete: (name: string) => void; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [name, setName] = useState("");
  const [replacing, setReplacing] = useState(false);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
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
  const label = mode === "save" ? "Save layout" : "Load layout";
  return (
    <dialog ref={ref} aria-label={label} onClose={() => !ref.current?.open && onClose()} style={{ overflowWrap: "anywhere" }}>
      {mode === "save" ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const n = name.trim();
            if (!n) return;
            if (!replacing && exists(n)) return setReplacing(true);
            onSave(n);
          }}
        >
          <label>
            Layout name <input autoFocus maxLength={60} value={name} onChange={(e) => { setName(e.target.value); setReplacing(false); }} />
          </label>
          {replacing && <p role="alert">A layout named &quot;{name.trim()}&quot; exists. Replace it?</p>}
          <button type="submit" disabled={!name.trim()}>{replacing ? "Replace" : "Save"}</button>{" "}
          <button type="button" onClick={onClose}>Cancel</button>
        </form>
      ) : (
        <>
          {layouts.length === 0 && <p>No saved layouts yet.</p>}
          <ul style={{ listStyle: "none", padding: 0 }}>
            {layouts.map((l) => (
              <li key={l.name}>
                <button type="button" disabled={busy} onClick={() => { setBusy(true); onLoad(l); }}>Load {l.name}</button>{" "}
                {deleting === l.name ? (
                  <button type="button" onClick={() => { onDelete(l.name); setDeleting(null); }}>Confirm delete {l.name}</button>
                ) : (
                  <button type="button" disabled={busy} onClick={() => setDeleting(l.name)}>Delete {l.name}</button>
                )}
              </li>
            ))}
          </ul>
          {busy && <p role="status">Loading…</p>}
          <button type="button" onClick={onClose}>Close</button>
        </>
      )}
    </dialog>
  );
}
