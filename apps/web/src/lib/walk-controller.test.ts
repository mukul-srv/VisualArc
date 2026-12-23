import { expect, test } from "vitest";
import * as THREE from "three";
import { createFpsMeter, createWalker, turnDirection, walkFov } from "./walk-controller";
import { animate, buildDoors, DOOR } from "./doors";
import { WALK } from "./walk";
import { buildPiece } from "./furniture";
import type { View } from "./building-view";

// a synthetic room: a 6 x 6 m floor centred on the origin and a wall across it at z = -2
function room() {
  const root = new THREE.Group();
  const mesh = (type: string, w: number, h: number, d: number, y: number, z: number) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshStandardMaterial());
    m.userData.type = type;
    m.position.set(0, y, z);
    root.add(m);
    return m;
  };
  mesh("floor_boundary", 6, 0.01, 6, 0, 0);
  const wall = mesh("wall", 6, 3, 0.2, 1.5, -2);
  root.updateMatrixWorld(true);
  return { root, wall };
}

function start(extra: () => THREE.Mesh[] = () => [], furniture?: () => ReadonlySet<THREE.Object3D>) {
  const { root, wall } = room();
  const camera = new THREE.PerspectiveCamera();
  camera.position.set(5, 5, 5);
  const view: View = { mode: "whole", activeId: null, gap: 0, ghost: false };
  const walker = createWalker({ camera, doors: [], building: () => null, view: () => view, notify: () => {}, extraColliders: extra, furniture });
  const target = new THREE.Vector3(1, 0, 1);
  expect(walker.enter(new Map([[null, root]]), target, () => {})).toBe(true);
  const run = (seconds: number) => {
    for (let i = 0; i < Math.round(seconds / 0.05); i++) walker.step(0.05);
  };
  // a tap on the point (x, y, z), seen from the walker's eye
  const tap = (x: number, y: number, z: number) => walker.goTo(new THREE.Ray(camera.position.clone(), new THREE.Vector3(x, y, z).sub(camera.position).normalize()));
  return { walker, camera, wall, run, tap };
}

test("enter stands at eye height in the room, exit returns the saved view and restores materials", () => {
  const { walker, camera, wall } = start();
  expect(camera.position.y).toBeCloseTo(WALK.eye, 1);
  expect((wall.material as THREE.Material).side).toBe(THREE.DoubleSide);
  const saved = walker.exit()!;
  expect(saved.position.toArray()).toEqual([5, 5, 5]);
  expect(saved.target.toArray()).toEqual([1, 0, 1]);
  expect((wall.material as THREE.Material).side).toBe(THREE.FrontSide);
  expect(walker.pos).toBeNull();
});

test("keys walk forward until the wall, and release stops", () => {
  const { walker, run } = start();
  const z0 = walker.pos!.z;
  walker.keyDown("w");
  run(0.5);
  expect(walker.pos!.z).toBeCloseTo(z0 - WALK.speed * 0.5, 1);
  walker.release();
  const z1 = walker.pos!.z;
  run(0.5);
  expect(walker.pos!.z).toBe(z1);
  walker.keyDown("w");
  run(5);
  expect(walker.pos!.z).toBeGreaterThanOrEqual(-1.9 + WALK.radius - 1e-6);
  expect(walker.pos!.z).toBeLessThan(-1.5);
  walker.keyUp("w");
});

test("looking turns the walking direction", () => {
  const { walker, run } = start();
  walker.look(Math.PI / 2 / 0.005, 0); // a drag right by a quarter turn
  walker.keyDown("w");
  const x0 = walker.pos!.x;
  run(0.5);
  expect(walker.pos!.x).toBeGreaterThan(x0 + WALK.speed * 0.5 * 0.9);
});

test("a half-pushed stick walks at half speed, a full diagonal no faster than keys, and release stops it", () => {
  const { walker, run } = start();
  const from = walker.pos!.clone();
  walker.move(0, 0.5);
  run(0.5);
  expect(from.z - walker.pos!.z).toBeCloseTo(WALK.speed * 0.25, 5);
  from.copy(walker.pos!);
  walker.move(1, -1);
  run(0.5);
  expect(from.distanceTo(walker.pos!)).toBeCloseTo(WALK.speed * 0.5, 5);
  walker.release();
  from.copy(walker.pos!);
  run(0.5);
  expect(walker.pos).toEqual(from);
});

test("a tapped floor spot is walked to and stopped at", () => {
  const { walker, run, tap } = start();
  expect(tap(1.5, 0, 1)).toBe(true);
  run(3);
  expect(walker.pos!.x).toBeCloseTo(1.5, 1);
  expect(walker.pos!.z).toBeCloseTo(1, 1);
});

