// Furniture edits: the user's ordered op list for a floor, replayed over the rule-based staging. Pure.
// Piece ids are positional (`<room>-<kind>-<n>`) and change when a plan changes, so each op carries `at` (a point
// inside the piece's room when the edit was made). An op whose piece is gone, whose room no longer holds `at`, or
// whose swap kind no longer fits the piece is returned in `dropped` for the user to see, never applied elsewhere.
import { API_BASE, send } from "./api";
import { corners, distToSeg, inside, SIZES, type Kind, type Piece, type Pt, type Result, type RoomIn } from "./furnish";
import type { Entry } from "./furniture-models";

export const MAX_FURNITURE_OPS = 500; // the server's cap (api building.py)

export type FurnitureOp =
  | { op: "move"; piece: string; at: Pt; x: number; y: number; rot: number }
  | { op: "swap"; piece: string; at: Pt; kind: Kind; model?: string | null }
  | { op: "delete"; piece: string; at: Pt }
  | { op: "add"; id: string; room_at: Pt; kind: Kind; x: number; y: number; rot: number };
export type Dropped = { op: FurnitureOp; why: "piece_gone" | "room_changed" | "kind_changed" | "no_room" | "model_unknown" | "id_taken" };

export const DROPPED_WHY: Record<Dropped["why"], string> = {
  id_taken: "its piece id is already used", model_unknown: "its model is not in the catalogue", piece_gone: "its piece is gone", room_changed: "its room changed", kind_changed: "it no longer fits that piece", no_room: "there is no room there",
};
export const droppedNote = (n: number) => `${n} furniture ${n === 1 ? "edit" : "edits"} no longer fit the plan and ${n === 1 ? "was" : "were"} left out.`;

export const KINDS = Object.keys(SIZES) as Kind[];
// kinds that fill the same slot: a swap stays within one group
const SLOTS: Kind[][] = [
  ["sofa", "armchair", "bench"], ["chair", "stool"], ["coffee-table", "side-table"], ["dining-table", "desk", "island"],
  ["console", "sideboard", "tv-unit"], ["wardrobe", "bookcase", "shelving"], ["bedside", "side-table", "boxes"],
  ["plant", "floor-lamp"], ["rug", "runner"], ["counter", "vanity"],
];
export const slotKinds = (kind: Kind): Kind[] => [kind, ...new Set(SLOTS.filter((s) => s.includes(kind)).flat().filter((k) => k !== kind))];

export type SwapOption = { kind: Kind; model?: string; label: string };
/** What a piece of `kind` may become: each same-slot kind as the viewer's own choice, plus every catalogue model of those kinds. */
export function swapOptions(kind: Kind, index: readonly Entry[] | null): SwapOption[] {
  return slotKinds(kind).flatMap((k) => {
    const models = (index ?? []).filter((e) => e.kind === k);
    return [{ kind: k, label: k.replace("-", " ") }, ...models.map((e, i) => ({ kind: k, model: e.file, label: `${k.replace("-", " ")} ${i + 1}` }))];
  });
}

const holesOf = (r: RoomIn) => r.holes ?? [];
export const inRoom = (r: RoomIn, p: Pt) => inside(p, r.polygon) && !holesOf(r).some((h) => inside(p, h));

