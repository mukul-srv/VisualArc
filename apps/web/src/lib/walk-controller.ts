// Walk mode's state and per-frame movement, free of the DOM so it is unit-testable. The viewer owns
// everything around it (events, materials, lighting, UI); collision and ground rules stay in walk.ts/ground.ts.
import * as THREE from "three";
import { blockedHint, blockedStairAt, blockedStairs, floorAtHeight, walkableFloors, type View } from "./building-view";
import type { Building } from "./building";
import { blocking, doorFor, type Door } from "./doors";
import { collectSupports, dampTo, fall, stepOnto, stepUpLimit } from "./ground";
import { resolve, solidsOfGroups, type Solid } from "./furniture-collide";
import { pickElement } from "./pick";
import type { OpeningData } from "./selection";
import { collectColliders, makeDoubleSided, moveWithCollision, spawnPoint, WALK } from "./walk";

type State = {
  pos: THREE.Vector3;
  floorY: number; // the walker's feet: on the ground, or falling towards it
  groundY: number; // the ground height under the walker (what the feet fall or step to)
  vy: number; // fall speed
  eyeY: number; // the smoothed height of the eye above that ground (stairs and ramps glide)
  yaw: number;
  pitch: number;
  colliders: THREE.Mesh[];
  supports: THREE.Mesh[]; // surfaces that can be stood on: floors, stair steps, ramps, balconies
  baseY: number; // the floor level the walk started at; where the walker lands off any surface
  stepUp: number; // m: the highest step taken without a ramp (the stairs' own riser)
  restore: () => void;
  saved: { position: THREE.Vector3; target: THREE.Vector3 };
};

type Host = {
  camera: THREE.Camera;
  doors: Door[]; // the viewer's live list
  building: () => Building | null;
  view: () => View;
  notify: (message: string) => void;
  tour?: (state: TourState) => void;
  furniture?: () => ReadonlySet<THREE.Object3D>; // staged furniture groups; a hidden group (furniture off) is not solid, a re-staged one is read again
  extraColliders?: () => THREE.Mesh[]; // solids outside the model that also stop the walker (the surroundings wall), read every step so a switch made while walking counts at once
};

export type TourState = "playing" | "paused" | "done" | null;
/** A tour waypoint in world metres; `door` is swung open on the way past it. */
export type Waypoint = { x: number; z: number; door?: Door };
const TOUR = { speed: 1.2, turn: 2.2 }; // m/s, rad/s
const MOVE_KEYS = ["w", "a", "s", "d", "q", "r", "arrowup", "arrowdown", "arrowleft", "arrowright"];
/** +1 turns left (arrow, Q), -1 right (arrow, R; E opens doors); both cancel out. */
export const turnDirection = (keys: ReadonlySet<string>) => (keys.has("arrowleft") || keys.has("q") ? 1 : 0) - (keys.has("arrowright") || keys.has("r") ? 1 : 0);
const TURN_RATE = Math.PI / 2; // rad/s for the arrow, Q and R keys: 90 degrees a second

/** The yaw that looks from `from` towards `to`. */
export const yawTo = (from: { x: number; z: number }, to: { x: number; z: number }) => Math.atan2(from.x - to.x, from.z - to.z);

/** Vertical field of view (degrees) while walking. A portrait screen widens it so about 55 degrees show
 *  across (at most 90 up and down: very tall screens get a little less); landscape keeps `base`. */
export function walkFov(aspect: number, base: number): number {
  if (!(aspect > 0 && aspect < 1)) return base;
  const wide = 2 * THREE.MathUtils.radToDeg(Math.atan(Math.tan(THREE.MathUtils.degToRad(55 / 2)) / aspect));
  return Math.min(90, Math.max(base, wide));
}

/** Frames per second over half-second windows: call once per frame with the time in ms; null until a window closes. */
export function createFpsMeter(windowMs = 500) {
  let from: number | null = null;
  let frames = 0;
  return (now: number): number | null => {
    if (from === null || now - from > 2 * windowMs) {
      from = now; // the first frame, or the first after a pause
      frames = 0;
      return null;
    }
    frames++;
    if (now - from < windowMs) return null;
    const fps = Math.round((frames * 1000) / (now - from));
    from = now;
    frames = 0;
    return fps;
  };
}

