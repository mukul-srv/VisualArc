import * as THREE from "three";
import { expect, test } from "vitest";
import { arriving, furnish, inside, limitedNote, roomType, roomTypes, skippedNote, type FloorIn, type Piece, type Pt, type RoomIn } from "./furnish";
import { buildFurniture, disposeFurniture } from "./furniture";
import { bakeItems } from "./bake";
import { collectColliders } from "./walk";
import { collectSupports } from "./ground";
import { pickElement } from "./pick";

const rect = (x: number, y: number, w: number, h: number): Pt[] => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];
const room = (name: string, polygon: Pt[], extra: Partial<RoomIn> = {}): RoomIn => ({ id: name.replace(/\W/g, "") || "r", name, polygon, ...extra });
const door = (a: Pt, b: Pt) => ({ kind: "door", span: { start: a, end: b }, width: { value: Math.hypot(b[0] - a[0], b[1] - a[1]) } });
const win = (a: Pt, b: Pt) => ({ kind: "window", span: { start: a, end: b }, width: { value: Math.hypot(b[0] - a[0], b[1] - a[1]) } });

// local frame of a piece: u along its width, v along its front (matches furnish.ts)
const local = (p: Piece, [x, y]: Pt): Pt => {
  const c = Math.cos(p.rot), s = Math.sin(p.rot), dx = x - p.x, dy = y - p.y;
  return [dx * -s + dy * c, dx * c + dy * s];
};
const hits = (p: Piece, q: Pt, grow = 0) => {
  const [u, v] = local(p, q);
  return Math.abs(u) < p.w / 2 + grow && Math.abs(v) < p.d / 2 + grow;
};
const rectCorners = (p: Piece): Pt[] => {
  const c = Math.cos(p.rot), s = Math.sin(p.rot);
  return ([[-1, -1], [1, -1], [1, 1], [-1, 1]] as Pt[]).map(([a, b]) => [p.x - s * a * (p.w / 2) + c * b * (p.d / 2), p.y + c * a * (p.w / 2) + s * b * (p.d / 2)]);
};
const flat = (p: Piece) => p.kind === "rug" || p.kind === "shower" || p.kind === "runner";
const hung = (p: Piece) => p.kind === "wall-cabinet" || p.kind === "art" || p.kind === "pendant"; // over what shares their footprint

test("room types come from the room's own label", () => {
  expect(roomType("Master Bedroom")).toBe("bedroom");
  expect(roomType("WC")).toBe("bath");
  expect(roomType("Kitchen\n12 m2")).toBe("kitchen");
  expect(roomType("Room 3")).toBeNull();
  expect(roomTypes("Living / Dining")).toEqual(["living", "dining"]);
  expect(roomTypes("Dining")).toEqual(["dining"]);
  expect(roomTypes("Study")).toEqual(["study"]);
});

test("unknown, numbered and defaulted names get no pieces and are reported", () => {
  const f: FloorIn = { rooms: [room("Room 3", rect(0, 0, 4000, 4000)), room("Room 4", rect(5000, 0, 4000, 4000), { name_source: "defaulted" })], openings: [] };
  const r = furnish(f);
  expect(r.pieces).toEqual([]);
  expect(r.skipped.map((s) => s.name)).toEqual(["Room 3", "Room 4"]);
  expect(r.skipped[1].why).toBe("no label in the drawing");
});

const house: FloorIn = {
  rooms: [
    room("Living / Dining", rect(0, 0, 8000, 5000)),
    room("Master Bedroom", rect(9000, 0, 4000, 4000)),
    room("Kitchen", rect(0, 6000, 4000, 3500)),
    room("Bath", rect(5000, 6000, 2400, 2200)),
    room("Study", rect(9000, 5000, 3000, 3000)),
    room("Hall", rect(14000, 0, 1800, 5000)),
  ],
  openings: [door([3000, 0], [3900, 0]), door([9000, 1000], [9000, 1900]), win([8000, 3000], [8000, 4200]), door([2000, 6000], [2900, 6000]), win([0, 7000], [0, 8000])],
};