test("a tap on a wall or above eye height starts no walk", () => {
  const { walker, run, tap } = start();
  const from = walker.pos!.clone();
  expect(tap(0, 1, -2)).toBe(false);
  expect(tap(0, 4, 0)).toBe(false);
  run(1);
  expect(walker.pos).toEqual(from);
});

test("a tapped walk ends at the first wall in the way, without sliding along it", () => {
  const { walker, wall, run, tap } = start();
  wall.visible = false;
  wall.position.y = -10; // out of the tap's ray, to aim past it
  wall.updateMatrixWorld(true);
  expect(tap(2, 0, -2.8)).toBe(true);
  wall.position.y = 1.5;
  wall.updateMatrixWorld(true);
  run(3);
  const end = walker.pos!.clone();
  expect(end.z).toBeGreaterThan(-1.9);
  expect(end.x).toBeLessThan(1.5); // stopped, not slid on to the target's x
  run(1);
  expect(walker.pos).toEqual(end);
});

test.each([
  ["a movement key", (w: ReturnType<typeof start>["walker"]) => w.keyDown("s")],
  ["the stick", (w: ReturnType<typeof start>["walker"]) => w.move(0, 0)],
  ["stop()", (w: ReturnType<typeof start>["walker"]) => w.stop()],
])("%s ends a tapped walk", (_, input) => {
  const { walker, run, tap } = start();
  tap(2, 0, 0);
  run(0.2);
  input(walker);
  walker.keyUp("s");
  const at = walker.pos!.clone();
  run(1);
  expect(walker.pos).toEqual(at);
});

test("the fps meter reports each window and starts over after a pause", () => {
  const meter = createFpsMeter(500);
  const feed = (from: number, ms: number, n: number) => Array.from({ length: n }, (_, i) => meter(from + i * ms)).filter((v) => v !== null);
  expect(feed(0, 20, 51)).toEqual([50, 50]);
  expect(feed(10_000, 40, 14)).toEqual([25]);
});

// the same floor, with a wall at z = -2 that has a 1 m doorway (plan y = 2000 mm) and its leaf
function doorway(kind = "door") {
  const { root, wall } = room();
  root.remove(wall);
  root.userData.floorRoot = true;
  const opening = { id: "d1", kind, span: { start: [-500, 2000], end: [500, 2000] }, sill_height: { value: 0 }, height: { value: 2100 }, swing: { hinge: "start", opens_toward: "+y" } };
  const box = (w: number, x: number, d: number, userData: object) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, 2.1, d), new THREE.MeshStandardMaterial());
    m.position.set(x, 1.05, -2);
    Object.assign(m.userData, userData);
    root.add(m);
  };
  box(2.5, -1.75, 0.2, { type: "wall", thickness: { value: 200 }, openings: [opening] });
  box(2.5, 1.75, 0.2, { type: "wall" });
  if (kind === "door") box(1, 0, 0.04, { type: "opening_part", part: "leaf", opening });
  root.updateMatrixWorld(true);
  const doors = buildDoors(root);
  const camera = new THREE.PerspectiveCamera();
  const walker = createWalker({ camera, doors, building: () => null, view: () => ({ mode: "whole", activeId: null, gap: 0, ghost: false }), notify: () => {} });
  walker.enter(new Map([[null, root]]), new THREE.Vector3(), () => {});
  const opened: string[] = [];
  // through the doorway to the floor behind the wall
  const tap = () => walker.tap(new THREE.Ray(camera.position.clone(), new THREE.Vector3(0, 0, -2.8).sub(camera.position).normalize()), [root], (o) => opened.push(o.id));
  const run = () => {
    for (let i = 0; i < 80; i++) walker.step(0.05);
  };
  return { walker, doors, opened, tap, run };
}

test("a tap on a closed door goes to the door, not into a walk", () => {
  const { walker, opened, tap, run } = doorway();
  const from = walker.pos!.clone();
  tap();
  run();
  expect(opened).toEqual(["d1"]);
  expect(walker.pos).toEqual(from);
});

test("a tap through an open passage walks through it", () => {
  const { walker, opened, tap, run } = doorway("opening");
  tap();
  run();
  expect(opened).toEqual([]);
  expect(walker.pos!.z).toBeCloseTo(-2.8, 1);
});

test("a tap through an open doorway walks through it", () => {
  const { walker, doors, opened, tap, run } = doorway();
  doors[0].open = true;
  animate(doors, DOOR.open / DOOR.speed);
  tap();
  run();
  expect(opened).toEqual([]);
  expect(walker.pos!.z).toBeCloseTo(-2.8, 1);
});

