// "Furnish as": the user's own choice of what to stage in a room whose name says nothing. Saved in the project
// (never in the drawing or the canonical model); the pieces it produces stay staged (inferred / defaulted).
import { API_BASE, send } from "./api";
import { inside, type FloorIn, type Pt, type RoomType } from "./furnish";

export const FURNISH_AS: Record<RoomType, string> = {
  living: "Living room", bedroom: "Bedroom", kitchen: "Kitchen", dining: "Dining room",
  bath: "Bathroom", study: "Study", hall: "Hall", store: "Store room",
};
// `at`: a point inside the chosen room, set by the server (absent only while the save is on its way)
export type Choice = { type: RoomType; source: "user_provided"; at?: Pt };
export type FurnishMap = Record<string, Choice>; // "<floor id>/<room id>"

export function parseFurnishAs(x: unknown): FurnishMap {
  const ok = Object.entries((x ?? {}) as Record<string, Partial<Choice> | null>).filter(
    ([, c]) => !!c && Object.hasOwn(FURNISH_AS, c.type as string) && c.source === "user_provided" && Array.isArray(c.at) && c.at.length === 2 && c.at.every(Number.isFinite),
  );
  return Object.fromEntries(ok) as FurnishMap;
}

/** The floor with each room marked with the user's choice. Room ids are renumbered when a plan changes, so a
 *  choice whose point is no longer inside that room is not applied to it. */
export function withChoices<F extends FloorIn>(floor: F, floorId: string, map: FurnishMap): F {
  return {
    ...floor,
    rooms: floor.rooms.map((r) => {
      const c = map[`${floorId}/${r.id}`];
      if (!c || (c.at && (!inside(c.at, r.polygon) || r.holes?.some((h) => inside(c.at!, h))))) return r;
      return { ...r, as: c.type };
    }),
  };
}

export const putFurnishAs = (pid: string, floorId: string, roomId: string, type: RoomType | null, generationId: string, f: typeof fetch = fetch) =>
  send<{ furnish_as: FurnishMap }>(() =>
    f(`${API_BASE}/api/v1/projects/${pid}/floors/${floorId}/rooms/${roomId}/furnish-as`, {
      method: "PUT",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ type, generation_id: generationId }),
    }),
  );

type Put = () => Promise<{ ok: true; furnish_as: FurnishMap } | { ok: false; message: string }>;

/** Shows a choice at once and saves one at a time, in the order made. A failed save drops only its own change. */
export function createChoices(show: (m: FurnishMap) => void, failed: (message: string) => void) {
  let saved: FurnishMap = {};
  let pending: { key: string; type: RoomType | null }[] = [];
  let queue = Promise.resolve();
  const emit = () => {
    const out = { ...saved };
    for (const p of pending) {
      if (p.type) out[p.key] = { type: p.type, source: "user_provided" };
      else delete out[p.key];
    }
    show(out);
  };
  return {
    /** What the server holds (load or refresh). Ignored while a save is on its way: its answer is newer. */
    reset(map: FurnishMap) {
      if (pending.length) return;
      saved = map;
      emit();
    },
    set(key: string, type: RoomType | null, put: Put): Promise<void> {
      const change = { key, type };
      pending.push(change);
      emit();
      return (queue = queue.then(async () => {
        const r = await put();
        pending = pending.filter((p) => p !== change);
        if (r.ok) saved = parseFurnishAs(r.furnish_as);
        else failed(r.message);
        emit();
      }));
    },
  };
}