test("output is deterministic and every room type gets furniture", () => {
  const a = furnish(house), b = furnish(house);
  expect(a).toEqual(b);
  const kinds = (id: string) => new Set(a.pieces.filter((p) => p.room === id).map((p) => p.kind));
  expect(kinds("LivingDining")).toContain("sofa");
  expect(kinds("LivingDining")).toContain("dining-table"); // both groups
  expect(kinds("MasterBedroom")).toContain("bed");
  expect(kinds("Kitchen")).toContain("counter");
  expect(kinds("Bath")).toContain("toilet");
  expect(a.pieces.every((p) => p.source === "inferred" || p.source === "defaulted")).toBe(true);
});

test("pieces stay inside their room, off each other and out of door swings", () => {
  const { pieces } = furnish(house);
  const byRoom = new Map(house.rooms.map((r) => [r.id, r]));
  for (const p of pieces) {
    const poly = byRoom.get(p.room)!.polygon;
    for (const c of rectCorners(p)) expect(inside(c, poly) || poly.some((q) => Math.hypot(q[0] - c[0], q[1] - c[1]) < 1), `${p.id} corner`).toBe(true);
  }
  const solid = pieces.filter((p) => !flat(p) && !hung(p));
  for (const p of solid) for (const q of solid) {
    if (p === q || p.room !== q.room) continue;
    // sample q's interior: nothing of it may lie inside p
    for (const [a, b] of [[0.3, 0.3], [-0.3, 0.3], [0.3, -0.3], [-0.3, -0.3], [0, 0]]) {
      const c = Math.cos(q.rot), s = Math.sin(q.rot), u = a * q.w, v = b * q.d;
      expect(hits(p, [q.x - s * u + c * v, q.y + c * u + s * v]), `${p.id} vs ${q.id}`).toBe(false);
    }
  }
  for (const o of house.openings.filter((o) => o.kind === "door")) {
    const [sx, sy] = o.span.start, [ex, ey] = o.span.end;
    const along = Math.atan2(ey - sy, ex - sx), len = Math.hypot(ex - sx, ey - sy);
    for (const side of [1, -1]) for (let t = 0.1; t <= 0.9; t += 0.2) for (let n = 200; n <= 800; n += 300) {
      const pt: Pt = [sx + Math.cos(along) * len * t - Math.sin(along) * n * side, sy + Math.sin(along) * len * t + Math.cos(along) * n * side];
      for (const p of solid) expect(hits(p, pt), `${p.id} in the swing of a door`).toBe(false);
    }
  }
});

test("an open passage is kept clear like a door", () => {
  const as = (kind: string) => furnish({ ...house, openings: house.openings.map((o) => (o.kind === "door" ? { ...o, kind } : o)) });
  expect(as("opening")).toEqual(as("door"));
});

test("an L-shaped room keeps pieces out of the missing corner", () => {
  const L: Pt[] = [[0, 0], [6000, 0], [6000, 2500], [2500, 2500], [2500, 6000], [0, 6000]];
  const { pieces } = furnish({ rooms: [room("Living", L)], openings: [] });
  expect(pieces.length).toBe(17);
  for (const p of pieces) {
    for (const c of rectCorners(p)) expect(inside(c, L) || L.some((q) => Math.hypot(q[0] - c[0], q[1] - c[1]) < 1) || c[0] < 2501 || c[1] < 2501).toBe(true);
    // no edge crosses the notch edge at x = 2500..6000, y = 2500
    const cs = rectCorners(p);
    expect(cs.some((c) => c[0] > 2600 && c[1] > 2600)).toBe(false);
  }
});

test("a window blocks the wall cabinet, not the counter", () => {
  const k = room("Kitchen", rect(0, 0, 4000, 3000));
  const longWall = win([300, 0], [3700, 0]); // one window along the whole bottom wall
  const a = furnish({ rooms: [k], openings: [longWall] });
  const counter = a.pieces.find((p) => p.kind === "counter");
  expect(counter).toBeDefined();
  if (counter && Math.abs(counter.y - 300) < 200) expect(a.pieces.some((p) => p.kind === "wall-cabinet" && Math.abs(p.y - counter.y) < 200)).toBe(false);
  expect(furnish({ rooms: [k], openings: [] }).pieces.some((p) => p.kind === "wall-cabinet")).toBe(true);
});