test("the walking view widens on portrait screens only", () => {
  const across = (aspect: number) => 2 * THREE.MathUtils.radToDeg(Math.atan(Math.tan(THREE.MathUtils.degToRad(walkFov(aspect, 50) / 2)) * aspect));
  expect(walkFov(16 / 9, 50)).toBe(50);
  expect(walkFov(1, 50)).toBe(50);
  expect(across(0.75)).toBeCloseTo(55, 5);
  expect(walkFov(0.46, 50)).toBe(90); // a tall phone hits the cap
  expect(across(0.46)).toBeGreaterThan(49);
  expect(walkFov(0, 50)).toBe(50); // a hidden pane has no size
});

test("enter reports a model with no floor to stand on", () => {
  const walker = createWalker({ camera: new THREE.PerspectiveCamera(), doors: [], building: () => null, view: () => ({ mode: "whole", activeId: null, gap: 0, ghost: false }), notify: () => {} });
  let touched = false;
  expect(walker.enter(new Map([[null, new THREE.Group()]]), new THREE.Vector3(), () => (touched = true))).toBe(false);
  expect(touched).toBe(false);
});

const tourRoom = () => {
  const states: (string | null)[] = [];
  const { root } = room();
  const view: View = { mode: "whole", activeId: null, gap: 0, ghost: false };
  const walker = createWalker({ camera: new THREE.PerspectiveCamera(), doors: [], building: () => null, view: () => view, notify: () => {}, tour: (s) => states.push(s) });
  walker.enter(new Map([[null, root]]), new THREE.Vector3(), () => {});
  const run = (seconds: number) => {
    for (let i = 0; i < Math.round(seconds / 0.05); i++) walker.step(0.05);
  };
  return { walker, states, run };
};

test("a tour walks its path, opens the door on the way and says when it is done", () => {
  const { walker, states, run } = tourRoom();
  const door = { open: false } as never as import("./doors").Door;
  walker.follow([{ x: 0, z: 0 }, { x: 1, z: 0, door }, { x: 1, z: 1 }], 0);
  run(0.1);
  expect(door.open).toBe(true);
  run(8);
  expect(walker.pos!.x).toBeCloseTo(1);
  expect(walker.pos!.z).toBeCloseTo(1);
  expect(states).toEqual(["playing", "done"]);
});

test("losing focus pauses a tour, which then stays put while frames keep running", () => {
  const { walker, states, run } = tourRoom();
  walker.follow([{ x: 0, z: 1 }, { x: 0, z: -1 }], 0);
  run(0.5);
  walker.suspend();
  const at = walker.pos!.clone();
  run(1);
  expect(walker.pos!.z).toBe(at.z);
  expect(states).toEqual(["playing", "paused"]);
});

test("manual input pauses a tour; resume goes back to the tour's own spot", () => {
  for (const input of ["key", "stick", "look", "touch"]) {
    const { walker, states, run } = tourRoom();
    walker.follow([{ x: 0, z: 1 }, { x: 0, z: -1 }], 0);
    run(0.5);
    const at = walker.pos!.clone();
    walker.keyDown("enter"); // presses a button, not a movement
    walker.move(0, 0); // the stick unmounting
    expect(states).toEqual(["playing"]);
    if (input === "key") walker.keyDown("s");
    if (input === "stick") walker.move(0, -1);
    if (input === "look") walker.look(100, 0);
    if (input === "touch") walker.stop();
    run(0.5);
    expect(states).toEqual(["playing", "paused"]);
    walker.resume();
    expect(walker.pos!.z).toBeCloseTo(at.z);
    walker.exit();
    expect(states.at(-1)).toBeNull();
  }
});

test("extra colliders (the surroundings wall) stop the walker, and only while they are listed", () => {
  const fence = new THREE.Mesh(new THREE.BoxGeometry(6, 0.8, 0.2), new THREE.MeshStandardMaterial({ side: THREE.DoubleSide }));
  fence.position.set(0, 0.4, -1);
  fence.updateMatrixWorld(true);
  let on = true;
  const { walker, run } = start(() => (on ? [fence] : []));
  walker.keyDown("w");
  run(2);
  expect(walker.pos!.z).toBeGreaterThanOrEqual(-0.9 + WALK.radius - 1e-6); // held at the fence (z -1.1 to -0.9)
  on = false;
  run(1);
  expect(walker.pos!.z).toBeLessThan(-1.2); // the switch went off mid-walk: free to pass
  walker.keyUp("w");
});

