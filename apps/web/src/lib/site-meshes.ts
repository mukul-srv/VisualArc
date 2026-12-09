// Low-poly parts of the surroundings (trees, hedge, flowers, outdoor furniture, gate). Every kind is ONE merged
// geometry with vertex colours, drawn as one InstancedMesh, so the whole garden costs a handful of draw calls and
// nothing per frame. `detail` 1 is the full shape; 0 (Low, touch) uses fewer segments. Pure three.js: no DOM.
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { PropKind, Species } from "./site";

export type Detail = 0 | 1;

/** One flat-coloured part, moved by `at` (x, y, z) and optionally squashed; unindexed so parts merge. */
function part(g: THREE.BufferGeometry, hex: string, at: [number, number, number] = [0, 0, 0], scale: [number, number, number] = [1, 1, 1], tilt = 0): THREE.BufferGeometry {
  const out = g.index ? g.toNonIndexed() : g.clone();
  out.deleteAttribute("uv");
  out.scale(...scale);
  if (tilt) out.rotateZ(tilt);
  out.translate(...at);
  const c = new THREE.Color(hex);
  const n = out.attributes.position.count;
  const col = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) col.set([c.r, c.g, c.b], i * 3);
  out.setAttribute("color", new THREE.BufferAttribute(col, 3));
  return out;
}

/** Darker at the bottom, lighter at the top: a cheap "light from above" so a blob reads as round. */
function shade(g: THREE.BufferGeometry, lo = 0.72, hi = 1.12): THREE.BufferGeometry {
  g.computeBoundingBox();
  const { min, max } = g.boundingBox!;
  const pos = g.attributes.position, col = g.attributes.color;
  for (let i = 0; i < pos.count; i++) {
    const k = lo + (hi - lo) * ((pos.getY(i) - min.y) / Math.max(1e-6, max.y - min.y));
    col.setXYZ(i, col.getX(i) * k, col.getY(i) * k, col.getZ(i) * k);
  }
  return g;
}

const merge = (parts: THREE.BufferGeometry[]) => {
  const g = mergeGeometries(parts)!;
  parts.forEach((p) => p.dispose());
  return g;
};
const box = (w: number, h: number, d: number) => new THREE.BoxGeometry(w, h, d);
const cyl = (rt: number, rb: number, h: number, seg: number) => new THREE.CylinderGeometry(rt, rb, h, seg);
const ball = (r: number, detail: Detail) => new THREE.IcosahedronGeometry(r, detail);

/** A tree of `species`, roots at the origin, about 4 to 5.5 m tall: trunk plus a layered foliage cluster. */
export function treeGeometry(species: Species, detail: Detail): THREE.BufferGeometry {
  const seg = detail ? 7 : 5;
  if (species === "pine") {
    const cones = [[1.45, 1.5, 1.2, "#2f5a3a"], [1.15, 1.45, 2.3, "#356440"], [0.85, 1.35, 3.3, "#3b6e46"], [0.5, 1.2, 4.2, "#41784c"]] as const;
    return merge([
      part(cyl(0.1, 0.17, 1.6, seg), "#5b4533", [0, 0.8, 0]),
      ...cones.map(([r, h, y, c]) => shade(part(new THREE.ConeGeometry(r, h, seg + 1), c, [0, y + h / 2, 0]), 0.7, 1.15)),
    ]);
  }
  if (species === "birch") {
    const blobs = [[0.7, 0, 3.0, 0, "#a3bf6a"], [0.6, 0.35, 3.6, 0.15, "#b3cc77"], [0.55, -0.3, 3.9, -0.2, "#9ab85f"], [0.5, 0.1, 4.5, 0.05, "#bdd47f"]] as const;
    return merge([
      part(cyl(0.06, 0.1, 3.4, seg), "#ddd8cc", [0, 1.7, 0]),
      part(cyl(0.035, 0.05, 1, seg), "#cfc9bb", [0.18, 2.5, 0], [1, 1, 1], -0.7),
      ...blobs.map(([r, x, y, z, c]) => shade(part(ball(r, detail), c, [x, y, z], [1, 1.3, 1]), 0.8, 1.12)),
    ]);
  }
  const blobs = [[1.15, 0, 2.55, 0, "#4f7a46"], [0.95, 0.75, 3.05, 0.3, "#5a8750"], [0.95, -0.7, 3.0, -0.3, "#477241"], [0.85, 0.1, 3.7, -0.5, "#628f56"], [0.8, -0.1, 3.5, 0.65, "#56834c"]] as const;
  return merge([
    part(cyl(0.12, 0.2, 2.1, seg), "#6a523c", [0, 1.05, 0]),
    part(cyl(0.05, 0.08, 0.9, seg), "#6a523c", [0.25, 1.9, 0.05], [1, 1, 1], -0.8),
    ...blobs.map(([r, x, y, z, c]) => shade(part(ball(r, detail), c, [x, y, z], [1, 0.9, 1]), 0.72, 1.15)),
  ]);
}