test("a hole in a room is not built over", () => {
  const hole = rect(1500, 1500, 1500, 1500);
  const { pieces } = furnish({ rooms: [room("Living", rect(0, 0, 4500, 4500), { holes: [hole] })], openings: [] });
  for (const p of pieces) for (const c of rectCorners(p)) expect(inside(c, hole)).toBe(false);
});

test("furniture is decor: picking, collisions and supports ignore it, and it frees what it owns", () => {
  const { group, count } = buildFurniture({ rooms: [room("Living", rect(0, 0, 5000, 4000))], openings: [] }, 0.1);
  expect(count).toBe(11);
  const root = new THREE.Group();
  const floor = new THREE.Mesh(new THREE.BoxGeometry(10, 0.1, 10), new THREE.MeshBasicMaterial());
  floor.userData = { type: "floor_boundary", id: "f" };
  root.add(floor, group);
  root.updateMatrixWorld(true);
  group.traverse((o) => expect(o.userData.type).toBeUndefined());
  expect(collectColliders(root)).toEqual([]);
  expect(collectSupports(root).every((m) => m === floor)).toBe(true);
  const ray = new THREE.Ray(new THREE.Vector3(2.5, 5, -2), new THREE.Vector3(0, -1, 0)); // straight down onto the room
  expect(pickElement(root, ray)?.mesh).toBe(floor);
  const mesh = group.getObjectByProperty("isMesh", true) as THREE.Mesh;
  let freed = 0;
  mesh.geometry.addEventListener("dispose", () => freed++);
  disposeFurniture(group);
  expect(freed).toBe(1);
  expect(group.parent).toBeNull();
});

test("skipped rooms are counted once each and the note says so", () => {
  const f: FloorIn = { rooms: [room("Room 3", rect(0, 0, 3000, 3000)), room("TRAY B", rect(4000, 0, 3000, 3000)), room("Kitchen", rect(8000, 0, 4000, 3500))], openings: [] };
  const { skipped } = buildFurniture(f, 0);
  expect(skipped).toHaveLength(2);
  const how = " A room is furnished once its name says what it is, such as Bedroom or Kitchen, or once an editor picks a type under Furnish as.";
  expect(skippedNote(skipped.length)).toBe("2 rooms have a name the rules do not know, or none, and stay empty." + how);
  expect(skippedNote(1)).toBe("1 room has a name the rules do not know, or none, and stays empty." + how);
});

// every sampled point of a footprint (inset 1 mm) is inside the room, so no piece hangs over a notch or a wall
const within = (p: Piece, poly: Pt[]) => {
  const c = Math.cos(p.rot), s = Math.sin(p.rot);
  for (let i = 0; i <= 8; i++) for (let j = 0; j <= 8; j++) {
    const u = (i / 8 - 0.5) * (p.w - 2), v = (j / 8 - 0.5) * (p.d - 2);
    if (!inside([p.x - s * u + c * v, p.y + c * u + s * v], poly)) return false;
  }
  return true;
};

test("a wall split by junction and duplicate vertices furnishes like a plain one", () => {
  const split: Pt[] = [];
  const plain = rect(0, 0, 5000, 4000);
  plain.forEach((a, i) => {
    const b = plain[(i + 1) % 4];
    for (let k = 0; k < 8; k++) split.push([a[0] + ((b[0] - a[0]) * k) / 8, a[1] + ((b[1] - a[1]) * k) / 8]);
    split.push(split[split.length - 1]);
  });
  for (const name of ["Living", "Bedroom", "Kitchen", "Bath"]) {
    expect(furnish({ rooms: [room(name, split)], openings: [] })).toEqual(furnish({ rooms: [room(name, plain)], openings: [] }));
  }
});

