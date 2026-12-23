import type { ProjectParam } from "./projects";

export const PARAM_LABEL: Record<string, string> = {
  wall_height: "Wall height (mm): the room height you see",
  ceiling_height: "Ceiling height (mm): drawn only in walk mode",
  slab_thickness: "Slab thickness (mm)",
  house_style: "House style",
  roof_type: "Roof type",
  roof_pitch: "Roof pitch (degrees)",
  stair_rise: "Stair rise (mm)",
  stair_run: "Stair run (mm)",
  window_sill: "Window sill height (mm)",
  lintel_height: "Lintel (opening head) height (mm)",
  railing_height: "Railing height (mm)",
};
/** The house styles the engine knows; the empty value leaves the parameter unset. */
export const HOUSE_STYLES = [
  { value: "", name: "Automatic" },
  { value: "classic", name: "Classic" },
  { value: "kerala", name: "Kerala" },
  { value: "indian", name: "Modern Indian" },
  { value: "gulf", name: "Gulf" },
  { value: "european", name: "European" },
  { value: "american", name: "American" },
  { value: "mediterranean", name: "Mediterranean" },
  { value: "hill", name: "Hill" },
] as const;

/** The five roof styles of the control: value, name (tooltip and accessible name) and its Icon glyph. */
export const ROOF_STYLES = [
  { value: "gable", name: "Gable", icon: "roof-gable" },
  { value: "hip", name: "Hip", icon: "roof-hip" },
  { value: "shed", name: "Shed", icon: "roof-shed" },
  { value: "flat", name: "Flat with parapet", icon: "roof-flat" },
  { value: "terrace", name: "Terrace", icon: "roof-terrace" },
] as const;

const ZERO_OK = ["roof_pitch", "window_sill"]; // every other parameter must be > 0

/** Changes between the loaded parameters and the form text: a number/string to set, null (emptied
 *  user-specified field) to reset to the preset default. Untouched fields are omitted, so an
 *  assumed default stays assumed; errors name the bad fields. */
export function diffParameters(
  loaded: Record<string, ProjectParam>,
  text: Record<string, string>,
  picked: string[] = [], // keys chosen explicitly: saved as user_provided even when equal to the assumed default
): { ok: true; values: Record<string, number | string | null> } | { ok: false; errors: string[] } {
  const values: Record<string, number | string | null> = {};
  const errors: string[] = [];
  for (const [k, p] of Object.entries(loaded)) {
    const t = (text[k] ?? "").trim();
    if (t === String(p.value) && !(picked.includes(k) && p.source !== "user_provided")) continue;
    if (t === "") {
      if (p.source === "user_provided") values[k] = null;
      continue;
    }
    if (k === "roof_type" || k === "house_style") {
      values[k] = t;
      continue;
    }
    const v = Number(t);
    const bad = !Number.isFinite(v) || v < 0 || (v === 0 && !ZERO_OK.includes(k)) || (k === "roof_pitch" && v >= 90);
    if (bad) errors.push(`${PARAM_LABEL[k] ?? k} is not a valid number`);
    else values[k] = v;
  }
  return errors.length ? { ok: false, errors } : { ok: true, values };
}

/** Floors that cannot be rebuilt (no stored settings): what to tell the person and where to go. */
export function legacyNotice(names: string[], projectId: string): { text: string; action: string; href: string } | null {
  if (names.length === 0) return null;
  const one = names.length === 1;
  return {
    text: `${one ? "The floor" : "These floors"} ${names.join(", ")} cannot be rebuilt from here: ${one ? "it was" : "they were"} created before the app kept the settings used to build ${one ? "it" : "them"}.`,
    action: `Add ${one ? "it" : "them"} again from the DXF, then remove the old ${one ? "floor" : "floors"} under Floors.`,
    href: `/new?project=${projectId}`,
  };
}
