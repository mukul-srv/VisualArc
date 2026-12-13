// Words for the server's version diff. Anything not known here is shown under its own field name, never hidden.
import type { VersionChange, VersionSnapshot } from "./projects";

const SECTIONS: Record<string, string> = {
  floors: "Floors and edits",
  generation_ids: "Generation ids",
  params: "Floor parameters",
  parameters: "Project parameters",
  pairings: "Stair pairings",
  materials: "Materials",
  lighting: "Lighting",
  furnish_as: "Furnishing choices",
  furniture: "Furniture edits",
  viewpoints: "Saved views",
};

/** Floor id -> name; the later snapshot wins, a removed floor keeps its old name. */
export const floorNames = (from: VersionSnapshot, to: VersionSnapshot): Record<string, string> =>
  Object.fromEntries([...(from.floors ?? []), ...(to.floors ?? [])].map((f) => [f.id, f.name]));

/** "floor-0" -> "Ground (floor-0)", also for material keys ("floor-0/wall-1"). */
const named = (part: string, names: Record<string, string>) => {
  const id = part.split("/")[0];
  return Object.hasOwn(names, id) ? `${names[id]} (${id})${part.slice(id.length)}` : part;
};

export function groupChanges(changes: VersionChange[], names: Record<string, string>) {
  const groups = new Map<string, (VersionChange & { label: string })[]>();
  for (const c of changes) {
    const [section = "", ...rest] = c.path;
    const title = Object.hasOwn(SECTIONS, section) ? SECTIONS[section] : `Other field: ${section}`;
    const label = rest.map((p) => named(p, names)).join(" > ") || "whole value";
    groups.set(title, [...(groups.get(title) ?? []), { ...c, label }]);
  }
  return [...groups].map(([title, items]) => ({ title, items }));
}

/** A recorded value as text, in full. */
export const showValue = (v: unknown): string => (v === null ? "none" : typeof v === "string" ? v || '""' : JSON.stringify(v));