const shapes: Record<string, Pt[]> = {
  L: [[0, 0], [7000, 0], [7000, 3500], [3500, 3500], [3500, 7000], [0, 7000]],
  T: [[0, 0], [9000, 0], [9000, 3500], [6500, 3500], [6500, 7000], [2500, 7000], [2500, 3500], [0, 3500]],
  U: [[0, 0], [9000, 0], [9000, 7000], [6000, 7000], [6000, 3500], [3000, 3500], [3000, 7000], [0, 7000]],
  diagonal: [[0, 0], [5000, 0], [7500, 2500], [5000, 5000], [0, 5000]],
  tilted: [[0, 0], [4330, 2500], [2330, 5964], [-2000, 3464]], // 5 x 4 m turned 30 degrees
  clockwise: [[0, 0], [0, 7000], [3500, 7000], [3500, 3500], [7000, 3500], [7000, 0]],
};
test.each(Object.entries(shapes))("%s room: key pieces placed, everything inside", (_, poly) => {
  for (const [name, key] of [["Living", "sofa"], ["Bedroom", "bed"], ["Kitchen", "counter"], ["Dining", "dining-table"], ["Bath", "toilet"]]) {
    const { pieces } = furnish({ rooms: [room(name, poly)], openings: [] });
    expect(pieces.map((p) => p.kind), name).toContain(key);
    for (const p of pieces) expect(within(p, poly), p.id).toBe(true);
  }
});

// true when any sampled point of the footprint falls inside the ring
const covers = (p: Piece, ring: Pt[]) => {
  const c = Math.cos(p.rot), s = Math.sin(p.rot);
  for (let i = 0; i <= 20; i++) for (let j = 0; j <= 20; j++) {
    const u = (i / 20 - 0.5) * (p.w - 2), v = (j / 20 - 0.5) * (p.d - 2);
    if (inside([p.x - s * u + c * v, p.y + c * u + s * v], ring)) return true;
  }
  return false;
};

test("stairs, ramps and columns are kept clear, rugs included", () => {
  const rooms = [room("Living", rect(0, 0, 8000, 6000)), room("Bedroom", rect(9000, 0, 5000, 5000))];
  const free = furnish({ rooms, openings: [] }).pieces;
  // drop each obstacle where a piece stands without it
  const at = (kind: string) => free.find((p) => p.kind === kind)!;
  const square = (p: Piece, r: number): Pt[] => rect(p.x - r, p.y - r, 2 * r, 2 * r);
  const sofa = at("sofa"), rug = at("rug"), bed = at("bed");
  const floor: FloorIn = {
    rooms, openings: [],
    stairs: [{ polygon: square(sofa, 500) }],
    ramps: [{ polygon: square(bed, 300) }],
    columns: [{ centre: [rug.x, rug.y], radius: { value: 200 } }, { polygon: square(at("wardrobe"), 150) }],
  };
  const rings = [square(sofa, 500), square(bed, 300), square(rug, 200), square(at("wardrobe"), 150)];
  const { pieces } = furnish(floor);
  expect(pieces.map((p) => p.kind)).toEqual(expect.arrayContaining(["sofa", "bed", "wardrobe"]));
  for (const p of pieces) for (const ring of rings) expect(covers(p, ring), p.id).toBe(false);
});

test("stairs from the floor below shift by the difference of the two offsets", () => {
  expect(arriving([{ polygon: [[0, 0], [1000, 0]] }], { x: 500, y: 200 }, { x: -100, y: 300 })).toEqual([{ polygon: [[600, -100], [1600, -100]] }]);
});

/** Independent check of the 600 mm rule on a 50 mm grid: can a person get from `from` to every one of `to`? */
function walkable(poly: Pt[], pieces: Piece[], from: Pt, to: ((q: Pt) => boolean)[]): boolean[] {
  const xs = poly.map((p) => p[0]), ys = poly.map((p) => p[1]);
  const solid = pieces.filter((p) => !["rug", "shower", "chair", "wall-cabinet", "runner", "stool", "art", "pendant"].includes(p.kind));
  const free = (q: Pt) => {
    if (!inside(q, poly)) return false;
    for (let a = 0; a < 16; a++) if (!inside([q[0] + 290 * Math.cos((a * Math.PI) / 8), q[1] + 290 * Math.sin((a * Math.PI) / 8)], poly)) return false;
    return !solid.some((p) => hits(p, q, 290));
  };
  const seen = new Set<string>(), todo: Pt[] = [from], met = to.map(() => false);
  while (todo.length) {
    const q = todo.pop()!;
    if (seen.has(String(q)) || q[0] < Math.min(...xs) || q[0] > Math.max(...xs) || q[1] < Math.min(...ys) || q[1] > Math.max(...ys) || !free(q)) continue;
    seen.add(String(q));
    to.forEach((t, i) => (met[i] ||= t(q)));
    todo.push([q[0] + 50, q[1]], [q[0] - 50, q[1]], [q[0], q[1] + 50], [q[0], q[1] - 50]);
  }
  return met;
}
const frontOf = (p: Piece) => (q: Pt) => {
  const [u, v] = local(p, q);
  return Math.abs(u) <= p.w / 2 && v > p.d / 2 && v <= p.d / 2 + 550;
};
const near = (a: Pt) => (q: Pt) => Math.hypot(q[0] - a[0], q[1] - a[1]) < 100;