/** A point well inside the room (the sampled point farthest from every wall): where an Add starts and what `at` records. */
export function innerPoint(r: RoomIn): Pt {
  const xs = r.polygon.map((p) => p[0]), ys = r.polygon.map((p) => p[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const rings = [r.polygon, ...holesOf(r)];
  let best: Pt = r.polygon[0], bestD = -1;
  const N = 24;
  for (let j = 0; j <= N; j++)
    for (let i = 0; i <= N; i++) {
      const p: Pt = [x0 + ((x1 - x0) * i) / N, y0 + ((y1 - y0) * j) / N];
      if (!inRoom(r, p)) continue;
      const d = Math.min(...rings.flatMap((ring) => ring.map((a, k) => distToSeg(p, a, ring[(k + 1) % ring.length]))));
      if (d > bestD) [best, bestD] = [p, d];
    }
  return bestD < 0 ? best : [Math.round(best[0]), Math.round(best[1])];
}

type Foot = { x: number; y: number; rot: number; w: number; d: number };
/** True when the whole footprint stands inside the room (its corners, drawn 5 mm in: a piece flush against a wall fits). */
export const fits = (r: RoomIn, b: Foot) => corners({ ...b, w: b.w - 10, d: b.d - 10 }).every((c) => inRoom(r, c));
/** The nearest spot to (x, y) where the footprint fits in the room: itself, else pulled toward the room's inner point. */
export function keepInRoom(r: RoomIn, b: Foot): { x: number; y: number } {
  if (fits(r, b)) return { x: b.x, y: b.y };
  const c = innerPoint(r);
  const at = (t: number) => ({ ...b, x: c[0] + (b.x - c[0]) * t, y: c[1] + (b.y - c[1]) * t });
  if (!fits(r, at(0))) return { x: c[0], y: c[1] }; // it cannot fit anywhere: leave it in the middle
  let [lo, hi] = [0, 1];
  for (let i = 0; i < 14; i++) {
    const mid = (lo + hi) / 2;
    if (fits(r, at(mid))) lo = mid;
    else hi = mid;
  }
  const p = at(lo);
  return { x: p.x, y: p.y }; // not rounded: a rounded point can fall back out by half a millimetre
}

const sizeOf = (kind: Kind) => ({ w: SIZES[kind][0], d: SIZES[kind][1], h: SIZES[kind][2] });
const roomOf = (rooms: readonly RoomIn[], at: Pt) => rooms.find((r) => inRoom(r, at));

/** The staged pieces with the ops applied in order. `rooms`: the floor's current rooms (their ids and outlines decide what an op still means). `catalogue`: undefined while it loads, null when it failed (a swap to a model not found in it is dropped). */
export function applyFurnitureOps(result: Pick<Result, "pieces">, ops: readonly FurnitureOp[], rooms: readonly RoomIn[], catalogue?: readonly Entry[] | null): { pieces: Piece[]; dropped: Dropped[] } {
  const pieces = result.pieces.map((p) => ({ ...p }));
  const dropped: Dropped[] = [];
  for (const op of ops) {
    if (op.op === "add") {
      const room = roomOf(rooms, op.room_at);
      if (!room) dropped.push({ op, why: "no_room" });
      else if (!KINDS.includes(op.kind)) dropped.push({ op, why: "kind_changed" });
      else if (pieces.some((p) => p.id === op.id)) dropped.push({ op, why: "id_taken" });
      else {
        const s = sizeOf(op.kind);
        const at = keepInRoom(room, { x: op.x, y: op.y, rot: op.rot, w: s.w, d: s.d });
        pieces.push({ id: op.id, room: room.id, kind: op.kind, ...at, rot: op.rot, ...s, source: "user_provided" });
      }
      continue;
    }
    if (op.op === "swap" && op.model && catalogue === undefined) continue; // not checkable yet: replayed once the catalogue has loaded (not a drop)
    const i = pieces.findIndex((p) => p.id === op.piece);
    const room = i < 0 ? null : rooms.find((r) => r.id === pieces[i].room);
    if (i < 0) dropped.push({ op, why: "piece_gone" });
    else if (!room || !inRoom(room, op.at)) dropped.push({ op, why: "room_changed" });
    else if (op.op === "delete") pieces.splice(i, 1);
    else if (op.op === "move") pieces[i] = { ...pieces[i], x: op.x, y: op.y, rot: op.rot, source: "user_provided" };
    else if (!slotKinds(pieces[i].kind).includes(op.kind)) dropped.push({ op, why: "kind_changed" });
    else if (op.model && !(catalogue ?? []).some((e) => e.file === op.model && e.kind === op.kind)) dropped.push({ op, why: "model_unknown" }); // a model is only ever looked up in the catalogue, never used as a path
    else {
      const p = pieces[i];
      const s = op.kind === p.kind ? { w: p.w, d: p.d, h: p.h } : { w: Math.min(p.w, SIZES[op.kind][0]), d: Math.min(p.d, SIZES[op.kind][1]), h: SIZES[op.kind][2] };
      const { model: _old, ...rest } = p; // eslint-disable-line @typescript-eslint/no-unused-vars
      pieces[i] = { ...rest, kind: op.kind, ...s, ...(op.model ? { model: op.model } : {}), source: "user_provided" };
    }
  }
  return { pieces, dropped };
}

/** Add `op`; a move straight after a move of the same piece replaces it (one drag or one turn is one undo step). */
export function pushOp(ops: readonly FurnitureOp[], op: FurnitureOp): FurnitureOp[] {
  const last = ops[ops.length - 1];
  const same = last && last.op === "move" && op.op === "move" && last.piece === op.piece;
  return [...(same ? ops.slice(0, -1) : ops), op];
}
/** Undo the last edit. */
export const undoOp = (ops: readonly FurnitureOp[]): FurnitureOp[] => ops.slice(0, -1);
/** Forget every edit made in `room` (an op belongs to the room holding its `at`). */
export const resetRoom = (ops: readonly FurnitureOp[], room: RoomIn): FurnitureOp[] =>
  ops.filter((o) => !inRoom(room, o.op === "add" ? o.room_at : o.at));
/** A new id for an added piece. */
export const newPieceId = (ops: readonly FurnitureOp[], pieces: readonly Piece[]) => {
  let n = ops.filter((o) => o.op === "add").length + 1;
  while (pieces.some((p) => p.id === `user-${n}`) || ops.some((o) => o.op === "add" && o.id === `user-${n}`)) n++;
  return `user-${n}`;
};

// ---- saving
const num = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const pt = (v: unknown): v is Pt => Array.isArray(v) && v.length === 2 && v.every(num);
/** Server data to ops: whatever is not a well-formed op is left out (the server validates the same shape). */
export function parseOps(x: unknown): FurnitureOp[] {
  if (!Array.isArray(x)) return [];
  const kind = (v: unknown) => KINDS.includes(v as Kind);
  return x.filter((e): e is FurnitureOp => {
    const o = e as Record<string, unknown> | null;
    if (!o || typeof o !== "object") return false;
    switch (o.op) {
      case "move": return typeof o.piece === "string" && pt(o.at) && num(o.x) && num(o.y) && num(o.rot);
      case "swap": return typeof o.piece === "string" && pt(o.at) && kind(o.kind) && (o.model == null || typeof o.model === "string");
      case "delete": return typeof o.piece === "string" && pt(o.at);
      case "add": return typeof o.id === "string" && pt(o.room_at) && kind(o.kind) && num(o.x) && num(o.y) && num(o.rot);
      default: return false;
    }
  });
}
export type FurnitureMap = Record<string, FurnitureOp[]>; // floor id -> ops
export const parseFurniture = (x: unknown): FurnitureMap =>
  Object.fromEntries(Object.entries((x ?? {}) as Record<string, unknown>).map(([k, v]) => [k, parseOps(v)]).filter(([, v]) => (v as FurnitureOp[]).length));

export const putFurniture = (pid: string, floorId: string, ops: readonly FurnitureOp[], generationId: string, f: typeof fetch = fetch) =>
  send<{ furniture: FurnitureMap }>(() =>
    f(`${API_BASE}/api/v1/projects/${pid}/floors/${floorId}/furniture`, {
      method: "PUT",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ops, generation_id: generationId }),
    }),
  );