export function createWalker({ camera, doors, building, view, notify, tour: report, extraColliders, furniture }: Host) {
  let walk: State | null = null;
  let lastBlocked: string | null = null;
  const keys = new Set<string>();
  let goal: THREE.Vector3 | null = null; // tap-to-walk: the floor spot being walked to
  const caster = new THREE.Raycaster();
  // footprints of the shown furniture groups, rebuilt only when that set changes (or a walk starts: floors may have moved)
  let solids: Solid[] = [];
  let seen: THREE.Object3D[] = [];
  const shown: THREE.Object3D[] = [];
  const shownSolids = (fresh = false): Solid[] => {
    let n = 0;
    let same = !fresh;
    for (const g of furniture?.() ?? []) {
      if (!g.visible) continue;
      same &&= seen[n] === g;
      shown[n++] = g;
    }
    shown.length = n;
    if (!same || n !== seen.length) {
      seen = shown.slice();
      solids = solidsOfGroups(seen);
    }
    return solids;
  };
  const stick = { x: 0, y: 0 }; // the on-screen stick: x right, y forward, -1..1
  // the tour keeps its own spot (`at`): resuming jumps back to it, wherever a paused walker went
  let tour: { path: Waypoint[]; next: number; at: THREE.Vector3; yaw: number; paused: boolean } | null = null;

  const endTour = (state: "done" | null) => {
    if (!tour) return;
    tour = null;
    report?.(state);
  };
  const pause = () => {
    if (!tour || tour.paused) return;
    tour.paused = true;
    report?.("paused");
  };

  const aim = () => {
    if (!walk) return;
    camera.position.set(walk.pos.x, walk.eyeY, walk.pos.z);
    camera.lookAt(
      camera.position.x - Math.sin(walk.yaw) * Math.cos(walk.pitch),
      camera.position.y + Math.sin(walk.pitch),
      camera.position.z - Math.cos(walk.yaw) * Math.cos(walk.pitch),
    );
  };

  /** Stand with the feet at `feet`, looking along `yaw`/`pitch`. */
  const place = (feet: THREE.Vector3, yaw: number, pitch = 0) => {
    if (!walk) return;
    goal = null;
    walk.pos.set(feet.x, walk.pos.y, feet.z);
    walk.floorY = walk.groundY = walk.baseY = feet.y;
    walk.vy = 0;
    walk.eyeY = feet.y + WALK.eye;
    walk.yaw = yaw;
    walk.pitch = pitch;
    aim();
  };

  const play = (dt: number) => {
    const t = tour!;
    const w = walk!;
    let left = TOUR.speed * dt;
    while (t.next < t.path.length) {
      const to = t.path[t.next];
      const from = t.path[t.next - 1];
      if (from?.door) from.door.open = true;
      if (to.door) to.door.open = true; // ahead of arriving, so it has swung by the time we are there
      const dist = Math.hypot(to.x - t.at.x, to.z - t.at.z);
      if (dist > 1e-6) {
        const turn = Math.atan2(Math.sin(yawTo(t.at, to) - t.yaw), Math.cos(yawTo(t.at, to) - t.yaw));
        t.yaw += Math.sign(turn) * Math.min(Math.abs(turn), TOUR.turn * dt);
        if (Math.abs(turn) > 1) break; // turn on the spot first, never walk backwards
        const k = Math.min(1, left / dist);
        t.at.x += (to.x - t.at.x) * k;
        t.at.z += (to.z - t.at.z) * k;
        left -= dist * k;
        if (k < 1) break;
      }
      t.next++;
    }
    place(t.at, t.yaw, dampTo(w.pitch, 0, dt));
    if (t.next >= t.path.length) endTour("done");
  };

  /** Walk straight towards the floor spot under `ray` (no path finding: the first obstruction ends it).
   *  False when the first thing the ray meets is not a floor below eye height. */
  const goTo = (ray: THREE.Ray): boolean => {
    if (!walk) return false;
    pause();
    caster.ray.copy(ray);
    const hit = caster.intersectObjects([...walk.supports, ...walk.colliders, ...doors.map((d) => d.leaf)], false)[0];
    if (!hit || hit.point.y >= walk.eyeY || !walk.supports.includes(hit.object as THREE.Mesh)) return false;
    goal = hit.point.clone();
    return true;
  };

  return {
    goTo,
    /** A tap along `ray` over the shown floor models: a door or window goes to `onOpening` (with the doors
     *  of its floor), anything else is walked to. */
    tap(ray: THREE.Ray, models: THREE.Object3D[], onOpening: (o: OpeningData, pool: Door[]) => void) {
      if (!walk) return;
      pause();
      const pick = pickElement(models, ray);
      const opening: OpeningData | undefined = pick?.opening ?? (pick?.mesh.userData.type === "opening_part" ? pick.mesh.userData.opening : undefined);
      if (!pick || !opening) return void goTo(ray);
      let root: THREE.Object3D = pick.mesh;
      while (root.parent && !root.userData.floorRoot) root = root.parent;
      const pool = doors.filter((d) => d.root === root);
      // an open doorway is a way through: the floor seen through its empty aperture wins over the door
      if (pick.opening && (opening.kind === "opening" || doorFor(pool, opening.id)?.open) && goTo(ray)) return;
      onOpening(opening, pool);
    },
    place,
    /** Play the path from its start, with the feet at height `y`. */
    follow(path: Waypoint[], y: number) {
      if (!walk || !path.length) return;
      this.release();
      const at = new THREE.Vector3(path[0].x, y, path[0].z);
      const yaw = path[1] ? yawTo(at, path[1]) : walk.yaw;
      tour = { path, next: 1, at, yaw, paused: false };
      place(at, yaw);
      report?.("playing");
    },
    pause,
    /** The pane or window lost focus, so no key release will arrive: let go of input and pause a tour. */
    suspend() {
      this.release();
      pause();
    },
    resume() {
      if (!tour?.paused) return;
      this.release();
      tour.paused = false;
      place(tour.at, tour.yaw);
      report?.("playing");
    },
    stopTour() {
      endTour(null);
    },
    /** Where the eye is and how it looks; null when not walking. */
    get pose() {
      return walk && { eye: new THREE.Vector3(walk.pos.x, walk.eyeY, walk.pos.z), feetY: walk.floorY, yaw: walk.yaw, pitch: walk.pitch };
    },
    /** The walker's feet position (x, z); null when not walking. */
    get pos() {
      return walk?.pos ?? null;
    },
    /** `before` runs once a spawn point is found and before any material is touched. False: nowhere to stand. */
    enter(roots: Map<string | null, THREE.Object3D>, target: THREE.Vector3, before: () => void): boolean {
      const v = view();
      const b = building();
      // the floors the walker can reach: shown at full strength and joined by paired stairs (no pairing, no passage)
      const ids = b && v.activeId ? walkableFloors(b, v) : null;
      const walkRoots = ids ? [...ids].flatMap((i) => roots.get(i) ?? []) : [...roots.values()];
      const home = roots.get(v.activeId) ?? walkRoots[0];
      const spawn = home && spawnPoint(home);
      if (!spawn) return false;
      before();
      // an unpaired stair is a solid block: neither climbed nor walked through
      const blocked = b ? blockedStairs(b) : new Set<string>();
      const isBlocked = (m: THREE.Mesh) => m.userData?.type === "stair" && blocked.has(`${m.userData.floor_id}/${m.userData.id}`);
      const surfaces = walkRoots.flatMap(collectSupports);
      const colliders = [...walkRoots.flatMap(collectColliders), ...surfaces.filter(isBlocked)];
      walk = {
        pos: spawn.pos,
        floorY: spawn.floorY,
        groundY: spawn.floorY,
        vy: 0,
        eyeY: spawn.floorY + WALK.eye,
        yaw: 0,
        pitch: 0,
        colliders,
        supports: surfaces.filter((m) => !isBlocked(m)),
        baseY: spawn.floorY,
        stepUp: Math.max(...walkRoots.map(stepUpLimit)),
        restore: makeDoubleSided([...colliders, ...doors.map((d) => d.leaf)]),
        saved: { position: camera.position.clone(), target: target.clone() },
      };
      const here = shownSolids(true);
      resolve(walk.pos, here, walk.floorY); // a spawn inside a table steps out of it
      aim();
      return true;
    },
    /** Ends the walk and returns the view it started from; null when not walking. */
    exit() {
      if (!walk) return null;
      const { saved } = walk;
      walk.restore();
      walk = null;
      endTour(null);
      this.release();
      return saved;
    },
    /** `key` is `KeyboardEvent.key` in lower case. */
    keyDown(key: string) {
      goal = null;
      if (MOVE_KEYS.includes(key)) pause(); // not Enter or Space: those press the tour's own buttons
      if (walk) keys.add(key);
    },
    keyUp(key: string) {
      keys.delete(key); // always, or a key released after Esc sticks
    },
    /** The on-screen stick; (0, 0) at rest. A part-way push walks slower. */
    move(x: number, y: number) {
      goal = null;
      if (x || y) pause();
      stick.x = walk ? x : 0;
      stick.y = walk ? y : 0;
    },
    /** Stop moving: focus lost while input is held, so no release arrives. */
    release() {
      keys.clear();
      stick.x = stick.y = 0;
      goal = null;
    },
    /** Any other manual input ends a tap-to-walk and pauses a tour. */
    stop() {
      goal = null;
      pause();
    },
    /** Turn by a pointer drag of (dx, dy) px. */
    look(dx: number, dy: number) {
      if (!walk) return;
      pause();
      walk.yaw -= dx * 0.005;
      walk.pitch = Math.max(-1.2, Math.min(1.2, walk.pitch - dy * 0.005));
      aim();
    },
    /** Doors on the floor the walker is on (opening ids repeat from floor to floor). */
    doorsHere(): Door[] {
      const b = building();
      if (!walk || !b) return doors;
      const fid = floorAtHeight(b, view(), walk.floorY);
      return doors.filter((d) => d.root?.userData.floorId === fid);
    },
    step(dt: number) {
      if (!walk) return;
      if (tour && !tour.paused) return play(dt);
      // the eye eases to the exact ground height every frame (also when standing still or falling)
      // gravity: the feet fall to the ground under them (off a stair's side, a ramp's edge...) and land;
      // the eye eases below, so the landing is soft and nothing teleports
      // the ground is looked up again where the walker stands, every frame: a stale one (a swapped model, a
      // floor that changed) cannot leave them floating, they fall to what is really below
      const here = stepOnto(walk.pos.x, walk.pos.z, walk.floorY, 0, walk.supports, walk.baseY, walk.stepUp);
      if (here.ok) walk.groundY = here.ground;
      ({ feet: walk.floorY, vy: walk.vy } = fall(walk.floorY, walk.groundY, walk.vy, dt));
      const eye = walk.floorY + WALK.eye;
      if (Math.abs(walk.eyeY - eye) > 1e-4) {
        walk.eyeY = dampTo(walk.eyeY, eye, dt);
        aim();
      }
      const b = building();
      const fid = b && floorAtHeight(b, view(), walk.floorY);
      const stuck = b && fid ? blockedStairAt(b, fid, walk.pos.x, walk.pos.z) : null;
      const stuckKey = stuck ? `${fid}/${stuck.stair}` : null;
      if (stuckKey !== lastBlocked) {
        lastBlocked = stuckKey;
        if (stuck) notify(blockedHint(stuck));
      }
      const turn = turnDirection(keys);
      if (turn) {
        pause();
        walk.yaw += turn * TURN_RATE * dt;
        aim();
      }
      const f = stick.y + (keys.has("w") || keys.has("arrowup") ? 1 : 0) - (keys.has("s") || keys.has("arrowdown") ? 1 : 0);
      const r = stick.x + (keys.has("d") ? 1 : 0) - (keys.has("a") ? 1 : 0);
      const d = new THREE.Vector2();
      if (f || r) {
        goal = null;
        const fx = -Math.sin(walk.yaw);
        const fz = -Math.cos(walk.yaw);
        d.set(fx * f - fz * r, fz * f + fx * r).clampLength(0, 1).multiplyScalar(WALK.speed * dt);
      } else if (goal) {
        d.set(goal.x - walk.pos.x, goal.z - walk.pos.z);
        if (d.length() < 0.05) {
          goal = null;
          return;
        }
        d.clampLength(0, WALK.speed * dt);
      } else return;
      const from = walk.pos.clone();
      // walls and every door that is closed; an open door is passable at once
      const solid = shownSolids();
      const floorY = walk.floorY;
      const colliders = [...walk.colliders, ...(extraColliders?.() ?? []), ...blocking(doors)];
      const settle = solid.length ? (p: THREE.Vector3) => resolve(p, solid, floorY) : undefined;
      const w = walk;
      const stepAt = () => stepOnto(w.pos.x, w.pos.z, w.floorY, from.distanceTo(w.pos), w.supports, w.baseY, w.stepUp);
      moveWithCollision(walk.pos, d, floorY, colliders, settle);
      let step = stepAt();
      if (!step.ok && d.x !== 0 && d.y !== 0) {
        // a diagonal move into a flight's side: slide along it, the x or the z part alone, each through the
        // same wall and furniture collision, before giving up
        for (const part of [new THREE.Vector2(d.x, 0), new THREE.Vector2(0, d.y)]) {
          walk.pos.copy(from);
          moveWithCollision(walk.pos, part, floorY, colliders, settle);
          if (!walk.pos.equals(from) && (step = stepAt()).ok) break;
        }
      }
      if (!step.ok) walk.pos.copy(from); // a stair's side or riser, a ramp's side or underside, a too steep ramp
      else {
        walk.groundY = step.ground;
        if (step.ground > walk.floorY) walk.floorY = step.ground; // a step up is taken at once (the eye eases it)
      }
      // blocked, or sliding along a wall: a tapped walk ends there instead of drifting off its line
      if (goal && from.distanceTo(walk.pos) < d.length() - 1e-6) goal = null;
      aim();
    },
  };
}