test.each(["Living / Dining", "Bedroom", "Kitchen", "Study", "Bath", "Hall"])("%s: doors stay connected and storage and fittings reachable", (name) => {
  for (const [w, h] of [[3000, 2600], [3600, 3200], [5000, 4000], [8000, 3000]]) {
    const poly = rect(0, 0, w, h);
    // doors in two opposite walls, 100 mm outside the inner face, as a wall centreline would be
    const openings = [door([-100, 300], [-100, 1200]), door([w + 100, h - 1200], [w + 100, h - 300])];
    const { pieces } = furnish({ rooms: [room(name, poly)], openings });
    const goals = pieces.filter((p) => ["wardrobe", "fridge", "counter", "toilet", "vanity", "bookcase"].includes(p.kind));
    const met = walkable(poly, pieces, [350, 750], [near([w - 350, h - 750]), ...goals.map(frontOf)]);
    expect(met, `${w}x${h} ${["far door", ...goals.map((p) => p.kind)]}`).toEqual(met.map(() => true));
  }
});

test("a piece that would cut one door off from another is left out", () => {
  // a 2.4 m wide room with a door at each end: a 2.1 m long bed would leave 300 mm to pass it
  const poly = rect(0, 0, 8000, 2400);
  const openings = [door([-100, 300], [-100, 1200]), door([8100, 300], [8100, 1200])];
  const { pieces } = furnish({ rooms: [room("Bedroom", poly)], openings });
  expect(pieces.map((p) => p.kind)).not.toContain("bed");
  expect(walkable(poly, pieces, [350, 750], [near([7650, 750])])).toEqual([true]);
  // without doors there is no path to protect
  expect(furnish({ rooms: [room("Bedroom", poly)], openings: [] }).pieces.map((p) => p.kind)).toContain("bed");
});

test("tight rooms with a door keep their key pieces", () => {
  for (const [name, w, h, keys] of [
    ["Bath", 1800, 1500, ["toilet", "vanity"]],
    ["WC", 1000, 1800, ["toilet"]],
    ["Bedroom", 2700, 3000, ["bed", "wardrobe"]],
    ["Kitchen", 2200, 2600, ["counter", "fridge"]],
    ["Living", 3000, 3500, ["sofa"]],
  ] as const) {
    const openings = [door([100, -100], [900, -100])];
    const kinds = furnish({ rooms: [room(name, rect(0, 0, w, h))], openings }).pieces.map((p) => p.kind);
    expect(kinds, name).toEqual(expect.arrayContaining([...keys]));
  }
});

test("a bedroom too tight for the 1.8 m wardrobe gets a narrower one", () => {
  const openings = [door([100, -100], [900, -100])];
  const width = (w: number, h: number) => furnish({ rooms: [room("Bedroom", rect(0, 0, w, h))], openings }).pieces.find((p) => p.kind === "wardrobe")?.w;
  expect(width(2400, 4800)).toBe(1200);
  expect(width(4000, 4000)).toBe(1800);
});

test("a 20-room floor is furnished quickly", () => {
  const names = ["Living / Dining", "Bedroom", "Kitchen", "Study", "Bath"];
  const rooms = Array.from({ length: 20 }, (_, i) => ({ ...room(names[i % 5], rect(i * 7000, 0, 6000, 5000)), id: `r${i}` }));
  const openings = rooms.map((_, i) => door([i * 7000 + 500, -100], [i * 7000 + 1400, -100]));
  const t = performance.now();
  furnish({ rooms, openings });
  expect(performance.now() - t).toBeLessThan(1000);
});

// ---- decor
const of = (name: string, w: number, h: number, openings: FloorIn["openings"] = []) =>
  furnish({ rooms: [room(name, rect(0, 0, w, h))], openings }).pieces;
