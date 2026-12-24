// The Surroundings scene parts (lawn, pavers, boundary wall with pilasters and gate, trees, hedge, flower beds,
// outdoor furniture, lamps, sky and a hazy treeline), built from the pure layout in site.ts. Everything lives in
// one group outside the floor roots: it is never in the bake scene key, never picked or measured, and nothing
// exists (no geometry, no texture) while the switch is off. Each kind is one InstancedMesh or one mesh, so there is
// no per-frame cost; Low (touch) builds fewer, simpler instances. Walk colliders: the wall, the closed gate, tree
// trunks and props (invisible cylinders); lawn, path, beds and hedge are walked over or through.
import * as THREE from "three";
import type { StyleId } from "./finishes";
import { LIBRARY, type MaterialDef } from "./material-library";
import { textureCache } from "./materials";
import { circlesOf, layoutOf, rngOf, seedOf, type Door, type Layout, type PropKind, type Rect, type Species } from "./site";
import { SITE_STYLE, SKY, TONE } from "./site-look";
import { bushGeometry, farTreeGeometry, flowerHeadGeometry, flowerLeafGeometry, gateGeometry, lampHeadGeometry, leafTexture, propGeometry, treeGeometry, type Detail } from "./site-meshes";

export const WALL_HEIGHT = 1.1; // m: a garden wall a walker cannot step over, low enough to see the garden over
const PILASTER = { w: 0.42, rise: 0.22, cap: 0.09, gateRise: 0.45 };
export type SiteInput = { foot: Rect; y: number; doors: Door[] };
export type Load = (url: string) => THREE.Texture;

const GROUND: Record<string, MaterialDef> = {
  grass: { id: "grass", label: "Grass", tile_m: 3.5, suits: [] },
  pavers: { id: "pavers", label: "Pavers", tile_m: 1.6, suits: [] },
  gravel: { id: "gravel", label: "Gravel", tile_m: 1.5, suits: [] },
};
const defOf = (id: string) => GROUND[id] ?? LIBRARY.find((d) => d.id === id)!;
// the ground sets live in public/site, the rest in public/materials (the one library the picker shows)
const siteLoad: Load = (u) => new THREE.TextureLoader().load(u.replace(/^\/materials\/(grass|pavers|gravel)\//, "/site/$1/"));

const dark = () => document.documentElement.dataset.theme === "dark";

/** A soft round fade: opaque in the middle, clear at the rim (used as an alpha map). */
function fadeTexture(): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d")!;
  const r = g.createRadialGradient(64, 64, 14, 64, 64, 64);
  r.addColorStop(0, "#fff");
  r.addColorStop(1, "#000");
  g.fillStyle = r;
  g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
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

/** Deterministic soft blotches (no Math.random): light and dark patches that break up the lawn's repeat. */
function mottleTexture(): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d")!;
  const img = g.createImageData(64, 64);
  const rnd = rngOf(7);
  const grid = Array.from({ length: 64 }, () => Array.from({ length: 64 }, () => rnd()));
  const at = (x: number, y: number) => grid[(y + 64) % 64][(x + 64) % 64];
  for (let y = 0; y < 64; y++) for (let x = 0; x < 64; x++) {
    let v = 0, w = 0;
    for (let dy = -3; dy <= 3; dy++) for (let dx = -3; dx <= 3; dx++) {
      const k = 4 - Math.hypot(dx, dy) / 1.2;
      if (k > 0) { v += at(x + dx, y + dy) * k; w += k; }
    }
    const t = v / w; // about 0.5; the patches sit a little either side
    const light = t > 0.5;
    img.data.set([light ? 255 : 20, light ? 250 : 40, light ? 200 : 20, Math.min(255, Math.abs(t - 0.5) * 520)], (y * 64 + x) * 4);
  }
  g.putImageData(img, 0, 0);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/** Scale a box's or plane's UVs to metres, so a library set tiles at real size whatever the size. */
function metres<G extends THREE.BufferGeometry>(g: G, w: number, h: number, d: number): G {
  const uv = g.attributes.uv;
  if (g instanceof THREE.PlaneGeometry) {
    for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) * w, uv.getY(i) * h);
    return g;
  }
  const faces: [number, number][] = [[d, h], [d, h], [w, d], [w, d], [w, h], [w, h]]; // px nx py ny pz nz
  for (let i = 0; i < uv.count; i++) {
    const [a, b] = faces[Math.floor(i / 4)];
    uv.setXY(i, uv.getX(i) * a, uv.getY(i) * b);
  }
  return g;
}
const boxM = (w: number, h: number, d: number) => metres(new THREE.BoxGeometry(w, h, d), w, h, d);

