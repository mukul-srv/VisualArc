import type { BuildingType, GenerationParams, Issue, Preflight } from "./api";

export const UNITS = ["mm", "cm", "m", "in", "ft"] as const;

export const BUILDING_TYPES: readonly BuildingType[] = ["residential", "commercial"];

// Empty height fields mean "use the preset"; the backend tags those values as assumed.
export type FormValues = {
  buildingType: BuildingType;
  wallHeight: string;
  ceilingHeight: string;
  units: string;
  scaleRatio: string; // "" = worked out by the engine
  doorHeight: string;
  windowHeight: string;
  windowSill: string;
};

// Blocking issues the parameter form itself resolves; they must not lock the button.
const FORM_RESOLVABLE = ["units_missing", "floor_split_unconfirmed"];

/** True when the drawing's size looks wrong for its units: the form then offers the units override. */
export const unitsDoubtful = (pre: Pick<Preflight, "issues">) =>
  pre.issues.some((i) => DOUBTFUL.includes(i.code));
// scale_unconfirmed / units_corrected: the size was asked or worked out, and the real unit can be chosen instead
const DOUBTFUL = ["units_implausible", "units_overridden", "units_corrected", "scale_unconfirmed"];

// Blocking issues a wrong unit can cause (walls too thin or too small to pair, markers missing their gaps)
const UNIT_SYMPTOMS = [
  "no_walls", "overlapping_wall_lines", "partial_wall_gap", "opening_marker_without_gap",
  "opening_marker_mismatch", "opening_marker_outside_wall", "opening_spans_multiple_gaps", "opening_host_mismatch",
];

/** Blocking issues the user cannot fix from the form. When the units look wrong, the geometry symptoms
 *  of reading them wrongly are not final (choosing the real units gets a fresh read); any other blocking
 *  issue still locks the button. */
export const unresolvable = (issues: Issue[], doubtful: boolean) =>
  issues.filter(
    (i) => i.severity === "blocking" && !FORM_RESOLVABLE.includes(i.code) && !(doubtful && UNIT_SYMPTOMS.includes(i.code)),
  );

function num(text: string, label: string, min: "positive" | "nonneg", errors: string[]): number | undefined {
  if (text.trim() === "") return undefined;
  const v = Number(text);
  if (!Number.isFinite(v) || (min === "positive" ? v <= 0 : v < 0)) {
    errors.push(`${label} must be a ${min === "positive" ? "positive" : "non-negative"} number (mm)`);
    return undefined;
  }
  return v;
}

/** Validates what the user typed. Empty fields are omitted: the backend fills them from the
 *  building-type preset and says so; only units (never defaultable) are required. */
export function buildRequest(
  pre: Preflight,
  f: FormValues,
): { ok: true; params: GenerationParams } | { ok: false; errors: string[] } {
  const errors: string[] = [];
  const wall_height = num(f.wallHeight, "Wall height", "positive", errors);
  const ceiling_height = num(f.ceilingHeight, "Ceiling height", "positive", errors);
  if (pre.needs.includes("units") && !f.units) errors.push("Drawing units are required (the DXF has none)");
  if (f.units && !(UNITS as readonly string[]).includes(f.units)) errors.push("Unknown units");
  const door_height = num(f.doorHeight, "Door height", "positive", errors);
  const window_height = num(f.windowHeight, "Window height", "positive", errors);
  const window_sill = num(f.windowSill, "Window sill", "nonneg", errors);
  if (errors.length) return { ok: false, errors };
  const params: GenerationParams = { upload_id: pre.upload_id, building_type: f.buildingType };
  // a unit chosen against a doubtful size replaces the header (explicit: it is then reported as overridden)
  const units_override = f.units && unitsDoubtful(pre) ? true : undefined;
  const set = { wall_height, ceiling_height, units: f.units || undefined, units_override, door_height, window_height, window_sill, scale_ratio: f.scaleRatio ? Number(f.scaleRatio) : undefined };
  for (const [k, v] of Object.entries(set)) if (v !== undefined) (params as Record<string, unknown>)[k] = v;
  return { ok: true, params };
}
