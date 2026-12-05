import { m2, PROVENANCE_LABEL, type RoomData } from "../lib/selection";

// Rooms of the shown floor with areas (to the inner wall faces); click one for its details.
export function RoomList({ rooms, onSelect }: { rooms: RoomData[]; onSelect: (r: RoomData) => void }) {
  if (!rooms.length) return null;
  return (
    <section aria-label="Rooms" className="rooms">
      <b className="caption">Rooms ({rooms.length})</b>
      <ul>
        {rooms.map((r) => (
          <li key={r.id}>
            <button type="button" data-variant="ghost" data-size="s" onClick={() => onSelect(r)}>{r.name}</button> <span>{m2(r.area)}</span>
            {r.name_source === "defaulted" && <small> [{PROVENANCE_LABEL.defaulted}]</small>}
          </li>
        ))}
      </ul>
    </section>
  );
}
