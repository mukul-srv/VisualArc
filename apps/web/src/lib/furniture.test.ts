import { expect, test } from "vitest";
import * as THREE from "three";
import type { Kind } from "./furnish";
import { buildFurniture, buildPiece, updateFurniture } from "./furniture";

// [small, large] as [w, d, h] mm, spanning what the solver asks for
const SIZES: Record<Kind, [[number, number, number], [number, number, number]]> = {
  sofa: [[1800, 850, 800], [2600, 950, 850]], armchair: [[700, 700, 800], [900, 900, 900]],
  "coffee-table": [[800, 500, 380], [1300, 700, 450]], "tv-unit": [[1200, 350, 450], [2000, 450, 550]],
  rug: [[2200, 1600, 10], [2400, 1700, 10]], plant: [[300, 300, 900], [500, 500, 1400]],
  "floor-lamp": [[250, 250, 1400], [400, 400, 1700]], bed: [[1400, 2000, 550], [1800, 2100, 550]],
  bedside: [[400, 350, 450], [550, 450, 550]], wardrobe: [[900, 550, 2000], [2400, 650, 2300]],
  counter: [[1200, 600, 900], [3600, 600, 900]], "wall-cabinet": [[1200, 330, 700], [3600, 330, 700]],
  fridge: [[600, 650, 1700], [900, 750, 1900]], "dining-table": [[1200, 800, 750], [2000, 1000, 750]],
  chair: [[400, 400, 800], [500, 500, 900]], sideboard: [[1000, 400, 750], [1800, 500, 900]],
  toilet: [[360, 600, 800], [450, 750, 800]], vanity: [[500, 400, 850], [1200, 550, 850]],
  shower: [[750, 750, 10], [1200, 900, 10]], desk: [[1000, 550, 750], [1800, 800, 750]],
  bookcase: [[600, 300, 1600], [1200, 400, 2200]], console: [[700, 300, 800], [1400, 400, 900]],
  art: [[500, 30, 700], [1200, 30, 700]], curtain: [[300, 100, 2000], [300, 100, 2300]], pendant: [[450, 450, 2400], [450, 450, 3500]],
  runner: [[1200, 700, 10], [8000, 800, 10]], stool: [[360, 360, 650], [360, 360, 650]], island: [[1600, 700, 900], [1600, 700, 900]],
  bench: [[900, 400, 450], [1200, 400, 450]], "side-table": [[450, 450, 550], [450, 450, 550]],
  shelving: [[900, 450, 1900], [1800, 450, 1900]], boxes: [[600, 450, 750], [600, 450, 750]],
};

test("every kind builds inside its footprint, front +z, at small and large sizes", () => {
  for (const [kind, sizes] of Object.entries(SIZES) as [Kind, (typeof SIZES)[Kind]][]) {
    for (const [w, d, h] of sizes) {
      // rot -90 deg leaves the group unrotated: world axes are the piece's local axes
      const g = buildPiece({ id: kind, room: "r", kind, x: 0, y: 0, rot: -Math.PI / 2, w, d, h, source: "inferred" }, 0);
      const b = new THREE.Box3().setFromObject(g);
      const label = `${kind} ${w}x${d}`;
      expect(g.children.length, label).toBeGreaterThan(0);
      for (const [v, limit] of [[-b.min.x, w], [b.max.x, w], [-b.min.z, d], [b.max.z, d]]) expect(v, label).toBeLessThanOrEqual(limit / 2000 + 1e-6);
      expect(b.min.y, label).toBeGreaterThanOrEqual(-1e-6);
      let tris = 0;
      g.traverse((o) => {
        const geo = (o as THREE.Mesh).geometry;
        if (geo) tris += (geo.index ?? geo.attributes.position).count / 3;
      });
      expect(tris, label).toBeLessThan(8000);
    }
  }
});

test("an edit updates the built furniture in place", () => {
  const floor = { rooms: [{ id: "r", name: "Living room", polygon: [[0, 0], [6000, 0], [6000, 5000], [0, 5000]] as [number, number][] }], openings: [] };
  const built = buildFurniture(floor, 0);
  const [moved, deleted, ...rest] = built.group.children;
  const id = (o: THREE.Object3D) => o.userData.pieceId as string;
  const at: [number, number] = [3000, 2500];
  const after = updateFurniture(built.group, floor, 0, undefined, [
    { op: "move", piece: id(moved), at, x: 1000, y: 1200, rot: 0 },
    { op: "delete", piece: id(deleted), at },
    { op: "add", id: "user-1", room_at: at, kind: "plant", x: 500, y: 500, rot: 0 },
  ]);
  expect(after.group).toBe(built.group);
  expect(after.count).toBe(built.count);
  expect(moved.parent).toBe(built.group);
  expect([moved.position.x, moved.position.z]).toEqual([1, -1.2]);
  expect(deleted.parent).toBeNull();
  rest.forEach((g) => expect(g.parent).toBe(built.group)); // untouched pieces keep their meshes
  expect(built.group.children.at(-1)!.userData.pieceId).toBe("user-1");
});