const kind = (pieces: Piece[], k: Piece["kind"]) => pieces.filter((p) => p.kind === k);
const touches = (a: Piece, b: Piece) => rectCorners(a).some((c) => hits(b, c, -1)) || rectCorners(b).some((c) => hits(a, c, -1)) || hits(a, [b.x, b.y], -1);

test("curtains flank a window without covering it, only in rooms that take them", () => {
  const window = win([2000, -100], [3200, -100]);
  const panels = kind(of("Bedroom", 5000, 4000, [window]), "curtain");
  expect(panels).toHaveLength(2);
  for (const p of panels) expect(p.x + p.w / 2 <= 2000 || p.x - p.w / 2 >= 3200, p.id).toBe(true);
  for (const name of ["Bath", "Kitchen", "Hall", "Room 3"]) expect(kind(of(name, 5000, 4000, [window]), "curtain"), name).toEqual([]);
});

test("art hangs on a wall, off windows, curtains and other art", () => {
  const openings = [win([1000, -100], [3000, -100]), door([-100, 1500], [-100, 2400])];
  const pieces = of("Living / Dining", 8000, 5000, openings);
  const art = kind(pieces, "art");
  expect(art.length).toBe(3);
  for (const a of art) {
    const toWall = Math.min(a.x, 8000 - a.x, a.y, 5000 - a.y);
    expect(toWall, a.id).toBeLessThan(25);
    expect(a.y < 100 && a.x + a.w / 2 > 1000 && a.x - a.w / 2 < 3000, `${a.id} over the window`).toBe(false);
    for (const o of [...art, ...kind(pieces, "curtain")]) if (o !== a) expect(touches(a, o), `${a.id} vs ${o.id}`).toBe(false);
  }
  for (const name of ["Study", "Bedroom", "Kitchen", "Hall"]) {
    const room = of(name, 4000, 4000);
    for (const a of kind(room, "art")) for (const o of room) if (o.h > 1200 && o.kind !== "art" && o.kind !== "pendant") expect(touches(a, o), `${a.id} in ${o.id}`).toBe(false);
  }
});

test("pendants hang over a table or bed and reach the ceiling", () => {
  const f: FloorIn = { rooms: [room("Dining", rect(0, 0, 4000, 4000))], openings: [], ceiling_height: { value: 3000 } };
  const pieces = furnish(f).pieces;
  const [lamp] = kind(pieces, "pendant"), [table] = kind(pieces, "dining-table");
  expect([lamp.x, lamp.y, lamp.h]).toEqual([table.x, table.y, 3000]);
});

test("a big kitchen gets an island with stools and a runner; flat things never overlap", () => {
  const pieces = of("Kitchen", 5000, 4500);
  expect(kind(pieces, "island")).toHaveLength(1);
  expect(kind(pieces, "stool").length).toBe(3);
  expect(kind(pieces, "dining-table")).toEqual([]);
  expect(kind(pieces, "runner")).toHaveLength(1);
  expect(kind(of("Kitchen", 3000, 3000), "island")).toEqual([]);
  for (const name of ["Living / Dining", "Study", "Bath"]) {
    const lying = of(name, 6000, 5000).filter(flat);
    for (const a of lying) for (const b of lying) if (a !== b) expect(touches(a, b), `${a.id} vs ${b.id}`).toBe(false);
  }
});

test("a corridor gets a runner past its doors", () => {
  const openings = [door([1000, -100], [1900, -100]), door([5000, 1900], [5900, 1900])];
  const [runner] = kind(of("Corridor", 8000, 1800, openings), "runner");
  expect(runner.w).toBeGreaterThanOrEqual(4500);
});

test("large rooms get a second seating group, side tables and a bench at the bed", () => {
  const big = of("Living", 8000, 6000), small = of("Living", 4000, 4000);
  expect(kind(big, "coffee-table")).toHaveLength(2);
  expect(kind(small, "coffee-table")).toHaveLength(1);
  expect(kind(big, "side-table").length).toBe(2);
  expect(kind(of("Bedroom", 4000, 4500), "bench")).toHaveLength(1);
});