const plane = (r: Rect, y: number, mat: THREE.Material) => {
  const w = r.x1 - r.x0, d = r.z1 - r.z0;
  const m = new THREE.Mesh(metres(new THREE.PlaneGeometry(w, d), w, d, 0), mat);
  m.rotation.x = -Math.PI / 2;
  m.position.set((r.x0 + r.x1) / 2, y, (r.z0 + r.z1) / 2);
  return m;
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

/** Draw calls and triangles of everything visible under `root` (an instanced mesh is one draw). */
export function siteCost(root: THREE.Object3D): { draws: number; tris: number } {
  let draws = 0, tris = 0;
  root.traverse((o) => {
    const m = o as THREE.InstancedMesh;
    if (!m.isMesh || !m.visible) return;
    draws++;
    const g = m.geometry;
    tris += ((g.index ? g.index.count : g.attributes.position.count) / 3) * (m.isInstancedMesh ? m.count : 1);
  });
  return { draws, tris };
}

type Built = {
  key: string; group: THREE.Group; colliders: THREE.Mesh[]; recolour: () => void; shade: (b: boolean) => void; glow: (n: number, sky: number) => void; cache: { dispose: () => void };
};

export function createSurroundings(scene: THREE.Scene, load: Load = siteLoad) {
  let on = false;
  let input: SiteInput | null = null;
  let built: Built | null = null;
  let skyStrength = 1;
  let baked = false;
  let detail: Detail = 1;
  let style: StyleId = "warm";

  const drop = () => {
    if (!built) return;
    scene.remove(built.group);
    dispose(built.group);
    built.cache.dispose();
    built = null;
  };

  const build = (inp: SiteInput, layout: Layout, key: string): Built => {
    const group = new THREE.Group();
    group.name = "surroundings";
    const { plot, path, plants } = layout;
    const { foot, y } = inp;
    const rnd = rngOf(seedOf(foot) ^ 0x51ed270b);
    const cache = textureCache(load);
    const paints: (() => void)[] = []; // tint rules, run on a theme or style change
    const lit: (THREE.MeshStandardMaterial | THREE.MeshLambertMaterial)[] = []; // every lit material, for the baked-light glow
    const std = (tint: () => string, set?: string, opts: THREE.MeshStandardMaterialParameters = {}) => {
      const { roughness = 1, ...rest } = opts;
      const maps = set ? cache.get(defOf(set)) : null;
      if (maps && !detail) maps.map.anisotropy = 2;
      // Low and touch: matte with the colour picture only; everything here is matte, so it looks the same and draws much faster
      const m = detail ? new THREE.MeshStandardMaterial({ roughness, metalness: 0, ...maps, ...rest }) : new THREE.MeshLambertMaterial({ ...(maps && { map: maps.map }), ...rest });
      m.userData.tinted = !m.vertexColors;
      lit.push(m);
      paints.push(() => m.color.set(tint()).multiply(new THREE.Color(dark() ? TONE.dark : TONE.light)));
      return m;
    };
    const look = () => SITE_STYLE[style];
    const span = Math.max(plot.x1 - plot.x0, plot.z1 - plot.z0);
    const cx = (plot.x0 + plot.x1) / 2, cz = (plot.z0 + plot.z1) / 2;
    const polygon = { polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 };

    // ground: grass fading out past the plot (the fade reads the second UV set, the grass the first), then the lawn
    const R = Math.min(140, Math.max(60, span * 3));
    const vg = new THREE.PlaneGeometry(2 * R, 2 * R);
    vg.setAttribute("uv1", vg.attributes.uv.clone());
    metres(vg, 2 * R, 2 * R, 0);
    const fade = fadeTexture();
    fade.channel = 1;
    const verge = std(() => look().lawn, "grass", { transparent: true, alphaMap: fade, depthWrite: false });
    const vm = new THREE.Mesh(vg, verge);
    vm.rotation.x = -Math.PI / 2;
    vm.position.set(cx, y - 0.008, cz);
    const lawnMesh = plane(plot, y - 0.004, std(() => look().lawn, "grass"));
    lawnMesh.receiveShadow = true;
    const mottleTex = mottleTexture();
    mottleTex.repeat.set(1 / 9, 1 / 9);
    const mottle = new THREE.MeshBasicMaterial({ map: mottleTex, transparent: true, depthWrite: false, opacity: 0.4, toneMapped: false, ...polygon });
    paints.push(() => mottle.color.set(dark() ? TONE.dark : TONE.light)); // an unlit layer: dim it with the rest in the dark theme
    group.add(vm, lawnMesh, plane(plot, y - 0.0035, mottle));

    // soft contact shadow under the building
    const blob = new THREE.Mesh(
      new THREE.PlaneGeometry(((foot.x1 - foot.x0) + 2.4) * (128 / 72), ((foot.z1 - foot.z0) + 2.4) * (128 / 72)),
      new THREE.MeshBasicMaterial({ map: blobTexture(), transparent: true, depthWrite: false, toneMapped: false, opacity: 0.18 }),
    );
    blob.rotation.x = -Math.PI / 2;
    blob.position.set((foot.x0 + foot.x1) / 2, y - 0.0025, (foot.z0 + foot.z1) / 2);
    group.add(blob);

    // path: pavers or gravel
    if (path) {
      const pm = plane(path, y - 0.002, std(() => look().pathTint, look().path, polygon));
      pm.receiveShadow = true;
      group.add(pm);
    }

    // boundary wall (walk colliders), its cap, the pilasters and the gate posts
    const wallMat = std(() => look().wallTint, look().wall, { side: THREE.DoubleSide });
    const capMat = std(() => look().cap, look().capSet);
    const walls = layout.walls.map((w) => {
      const [dx, dz] = [w.x1 - w.x0, w.z1 - w.z0];
      const m = new THREE.Mesh(boxM(dx, WALL_HEIGHT, dz), wallMat);
      m.position.set((w.x0 + w.x1) / 2, y + WALL_HEIGHT / 2, (w.z0 + w.z1) / 2);
      m.castShadow = m.receiveShadow = true;
      m.updateMatrixWorld(true);
      const cap = new THREE.Mesh(boxM(dx + 0.08, 0.07, dz + 0.08), capMat);
      cap.position.set(m.position.x, y + WALL_HEIGHT + 0.035, m.position.z);
      cap.castShadow = true;
      group.add(cap);
      return m;
    });
    group.add(...walls);
    if (layout.pilasters.length) {
      const n = layout.pilasters.length;
      const shaft = new THREE.InstancedMesh(boxM(PILASTER.w, 1, PILASTER.w), wallMat, n);
      const top = new THREE.InstancedMesh(boxM(PILASTER.w + 0.12, PILASTER.cap, PILASTER.w + 0.12), capMat, n);
      const d = new THREE.Object3D();
      layout.pilasters.forEach((p, i) => {
        const h = WALL_HEIGHT + (p.gate ? PILASTER.gateRise : PILASTER.rise);
        d.position.set(p.x, y + h / 2, p.z);
        d.scale.set(1, h, 1);
        d.updateMatrix();
        shaft.setMatrixAt(i, d.matrix);
        d.position.y = y + h + PILASTER.cap / 2;
        d.scale.set(1, 1, 1);
        d.updateMatrix();
        top.setMatrixAt(i, d.matrix);
      });
      for (const im of [shaft, top]) {
        im.castShadow = im.receiveShadow = true;
        im.frustumCulled = false;
        group.add(im);
      }
    }

    // gate: an iron leaf in the gap, closed (it also stops a walker leaving the plot)
    const colliders: THREE.Mesh[] = [...walls];
    const solid = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide });
    const collide = (g: THREE.BufferGeometry, x: number, z: number) => {
      const m = new THREE.Mesh(g, solid); // not in the scene: only raycast by the walker
      m.position.set(x, y, z);
      m.updateMatrixWorld(true);
      colliders.push(m);
    };
    const gate = layout.gate;
    if (gate) {
      const [gx, gz] = [gate.x1 - gate.x0, gate.z1 - gate.z0];
      const leaf = new THREE.Mesh(gateGeometry(Math.max(gx, gz)), std(() => "#ffffff", undefined, { vertexColors: true, roughness: 0.55 }));
      leaf.position.set((gate.x0 + gate.x1) / 2, y, (gate.z0 + gate.z1) / 2);
      if (gx < gz) leaf.rotation.y = Math.PI / 2;
      leaf.castShadow = true;
      group.add(leaf);
      collide(new THREE.BoxGeometry(gx + 0.1, 1.6, gz + 0.1).translate(0, 0.8, 0), (gate.x0 + gate.x1) / 2, (gate.z0 + gate.z1) / 2);
    }

    // trees: one instanced mesh per species, a merged trunk and foliage cluster with vertex colours
    const leafyMat = () => std(() => "#ffffff", undefined, { vertexColors: true, map: leafTexture(), alphaTest: 0.45 });
    const vertexMat = () => std(() => "#ffffff", undefined, { vertexColors: true });
    const tint = new THREE.Color();
    const inst = (g: THREE.BufferGeometry, m: THREE.Material, n: number, place: (i: number, d: THREE.Object3D) => void, shadow = true) => {
      const im = new THREE.InstancedMesh(g, m, Math.max(1, n));
      im.count = n;
      const d = new THREE.Object3D();
      for (let i = 0; i < n; i++) {
        d.rotation.set(0, 0, 0);
        d.scale.set(1, 1, 1);
        place(i, d);
        d.updateMatrix();
        im.setMatrixAt(i, d.matrix);
      }
      im.castShadow = im.receiveShadow = shadow;
      im.frustumCulled = false; // the instances are spread over the plot; the base bounds are one unit
      return im;
    };
    const shades = (im: THREE.InstancedMesh, n: number, lo = 0.86, hi = 1.08) => {
      for (let i = 0; i < n; i++) im.setColorAt(i, tint.setScalar(lo + (hi - lo) * rnd()));
    };
    const trees = plants.filter((p) => p.kind === "tree");
    const treeMat = leafyMat();
    for (const sp of ["oak", "pine", "birch"] as Species[]) {
      const list = trees.filter((p) => p.species === sp);
      if (!list.length) continue;
      const im = inst(treeGeometry(sp, detail), treeMat, list.length, (i, d) => {
        const p = list[i];
        d.position.set(p.x, y, p.z);
        d.rotation.y = p.rot;
        d.scale.set(p.scale, p.scale * (0.92 + 0.16 * rnd()), p.scale);
      });
      shades(im, list.length);
      group.add(im);
    }

    // shrubs and a hedge along the boundary (every second bush on Low)
    const bushMat = treeMat;
    const shrubs = plants.filter((p) => p.kind === "shrub");
    if (shrubs.length) {
      const im = inst(bushGeometry(detail, 0.62, 0.55), bushMat, shrubs.length, (i, d) => {
        d.position.set(shrubs[i].x, y, shrubs[i].z);
        d.rotation.y = shrubs[i].rot;
        d.scale.setScalar(shrubs[i].scale * 1.25);
      });
      shades(im, shrubs.length, 0.8, 1.12);
      group.add(im);
    }
    const hedge = layout.hedge.filter((_, i) => detail === 1 || i % 2 === 0);
    if (hedge.length) {
      // a hedge: long blobs that overlap along the wall (a north or south run lies along x, an east or west one along z)
      const alongX = (p: { z: number }) => Math.min(Math.abs(p.z - plot.z0), Math.abs(p.z - plot.z1)) < 1;
      const im = inst(bushGeometry(detail, 0.5, 0.62), bushMat, hedge.length, (i, d) => {
        d.position.set(hedge[i].x, y, hedge[i].z);
        d.rotation.y = alongX(hedge[i]) ? 0 : Math.PI / 2;
        d.scale.set((detail ? 1.6 : 2.6), 1.05 + 0.2 * rnd(), 1);
      });
      shades(im, hedge.length, 0.78, 1.1);
      group.add(im);
    }

    // flower beds: soil, leaves and coloured heads
    const soil = std(() => "#6b5340");
    const heads = layout.beds.flatMap((b) => b.flowers.filter((_, i) => detail === 1 || i % 2 === 0));
    for (const b of layout.beds) {
      const [w, d] = [b.rect.x1 - b.rect.x0, b.rect.z1 - b.rect.z0];
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, 0.12, d), soil);
      m.position.set(b.rect.x0 + w / 2, y + 0.04, b.rect.z0 + d / 2);
      m.receiveShadow = true;
      group.add(m);
    }
    if (heads.length) {
      const place = (i: number, d: THREE.Object3D) => {
        d.position.set(heads[i].x, y + 0.1, heads[i].z);
        d.scale.setScalar(heads[i].scale);
      };
      const leaves = inst(flowerLeafGeometry(detail), vertexMat(), heads.length, place, false);
      const tops = inst(flowerHeadGeometry(), std(() => "#ffffff", undefined, { vertexColors: true }), heads.length, place, false);
      const palette = ["#e8586e", "#f4d35e", "#f2f0ea", "#9d7ad9"];
      heads.forEach((h, i) => tops.setColorAt(i, tint.set(palette[h.tint % 4])));
      group.add(leaves, tops);
    }

    // outdoor furniture and lamp posts
    const propMat = vertexMat();
    const lampHeads: { x: number; z: number }[] = [];
    for (const kind of ["bench", "planter", "table", "chair", "lamp"] as PropKind[]) {
      const list = layout.props.filter((p) => p.kind === kind && (detail === 1 || kind !== "chair"));
      if (!list.length) continue;
      group.add(inst(propGeometry(kind), propMat, list.length, (i, d) => {
        d.position.set(list[i].x, y, list[i].z);
        d.rotation.y = list[i].rot;
      }));
      if (kind === "lamp") list.forEach((p) => lampHeads.push(p));
    }
    // lamp glow: an emissive head and a pool of light on the ground, both brightening as the sky darkens
    const headMat = std(() => "#ffffff", undefined, { emissive: new THREE.Color("#ffb55a"), emissiveIntensity: 0.15, vertexColors: true });
    const glowMat = new THREE.MeshBasicMaterial({ color: "#ffb866", alphaMap: fadeTexture(), transparent: true, depthWrite: false, toneMapped: false, blending: THREE.AdditiveBlending, opacity: 0, ...polygon });
    let pools: THREE.InstancedMesh | null = null;
    if (lampHeads.length) {
      group.add(inst(lampHeadGeometry(), headMat, lampHeads.length, (i, d) => d.position.set(lampHeads[i].x, y, lampHeads[i].z), false));
      pools = inst(new THREE.PlaneGeometry(3.6, 3.6).rotateX(-Math.PI / 2), glowMat, lampHeads.length, (i, d) => d.position.set(lampHeads[i].x, y + 0.002, lampHeads[i].z), false);
      pools.visible = false;
      group.add(pools);
    }

    // contact shadows: a soft dark disc under every tree, shrub and prop (baked-looking, no per-frame cost)
    const discs = [
      ...trees.map((p) => ({ x: p.x, z: p.z, r: 1.7 * p.scale })),
      ...shrubs.map((p) => ({ x: p.x, z: p.z, r: 0.95 * p.scale })),
      ...layout.props.filter((p) => p.kind !== "lamp").map((p) => ({ x: p.x, z: p.z, r: p.r * 1.5 })),
    ];
    if (discs.length) {
      const dm = new THREE.MeshBasicMaterial({ color: "#000", alphaMap: fadeTexture(), transparent: true, opacity: 0.32, depthWrite: false, toneMapped: false, ...polygon });
      group.add(inst(new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2), dm, discs.length, (i, d) => {
        d.position.set(discs[i].x, y - 0.001, discs[i].z);
        d.scale.set(discs[i].r * 2, 1, discs[i].r * 2);
      }, false));
    }

    // colliders: trunks and props as short invisible cylinders
    for (const c of circlesOf(layout)) collide(new THREE.CylinderGeometry(c.r, c.r, c.h, 8).translate(0, c.h / 2, 0), c.x, c.z);

    // sky dome: a vertical gradient around the model, behind everything
    const skyG = new THREE.SphereGeometry(1, 24, 12);
    skyG.setAttribute("color", new THREE.BufferAttribute(new Float32Array(skyG.attributes.position.count * 3), 3));
    const skyMat = new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.BackSide, depthWrite: false, fog: false, toneMapped: false });
    const sky = new THREE.Mesh(skyG, skyMat);
    sky.scale.setScalar(400);
    sky.position.set(cx, y, cz);
    sky.renderOrder = -10;
    group.add(sky);

    // a hazy treeline round the horizon: green at the top fading into the horizon colour at the base
    const farG = farTreeGeometry(detail);
    farG.setAttribute("color", new THREE.BufferAttribute(new Float32Array(farG.attributes.position.count * 3), 3));
    const farMat = new THREE.MeshBasicMaterial({ vertexColors: true, fog: false, toneMapped: false });
    const N = detail ? 96 : 48, Rt = R * 1.18;
    group.add(inst(farG, farMat, N, (i, d) => {
      const a = ((i + rnd() * 0.8) / N) * Math.PI * 2, r = Rt * (0.97 + 0.1 * rnd()), s = 3 + 3 * rnd();
      d.position.set(cx + Math.cos(a) * r, y - 1.2, cz + Math.sin(a) * r);
      d.scale.set(s * 1.9, s * (0.55 + 0.45 * rnd()), s * 1.9);
    }, false));

    const c = new THREE.Color();
    const recolour = () => {
      paints.forEach((f) => f());
      const p = dark() ? SKY.dark : SKY.light;
      const top = new THREE.Color(p.top), hor = new THREE.Color(p.horizon), tree = new THREE.Color(p.far);
      const pos = skyG.attributes.position, col = skyG.attributes.color;
      for (let i = 0; i < pos.count; i++) {
        c.copy(hor).lerp(top, Math.min(1, Math.max(0, pos.getY(i)) ** 0.7));
        col.setXYZ(i, c.r, c.g, c.b);
      }
      col.needsUpdate = true;
      const fp = farG.attributes.position, fc = farG.attributes.color;
      farG.computeBoundingBox();
      const { min, max } = farG.boundingBox!;
      for (let i = 0; i < fp.count; i++) {
        c.copy(hor).lerp(tree, Math.min(1, Math.max(0, (fp.getY(i) - min.y) / (max.y - min.y)) ** 0.8));
        fc.setXYZ(i, c.r, c.g, c.b);
      }
      fc.needsUpdate = true;
    };
    // baked light turns the sun and sky off: the surroundings then glow a little by themselves (unlit would look flat)
    const shade = (b: boolean) => lit.forEach((m) => {
      if (m === headMat) return;
      if (!b) m.emissive.set(0);
      else if (m.userData.tinted) m.emissive.copy(m.color).multiplyScalar(0.55);
      else m.emissive.set(dark() ? TONE.dark : TONE.light).multiplyScalar(0.28);
      m.needsUpdate = true;
    });
    // evening: lamp heads and pools of light come up as the sky strength falls; the far trees and the sky dim with it
    const glow = (n: number, skyS: number) => {
      headMat.emissiveIntensity = 0.15 + 2.2 * n;
      glowMat.opacity = 0.5 * n;
      if (pools) pools.visible = n > 0.02;
      skyMat.color.setScalar(0.55 + 0.45 * skyS);
    };
    return { key, group, colliders, recolour, shade, glow, cache };
  };

  const lighting = () => {
    if (!built) return;
    built.shade(baked);
    built.glow(Math.min(1, Math.max(0, (0.55 - skyStrength) / 0.4)), skyStrength);
  };
  // the layout and its key are worked out only when the switch, the footprint the detail or the style changes, never per lighting update
  const sync = () => {
    if (!on || !input) return drop();
    const layout = layoutOf(input.foot, input.doors);
    const key = JSON.stringify([layout, input.y, input.foot, detail, style]);
    if (built?.key !== key) {
      drop();
      built = build(input, layout, key);
      scene.add(built.group);
      built.recolour();
    }
    lighting();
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
    /** The staged style (wall, pavers and lawn follow it). */
    style(s: StyleId) {
      if (s === style) return;
      style = s; // the wall and path sets differ per style, so the garden is rebuilt
      sync();
    },
    /** Sky strength 0..1 from the sun setting, whether baked light is on, and the quality (Low builds a lighter garden). */
    light(sky: number, bakedOn: boolean, quality?: string) {
      skyStrength = sky;
      baked = bakedOn;
      const want: Detail = quality === "low" ? 0 : 1;
      if (want !== detail) {
        detail = want;
        sync();
      } else lighting();
    },
    /** Walk colliders: the wall, the closed gate, tree trunks and props (empty while off). */
    colliders: (): THREE.Mesh[] => built?.colliders ?? [],
    /** Draw calls and triangles of what is built now (zero while off). */
    stats: () => (built ? siteCost(built.group) : { draws: 0, tris: 0 }),
    dispose: drop,
  };
}
export type Surroundings = ReturnType<typeof createSurroundings>;
