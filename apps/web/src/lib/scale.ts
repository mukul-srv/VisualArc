import type { DrawingScale, Issue } from "./api";
import { UNITS } from "./params";

// Presentation of the drawing's scale (real size / size in the drawing's units). The engine decides it; nothing here
// reads geometry beyond measuring the two points the user clicked.
export const MAX_RATIO = 100_000;

/** The N the user typed, or null when it is not a number above 0 and at most MAX_RATIO. */
export function parseRatio(text: string): number | null {
  const n = Number(text.trim());
  return text.trim() !== "" && n > 0 && n <= MAX_RATIO ? n : null;
}

export const roundRatio = (n: number) => Number(n.toPrecision(4));

export function scaleLabel(s: DrawingScale | null | "mixed"): string {
  if (s === "mixed") return "mixed scales";
  if (s?.units) return `read in ${s.units}`;
  if (!s || s.ratio === 1) return "scale as drawn";
  return `scale 1:${roundRatio(s.ratio)}`;
}

export function scaleHow(s: DrawingScale | null | "mixed"): string {
  if (s === "mixed") return "The floors were read at different scales. Changing it sets one scale for all of them.";
  if (!s) return "Sizes are used as the drawing's units say. Change the scale if a length you know is different.";
  if (s.source === "user_provided") return "You set this scale. It is kept when the model is rebuilt.";
  return `Worked out from the drawing${s.units ? " (its stated units made no sense)" : ""}. Change it if a length you know is different.`;
}

/** The one scale of several floors: null = all as drawn, "mixed" = they differ. */
export function commonScale(list: (DrawingScale | null | undefined)[]): DrawingScale | null | "mixed" {
  const [first = null, ...rest] = list.map((s) => s ?? null);
  const same = (a: DrawingScale | null) => (a && first ? roundRatio(a.ratio) === roundRatio(first.ratio) && a.units === first.units : a === first);
  return rest.every(same) ? first : "mixed";
}

/** The engine's best guess when it asks for the scale. */
export const suggestedScale = (issues: Issue[]): number | null =>
  parseRatio(issues.find((i) => i.code === "scale_unconfirmed")?.suggestions?.find((s) => s.kind === "scale")?.value ?? "");

/** The unit the drawing makes sense in, when the engine has to ask for it. */
export const suggestedUnit = (issues: Issue[]): string | null =>
  issues.flatMap((i) => i.suggestions ?? []).find((s) => s.kind === "units" && (UNITS as readonly string[]).includes(s.value))?.value ?? null;

/** The ratio that makes the clicked distance (plan mm, drawn at `planRatio`) measure `realMm`. */
export function measuredRatio(planRatio: number, a: [number, number], b: [number, number], realMm: number): number | null {
  const drawn = Math.hypot(b[0] - a[0], b[1] - a[1]);
  const n = (planRatio * realMm) / drawn;
  return drawn > 0 && realMm > 0 && n <= MAX_RATIO ? n : null;
}

// Findings about particular lines: left out, or turned into something that was not drawn as such.
const CHECK_CODES = new Set([
  "ambiguous_pairing", "unpaired_segment", "partial_wall_gap", "overlapping_wall_lines", "unmarked_wall_gap",
  "gap_closed_by_jamb_pair", "non_orthogonal_segment", "block_symbol_ambiguous", "block_element_inferred",
  "window_from_inner_lines", "unmarked_gap_bridged", "opening_cut_into_wall",
  "opening_marker_mismatch", "opening_marker_without_gap", "opening_marker_outside_wall", "opening_spans_multiple_gaps",
  "multiple_opening_markers", "opening_host_mismatch", "invalid_opening_marker",
]);

/** Source entity handles worth a look in the plan editor. */
export const checkHandles = (issues: Issue[]): Set<string> =>
  new Set(issues.filter((i) => CHECK_CODES.has(i.code)).flatMap((i) => i.sources.map((s) => s.entity_handle)));
