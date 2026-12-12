import { API_BASE, send } from "./api";
import { nextId, pointInPolygon, type EditModel, type EditOp, type Pt } from "./plan-edit";

// Picture trace suggestions (R5 S3): walls and room names found in the picture, shown as ghosts. Nothing here is saved
// or built: a ghost only becomes a wall when the user accepts it, as a normal `add_wall` edit.
type Fetch = typeof fetch;

export type Ghost = { start: Pt; end: Pt; thickness: number; kind?: "double" | "single" }; // single: a one-line wall, its thickness is a default
export type SuggestedLabel = { text: string; at: Pt };
export type Suggestions = { walls: Ghost[]; labels: SuggestedLabel[]; truncated?: boolean; single_thickness?: number }; // truncated: a busy picture, only its longest lines were looked at

export const CONFIRMED_NOTE = "confirmed from picture suggestion"; // the server reads a note as "the user confirmed this"

export const getSuggestions = (pid: string, floorId: string, f: Fetch = fetch) =>
  send<Suggestions>(() => f(`${API_BASE}/api/v1/projects/${pid}/floors/${floorId}/underlay/suggestions`, { credentials: "include" }));

export const AUTO_NOTE = "built automatically from picture"; // same text as the server's PICTURE_AUTO_NOTE: it adds the low-confidence issue

/** The edit that accepts a ghost: a normal new wall, with the note that says it came from a suggestion. */
export const acceptOp = (id: string, g: Ghost, note = CONFIRMED_NOTE): EditOp => ({ op: "add_wall", id, start: g.start, end: g.end, thickness: g.thickness, note });

/** The edits that accept `ghosts`, with ids that continue after `ops`. */
export function acceptOps(ghosts: Ghost[], ops: EditOp[], note = CONFIRMED_NOTE): EditOp[] {
  const out: EditOp[] = [];
  for (const g of ghosts) out.push(acceptOp(nextId([...ops, ...out]), g, note));
  return out;
}

/** Accepting `list` out of `found`: the edits and the ghosts left, or an error (at the edit limit nothing changes, the ghosts stay). */
export function acceptPlan(list: Ghost[], found: Ghost[], allOps: EditOp[], used: number, max: number, note = CONFIRMED_NOTE):
  { ok: true; ops: EditOp[]; rest: Ghost[] } | { ok: false; error: string } {
  const ops = acceptOps(list, allOps, note);
  if (used + ops.length > max) return { ok: false, error: `Too many edits at once (at most ${max}): save first, then accept the rest.` };
  return { ok: true, ops, rest: found.filter((g) => !list.includes(g)) };
}

/** The suggested walls to show: one-line walls only when the user asked for them. */
export const visibleGhosts = (found: Ghost[], singles: boolean): Ghost[] => (singles ? found : found.filter((g) => g.kind !== "single"));

/** A tap on this wall drops it: it came from "Accept all". Ids stay in `review` until save, so an undone drop can be dropped again. */
export const inReview = (review: string[], wall: { handles: string[] }): boolean => wall.handles.some((h) => review.includes(h));

/** Distance from `p` to the segment of `g` (plan mm). */
function distance(g: Ghost, p: Pt): number {
  const [dx, dy] = [g.end[0] - g.start[0], g.end[1] - g.start[1]];
  const t = Math.max(0, Math.min(1, ((p[0] - g.start[0]) * dx + (p[1] - g.start[1]) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(p[0] - (g.start[0] + t * dx), p[1] - (g.start[1] + t * dy));
}

/** The ghost under `p` (the nearest within its half thickness plus `tol`), or null. */
export function ghostAt(ghosts: Ghost[], p: Pt, tol: number): Ghost | null {
  let best: Ghost | null = null;
  let bestD = Infinity;
  for (const g of ghosts) {
    const d = distance(g, p);
    if (d <= g.thickness / 2 + tol && d < bestD) [best, bestD] = [g, d];
  }
  return best;
}

/** The ghosts that lie wholly inside the box spanned by `a` and `b` (a box-select). */
export function ghostsIn(ghosts: Ghost[], a: Pt, b: Pt): Ghost[] {
  const [x0, x1, y0, y1] = [Math.min(a[0], b[0]), Math.max(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[1], b[1])];
  return ghosts.filter((g) => [g.start, g.end].every((p) => p[0] >= x0 && p[0] <= x1 && p[1] >= y0 && p[1] <= y1));
}

export type Chip = { text: string; at: Pt; point: Pt };

/** Room-name chips: a suggested name whose spot lies inside a room that does not carry that name yet. */
export function chips(labels: SuggestedLabel[], m: EditModel): Chip[] {
  return labels.flatMap((l) => {
    const r = m.rooms.find((x) => pointInPolygon(l.at, x.polygon));
    return r && r.name.toLowerCase() !== l.text.toLowerCase() ? [{ text: l.text, at: l.at, point: r.label_point }] : [];
  });
}
