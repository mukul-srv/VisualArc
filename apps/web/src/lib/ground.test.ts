import { expect, test } from "vitest";
import * as THREE from "three";
import { collectSupports, dampTo, fall, groundLevel, maxRiser, stepOnto, stepUpLimit } from "./ground";

/** The ground at a point, or null when the move is blocked (the tests below judge both). */
const resolveHeight = (x: number, z: number, feet: number, travel: number, supports: THREE.Mesh[], base: number, stepUp: number) => {
  const r = stepOnto(x, z, feet, travel, supports, base, stepUp);
  return r.ok ? r.ground : null;
};

const box = (type: string, x0: number, x1: number, y0: number, y1: number, z0 = 0, z1 = 1, extra: object = {}) => {
  const m = new THREE.Mesh(new THREE.BoxGeometry(x1 - x0, y1 - y0, z1 - z0), new THREE.MeshBasicMaterial());
  m.position.set((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2);
  m.userData = { type, ...extra };
  m.updateMatrixWorld(true);
  return m;
};

// 19 treads of 0.25 m, risers of 0.16 m, like fixture_stairs: block k spans x in [(k-1)*.25, k*.25], top k*.16
function stairModel() {
  const g = new THREE.Group();
  for (let k = 1; k <= 19; k++) g.add(box("stair", (k - 1) * 0.25, k * 0.25, 0, k * 0.16, 0, 1, k === 1 ? { riser_height: { value: 160 } } : {}));
  g.add(box("floor_boundary", -3, 0, -0.001, 0, 0, 1)); // the floor in front of the stair
  g.updateMatrixWorld(true);
  return g;
}

/** Walk along +x in `d` m increments; the new height is applied each step, a null result stops. */
function walkX(model: THREE.Object3D, x: number, feet: number, to: number, d = 0.05) {
  const supports = collectSupports(model);
  const limit = stepUpLimit(model);
  for (; x < to - 1e-9; ) {
    const nx = Math.min(to, x + d);
    const y = resolveHeight(nx, 0.5, feet, nx - x, supports, 0, limit);
    if (y === null) return { x, feet, blocked: true };
    x = nx;
    feet = y;
  }
  return { x, feet, blocked: false };
}

test("the step limit comes from the stairs' own riser", () => {
  const m = stairModel();
  expect(maxRiser(m)).toBeCloseTo(0.16);
  expect(stepUpLimit(m)).toBeCloseTo(0.18);
  expect(stepUpLimit(new THREE.Group())).toBeCloseTo(0.22); // no stairs: the kerb-sized default
});

test("walking along a stair climbs one riser per tread to the top tread", () => {
  const r = walkX(stairModel(), -1, 0, 19 * 0.25 - 0.01);
  expect(r.blocked).toBe(false);
  expect(r.feet).toBeCloseTo(19 * 0.16); // 19 treads: the top riser meets the floor above
});

test("a wall of two risers cannot be stepped onto, and stepping back down is allowed", () => {
  const g = new THREE.Group();
  g.add(box("stair", 0, 1, 0, 0.16, 0, 1, { riser_height: { value: 160 } }), box("stair", 1, 2, 0, 0.5, 0, 1)); // 0.34 above the first step
  g.updateMatrixWorld(true);
  const up = walkX(g, -0.5, 0, 3);
  expect(up).toMatchObject({ blocked: true });
  expect(up.feet).toBeCloseTo(0.16); // got onto the first step, not the second
  const supports = collectSupports(g);
  expect(resolveHeight(0.5, 0.5, 0.5, 0.05, supports, 0, 0.18)).toBeCloseTo(0.16); // down a riser
});

test("a ramp is climbed within the slope limit and refused when steeper", () => {
  const ramp = (rise: number) => {
    const g = new THREE.Group();
    const m = box("ramp", 0, 4, -0.2, 0, 0, 1);
    // shear the slab so its top rises from 0 at x=0 to `rise` at x=4 (like the engine's ramp)
    const a = m.geometry.attributes.position;
    for (let i = 0; i < a.count; i++) a.setY(i, a.getY(i) + (rise * (a.getX(i) + 2)) / 4);
    m.updateMatrixWorld(true);
    g.add(m);
    g.updateMatrixWorld(true);
    return g;
  };
  const gentle = walkX(ramp(2), 0.1, 0.05, 3.9, 0.05); // slope 0.5
  expect(gentle.blocked).toBe(false);
  expect(gentle.feet).toBeCloseTo((2 * 3.9) / 4, 1);
  const steep = walkX(ramp(8), 0.1, 0.2, 3.9, 0.05); // slope 2 > 1
  expect(steep.blocked).toBe(true);
});

test("off the side of a raised surface the walker drops to the baseline", () => {
  const g = new THREE.Group();
  g.add(box("stair", 0, 1, 0, 0.16, 0, 1, { riser_height: { value: 160 } }));
  g.updateMatrixWorld(true);
  expect(resolveHeight(5, 0.5, 0.16, 0.05, collectSupports(g), 0, 0.18)).toBe(0); // no support there
});

test("the ground level is the common base of slab and walls", () => {
  const g = new THREE.Group();
  // slab 0..0.2 inside walls 0..3.2: both start at the base (y = 0), the finished floor is 0.2
  g.add(box("slab", 0.2, 4.8, 0, 0.2, 0.2, 4.8), box("wall", 0, 5, 0, 3.2, 0, 0.2), box("wall", 0, 5, 0, 3.2, 4.8, 5));
  g.updateMatrixWorld(true);
  expect(groundLevel(g)).toBeCloseTo(0); // the grid: where the walls (and the slab) start
  expect(groundLevel(g, 3200)).toBeCloseTo(3.2); // a project's lowest floor base wins when known
  expect(groundLevel(new THREE.Group())).toBe(0);
});

test("the eye height eases to the target without overshoot, whatever the frame rate", () => {
  const run = (fps: number, seconds: number) => {
    let y = 1.6;
    for (let i = 0; i < Math.round(fps * seconds); i++) y = dampTo(y, 1.76, 1 / fps); // one tread (0.16 m) up
    return y;
  };
  expect(run(60, 0.5)).toBeCloseTo(run(30, 0.5), 9); // frame-rate independent (whole frames)
  expect(run(144, 0.5)).toBeCloseTo(run(24, 0.5), 9);
  let y = 1.6;
  let prev = y;
  for (let i = 0; i < 120; i++) {
    y = dampTo(y, 1.76, 1 / 60);
    expect(y).toBeGreaterThanOrEqual(prev); // monotonic: no jitter
    expect(y).toBeLessThanOrEqual(1.76 + 1e-12); // no overshoot
    prev = y;
  }
  expect(y).toBeCloseTo(1.76, 3); // settles
  expect(dampTo(1.6, 1.76, 0)).toBe(1.6); // no time, no move
  expect(dampTo(1.76, 1.6, 1 / 60)).toBeLessThan(1.76); // easing down works too (stepping off, falling)
});

test("climbing tread by tread, the eased eye never jumps more than a small step per frame", () => {
  const supports = collectSupports(stairModel());
  const model = stairModel();
  const limit = stepUpLimit(model);
  let x = -1, feet = 0, eye = 1.6;
  let maxJump = 0;
  while (x < 4.7) {
    const nx = x + 0.033; // 2 m/s at 60 fps
    const y = resolveHeight(nx, 0.5, feet, 0.033, supports, 0, limit);
    if (y === null) break;
    x = nx;
    feet = y;
    const next = dampTo(eye, feet + 1.6, 1 / 60);
    maxJump = Math.max(maxJump, Math.abs(next - eye));
    eye = next;
  }
  expect(feet).toBeGreaterThan(2.5);
  expect(maxJump).toBeLessThan(0.16 * 0.3); // under a third of a riser per frame (unsmoothed it is the whole riser); the ground stays exact
});

test("a stair is a solid mass: from the floor its side, its riser and the space under a ramp are blocked", () => {
  const g = new THREE.Group();
  // a flight of 19 treads (x 0..4.75, z 0..1) and a ramp wedge beside it (z 2..3) rising to 3 m at x = 4
  for (let k = 1; k <= 19; k++) g.add(box("stair", (k - 1) * 0.25, k * 0.25, 0, k * 0.16, 0, 1, k === 1 ? { riser_height: { value: 160 } } : {}));
  const ramp = box("ramp", 0, 4, -0.2, 0, 2, 3);
  const a = ramp.geometry.attributes.position;
  for (let i = 0; i < a.count; i++) a.setY(i, a.getY(i) + (3 * (a.getX(i) + 2)) / 4);
  ramp.updateMatrixWorld(true);
  g.add(ramp, box("floor_boundary", -5, 8, -0.001, 0, -3, 6));
  g.updateMatrixWorld(true);
  const supports = collectSupports(g);
  const limit = stepUpLimit(g);
  const moveIn = (from: [number, number], to: [number, number], feet = 0) => resolveHeight(to[0], to[1], feet, Math.hypot(to[0] - from[0], to[1] - from[1]), supports, 0, limit);
  expect(moveIn([2.0, -0.1], [2.0, 0.05])).toBeNull(); // the side of tread 8 (top 1.28 m)
  expect(moveIn([4.0, -0.1], [4.0, 0.05])).toBeNull(); // the side, further up
  expect(moveIn([-0.1, 0.5], [0.2, 0.5], 0)).toBeCloseTo(0.16); // the front: onto the first tread
  expect(moveIn([0.2, 0.5], [0.3, 0.5], 0)).toBeNull(); // the second riser from the floor: too high a step
  expect(moveIn([2.0, 3.1], [2.0, 2.9])).toBeNull(); // the side of the ramp (2 m up there)
  expect(moveIn([3.0, 1.9], [3.0, 2.1])).toBeNull(); // under the ramp: the floor is there, the ramp is not passable from below
});

test("walking off the side of a stair or ramp is allowed; the walker FALLS to the floor, eased, without teleporting", () => {
  const g = new THREE.Group();
  for (let k = 1; k <= 19; k++) g.add(box("stair", (k - 1) * 0.25, k * 0.25, 0, k * 0.16, 0, 1, k === 1 ? { riser_height: { value: 160 } } : {}));
  g.add(box("floor_boundary", -5, 8, -0.001, 0, -3, 6));
  g.updateMatrixWorld(true);
  const supports = collectSupports(g);
  const limit = stepUpLimit(g);
  // standing on tread 12 (top 1.92 m), stepping sideways off the stair at z = 1.05
  const r = stepOnto(2.9, 1.05, 1.92, 0.05, supports, 0, limit);
  expect(r).toEqual({ ok: true, ground: expect.closeTo(0, 6) }); // allowed; the ground is the floor, 1.92 m below
  let feet = 1.92, vy = 0, prev = feet, maxStep = 0, frames = 0;
  while (feet > 0 && frames < 600) {
    ({ feet, vy } = fall(feet, 0, vy, 1 / 60));
    expect(feet).toBeLessThanOrEqual(prev); // monotonic
    maxStep = Math.max(maxStep, prev - feet);
    prev = feet;
    frames++;
  }
  expect(feet).toBe(0); // landed
  expect(vy).toBe(0);
  expect(frames).toBeGreaterThan(20); // not a teleport: about 0.6 s of falling
  expect(maxStep).toBeLessThan(0.4); // fastest frame: well under half a metre
  // a step up is taken at once, and a walker already on the ground stays
  expect(fall(0, 0.16, 0, 1 / 60)).toEqual({ feet: 0.16, vy: 0 });
  expect(fall(0.5, 0.5, 0, 1 / 60)).toEqual({ feet: 0.5, vy: 0 });
});

test("no tunnelling: a falling walker beside the stair still cannot enter its body", () => {
  const g = new THREE.Group();
  for (let k = 1; k <= 19; k++) g.add(box("stair", (k - 1) * 0.25, k * 0.25, 0, k * 0.16, 0, 1, k === 1 ? { riser_height: { value: 160 } } : {}));
  g.add(box("floor_boundary", -5, 8, -0.001, 0, -3, 6));
  g.updateMatrixWorld(true);
  const supports = collectSupports(g);
  // at 0.7 m above the floor (mid-fall) walking back into tread 12's side (top 1.92): blocked
  expect(resolveHeight(2.9, 0.95, 0.7, 0.05, supports, 0, 0.18)).toBeNull();
});

test("slabs and balconies overhead are not bodies: a walker beneath an upper floor is not blocked", () => {
  const g = new THREE.Group();
  g.add(box("floor_boundary", -5, 8, -0.001, 0, -3, 6)); // the ground floor
  g.add(box("floor_boundary", -5, 8, 3.199, 3.2, -3, 6)); // an upper floor's surface at 3.2 m, overhead
  g.add(box("balcony", 2, 4, 2.9, 3.1, 2, 4)); // a balcony slab above head height
  g.updateMatrixWorld(true);
  const supports = collectSupports(g);
  for (const [x, z] of [[0, 0], [3, 3], [5, 1]]) {
    expect(stepOnto(x, z, 0, 0.05, supports, 0, 0.18)).toEqual({ ok: true, ground: expect.closeTo(0, 6) }); // walks, stands on the floor
  }
  // while a stair on the same floor still blocks from the side
  g.add(box("stair", 0, 1, 0, 1.0, 0, 1, { riser_height: { value: 160 } }));
  g.updateMatrixWorld(true);
  expect(stepOnto(0.5, 0.5, 0, 0.05, collectSupports(g), 0, 0.18).ok).toBe(false);
});

test("no tunnelling at the largest frame step: 0.1 m moves into a solid are blocked at every position", () => {
  const g = new THREE.Group();
  for (let k = 1; k <= 19; k++) g.add(box("stair", (k - 1) * 0.25, k * 0.25, 0, k * 0.16, 0, 1, k === 1 ? { riser_height: { value: 160 } } : {}));
  g.add(box("floor_boundary", -5, 8, -0.001, 0, -3, 6));
  g.updateMatrixWorld(true);
  const supports = collectSupports(g);
  // the viewer clamps dt to 0.05 s at 2 m/s: a move is at most 0.1 m, less than the thinnest solid (a 0.25 m tread)
  for (const z of [-0.5, -0.3, -0.1, 0.05, 0.15, 0.25, 0.35]) {
    const inside = z > 0; // z 0..1 is the stair's side (tread 9, top 1.44 m)
    expect(stepOnto(2.3, z, 0, 0.1, supports, 0, 0.18).ok).toBe(!inside);
  }
  // and a fall with the largest dt never undershoots the ground, stays monotonic and lands at rest
  let feet = 1.92, vy = 0, prev = feet;
  for (let i = 0; i < 100 && feet > 0; i++) {
    ({ feet, vy } = fall(feet, 0, vy, 0.05));
    expect(feet).toBeGreaterThanOrEqual(0);
    expect(feet).toBeLessThanOrEqual(prev);
    prev = feet;
  }
  expect(feet).toBe(0);
  expect(vy).toBe(0);
});

test("a stale ground height cannot leave the walker floating: looking the ground up again where they stand drops them", () => {
  const g = new THREE.Group();
  g.add(box("floor_boundary", -5, 8, -0.001, 0, -3, 6)); // only the floor is left; the surface they stood on is gone
  g.updateMatrixWorld(true);
  const supports = collectSupports(g);
  let feet = 1.0, ground = 1.0, vy = 0; // stale: both still at 1 m
  const here = stepOnto(2, 2, feet, 0, supports, 0, 0.18); // the per-frame lookup (no travel)
  expect(here.ok).toBe(true);
  if (here.ok) ground = here.ground;
  expect(ground).toBeCloseTo(0, 6);
  for (let i = 0; i < 200 && feet > ground; i++) ({ feet, vy } = fall(feet, ground, vy, 1 / 60));
  expect(feet).toBeCloseTo(0, 6); // fell to the floor, and can move again from there
  expect(stepOnto(2.05, 2, feet, 0.05, supports, 0, 0.18).ok).toBe(true);
  // with no surface at all, the baseline is the ground
  expect(stepOnto(2, 2, 1.0, 0, collectSupports(new THREE.Group()), 0, 0.18)).toEqual({ ok: true, ground: 0 });
});

/** A 6 x 6 m terrace deck at y = 3 with a 1 m wide stair of 0.15 m risers leaving its +x side. */
function terrace(kind = "terrace") {
  const g = new THREE.Group();
  g.add(box("roof", 0, 6, 2.8, 3, 0, 6, { kind }));
  for (let k = 1; k <= 19; k++) g.add(box("stair", 6 + (19 - k) * 0.28, 6 + (20 - k) * 0.28, 0, k * 0.15, 2.5, 3.5, k === 1 ? { riser_height: { value: 150 }, roof_id: "roof-001" } : { roof_id: "roof-001" }));
  g.updateMatrixWorld(true);
  return g;
}

test("a terrace deck is walked on, a pitched or flat roof is not", () => {
  expect(resolveHeight(3, 3, 3, 0.05, collectSupports(terrace()), 0, 0.17)).toBeCloseTo(3);
  expect(collectSupports(terrace("flat")).some((m) => m.userData.type === "roof")).toBe(false);
});

test("the deck is left from the stair head one riser up, never off its edge", () => {
  const supports = collectSupports(terrace());
  // top step (k = 19) top is 2.85: the deck 0.15 above is a step up
  expect(resolveHeight(6.1, 3, 2.85, 0.05, supports, 0, 0.17)).toBeCloseTo(2.85);
  expect(resolveHeight(5.9, 3, 2.85, 0.05, supports, 0, 0.17)).toBeCloseTo(3);
  // a radius inside the edge is fine, closer is blocked; the stair side of the deck stays open
  expect(resolveHeight(5.5, 3, 3, 0.05, supports, 0, 0.17)).toBeCloseTo(3);
  expect(resolveHeight(3, 0.1, 3, 0.05, supports, 0, 0.17)).toBeNull();
  expect(resolveHeight(0.1, 3, 3, 0.05, supports, 0, 0.17)).toBeNull();
  expect(resolveHeight(5.85, 3, 3, 0.05, supports, 0, 0.17)).toBeCloseTo(3); // over the stair head: ground below within the stair
});

test("a hidden roof is not a floor, and neither is its stair", () => {
  const g = terrace();
  g.traverse((o) => { if (o.userData.type === "roof" || o.userData.roof_id) o.visible = false; });
  expect(collectSupports(g)).toHaveLength(0);
});

test("the walker climbs the terrace stair, crosses the railing gap at its head onto the deck and walks on, never off the edge", () => {
  const supports = collectSupports(terrace());
  let x = 11.5;
  let feet = 0;
  for (; x > 3; x -= 0.05) {
    const r = stepOnto(x - 0.05, 3, feet, 0.05, supports, 0, 0.17);
    expect(r.ok, `blocked at x=${x.toFixed(2)}`).toBe(true);
    if (r.ok) feet = r.ground;
  }
  expect(feet).toBeCloseTo(3); // on the deck, past the stair head at x = 6
  // the same line carried on reaches the far edge's margin and stops there
  let stopped = x;
  for (; stopped > 0; stopped -= 0.05) if (!stepOnto(stopped - 0.05, 3, 3, 0.05, supports, 0, 0.17).ok) break;
  expect(stopped).toBeGreaterThan(0.2);
  expect(stopped).toBeLessThan(0.4);
});

test("two stacked flights: up and down both, the flight overhead never blocks; the side of a flight still does", () => {
  const g = new THREE.Group();
  const rise = 0.147; // 19 risers = 2.79 m, one storey; the 19th riser is the landing (as the engine builds it: n-1 blocks)
  const top = 19 * rise;
  for (let k = 1; k <= 18; k++) {
    const extra = k === 1 ? { riser_height: { value: 147 } } : {};
    g.add(box("stair", (k - 1) * 0.25, k * 0.25, 0, k * rise, 0, 1, extra)); // floor 0 flight
    g.add(box("stair", (k - 1) * 0.25, k * 0.25, top, top + k * rise, 0, 1, extra)); // floor 1 flight on the same footprint
  }
  g.add(box("floor_boundary", -3, 0, -0.001, 0, 0, 1)); // floor 0
  g.add(box("floor_boundary", -3, 0, top - 0.001, top, 0, 1), box("floor_boundary", 4.5, 8, top - 0.001, top, 0, 1)); // floor 1 either side of the flights
  g.updateMatrixWorld(true);
  const supports = collectSupports(g);
  const limit = stepUpLimit(g);
  /** Walk from `x` to `to` in 0.05 m steps (either way) at z 0.5; the walker's feet follow the ground. */
  const walk = (x: number, feet: number, to: number) => {
    const dir = Math.sign(to - x);
    while (Math.abs(to - x) > 1e-9) {
      const nx = x + dir * Math.min(0.05, Math.abs(to - x));
      const y = resolveHeight(nx, 0.5, feet, Math.abs(nx - x), supports, 0, limit);
      if (y === null) return { x, feet, blocked: true };
      x = nx;
      feet = y;
    }
    return { x, feet, blocked: false };
  };
  const up0 = walk(-0.2, 0, 4.7); // floor 0 up the lower flight onto the landing
  expect(up0).toMatchObject({ blocked: false });
  expect(up0.feet).toBeCloseTo(top, 2);
  const down0 = walk(4.7, top, -0.2); // and back down
  expect(down0).toMatchObject({ blocked: false });
  expect(down0.feet).toBeCloseTo(0, 2);
  const up1 = walk(-0.2, top, 4.5); // floor 1 up the upper flight to its top tread
  expect(up1).toMatchObject({ blocked: false });
  expect(up1.feet).toBeCloseTo(top + 18 * rise, 2);
  const down1 = walk(4.5, top + 18 * rise, -0.2);
  expect(down1).toMatchObject({ blocked: false });
  expect(down1.feet).toBeCloseTo(top, 2);
  // the side of the lower flight is still a wall to someone standing beside it
  expect(resolveHeight(2, 0.05, 0, 0.05, supports, 0, limit)).toBeNull();
});

test("from one flight, stepping sideways into the side of a taller adjacent flight is blocked", () => {
  const g = new THREE.Group();
  for (let k = 1; k <= 19; k++) {
    g.add(box("stair", (k - 1) * 0.25, k * 0.25, 0, k * 0.16, 0, 1, k === 1 ? { riser_height: { value: 160 } } : {})); // flight A, z 0..1
    g.add(box("stair", (k - 1) * 0.25, k * 0.25, 0, k * 0.32, 1.2, 2.2)); // flight B beside it, twice as steep
  }
  g.add(box("floor_boundary", -3, 0, -0.001, 0, 0, 3));
  g.updateMatrixWorld(true);
  const supports = collectSupports(g);
  const limit = stepUpLimit(g);
  // on tread 8 of A (top 1.28 m), a step towards B lands at z 1.25 where B's tread is 2.56 m up
  expect(stepOnto(2.0, 0.95, 1.28, 0.05, supports, 0, limit).ok).toBe(true); // along A: fine
  expect(stepOnto(2.0, 1.25, 1.28, 0.3, supports, 0, limit).ok).toBe(false); // into B's side
});
