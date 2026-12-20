import type * as THREE from "three";

/** Calls `wake` whenever the manager finishes an asset (texture, image, GLB part), so a still scene redraws with it.
 *  Chains any handler already set; the returned function puts it back. */
export function wakeOnAssets(manager: THREE.LoadingManager, wake: () => void): () => void {
  const { onProgress } = manager;
  manager.onProgress = (url, loaded, total) => {
    wake();
    onProgress?.(url, loaded, total);
  };
  return () => {
    manager.onProgress = onProgress;
  };
}
