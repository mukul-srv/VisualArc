// The pure half of materials.ts: no three.js, so pages without 3D can use it.
import index from "../../public/materials/index.json";

// Material library (CC0 PBR sets in public/materials) and its per-element use. The project stores
// "<floor id>/<element id>" -> library id (server validates the ids); no entry = the default flat colour.
export type MaterialDef = { id: string; label: string; tile_m: number; suits: string[]; metalness?: number; /** Mean colour of the set, for tinting it to a wanted colour. */ mean?: string };
export type MaterialMap = Record<string, string>;
export const LIBRARY: MaterialDef[] = index;

export const materialKey = (floorId: string, elementId: string) => `${floorId}/${elementId}`;
export const libraryFor = (type: string) => LIBRARY.filter((m) => m.suits.includes(type));
export const labelOf = (id: string) => LIBRARY.find((m) => m.id === id)?.label ?? id;

/** Keep only string -> known library id entries (untrusted manifest). */
export function parseMaterials(x: unknown): MaterialMap {
  const out: MaterialMap = {};
  if (x && typeof x === "object")
    for (const [k, v] of Object.entries(x)) if (typeof v === "string" && LIBRARY.some((m) => m.id === v)) out[k] = v;
  return out;
}
