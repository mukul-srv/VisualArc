// Saved viewpoints: where the walker stood and looked, kept in the project (never in the drawing).
import { API_BASE, send, type Result } from "./api";

// `pos`: the eye in metres in the floor model's own frame; yaw and pitch in radians
export type Viewpoint = { id: string; name: string; floor_id: string; pos: [number, number, number]; yaw: number; pitch: number };
export type NewViewpoint = Omit<Viewpoint, "id">;

export const parseViewpoints = (x: unknown): Viewpoint[] =>
  (Array.isArray(x) ? (x as Partial<Viewpoint>[]) : []).filter(
    (v): v is Viewpoint =>
      !!v && typeof v.id === "string" && typeof v.name === "string" && typeof v.floor_id === "string" &&
      Array.isArray(v.pos) && v.pos.length === 3 && [...v.pos, v.yaw, v.pitch].every(Number.isFinite),
  );

type Reply = Result<{ viewpoints: Viewpoint[] }>;
const url = (pid: string) => `${API_BASE}/api/v1/projects/${pid}/viewpoints`;

export const addViewpoint = (pid: string, view: NewViewpoint, f: typeof fetch = fetch): Promise<Reply> =>
  send(() => f(url(pid), { method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify(view) }));

export const deleteViewpoint = (pid: string, id: string, f: typeof fetch = fetch): Promise<Reply> =>
  send(() => f(`${url(pid)}/${encodeURIComponent(id)}`, { method: "DELETE", credentials: "include" }));

/** One project's list as the server last gave it. Saves run one at a time, so a late answer cannot undo a newer
 *  one; an answer for a project no longer shown is dropped. */
export function createViews(show: (v: Viewpoint[]) => void, failed: (message: string) => void) {
  let project: string | null = null;
  let saved: Viewpoint[] = [];
  const pending: string[] = []; // the project of each save on its way
  let queue: Promise<unknown> = Promise.resolve();
  const emit = (v: Viewpoint[]) => show((saved = v));
  return {
    /** What the server holds (load or refresh). A refresh is ignored while a save for that project is on its
     *  way: its answer is newer. Another project's list always replaces this one. */
    reset(pid: string, v: Viewpoint[]) {
      if (pid === project && pending.includes(pid)) return;
      project = pid;
      emit(v);
    },
    /** `gone`: the id being deleted, dropped from the list when the server says it is not there. */
    run(pid: string, call: () => Promise<Reply>, gone?: string): Promise<boolean> {
      pending.push(pid);
      const done = queue.then(async () => {
        try {
          const r = await call().catch((): Reply => ({ ok: false, kind: "error", message: "The server sent an unreadable answer.", issues: [] }));
          if (pid !== project) return r.ok;
          if (r.ok) emit(parseViewpoints(r.viewpoints));
          else {
            if (gone && r.kind === "not_found") emit(saved.filter((v) => v.id !== gone));
            failed(r.message);
          }
          return r.ok;
        } finally {
          pending.splice(pending.indexOf(pid), 1);
        }
      });
      queue = done.catch(() => {}); // a throwing callback must not stop later saves
      return done;
    },
  };
}
