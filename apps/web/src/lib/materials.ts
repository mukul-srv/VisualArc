import * as THREE from "three";
import { API_BASE, send } from "./api";
import { LIBRARY, materialKey, type MaterialDef, type MaterialMap } from "./material-library";

export * from "./material-library";

type Maps = { map: THREE.Texture; normalMap: THREE.Texture; roughnessMap: THREE.Texture };
export type TextureCache = { get: (def: MaterialDef) => Maps; dispose: () => void };

/** One set of textures per library id, loaded once. UVs are metres (engine box projection), so the
 *  repeat is 1 / tile size. `load` is injectable for tests. */
export function textureCache(load: (url: string) => THREE.Texture = (u) => new THREE.TextureLoader().load(u)): TextureCache {
  const sets = new Map<string, Maps>();
  const tex = (def: MaterialDef, name: string, srgb: boolean) => {
    const t = load(`/materials/${def.id}/${name}.jpg`);
    t.name = `${def.id}/${name}`; // tells two finishes apart in the bake's scene key
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.repeat.set(1 / def.tile_m, 1 / def.tile_m);
    t.anisotropy = 8; // roofs and floors are seen at a low angle: without it their courses turn to moire
    if (srgb) t.colorSpace = THREE.SRGBColorSpace;
    return t;
  };
  return {
    get: (def) => {
      let s = sets.get(def.id);
      if (!s) sets.set(def.id, (s = { map: tex(def, "color", true), normalMap: tex(def, "normal", false), roughnessMap: tex(def, "roughness", false) }));
      return s;
    },
    dispose: () => {
      sets.forEach((s) => Object.values(s).forEach((t) => t.dispose()));
      sets.clear();
    },
  };
}

/** Apply the chosen library materials to a floor's meshes (one material per mesh, so ghosting and
 *  selection never leak to another mesh); a mesh with no choice gets its original GLB material back. */
export function applyMaterials(root: THREE.Object3D, floorId: string | null, map: MaterialMap, cache: TextureCache): void {
  root.traverse((o) => {
    const mesh = o as THREE.Mesh;
    const id = mesh.userData?.id as string | undefined;
    if (!mesh.isMesh || !id || floorId === null) return;
    const def = LIBRARY.find((m) => m.id === map[materialKey(floorId, id)]);
    const applied = mesh.userData.appliedMaterial as THREE.Material | undefined;
    if (!def) {
      if (!applied) return;
      mesh.material = mesh.userData.originalMaterial;
      applied.dispose();
      delete mesh.userData.appliedMaterial;
      return;
    }
    if (applied?.userData.libraryId === def.id) return;
    mesh.userData.originalMaterial ??= mesh.material;
    // the GLB may carry no NORMAL (GLTFLoader then flat-shades the original material); a lit material
    // with no normals renders black, so compute them (vertices are unmerged, so this is flat shading)
    if (!mesh.geometry.attributes.normal) mesh.geometry.computeVertexNormals();
    const mat = new THREE.MeshStandardMaterial({ ...cache.get(def), roughness: 1, metalness: def.metalness ?? 0 });
    mat.userData.libraryId = def.id;
    mesh.material = mat;
    mesh.userData.appliedMaterial = mat;
    applied?.dispose();
  });
}

export const putMaterials = (pid: string, materials: MaterialMap, f: typeof fetch = fetch) =>
  send<{ materials: MaterialMap; version: number }>(() =>
    f(`${API_BASE}/api/v1/projects/${pid}/materials`, {
      method: "PUT",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ materials }),
    }),
  );
