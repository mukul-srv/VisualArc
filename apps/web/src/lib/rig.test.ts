import * as THREE from "three";
import { afterEach, expect, test, vi } from "vitest";
import { BAKED_SUN_DIR } from "./lighting";
import { QUALITY } from "./quality";
import { createRig } from "./rig";

afterEach(() => vi.unstubAllGlobals());

test("the baked view keeps a dark, shadow-casting sun for the ground shadow", () => {
  vi.stubGlobal("window", { devicePixelRatio: 1 });
  const renderer = { shadowMap: {}, setPixelRatio() {}, getPixelRatio: () => 1, setSize() {} } as unknown as THREE.WebGLRenderer;
  const rig = createRig(new THREE.Scene(), renderer);
  const input = { quality: { ...QUALITY.medium, env: false }, sunDir: null, sunStrength: 1, skyStrength: 1, lights: [], selectedLight: null };
  const roots = { rootOf: () => undefined, elevationMm: () => 0 };
  rig.update({ ...input, baked: true }, roots);
  expect(rig.sun.castShadow).toBe(true);
  expect(rig.sun.intensity).toBe(0); // no double darkening or brightening of the baked model
  expect(rig.hemi.intensity).toBe(0);
  const dir = rig.sun.position.clone().sub(rig.sun.target.position).normalize();
  expect(dir.distanceTo(new THREE.Vector3(...BAKED_SUN_DIR))).toBeLessThan(0.01);
});
