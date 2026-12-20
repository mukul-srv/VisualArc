import { expect, test, vi } from "vitest";
import * as THREE from "three";
import { wakeOnAssets } from "./asset-wake";

test("each finished asset wakes the loop, the old handler still runs, and undo restores it", () => {
  const manager = new THREE.LoadingManager();
  const old = vi.fn();
  manager.onProgress = old;
  const wake = vi.fn();
  const undo = wakeOnAssets(manager, wake);
  manager.itemStart("a.png");
  manager.itemEnd("a.png");
  expect(wake).toHaveBeenCalledTimes(1);
  expect(old).toHaveBeenCalledTimes(1);
  undo();
  manager.itemStart("b.png");
  manager.itemEnd("b.png");
  expect(wake).toHaveBeenCalledTimes(1);
  expect(manager.onProgress).toBe(old);
});
