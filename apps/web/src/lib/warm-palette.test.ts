import * as THREE from "three";
import { expect, test } from "vitest";
import { applyWarmPalette, WARM } from "./warm-palette";

const lum = (hex: string) => new THREE.Color(hex).getHSL({ h: 0, s: 0, l: 0 }).l;

test("warm colours apply by kind name and the engine colour comes back", () => {
  const wall = new THREE.MeshStandardMaterial({ name: "wall_exterior", color: "#b5654a" });
  const other = new THREE.MeshStandardMaterial({ name: "column", color: "#a9824f" });
  const root = new THREE.Group().add(new THREE.Mesh(undefined, wall), new THREE.Mesh(undefined, other));
  applyWarmPalette(root, true);
  expect("#" + wall.color.getHexString()).toBe(WARM.wall_exterior);
  expect("#" + other.color.getHexString()).toBe("#a9824f");
  applyWarmPalette(root, false);
  expect("#" + wall.color.getHexString()).toBe("#b5654a");
  expect(lum(WARM.wall_exterior)).toBeLessThan(lum(WARM.wall_interior));
});

test("the floor texture is on only with the warm look", () => {
  const floor = new THREE.MeshStandardMaterial({ name: "floor_boundary", color: "#cccccc" });
  const root = new THREE.Group().add(new THREE.Mesh(undefined, floor));
  const wood = new THREE.Texture();
  applyWarmPalette(root, true, wood);
  expect(floor.map).toBe(wood);
  applyWarmPalette(root, false, wood);
  expect(floor.map).toBeNull();
  expect("#" + floor.color.getHexString()).toBe("#cccccc");
});
