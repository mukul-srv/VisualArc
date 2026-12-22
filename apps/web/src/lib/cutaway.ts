// Cutaway: walls, junctions, doors/windows and columns are clipped at door-head height so rooms read from above
// (viewer only: the GLB, picking and measurements are untouched). Free of the DOM so it is unit-testable.
import * as THREE from "three";

export const CUT_M = 2.1; // door-head height: every furnished piece fits under the cut and doors stay whole
const CLIPPED = new Set(["wall", "junction", "opening", "opening_part", "facade_part", "column"]);
const CAPPED = new Set(["wall", "junction", "column"]);
const CAP_LOWER = 0.002; // the cap sits just under the plane so the clip never eats it

/** A plane keeping everything at or below `y` (world). */
export const cutPlane = (y: number) => new THREE.Plane(new THREE.Vector3(0, -1, 0), y);

/** World height of the cut for a floor root at `rootY` whose finished floor is `top` above its origin. */
export const cutHeight = (rootY: number, top: number) => rootY + top + CUT_M;

/** A flat lid for a clipped solid: its bottom face (the footprint, doors left open) turned up at the cut.
 *  Under a window the lid sits above the real wall top: a viewing aid, not geometry. */
function capOf(mesh: THREE.Mesh, y: number): THREE.Mesh | null {
  const pos = mesh.geometry.getAttribute("position");
  if (!pos || !mesh.matrix.equals(new THREE.Matrix4())) return null; // only meshes sitting at their root's origin
  const idx = mesh.geometry.getIndex();
  const n = idx ? idx.count : pos.count;
  const at = (i: number) => (idx ? idx.getX(i) : i);
  let low = Infinity;
  for (let i = 0; i < pos.count; i++) low = Math.min(low, pos.getY(i));
  const out: number[] = [];
  for (let i = 0; i < n; i += 3) {
    const [a, b, c] = [0, 1, 2].map((k) => at(i + k));
    if ([a, b, c].every((v) => Math.abs(pos.getY(v) - low) < 1e-4))
      // reversed winding: the bottom face looks down, the lid looks up
      for (const v of [a, c, b]) out.push(pos.getX(v), y, pos.getZ(v));
  }
  if (!out.length) return null;
  const geo = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(out, 3));
  geo.computeVertexNormals();
  const cap = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: "#e6e0d5", roughness: 0.9 }));
  cap.userData = { decor: true, cap: true, y };
  cap.raycast = () => {};
  cap.receiveShadow = true;
  return cap;
}

/** Clip (or restore) the cut meshes of one floor root, and show or hide their lids. `capY` is the cut
 *  height inside the root. Walls and junctions share one GLB material, openings their own, and every floor
 *  is its own GLB, so a clipped material is never shared with an uncut mesh (the floor, roof and stairs have
 *  their own). Back faces show through the cut so a wall reads as a solid, not a hole; the original side is
 *  kept to restore it exactly. */
export function applyCutaway(root: THREE.Object3D, plane: THREE.Plane | null, capY = 0): void {
  root.traverse((o) => {
    const mesh = o as THREE.Mesh;
    // outlines: the walls' own lines (children of the floor root) and the ones on door and window parts
    const line = (o as THREE.Line).isLine && (o.parent === root || CLIPPED.has(o.parent?.userData?.type));
    const solid = mesh.isMesh && (CLIPPED.has(mesh.userData?.type) || !!mesh.userData?.cut); // cut: staged trim
    if (!solid && !line) return;
    // the skin runs the wall's height, so it is cut and lidded like the wall; plinth, sills and the rest lie wholly
    // below or above the cut and get no lid (it would float at the cut height)
    const skin = mesh.userData?.type === "facade_part" && mesh.userData.part === "skin";
    if (solid && (CAPPED.has(mesh.userData.type) || skin)) {
      let cap = mesh.userData.cap as THREE.Mesh | null | undefined;
      if (plane && (cap === undefined || (cap && Math.abs(cap.userData.y - (capY - CAP_LOWER)) > 1e-9))) {
        cap?.geometry.dispose();
        (cap?.material as THREE.Material | undefined)?.dispose();
        cap?.removeFromParent();
        cap = capOf(mesh, capY - CAP_LOWER);
        mesh.userData.cap = cap;
        if (cap) mesh.add(cap);
      }
      if (cap) cap.visible = !!plane;
    }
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