/** A hedge or garden bush: a squashed rounded blob. */
export const bushGeometry = (detail: Detail, w = 0.6, h = 0.5) => shade(part(ball(1, detail), "#5f8a52", [0, h * 0.62, 0], [w, h, w]), 0.75, 1.1);

/** A flower's leaf clump and stem (plain) and its head (white: the instance colour tints it). */
export const flowerLeafGeometry = (detail: Detail) => merge([part(ball(0.13, detail), "#5d8a4a", [0, 0.09, 0], [1, 0.8, 1]), part(cyl(0.012, 0.012, 0.2, 4), "#4f7a3f", [0, 0.17, 0])]);
export const flowerHeadGeometry = () => part(ball(0.075, 0), "#ffffff", [0, 0.3, 0], [1, 0.7, 1]);

const TIMBER = "#9a7650", DARK = "#2f3236", TERRA = "#b4673f";

const PROPS: Record<PropKind, () => THREE.BufferGeometry[]> = {
  bench: () => [
    part(box(1.5, 0.05, 0.46), TIMBER, [0, 0.45, 0]),
    part(box(1.5, 0.34, 0.04), TIMBER, [0, 0.74, -0.2], [1, 1, 1], 0),
    part(box(0.06, 0.45, 0.46), DARK, [-0.66, 0.225, 0]),
    part(box(0.06, 0.45, 0.46), DARK, [0.66, 0.225, 0]),
    part(box(0.06, 0.4, 0.05), DARK, [-0.66, 0.65, -0.2]),
    part(box(0.06, 0.4, 0.05), DARK, [0.66, 0.65, -0.2]),
  ],
  planter: () => [
    part(cyl(0.3, 0.22, 0.5, 8), TERRA, [0, 0.25, 0]),
    part(cyl(0.32, 0.32, 0.05, 8), "#a0583a", [0, 0.52, 0]),
    shade(part(ball(0.34, 1), "#5f8f4f", [0, 0.72, 0], [1, 0.85, 1]), 0.75, 1.1),
    part(ball(0.07, 0), "#d96a8a", [0.12, 0.98, 0.08]),
    part(ball(0.07, 0), "#f0d85a", [-0.14, 0.94, -0.06]),
  ],
  table: () => [
    part(cyl(0.55, 0.55, 0.04, 14), "#8a6a4a", [0, 0.74, 0]),
    part(cyl(0.04, 0.04, 0.72, 6), DARK, [0, 0.36, 0]),
    part(cyl(0.28, 0.28, 0.03, 10), DARK, [0, 0.015, 0]),
  ],
  chair: () => [
    part(box(0.42, 0.04, 0.42), TIMBER, [0, 0.45, 0]),
    part(box(0.42, 0.4, 0.04), TIMBER, [0, 0.68, -0.19]),
    ...[[-0.18, -0.18], [0.18, -0.18], [-0.18, 0.18], [0.18, 0.18]].map(([x, z]) => part(box(0.04, 0.44, 0.04), DARK, [x, 0.22, z])),
  ],
  lamp: () => [
    part(cyl(0.05, 0.07, 2.2, 6), DARK, [0, 1.1, 0]),
    part(cyl(0.12, 0.12, 0.06, 8), DARK, [0, 0.03, 0]),
    part(cyl(0.16, 0.05, 0.06, 8), DARK, [0, 2.3, 0]),
  ],
};

/** One prop kind; a bench or chair faces +z, so the layout's rotation turns it to the house. */
export const propGeometry = (kind: PropKind) => merge(PROPS[kind]());

/** The glowing head of a lamp post, drawn with an emissive material that brightens in the evening. */
export const lampHeadGeometry = () => part(ball(0.15, 1), "#fff2cf", [0, 2.45, 0], [1, 1.25, 1]);

/** A closed iron gate leaf of `width` m: two side bars, rails and pickets, one merged geometry, centred at the origin. */
export function gateGeometry(width: number, height = 1.05): THREE.BufferGeometry {
  const n = Math.max(5, Math.round(width / 0.14));
  const parts = [
    part(box(0.05, height, 0.04), DARK, [-width / 2 + 0.025, height / 2, 0]),
    part(box(0.05, height, 0.04), DARK, [width / 2 - 0.025, height / 2, 0]),
    part(box(width, 0.05, 0.04), DARK, [0, height - 0.05, 0]),
    part(box(width, 0.05, 0.04), DARK, [0, 0.15, 0]),
  ];
  for (let i = 1; i < n; i++) parts.push(part(box(0.022, height - 0.1, 0.022), DARK, [-width / 2 + (width * i) / n, (height - 0.1) / 2 + 0.05, 0]));
  return merge(parts);
}

/** A hazy treeline blob: dark at the top, fading to the horizon colour at the base (the caller paints it). */
export const farTreeGeometry = (detail: Detail) => part(ball(1, detail), "#ffffff", [0, 0.2, 0], [1, 0.8, 1]);
