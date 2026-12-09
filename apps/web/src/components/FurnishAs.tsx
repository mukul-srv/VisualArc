import type { RoomType } from "../lib/furnish";
import { FURNISH_AS } from "../lib/furnish-as";

export type EmptyRoom = { room: string; name: string; type: RoomType | null; fitted: boolean };

/** The shown floor's rooms whose names say nothing, and what the user wants staged in each. Without `onChoose`
 *  (viewer role, share link, older version) it only reports the choices. */
export function FurnishAs({ floorName, rooms, onChoose }: { floorName: string; rooms: EmptyRoom[]; onChoose?: (room: string, type: RoomType | null) => void }) {
  if (!rooms.length) return null;
  const twice = new Set(rooms.map((r) => r.name).filter((n, i, all) => all.indexOf(n) !== i));
  return (
    <details className="vm-sub furnish-as">
      <summary>Furnish as… ({rooms.length} on {floorName})</summary>
      <ul>
        {rooms.map((r) => {
          const name = twice.has(r.name) ? `${r.name} (${r.room})` : r.name;
          return (
            <li key={r.room}>
              <span>{name}</span>
              {onChoose ? (
                <select aria-label={`Furnish ${name} as`} value={r.type ?? ""} onChange={(e) => onChoose(r.room, (e.target.value || null) as RoomType | null)}>
                  <option value="">Leave empty</option>
                  {Object.entries(FURNISH_AS).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                </select>
              ) : (
                <span>{r.type ? FURNISH_AS[r.type] : "Empty"}</span>
              )}
              {r.type && !r.fitted && <span>Nothing fits in this room.</span>}
            </li>
          );
        })}
      </ul>
      <span>Types here were chosen by a project editor, not read from the drawing. The pieces are staged by rule.</span>
    </details>
  );
}
