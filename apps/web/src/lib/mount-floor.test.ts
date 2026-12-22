import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, test, vi } from "vitest";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import type { Building } from "./building";
import { placements } from "./building-view";
import { mountFloor } from "./mount-floor";
import { openingFrame } from "./pick";
import { addRelief } from "./relief";
import { prepareMeshes } from "./rig";
import type { OpeningData } from "./selection";

// The model as the viewer shows it (loaded, prepared, doors hung, floors placed) against the canonical model: every
// wall and opening must stand where the plan says. The GLB is built from the committed fixture, never a stale copy.
const repo = path.resolve(__dirname, "../../../..");
const OFFSET = { x: 1200, y: -700 }; // a floor moved in the plan (mm)
const MM = 0.001, TOL = 1 * MM;

type Wall = { id: string; centreline: { start: [number, number]; end: [number, number] }; thickness: { value: number }; height: { value: number } };
type FloorJson = { walls: Wall[]; openings: (OpeningData & { id: string; wall_id: string })[]; elevation: { value: number } };

beforeAll(() => void vi.stubGlobal("document", { createElement: () => ({ getContext: () => null }) })); // no 2D canvas here: the shading planes are left out
afterAll(() => void vi.unstubAllGlobals());

/** Plan mm (offset applied) -> the viewer's metres. */
const at = (x: number, y: number, z: number) => new THREE.Vector3((x + OFFSET.x) * MM, z * MM, -(y + OFFSET.y) * MM);
function expectSame(got: THREE.Box3, want: THREE.Box3, what: string) {
  for (const side of ["min", "max"] as const)
    for (const k of ["x", "y", "z"] as const) expect(Math.abs(got[side][k] - want[side][k]), `${what} ${side}.${k}`).toBeLessThanOrEqual(TOL);
}

describe.each(["fixture_a", "fixture_openings", "fixture_diagonal"])("%s", (name) => {
  let floor: FloorJson;
  let root: THREE.Object3D;
  beforeAll(async () => {
    const out = mkdtempSync(path.join(tmpdir(), "mount-floor-"));
    execFileSync("uv", ["run", "python", "-m", "api.cli", "build", path.join(repo, `fixtures/input/${name}.dxf`), "--wall-height", "3000", "--ceiling-height", "3000", "--out", out],
      { cwd: path.join(repo, "services/api"), stdio: "pipe" });
    const buf = readFileSync(path.join(out, `${name}.glb`));
    floor = JSON.parse(readFileSync(path.join(out, `${name}.canonical.json`), "utf8")).buildings[0].floors[0];
    root = (await new GLTFLoader().parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength) as ArrayBuffer, "")).scene;
    const group = new THREE.Group();
    mountFloor(group, root, "floor-0", prepareMeshes);
    addRelief([root]);
    const building = { floors: [{ id: "floor-0", offset: OFFSET }] } as unknown as Building;
    const p = placements(building, { mode: "whole", activeId: "floor-0", gap: 0, ghost: false }).get("floor-0")!;
    root.position.set(p.x, p.y, p.z);
    group.updateMatrixWorld(true);
  }, 120_000);

  test("every wall stands on its plan rectangle at its height", () => {
    expect(floor.walls.length).toBeGreaterThan(0);
    for (const w of floor.walls) {
      const mesh = root.getObjectByName(w.id);
      expect(mesh, w.id).toBeDefined();
      const [[ax, ay], [bx, by]] = [w.centreline.start, w.centreline.end];
      const len = Math.hypot(bx - ax, by - ay), h = w.thickness.value / 2, z = floor.elevation.value;
      const [nx, ny] = [(-(by - ay) / len) * h, ((bx - ax) / len) * h];
      const want = new THREE.Box3().setFromPoints([z, z + w.height.value].flatMap((v) => [
        at(ax + nx, ay + ny, v), at(ax - nx, ay - ny, v), at(bx + nx, by + ny, v), at(bx - nx, by - ny, v)]));
      expectSame(new THREE.Box3().setFromObject(mesh!), want, w.id);
    }
  });

  test("every opening is a hole of its size in its wall, filled by its frame", () => {
    for (const o of floor.openings) {
      const w = floor.walls.find((x) => x.id === o.wall_id)!;
      const { box, yaw } = openingFrame(o, w.thickness.value, floor.elevation.value * MM, new THREE.Vector2(root.position.x, root.position.z));
      const mid = box.getCenter(new THREE.Vector3()), size = box.getSize(new THREE.Vector3());
      const alongX = yaw !== 0 || size.x >= size.z;
      const along = (alongX ? new THREE.Vector3(1, 0, 0) : new THREE.Vector3(0, 0, 1)).applyAxisAngle(new THREE.Vector3(0, 1, 0), yaw);
      const across = new THREE.Vector3(-along.z, 0, along.x);
      const half = (alongX ? size.x : size.z) / 2;
      const parts: THREE.Mesh[] = [];
      root.traverse((m) => m instanceof THREE.Mesh && m.userData.type === "opening_part" && (m.userData.opening as OpeningData).id === o.id && parts.push(m));
      expect(parts.length, o.id).toBeGreaterThan(0);
      const p = new THREE.Vector3(), s: number[] = [], y: number[] = [];
      for (const m of parts) {
        const pos = m.geometry.getAttribute("position");
        for (let i = 0; i < pos.count; i++) {
          p.fromBufferAttribute(pos, i).applyMatrix4(m.matrixWorld).sub(mid);
          s.push(p.dot(along));
          y.push(p.y);
        }
      }
      const got = [Math.min(...s), Math.max(...s), Math.min(...y), Math.max(...y)];
      [-half, half, -size.y / 2, size.y / 2].forEach((v, i) => expect(Math.abs(got[i] - v), `${o.id} side ${i}`).toBeLessThanOrEqual(TOL));

      // the wall is open just inside the opening and solid just outside it
      const wall = root.getObjectByName(o.wall_id)!;
      const solid = (ds: number, dy: number) => {
        const from = mid.clone().addScaledVector(along, ds).addScaledVector(across, 5);
        from.y += dy;
        return new THREE.Raycaster(from, across.clone().negate(), 0, 10).intersectObject(wall, false).length > 0;
      };
      const e = 5 * MM;
      for (const side of [-1, 1]) {
        expect(solid(side * (half - e), 0), `${o.id} open at its side`).toBe(false);
        expect(solid(side * (half + e), 0), `${o.id} solid beside it`).toBe(true);
      }
      expect(solid(0, size.y / 2 - e), `${o.id} open at its head`).toBe(false);
      expect(solid(0, size.y / 2 + e), `${o.id} solid over it`).toBe(true);
    }
  });
});