test("staged furniture stops the walker and is slid along; hidden, it is not solid; re-staged, it is again", () => {
  const group = new THREE.Group();
  // a 1.0 x 0.6 m sideboard 1.2 m ahead (plan y 1200 = z -1.2), in front of the wall at z -2
  group.add(buildPiece({ id: "s", room: "r", kind: "sideboard", x: 0, y: 1200, rot: 0, w: 1000, d: 600, h: 850, source: "defaulted" }, 0));
  group.updateMatrixWorld(true);
  const set = new Set<THREE.Object3D>([group]);
  const { walker, run } = start(() => [], () => set);
  walker.keyDown("w");
  run(2);
  expect(walker.pos!.z).toBeGreaterThanOrEqual(-0.9 + WALK.radius - 1e-6); // its near face is at z -0.9
  walker.keyUp("w");
  walker.keyDown("d"); // sideways along its face: not stuck
  run(0.5);
  expect(walker.pos!.x).toBeGreaterThan(0.5);
  walker.keyUp("d");
  group.visible = false; // Furniture (staged) off
  walker.keyDown("a");
  walker.keyDown("w");
  run(1);
  expect(walker.pos!.z).toBeLessThan(-1.2);
  walker.keyUp("a");
  walker.keyUp("w");
});

test("a diagonal move into the side of a stair slides along it instead of stopping dead", () => {
  const { root } = room();
  const side = new THREE.Mesh(new THREE.BoxGeometry(1.5, 1.2, 6), new THREE.MeshStandardMaterial()); // a flight's side, x 1.5..3
  side.userData.type = "stair";
  side.position.set(2.25, 0.6, 0);
  root.add(side);
  root.updateMatrixWorld(true);
  const camera = new THREE.PerspectiveCamera();
  const view: View = { mode: "whole", activeId: null, gap: 0, ghost: false };
  const walker = createWalker({ camera, doors: [], building: () => null, view: () => view, notify: () => {}, extraColliders: () => [] });
  expect(walker.enter(new Map([[null, root]]), new THREE.Vector3(1.2, 0, 1), () => {})).toBe(true);
  walker.look(Math.PI / 4 / 0.005, 0); // half way between forward and right
  walker.keyDown("w");
  const z0 = walker.pos!.z;
  for (let i = 0; i < 10; i++) walker.step(0.05);
  expect(walker.pos!.z).toBeLessThan(z0 - 0.4); // slid forward along the side
  expect(walker.pos!.x).toBeLessThan(1.5);
});

test("a slide along a flight's side still stops at the wall in its way", () => {
  const { root } = room(); // the wall across the room is at z = -2
  const side = new THREE.Mesh(new THREE.BoxGeometry(1.5, 1.2, 6), new THREE.MeshStandardMaterial());
  side.userData.type = "stair";
  side.position.set(2.25, 0.6, 0);
  root.add(side);
  root.updateMatrixWorld(true);
  const camera = new THREE.PerspectiveCamera();
  const view: View = { mode: "whole", activeId: null, gap: 0, ghost: false };
  const walker = createWalker({ camera, doors: [], building: () => null, view: () => view, notify: () => {}, extraColliders: () => [] });
  expect(walker.enter(new Map([[null, root]]), new THREE.Vector3(1.2, 0, 1), () => {})).toBe(true);
  walker.look(Math.PI / 4 / 0.005, 0);
  walker.keyDown("w");
  for (let i = 0; i < 100; i++) walker.step(0.05);
  expect(walker.pos!.z).toBeGreaterThanOrEqual(-1.9 + WALK.radius - 1e-6); // not through the wall
  expect(walker.pos!.z).toBeLessThan(-1.4); // but it did slide up to it
  expect(walker.pos!.x).toBeLessThan(1.5);
});

test("left and right arrows turn in place, A and D strafe", () => {
  const { walker, run } = start();
  const p = walker.pos!.clone();
  const yaw = walker.pose!.yaw;
  walker.keyDown("arrowleft");
  run(1);
  walker.keyUp("arrowleft");
  expect(walker.pose!.yaw - yaw).toBeCloseTo(Math.PI / 2, 1);
  expect(walker.pos!.distanceTo(p)).toBeLessThan(1e-6);
  walker.keyDown("d");
  run(0.5);
  expect(walker.pos!.distanceTo(p)).toBeGreaterThan(0.1);
});

test("Q and the left arrow turn left; R and the right arrow turn right; both cancel", () => {
  expect(turnDirection(new Set(["q"]))).toBe(1);
  expect(turnDirection(new Set(["arrowleft"]))).toBe(1);
  expect(turnDirection(new Set(["r"]))).toBe(-1);
  expect(turnDirection(new Set(["arrowright"]))).toBe(-1);
  expect(turnDirection(new Set(["q", "r"]))).toBe(0);
  expect(turnDirection(new Set(["e"]))).toBe(0); // E opens doors
});