test("wall-hung decor is cut with the walls on its own materials; pendants show only to a walking camera", () => {
  const { group } = buildFurniture({ rooms: [room("Living / Dining", rect(0, 0, 8000, 5000))], openings: [win([2000, -100], [3200, -100])] }, 0);
  const cut = new Set<THREE.Material>(), whole = new Set<THREE.Material>();
  const camera = new THREE.PerspectiveCamera();
  let pendants = 0;
  group.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh) return;
    (m.userData.cut ? cut : whole).add(m.material as THREE.Material);
    if (m.userData.overhead) pendants++;
    expect(m.layers.test(camera.layers)).toBe(!m.userData.overhead);
  });
  expect(cut.size).toBe(6);
  expect([...cut].filter((m) => whole.has(m))).toEqual([]);
  expect(pendants).toBe(8); // two lamps of a rod, a shade, a rose and a bulb
  expect(bakeItems(new THREE.Group().add(group), new Set()).some((i) => i.mesh.userData.overhead)).toBe(false);
  disposeFurniture(group);
});

test("pieces made to stand against a wall sit 5 mm from its face and never inside it", () => {
  // rooms as the engine gives them for a 200 mm outer / 100 mm inner wall plan: polygons are the wall faces
  const rooms = [
    room("Kitchen", rect(100, 100, 4850, 4350)), room("Maid Room", rect(5050, 100, 3400, 4350)),
    room("Majlis", rect(100, 6050, 5850, 5850)), room("Living", rect(6050, 6050, 5400, 5850)),
  ];
  const { pieces } = furnish({ rooms, openings: [], ceiling_height: { value: 3000 } });
  const backed = pieces.filter((p) => ["sofa", "bed", "wardrobe", "tv-unit", "counter", "fridge", "bookcase", "console", "sideboard"].includes(p.kind));
  expect(backed.length).toBeGreaterThan(8);
  for (const p of backed) {
    const ring = rooms.find((r) => r.id === p.room)!.polygon;
    const gap = (q: Pt) => Math.min(...ring.map((a, i) => {
      const b = ring[(i + 1) % ring.length];
      const t = Math.max(0, Math.min(1, ((q[0] - a[0]) * (b[0] - a[0]) + (q[1] - a[1]) * (b[1] - a[1])) / ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2)));
      return Math.hypot(q[0] - a[0] - t * (b[0] - a[0]), q[1] - a[1] - t * (b[1] - a[1]));
    }));
    const cs = rectCorners(p);
    expect(cs.every((q) => inside(q, ring)), `${p.id} inside`).toBe(true);
    expect(Math.min(...cs.map(gap)), `${p.id} gap`).toBeCloseTo(5, 0);
  }
});

// walls around a room (centrelines on the room's edges), each `h` tall
const wallsAround = (x: number, y: number, w: number, d: number, h: number | null): NonNullable<FloorIn["walls"]> =>
  rect(x, y, w, d).map((a, i, all) => ({ centreline: { start: a, end: all[(i + 1) % 4] }, thickness: { value: 200 }, height: h === null ? null : { value: h } }));
const top = (p: Piece) => (p.kind === "wall-cabinet" ? 1400 : 0) + p.h; // where the piece ends above the floor

