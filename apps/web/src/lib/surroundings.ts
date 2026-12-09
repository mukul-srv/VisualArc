// The Surroundings scene parts (lawn, path, boundary wall, planting, sky, contact shadow), built from the
// pure layout in site.ts. Everything lives in one group outside the floor roots: it is never in the bake
// scene key, never picked or measured, and nothing exists (no geometry, no texture) while the switch is off.
// Only the boundary wall is a walk collider; lawn, path and planting are walked over or through.
import * as THREE from "three";
import { layoutOf, type Door, type Layout, type Rect } from "./site";

export const WALL_HEIGHT = 0.8; // m: low enough to read as a garden wall, high enough that a walker cannot step over it
export type SiteInput = { foot: Rect; y: number; doors: Door[] };

const PALETTE = {
  light: { lawn: "#93a97c", verge: "#b9c4a4", path: "#cfc8ba", wall: "#ddd7cb", canopy: ["#6f8d5b", "#7d9a63", "#5f7f50"], trunk: "#7a6650", skyTop: "#cddbe8", skyHorizon: "#eef1ee" },
  dark: { lawn: "#3f503c", verge: "#2b352b", path: "#6b675f", wall: "#7a766e", canopy: ["#38503a", "#40593f", "#304832"], trunk: "#4d4236", skyTop: "#12151b", skyHorizon: "#2a2f36" },
};
const look = () => PALETTE[document.documentElement.dataset.theme === "dark" ? "dark" : "light"];

/** Soft deterministic noise (no Math.random: the lawn looks the same every time), near white so the lawn colour leads. */
function noiseTexture(): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d")!;
  const img = g.createImageData(128, 128);
  let s = 12345;
  for (let i = 0; i < 128 * 128; i++) {
    s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
    const v = 226 + (s >>> 24) / 255 * 29;
    img.data.set([v, v, v, 255], i * 4);
  }
  g.putImageData(img, 0, 0);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/** A soft dark square: the contact shadow of the building on the lawn (works with shadow maps off). */
function blobTexture(): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d")!;
  g.shadowColor = "rgba(0,0,0,0.55)";
  g.shadowBlur = 16;
  g.fillStyle = "#000";
  g.fillRect(28, 28, 72, 72);
  return new THREE.CanvasTexture(c);
}

/** A radial fade: opaque in the middle, clear at the rim. */
function fadeTexture(): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d")!;
  const r = g.createRadialGradient(64, 64, 20, 64, 64, 64);
  r.addColorStop(0, "#fff");
  r.addColorStop(1, "#000");
  g.fillStyle = r;
  g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
}

const plane = (r: Rect, y: number, mat: THREE.Material) => {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(r.x1 - r.x0, r.z1 - r.z0), mat);
  m.rotation.x = -Math.PI / 2;
  m.position.set((r.x0 + r.x1) / 2, y, (r.z0 + r.z1) / 2);
  return m; // no receiveShadow: the viewer's soft ground-shadow plane sits just above and takes the shadows
};

function dispose(o: THREE.Object3D) {
  o.traverse((c) => {
    const m = c as THREE.Mesh;
    m.geometry?.dispose();
    [m.material].flat().forEach((x) => {
      if (!x) return;
      for (const v of Object.values(x)) if (v instanceof THREE.Texture) v.dispose();
      x.dispose();
    });
    (c as THREE.InstancedMesh).dispose?.();
  });
}

/** Ground-storey doors cut into an exterior wall, at their world plan position (floor offsets included). */
export function exteriorDoors(roots: THREE.Object3D[], doors: { opening: { wall_id: string; span: { start: [number, number]; end: [number, number] } }; root?: THREE.Object3D }[]): Door[] {
  const shown = roots.filter((r) => r.visible);
  if (!shown.length) return [];
  const low = Math.min(...shown.map((r) => r.position.y));
  return doors.flatMap(({ opening: o, root: r }) => {
    if (!r || !r.visible || r.position.y > low + 0.01) return [];
    let exterior = false;
    r.traverse((n) => {
      if (n.userData?.type === "wall" && n.userData.id === o.wall_id && n.userData.role === "exterior") exterior = true;
    });
    return exterior ? [{ x: (o.span.start[0] + o.span.end[0]) / 2000 + r.position.x, z: -(o.span.start[1] + o.span.end[1]) / 2000 + r.position.z }] : [];
  });
}

