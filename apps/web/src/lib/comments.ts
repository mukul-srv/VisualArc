import { API_BASE, send, type Result } from "./api";

export type Comment = {
  id: string;
  author: string;
  body: string;
  created_at: string;
  floor_id: string | null;
  floor_name: string | null;
  element_id: string | null;
  anchor_state: "current" | "floor_changed" | "floor_removed";
};
export type CommentList = { comments: Comment[]; blocked_reason: "project_off" | "user_off" | null; can_manage: boolean };

/** What the focused tab shows, as far as a comment can be attached to it. */
export type Anchor = { projectId: string; floorId: string; floorName: string; generationId: string; elementId?: string; elementLabel?: string };
export type Level = "project" | "floor" | "element";
export type Target = { level: Level; key: string; label: string; floorId?: string; elementId?: string; generationId?: string };

/** The target kind in force for a project: picked in the list (`byUser`), or held because text was typed there. */
export type Choice = { level: Level; byUser: boolean };

/** null: the chosen kind is not available here. Never substitute another one, the text would change target. */
export function pickTarget(options: Target[], choice: Choice | undefined): Target | null {
  return choice ? (options.find((t) => t.level === choice.level) ?? null) : options[options.length - 1];
}

export const MAX_BODY = 2000;

/** The places a new comment can go from here, least specific first. `key` identifies the place (drafts are kept per key). */
export function targets(projectId: string, anchor: Anchor | null): Target[] {
  const make = (level: Level, label: string, floorId?: string, elementId?: string): Target => ({
    level, label, floorId, elementId, generationId: floorId ? anchor!.generationId : undefined,
    key: JSON.stringify([projectId, floorId ?? null, elementId ?? null]),
  });
  const out = [make("project", "The whole project")];
  if (anchor?.projectId !== projectId) return out;
  out.push(make("floor", `Floor: ${anchor.floorName}`, anchor.floorId));
  if (anchor.elementId) out.push(make("element", `${anchor.elementLabel ?? "Element"} ${anchor.elementId} (floor ${anchor.floorName})`, anchor.floorId, anchor.elementId));
  return out;
}

export function anchorText(c: Comment): string {
  if (!c.floor_id) return "On the project";
  const floor = `floor ${c.floor_name}`;
  return c.element_id ? `On element ${c.element_id}, ${floor}` : `On ${floor}`;
}

export function anchorNote(c: Comment): string | null {
  if (c.anchor_state === "floor_removed") return "That floor is no longer in the project.";
  if (c.anchor_state === "floor_changed") return `The floor's model has changed since this comment${c.element_id ? "; this element id may now mean something else" : ""}.`;
  return null;
}

export type CommentError = { status: number; message: string };

/** Plain wording per failure; `status` 0 is a network failure. */
export function commentError(status: number, detail: string): string {
  if (status === 401) return "Your session has expired. Sign in again (in another browser tab, to keep this text).";
  if (status === 403) return `Not allowed: ${detail}.`;
  if (status === 404) return `Not found, or you no longer have access (${detail}).`;
  if (status === 409) return "This floor changed since you started writing. Check the target, then post again; if this repeats, close the tab and reopen it.";
  if (status === 422) return `Not accepted: ${detail}`;
  if (status === 429) return "Too many requests. Wait a moment, then try again.";
  if (status === 503) return `Temporarily unavailable: ${detail}`;
  return detail;
}

type Fetch = typeof fetch;
async function request<T>(path: string, init: RequestInit, f: Fetch): Promise<({ ok: true } & T) | ({ ok: false } & CommentError)> {
  let status = 0;
  let r: Result<T>;
  try {
    r = await send<T>(async () => {
      const res = await f(`${API_BASE}/api/v1${path}`, { credentials: "include", ...init });
      status = res.status;
      return res;
    });
  } catch {
    return { ok: false, status, message: "The server sent an unreadable answer. Refresh to see what was saved." };
  }
  return r.ok ? r : { ok: false, status, message: commentError(status, r.message) };
}

export const listComments = (pid: string, f: Fetch = fetch) => request<CommentList>(`/projects/${pid}/comments`, {}, f);
export const postComment = (pid: string, body: string, t: Pick<Target, "floorId" | "elementId" | "generationId">, f: Fetch = fetch) =>
  request<Comment>(`/projects/${pid}/comments`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ body, floor_id: t.floorId, element_id: t.elementId, generation_id: t.generationId }),
  }, f);
