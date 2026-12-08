import * as THREE from "three";
import { expect, it } from "vitest";
import type { Door } from "./doors";
import type { TourFloor } from "./tour";
import { worldTour } from "./tour-view";

it("moves the tour with its floor model and takes that floor's door", () => {
  const rect = (x: number): [number, number][] => [[x, 0], [x + 3000, 0], [x + 3000, 3000], [x, 3000]];
  const floor: TourFloor = {
    rooms: [{ id: "a", name: "A", polygon: rect(0) }, { id: "b", name: "B", polygon: rect(3200) }],
    openings: [{ id: "o", wall_id: "w", span: { start: [3100, 1000], end: [3100, 1900] }, sill_height: { value: 0 }, height: { value: 2100 } }],
    walls: [{ id: "w", thickness: { value: 200 } }],
  };
  const root = new THREE.Group();
  root.position.set(10, 0, -5);
  const other = { opening: { id: "o" }, root: new THREE.Group() } as unknown as Door;
  const own = { opening: { id: "o" }, root } as unknown as Door;
  const t = worldTour(floor, root, [other, own]);
  expect(t.path[0].x).toBeCloseTo(t.points[0].at[0] / 1000 + 10);
  expect(t.path[0].z).toBeCloseTo(-t.points[0].at[1] / 1000 - 5);
  expect(t.path.find((p) => p.door)!.door).toBe(own);
  expect(t.stand(1).feet.x).toBeGreaterThan(13.2);
});