type Put = (ops: FurnitureOp[]) => Promise<{ ok: true; furniture: FurnitureMap } | { ok: false; message: string }>;

/** One floor's edits: shows each change at once and saves them one at a time (the PUT replaces the list, so each
 *  save sends the newest list and a quick second edit cannot be overwritten by the first's answer). A failed save
 *  falls back to what the server holds, once nothing newer is waiting. */
export function createFurnitureEdits(show: (ops: FurnitureOp[]) => void, failed: (message: string) => void) {
  let saved: FurnitureOp[] = [];
  let want: FurnitureOp[] = [];
  let waiting = 0;
  let late: FurnitureOp[] | null = null; // a reset that arrived mid-save: applied once the queue drains
  let queue = Promise.resolve();
  const same = (a: readonly FurnitureOp[], b: readonly FurnitureOp[]) => JSON.stringify(a) === JSON.stringify(b);
  return {
    get ops() { return want; },
    /** What the server holds (load or refresh). Held back while a save is on its way (a save that succeeds is newer). */
    reset(ops: FurnitureOp[]) {
      if (waiting) return void (late = ops);
      saved = want = ops;
      show(want);
    },
    set(ops: FurnitureOp[], put: Put, floorId: string): Promise<void> {
      want = ops;
      show(want);
      waiting++;
      return (queue = queue.then(async () => {
        if (!same(want, saved)) {
          const r = await put(want);
          if (r.ok) {
            saved = parseFurniture(r.furniture)[floorId] ?? [];
            late = null; // our save answered after it: this is newer, and a stale list must not be saved back over it
          } else {
            failed(r.message);
            if (waiting === 1) want = saved; // nothing newer queued: show what the server holds
          }
        }
        waiting--;
        if (!waiting && late) {
          saved = want = late;
          late = null;
        }
        show(want);
      }));
    },
  };
}