test("low walls lower or drop the tall pieces; nothing rises above them and the cut is counted", () => {
  const rooms = [room("Kitchen", rect(0, 0, 4000, 3500)), room("Bedroom", rect(5000, 0, 4000, 4000))];
  const floor = (h: number | null, walls = [...wallsAround(0, 0, 4000, 3500, h), ...wallsAround(5000, 0, 4000, 4000, h)]): FloorIn =>
    ({ rooms, openings: [door([1000, 0], [1900, 0]), door([5000, 1000], [5000, 1900])], walls, ceiling_height: { value: 2700 } });
  const free = furnish(floor(2700));
  expect(free.limited).toBe(0);
  expect(free.pieces.some((p) => top(p) > 2000)).toBe(true); // the control: tall pieces exist
  expect(furnish(floor(null))).toEqual(free); // unknown wall heights limit nothing
  for (const h of [1600, 2000, 2400]) {
    const r = furnish(floor(h));
    if (h < 2100) expect(r.limited, `${h}`).toBeGreaterThan(0);
    else {
      expect(r.limited).toBe(0); // 2400 already clears every piece; only the ceiling decor (pendant, curtain) follows the walls
      const same = (x: Piece) => x.kind !== "pendant" && x.kind !== "curtain";
      expect(r.pieces.filter(same)).toEqual(free.pieces.filter(same));
    }
    for (const p of r.pieces) expect(top(p), `${h} ${p.kind}`).toBeLessThanOrEqual(h);
  }
  expect(furnish(floor(2000)).pieces.find((p) => p.kind === "wardrobe")?.h).toBe(2000); // lowered, not lost
  expect(furnish(floor(2000)).pieces.find((p) => p.kind === "wall-cabinet")?.h).toBe(600);
  expect(furnish(floor(1600)).pieces.some((p) => p.kind === "wall-cabinet")).toBe(false); // 200 mm above the hanging height is too little
  // only the room's own walls count: low walls elsewhere do not touch this room
  const far = furnish(floor(2700, [...wallsAround(0, 0, 4000, 3500, 2700), ...wallsAround(5000, 0, 4000, 4000, 2000)]));
  expect(far.pieces.filter((p) => p.room === "Kitchen")).toEqual(free.pieces.filter((p) => p.room === "Kitchen"));
  const two = furnish(floor(2000));
  const nominal = new Map(free.pieces.map((p) => [p.kind, p.h]));
  const cut = two.pieces.filter((p) => p.kind !== "pendant" && p.h < nominal.get(p.kind)!); // placed lower than the catalogue height (the pendant just hangs from the lower top)
  const gone = [...nominal.keys()].filter((k) => k === "wall-cabinet" && !two.pieces.some((p) => p.kind === k)).length; // dropped outright
  expect(cut.map((p) => p.kind).sort()).toEqual(["wall-cabinet", "wardrobe"]); // the known room: kitchen cabinet, bedroom wardrobe
  expect(two.limited).toBe(cut.length + gone); // each cut piece once, none for attempts that placed nothing
  expect(furnish(floor(0))).toEqual(free); // a non-positive wall height is unknown, not a zero-height room
  expect(limitedNote(2)).toMatch(/^2 pieces were lowered or left out/);
});

test("on every fixture, with the walls set low, no piece (or its scanned model) rises above the wall top", async () => {
  const { readFileSync, readdirSync } = await import("node:fs");
  const dir = new URL("../../../../fixtures/expected/", import.meta.url);
  const files = readdirSync(dir).filter((f) => f.endsWith(".canonical.json"));
  expect(files.length).toBe(6);
  const names = ["Kitchen", "Living Room", "Bedroom", "Bathroom"];
  let placed = 0;
  for (const f of files) {
    const model = JSON.parse(readFileSync(new URL(f, dir), "utf8"));
    for (const fl of model.buildings.flatMap((b: { floors: FloorIn[] }) => b.floors)) {
      for (const wallTop of [1800, 2400]) {
        const floor: FloorIn = {
          ...fl,
          rooms: fl.rooms.map((r: RoomIn, i: number) => ({ ...r, name: names[i % names.length] })),
          walls: ((fl.walls ?? []) as NonNullable<FloorIn["walls"]>).map((w) => ({ ...w, height: { value: wallTop } })),
          ceiling_height: { value: 2700 },
        };
        for (const p of furnish(floor).pieces) {
          if (["pendant", "art", "curtain"].includes(p.kind)) continue; // hang from the room top by construction
          placed++;
          expect(top(p), `${f} ${p.kind} @${wallTop}`).toBeLessThanOrEqual(wallTop);
        }
      }
    }
  }
  expect(placed).toBe(118);
});

test("a 1200 mm door keeps its whole swing clear of solid pieces", () => {
  const o = door([2000, -100], [3200, -100]);
  const { pieces } = furnish({ rooms: [room("Living", rect(0, 0, 6000, 5000))], openings: [o] } as FloorIn);
  const solid = pieces.filter((p) => !flat(p) && !hung(p));
  expect(solid.length).toBe(13);
  for (let x = 2000; x <= 3200; x += 200) for (let n = 0; n <= 1100; n += 150) for (const p of solid) expect(hits(p, [x, n]), `${p.id} at ${x},${n}`).toBe(false);
});

test("a room too large for the walkway grid is furnished without allocating one", () => {
  const f: FloorIn = { rooms: [room("Living", rect(0, 0, 120_000, 120_000))], openings: [door([1000, 0], [1900, 0])] };
  expect(() => furnish(f)).not.toThrow();
});
