import type { Floor } from "./project";
import type { ProjectParam } from "./projects";

// Every value the drawing did not give, in one list. IFC floors carry their file's own values and are left out.
const HEIGHTS = [["wall_height", "Wall height"], ["ceiling_height", "Ceiling height"]] as const;

export type DefaultedHeight = { key: (typeof HEIGHTS)[number][0]; label: string; value: number };
export type DefaultedElevation = { floorId: string; name: string; value: number };
export type Defaulted = { heights: DefaultedHeight[]; elevations: DefaultedElevation[] };

export function defaultedValues(floors: Floor[], params: Record<string, ProjectParam>, ifc: Set<string>): Defaulted {
  const own = floors.filter((f) => !ifc.has(f.id));
  return {
    heights: own.length ? HEIGHTS.flatMap(([key, label]) => (params[key]?.source === "defaulted" ? [{ key, label, value: Number(params[key].value) }] : [])) : [],
    elevations: own.filter((f) => f.elevation.source === "defaulted").map((f) => ({ floorId: f.id, name: f.name, value: f.elevation.value })),
  };
}

export type ParameterValues = { wall_height?: number; ceiling_height?: number; elevations?: Record<string, number> };

/** The save body from what was typed (field id = a height's key or a floor id); an empty field keeps its default. */
export function typedValues(d: Defaulted, text: Record<string, string>): { ok: true; values: ParameterValues } | { ok: false; error: string } {
  const values: ParameterValues = {};
  for (const h of d.heights) {
    const t = text[h.key]?.trim();
    if (!t) continue;
    if (!(Number(t) > 0 && Number.isFinite(Number(t)))) return { ok: false, error: `${h.label} must be a positive number (mm).` };
    values[h.key] = Number(t);
  }
  for (const e of d.elevations) {
    const t = text[e.floorId]?.trim();
    if (!t) continue;
    if (!Number.isFinite(Number(t))) return { ok: false, error: `${e.name} elevation must be a number (mm).` };
    (values.elevations ??= {})[e.floorId] = Number(t);
  }
  return { ok: true, values };
}
