"use client";

import { useEffect, useState } from "react";
import { shareLink } from "../lib/project";
import { createLink, getAccess, revokeLink } from "../lib/projects";
import CopyLink from "./CopyLink";

/** The share body: one read-only link. Create makes it, Copy puts the clean URL on the clipboard, Revoke stops it.
 *  Collaborators by email stay in the project's Sharing tab. Mount only while shown (it fetches). */
export function ShareLink({ projectId }: { projectId: string }) {
  const [token, setToken] = useState<string | null | undefined>(undefined); // undefined: still loading
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    void getAccess(projectId).then((r) => {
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
    <div className="share-link">
      {token === undefined && !error && <p role="status" className="share-quiet">Loading…</p>}
      {link ? (
        <>
          <div className="share-field">
            <input readOnly aria-label="Share link" value={link} onFocus={(e) => e.currentTarget.select()} />
            <CopyLink link={link} inline />
          </div>
          <p className="share-row">
            <span className="share-quiet">Anyone with the link can view</span>
            <button type="button" data-variant="ghost" data-size="s" disabled={busy} onClick={() => run(() => revokeLink(projectId), () => null)}>Revoke</button>
          </p>
        </>
      ) : (
        token === null && (
          <p className="share-row">
            <span className="share-quiet">Anyone with the link can view</span>
            <button type="button" data-variant="primary" data-size="s" disabled={busy} onClick={() => run(() => createLink(projectId), (r) => String(r.token ?? "") || null)}>Create link</button>
          </p>
        )
      )}
      {error && <p role="alert" className="error-text">{error}</p>}
    </div>
  );
}
