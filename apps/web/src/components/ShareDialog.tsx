"use client";

import { useEffect, useRef, useState } from "react";
import { leaveDialog } from "../lib/leave-dialog";
import { HELP } from "../lib/help";
import { shareLink } from "../lib/project";
import { createLink, getAccess, revokeLink } from "../lib/projects";
import CopyLink from "./CopyLink";
import { Hint } from "./Hint";

/** Share in place: one click makes the project's read-only link (can view), Copy puts the clean URL on the clipboard,
 *  Revoke stops it. Collaborators by email stay in the project's Sharing tab. Mount only while open. */
export function ShareDialog({ projectId, onClose }: { projectId: string; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [token, setToken] = useState<string | null | undefined>(undefined); // undefined: still loading
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const d = ref.current;
    const opener = document.activeElement as HTMLElement | null;
    d?.showModal();
    d?.focus(); // not the ? hint in the heading: its text would open over the buttons
    return () => {
      d?.close();
      leaveDialog(d);
      opener?.focus?.();
    };
  }, []);
  useEffect(() => {
    let live = true;
    getAccess(projectId).then((r) => {
      if (!live) return;
      if (r.ok) setToken((r.link_token as string | null) ?? null);
      else setError(r.message);
    });
    return () => {
      live = false;
    };
  }, [projectId]);
  const run = async (call: () => ReturnType<typeof createLink>, next: (r: Record<string, unknown>) => string | null) => {
    setBusy(true);
    try {
      const r = await call();
      if (r.ok) {
        setError(null);
        setToken(next(r));
      } else setError(r.message);
    } catch {
      setError("Could not reach the server.");
    } finally {
      setBusy(false);
    }
  };
  const link = token ? shareLink(window.location.origin, projectId, token) : null;
  return (
    <dialog ref={ref} aria-label="Share" tabIndex={-1} onClose={() => !ref.current?.open && onClose()}>
      <h2>Share<Hint text={HELP.link} /></h2>
      {token === undefined && !error && <p role="status">Loading…</p>}
      {link ? (
        <p>
          <label>Can view <input readOnly aria-label="Share link" value={link} size={40} onFocus={(e) => e.currentTarget.select()} /></label>{" "}
          <CopyLink link={link} />{" "}
          <button type="button" disabled={busy} onClick={() => run(() => revokeLink(projectId), () => null)}>Revoke</button>
        </p>
      ) : (
        token === null && <p><button type="button" data-variant="primary" disabled={busy} onClick={() => run(() => createLink(projectId), (r) => String(r.token ?? "") || null)}>Create link (can view)</button></p>
      )}
      {error && <p role="alert" className="error-text">{error}</p>}
      <button type="button" onClick={onClose}>Done</button>
    </dialog>
  );
}