export function createSurroundings(scene: THREE.Scene) {
  let on = false;
  let input: SiteInput | null = null;
  let built: { key: string; group: THREE.Group; walls: THREE.Mesh[]; recolour: () => void; shade: (b: boolean) => void; sky: THREE.Mesh } | null = null;
  let skyStrength = 1;
  let baked = false;

  const drop = () => {
    if (!built) return;
    scene.remove(built.group);
    dispose(built.group);
    built = null;
  };

  const build = (inp: SiteInput, layout: Layout) => {
    const group = new THREE.Group();
    group.name = "surroundings";
    const { plot, path, plants } = layout;
    const { foot, y } = inp;
    const mats: THREE.MeshStandardMaterial[] = [];
    const std = () => {
      const m = new THREE.MeshStandardMaterial({ roughness: 1, metalness: 0 });
      mats.push(m);
      return m;
    };

    // ground: a faded verge past the plot, then the lawn
    const span = Math.max(plot.x1 - plot.x0, plot.z1 - plot.z0);
    const verge = std();
    verge.transparent = true;
    verge.alphaMap = fadeTexture();
    verge.depthWrite = false;
    const R = Math.max(60, span * 4);
    const cx = (plot.x0 + plot.x1) / 2, cz = (plot.z0 + plot.z1) / 2;
    const vm = plane({ x0: cx - R, x1: cx + R, z0: cz - R, z1: cz + R }, y - 0.008, verge);
    const lawn = std();
    lawn.map = noiseTexture();
    lawn.map.repeat.set((plot.x1 - plot.x0) / 2, (plot.z1 - plot.z0) / 2);
    group.add(vm, plane(plot, y - 0.004, lawn));

    // soft contact shadow under the building
    const blob = new THREE.Mesh(
      new THREE.PlaneGeometry(((foot.x1 - foot.x0) + 2.4) * (128 / 72), ((foot.z1 - foot.z0) + 2.4) * (128 / 72)),
      new THREE.MeshBasicMaterial({ map: blobTexture(), transparent: true, depthWrite: false, toneMapped: false, opacity: 0.18 }),
    );
    blob.rotation.x = -Math.PI / 2;
    blob.position.set((foot.x0 + foot.x1) / 2, y - 0.0025, (foot.z0 + foot.z1) / 2);
    group.add(blob);

    const pathMat = std();
    if (path) group.add(plane(path, y - 0.002, pathMat));

    // boundary wall: a few boxes (walk colliders)
    const wallMat = std();
    wallMat.side = THREE.DoubleSide;
    const box = new THREE.BoxGeometry(1, 1, 1);
    const walls = layout.walls.map((w) => {
      const m = new THREE.Mesh(box, wallMat);
      m.scale.set(w.x1 - w.x0, WALL_HEIGHT, w.z1 - w.z0);
      m.position.set((w.x0 + w.x1) / 2, y + WALL_HEIGHT / 2, (w.z0 + w.z1) / 2);
      m.castShadow = m.receiveShadow = true;
      m.updateMatrixWorld(true);
      return m;
    });
    group.add(...walls);

    // planting: one instanced mesh per part, low-poly
    const trees = plants.filter((p) => p.kind === "tree");
    const shrubs = plants.filter((p) => p.kind === "shrub");
    const trunkG = new THREE.CylinderGeometry(0.07, 0.11, 1.3, 6).translate(0, 0.65, 0);
    const crownG = new THREE.IcosahedronGeometry(1, 1).scale(1.1, 1.35, 1.1).translate(0, 2.4, 0);
    const bushG = new THREE.IcosahedronGeometry(0.6, 1).scale(1, 0.75, 1).translate(0, 0.4, 0);
    const trunkM = std(), crownM = std(), bushM = std();
    const inst = (g: THREE.BufferGeometry, m: THREE.Material, list: typeof plants) => {
      const im = new THREE.InstancedMesh(g, m, Math.max(1, list.length));
      im.count = list.length;
      const d = new THREE.Object3D();
      list.forEach((p, i) => {
        d.position.set(p.x, y, p.z);
        d.rotation.y = i * 1.9;
        d.scale.setScalar(p.scale);
        d.updateMatrix();
        im.setMatrixAt(i, d.matrix);
      });
      im.castShadow = im.receiveShadow = true;
      im.frustumCulled = false; // the instances are spread over the plot; the base bounds are one unit
      return im;
    };
    const crowns = inst(crownG, crownM, trees), bushes = inst(bushG, bushM, shrubs);
    if (trees.length) group.add(inst(trunkG, trunkM, trees), crowns);
    if (shrubs.length) group.add(bushes);

    // sky dome: a vertical gradient around the model, behind everything
    const skyG = new THREE.SphereGeometry(1, 24, 12);
    skyG.setAttribute("color", new THREE.BufferAttribute(new Float32Array(skyG.attributes.position.count * 3), 3));
    const sky = new THREE.Mesh(skyG, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.BackSide, depthWrite: false, fog: false, toneMapped: false }));
    sky.scale.setScalar(400);
    sky.position.set(cx, y, cz);
    sky.renderOrder = -10;
    group.add(sky);

    const recolour = () => {
      const p = look();
      verge.color.set(p.verge);
      lawn.color.set(p.lawn);
      pathMat.color.set(p.path);
      wallMat.color.set(p.wall);
      trunkM.color.set(p.trunk);
      crownM.color.set("#ffffff");
      bushM.color.set("#ffffff");
      const c = new THREE.Color();
      trees.forEach((_, i) => crowns.setColorAt(i, c.set(p.canopy[i % 3])));
      shrubs.forEach((_, i) => bushes.setColorAt(i, c.set(p.canopy[(i + 1) % 3])));
      if (crowns.instanceColor) crowns.instanceColor.needsUpdate = true;
      if (bushes.instanceColor) bushes.instanceColor.needsUpdate = true;
      const top = new THREE.Color(p.skyTop), hor = new THREE.Color(p.skyHorizon);
      const pos = skyG.attributes.position, col = skyG.attributes.color;
      for (let i = 0; i < pos.count; i++) {
        c.copy(hor).lerp(top, Math.min(1, Math.max(0, pos.getY(i)) ** 0.7));
        col.setXYZ(i, c.r, c.g, c.b);
      }
      col.needsUpdate = true;
    };
    // baked light turns the sun and sky off: the surroundings then glow a little by themselves (unlit would look flat)
    const shade = (b: boolean) => mats.forEach((m) => {
      m.emissive.copy(m.color).multiplyScalar(b ? 0.55 : 0);
      m.needsUpdate = true;
    });
    return { key: JSON.stringify([layout, y, foot]), group, walls, recolour, shade, sky };
  };

  const lit = () => {
    if (!built) return;
    built.shade(baked);
    (built.sky.material as THREE.MeshBasicMaterial).color.setScalar(0.55 + 0.45 * skyStrength);
  };
  // the layout and its key are worked out only when the switch or the footprint changes, never per lighting update
  const sync = () => {
    if (!on || !input) return drop();
    const layout = layoutOf(input.foot, input.doors);
    const key = JSON.stringify([layout, input.y, input.foot]);
    if (built?.key !== key) {
      drop();
      built = build(input, layout);
      scene.add(built.group);
      built.recolour();
    }
    lit();
  };

  return {
    /** Switch on or off. Off frees everything. */
    set(v: boolean) {
      on = v;
      sync();
    },
    isOn: () => on,
    /** The building's plan footprint, its ground level and its exterior doors (viewer metres). */
    update(i: SiteInput) {
      input = i;
      sync();
    },
    theme() {
      built?.recolour();
      built?.shade(baked);
    },
    /** Sky strength 0..1 from the sun setting, and whether baked light is on. */
    light(sky: number, bakedOn: boolean) {
      skyStrength = sky;
      baked = bakedOn;
      lit();
    },
    /** Walk colliders: the boundary wall only (empty while off). */
    colliders: (): THREE.Mesh[] => built?.walls ?? [],
    dispose: drop,
  };
}
export type Surroundings = ReturnType<typeof createSurroundings>;
