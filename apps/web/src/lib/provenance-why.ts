// "Why" text for the Provenance tab. The model records no reasons: everything here is a fixed explanation of the source
// tag or issue code the engine did record. An unknown tag or code is called unknown, never guessed.
import type { Issue } from "./api";
import { catalogEntry } from "./issues";
import { describeElement, describeOpening, describeRoom, refs, type ElementData, type OpeningData, type Panel, type Provenance, type RoomData } from "./selection";
import type { Selection } from "./plan-edit";

const WHY: Record<Provenance, string> = {
  source_extracted: "Read from the source file.",
  user_provided: "Supplied by a person, not read from the source file.",
  defaulted: "A default value was used.",
  inferred: "Inferred by the engine, not read from the source file.",
  user_modified: "Changed by a user in the editor.",
};

export const whySource = (tag: string): string => (Object.hasOwn(WHY, tag) ? WHY[tag as Provenance] : `Unknown source tag "${tag}": no explanation available.`);

export const whyIssue = (code: string): { title: string; help: string } =>
  catalogEntry(code) ?? { title: `Unknown issue code "${code}"`, help: "No explanation available for this code." };

/** Issues that name one of the element's source entities (`sources` as "layer:handle", from a Panel). */
export const issuesFor = (sources: string[], issues: Issue[]): Issue[] => issues.filter((i) => refs(i.sources).some((r) => sources.includes(r)));

/** The parts of a canonical.json floor the plan editor can select. */
export type CanonicalFloor = { walls?: ElementData[]; openings?: OpeningData[]; rooms?: RoomData[] };

/** The saved model's record of a plan selection, or null when the saved model has no such element. */
export function planElement(floor: CanonicalFloor, sel: Selection): Panel | null {
  if (sel.kind === "room") {
    const r = floor.rooms?.find((x) => x.id === sel.id);
    return r ? describeRoom(r) : null;
  }
  if (sel.kind === "opening") {
    const o = floor.openings?.find((x) => x.id === sel.id);
    return o ? describeOpening(o) : null;
  }
  const w = floor.walls?.find((x) => x.id === sel.id);
  return w ? describeElement({ ...w, openings: floor.openings?.filter((o) => o.wall_id === w.id) }) : null;
}
