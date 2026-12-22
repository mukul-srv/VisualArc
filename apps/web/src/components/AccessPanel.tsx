"use client";

import { useCallback, useEffect, useState } from "react";
import { createLink, getAccess, grantAccess, removeAccess, revokeLink, setCommentsEnabled, type AccessInfo } from "../lib/projects";
import { viewerUrl } from "../lib/project";
import { HELP } from "../lib/help";
import { emitCommentsChanged } from "../lib/shell-events";
import { Hint } from "./Hint";
import { ConfirmDialog } from "./ConfirmDialog";
import styles from "./dashboard.module.css";
import CopyLink from "./CopyLink";

type Role = "viewer" | "editor";
type Pending = { kind: "remove"; email: string } | { kind: "revoke" };

/** Copy for the confirm dialog that guards Remove and Revoke link. */
export function pendingCopy(p: Pending): { label: string; text: string; confirmLabel: string } {
  return p.kind === "remove"
    ? { label: "Remove access", text: `Remove ${p.email} from this project? They lose access at once.`, confirmLabel: "Remove" }
    : { label: "Revoke link", text: "Revoke link? People with the old link lose access. A new link gets a new token.", confirmLabel: "Revoke link" };
}

/** A new email needs a free slot; changing an existing collaborator's role does not. */
export function addBlocked(info: AccessInfo, email: string): string | null {
  const e = email.trim().toLowerCase();
  const exists = [...info.collaborators, ...info.invites].some((x) => x.email === e);
  const used = info.collaborators.length + info.invites.length;
  if (!exists && used >= info.max_collaborators)
    return `Limit of ${info.max_collaborators} collaborators reached. Remove someone to invite more.`;
  return null;
}

// Owner-only sharing panel: collaborators and pending invites (role change, remove) and the read-only link.
export function AccessPanel({ projectId }: { projectId: string }) {
  const [info, setInfo] = useState<AccessInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [busy, setBusy] = useState(false);
  const [canComment, setCanComment] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);

  const apply = useCallback((r: Awaited<ReturnType<typeof getAccess>>) => {
    if (r.ok) {
      const { ok: _ok, ...rest } = r;
      void _ok;
      setInfo(rest as unknown as AccessInfo);
      setError(null);
    } else setError(r.message);
  }, []);
  useEffect(() => {
    void getAccess(projectId).then(apply);
  }, [projectId, apply]);

  async function act(call: () => ReturnType<typeof getAccess>, after?: () => void) {
    setBusy(true);
    const r = await call();
    if (!r.ok) setError(r.message);
    else {
      after?.();
      emitCommentsChanged();
      await getAccess(projectId).then(apply);
    }
    setBusy(false);
  }

  const link = info?.link_token ? `${window.location.origin}${viewerUrl(projectId, undefined, undefined, info.link_token)}` : null;
  const blocked = info ? addBlocked(info, email) : null;
  const used = info ? info.collaborators.length + info.invites.length : 0;
  const rows = info ? [
    ...info.collaborators.map((c) => ({ email: c.email, label: `${c.display_name} <${c.email}>`, role: c.role, canComment: c.can_comment })),
    ...info.invites.map((i) => ({ email: i.email, label: `${i.email} (invited, not registered yet)`, role: i.role, canComment: i.can_comment })),
  ] : [];
  const known = rows.some((r) => r.email === email.trim().toLowerCase()); // changed in the list, not by the add form
  return (
    <section aria-label="Sharing">
      <h2 tabIndex={-1}>Sharing<Hint text={`Invite people by email, or create a link that lets anyone look at the model. ${HELP.roles}`} /></h2>
      {error && <p role="alert" className={styles.error}>Error: {error}</p>}
      {notice && <p role="status">{notice}</p>}
      {!info && !error && <p role="status">Loading…</p>}
      {info && (
        <>
          <p>{used} of {info.max_collaborators} collaborator slots used (people with access plus pending invites).</p>
          {blocked && email.trim() && <p role="status">{blocked}</p>}
          {used >= info.max_collaborators && !email.trim() && <p role="status">Limit of {info.max_collaborators} collaborators reached. Remove someone to invite more.</p>}
          <label className={styles.row}>
            <input type="checkbox" checked={info.comments_enabled} disabled={busy} onChange={(e) => act(() => setCommentsEnabled(projectId, e.target.checked))} />
            Allow comments on this project
          </label>
          {!info.comments_enabled && <p role="status">Nobody can post comments while this is off; existing comments stay readable.</p>}
          <ul>
            {rows.map((r) => (
              <li key={r.email} className={styles.row}>
                {r.label}
                <select aria-label={`Role for ${r.email}`} value={r.role} disabled={busy}
                  onChange={(e) => act(() => grantAccess(projectId, r.email, e.target.value as Role))}>
                  <option value="viewer">viewer</option>
                  <option value="editor">editor</option>
                </select>
                {r.role === "viewer" && (
                  <label>
                    <input type="checkbox" aria-label={`${r.email} can comment`} checked={r.canComment} disabled={busy}
                      onChange={(e) => act(() => grantAccess(projectId, r.email, "viewer", undefined, e.target.checked))} /> Can comment
                  </label>
                )}
                <button type="button" disabled={busy} onClick={() => setPending({ kind: "remove", email: r.email })}>Remove</button>
              </li>
            ))}
          </ul>
          <form className={styles.row} onSubmit={(e) => { e.preventDefault(); void act(() => grantAccess(projectId, email.trim(), role, undefined, role === "viewer" && !known ? canComment : undefined), () => { setNotice(`Invited ${email.trim()}. They will see this project when they sign in.`); setEmail(""); setCanComment(true); }); }}>
            <label>Email <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
            <select aria-label="Role" value={role} onChange={(e) => setRole(e.target.value as Role)}>
              <option value="viewer">viewer</option>
              <option value="editor">editor</option>
            </select>
            {role === "viewer" && !known && (
              <label>
                <input type="checkbox" checked={canComment} onChange={(e) => setCanComment(e.target.checked)} /> New viewer can comment
              </label>
            )}
            <button type="submit" disabled={busy || !email.trim() || blocked !== null} title={blocked ?? (email.trim() ? undefined : "Enter an email first")}>Add</button>
          </form>
          <details>
            <summary>About invites to people without an account</summary>
            <p>Invites for emails without an account convert only when that person signs in with GitHub or Google using the same verified email. Someone who signs up with a password must be added again after registering.</p>
          </details>
          <h3>Read-only link<Hint text={HELP.link} /></h3>
          {link ? (
            <div className={styles.row}>
              <input readOnly aria-label="Share link" value={link} size={50} onFocus={(e) => e.currentTarget.select()} />
              <CopyLink link={link} />
              <button type="button" disabled={busy} onClick={() => setPending({ kind: "revoke" })}>Revoke link</button>
            </div>
          ) : (
            <button type="button" disabled={busy} onClick={() => act(() => createLink(projectId))}>Create read-only link</button>
          )}
        </>
      )}
      {pending && (() => {
        const c = pendingCopy(pending);
        return (
          <ConfirmDialog label={c.label} confirmLabel={c.confirmLabel} busy={busy}
            onCancel={() => setPending(null)}
            onConfirm={() => {
              const p = pending;
              setPending(null);
              if (p.kind === "remove") void act(() => removeAccess(projectId, p.email), () => setNotice(`Removed access for ${p.email}.`));
              else void act(() => revokeLink(projectId));
            }}>
            {c.text}
          </ConfirmDialog>
        );
      })()}
    </section>
  );
}
