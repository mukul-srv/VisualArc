// Cutaway: walls, junctions, doors/windows and columns are clipped at a low height so rooms read from above
// (viewer only: the GLB, picking and measurements are untouched). Free of the DOM so it is unit-testable.
import * as THREE from "three";

export const CUT_M = 1.2;
const CLIPPED = new Set(["wall", "junction", "opening", "opening_part", "column"]);

/** A plane keeping everything at or below `y` (world). */
export const cutPlane = (y: number) => new THREE.Plane(new THREE.Vector3(0, -1, 0), y);

/** World height of the cut for a floor root at `rootY` whose finished floor is `top` above its origin. */
export const cutHeight = (rootY: number, top: number) => rootY + top + CUT_M;

/** Clip (or restore) the cut meshes of one floor root. The back faces show through the cut so a clipped
 *  wall reads as a hollow shell, not a hole; the original side is kept to restore it exactly. */
export function applyCutaway(root: THREE.Object3D, plane: THREE.Plane | null): void {
  root.traverse((o) => {
    const mesh = o as THREE.Mesh;
    // the outline lines of walls and openings are clipped with them (roof outlines stay: the roof is not cut)
    const line = (o as THREE.Line).isLine && o.parent?.userData?.type !== "roof";
    if (!(mesh.isMesh && CLIPPED.has(mesh.userData?.type)) && !line) return;
    for (const m of [mesh.material].flat()) {
      const want = plane ? [plane] : null;
      if ((m.clippingPlanes?.[0] ?? null) === (want?.[0] ?? null)) continue;
      if (!line && plane) {
        m.userData.cutSide ??= { side: m.side };
        m.side = THREE.DoubleSide;
      } else if (!line && m.userData.cutSide) {
        m.side = m.userData.cutSide.side;
        delete m.userData.cutSide;
      }
      m.clippingPlanes = want;
      m.needsUpdate = true;
    }
  });
}
