"use client";

import { useEffect, useState, type Dispatch, type SetStateAction } from "react";
import { anchorNote, anchorText, listComments, MAX_BODY, pickTarget, postComment, targets, type Anchor, type Choice, type CommentList, type Level } from "../lib/comments";
import { shortDate } from "../lib/projects";
import { emitCommentsChanged, onCommentsChanged } from "../lib/shell-events";

/** Unsent text per target. Owned by the inspector, so it survives switching tabs, elements and projects. */
export type Draft = { text: string; label: string; generationId?: string; sending?: boolean; error?: string };
export type Drafts = Record<string, Draft>;

export function CommentsPanel({ projectId, anchor, choice, setChoice, drafts, setDrafts }: { projectId: string; anchor: Anchor | null; choice: Choice | undefined; setChoice: (f: (c: Choice | undefined) => Choice | undefined) => void; drafts: Drafts; setDrafts: Dispatch<SetStateAction<Drafts>> }) {
  const [data, setData] = useState<CommentList | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => onCommentsChanged(() => setTick((t) => t + 1)), []);
  useEffect(() => {
    let live = true;
    void listComments(projectId).then((r) => {
      if (!live) return;
      setLoadError(r.ok ? null : r.message);
      if (r.ok) setData(r);
      else if (r.status === 401 || r.status === 404) setData(null); // nothing to keep showing
    });
    return () => {
      live = false;
    };
  }, [projectId, tick]);

  const options = targets(projectId, anchor);
  const target = pickTarget(options, choice);
  const draft = target ? drafts[target.key] : undefined;
  const text = draft?.text ?? "";
  const length = [...text.trim()].length;
  const elsewhere = Object.entries(drafts).filter(([key, d]) => key !== target?.key && key.startsWith(`["${projectId}",`) && d.text.trim());
  const blocked = data?.blocked_reason ?? null;

  const patch = (key: string, d: Draft | null) =>
    setDrafts((all) => {
      const next = { ...all };
      if (d) next[key] = d;
      else delete next[key];
      return next;
    });

  // a kind held only because of typed text is let go once that text is posted or erased
  const release = (level: Level) => setChoice((c) => (c && !c.byUser && c.level === level ? undefined : c));

  function type(value: string) {
    if (!target) return;
    patch(target.key, value ? { text: value, label: target.label, generationId: draft?.generationId ?? target.generationId } : null);
    if (value) setChoice((c) => c ?? { level: target.level, byUser: false });
    else release(target.level);
  }

  async function post() {
    if (!target) return;
    const { key, label, level } = target;
    const sent: Draft = { text, label, generationId: draft?.generationId ?? target.generationId, sending: true };
    patch(key, sent);
    const r = await postComment(projectId, text, { ...target, generationId: sent.generationId });
    // by key: the user may be looking at another target or project by now
    if (r.ok) {
      patch(key, null);
      release(level);
    } else patch(key, { text: sent.text, label, generationId: r.status === 409 ? undefined : sent.generationId, error: r.message });
    if (r.ok || r.status === 403) emitCommentsChanged();
  }

  const refresh = (
    <button type="button" onClick={() => setTick((t) => t + 1)}>
      Refresh comments
    </button>
  );
  if (!data)
    return loadError ? (
      <>
        <p role="alert">Comments could not be loaded. {loadError}</p>
        {refresh}
      </>
    ) : (
      <p role="status">Loading comments…</p>
    );
  return (
    <section aria-label="Comments" style={{ overflowWrap: "anywhere" }}>
      {loadError && <p role="alert">Comments could not be refreshed. {loadError}</p>}
      {refresh}
      {data.comments.length === 0 ? (
        <p>No comments yet.</p>
      ) : (
        <ul aria-label="Comment list" className="notes">
          {data.comments.map((c) => (
            <li key={c.id}>
              <span className="note-face" aria-hidden="true">{c.author.charAt(0).toUpperCase()}</span>
              <b>{c.author}</b> <small className="note-time">{shortDate(c.created_at)}</small>
              <div className="note-body">{c.body}</div>
              <small className="note-anchor">
                {anchorText(c)}
                {anchorNote(c) && <>. {anchorNote(c)}</>}
              </small>
            </li>
          ))}
        </ul>
      )}
      {blocked && (
        <p role="status">
          {blocked === "user_off"
            ? "The project owner has turned commenting off for your access. You can still read comments."
            : data.can_manage
              ? "Comments are turned off for this project, so nobody can post. You can turn them on under Sharing."
              : "The project owner has turned comments off for this project, so nobody can post. Existing comments stay readable."}
        </p>
      )}
      {(!blocked || text || !target) && (
        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault();
            void post();
          }}
        >
          <label style={{ display: "block" }}>
            Comment on{" "}
            <select value={target?.level ?? choice?.level} onChange={(e) => setChoice(() => ({ level: e.target.value as Level, byUser: true }))} style={{ maxWidth: "100%" }}>
              {!target && (
                <option value={choice?.level} disabled>
                  No {choice?.level} in this view
                </option>
              )}
              {options.map((t) => (
                <option key={t.level} value={t.level}>
                  {t.label}
                </option>
              ))}
            </select>
          </label>
          {target ? (
            <label style={{ display: "block" }}>
              New comment
              <textarea
                rows={4}
                value={text}
                readOnly={draft?.sending}
                onChange={(e) => type(e.target.value)}
                style={{ display: "block", width: "100%", boxSizing: "border-box" }}
              />
            </label>
          ) : (
            <p role="status">The {choice?.level} you chose to comment on is not selected in this view, so nothing can be posted. Select it again, or choose another target.</p>
          )}
          {length > MAX_BODY && (
            <p role="alert">
              Too long: {length} of {MAX_BODY} characters.
            </p>
          )}
          {draft?.error && <p role="alert">Not posted. {draft.error}</p>}
          <button type="submit" disabled={!target || blocked !== null || draft?.sending || length === 0 || length > MAX_BODY}>{draft?.sending ? "Posting…" : "Post comment"}</button>
          <p>
            <small>Everyone with access to this project can read comments. Share-link visitors cannot.</small>
          </p>
        </form>
      )}
      {elsewhere.length > 0 && <p>Unsent text is also kept for: {elsewhere.map(([, d]) => d.label).join("; ")}.</p>}
    </section>
  );
}
