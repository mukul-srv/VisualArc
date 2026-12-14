// "Export GLB": the model as the engine built it, every floor at its building offset, in one binary glTF.
// Loads the floor GLBs afresh, so viewer-only state (cutaway, staged furniture, finishes) never leaks into the file.
import * as THREE from "three";
import { GLTFExporter } from "three/examples/jsm/exporters/GLTFExporter.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

export type GlbFloor = { url: string; offset?: { x: number; y: number } | null }; // offset in plan mm

export async function downloadGlb(floors: GlbFloor[], name: string): Promise<void> {
  const loader = new GLTFLoader();
  const loaded = await Promise.all(floors.map((f) => loader.loadAsync(f.url)));
  const group = new THREE.Group();
  loaded.forEach((g, i) => {
    const off = floors[i].offset;
    if (off) g.scene.position.set(off.x / 1000, 0, -off.y / 1000); // as placements() stacks them
    group.add(g.scene);
  });
  const data = (await new GLTFExporter().parseAsync(group, { binary: true })) as ArrayBuffer;
  const a = Object.assign(document.createElement("a"), {
    href: URL.createObjectURL(new Blob([data], { type: "model/gltf-binary" })),
    download: `${name.replace(/[^\w-]+/g, "-") || "model"}.glb`,
  });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
