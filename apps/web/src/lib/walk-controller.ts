// Walk mode's state and per-frame movement, free of the DOM so it is unit-testable. The viewer owns
// everything around it (events, materials, lighting, UI); collision and ground rules stay in walk.ts/ground.ts.
import * as THREE from "three";
import { blockedHint, blockedStairAt, blockedStairs, floorAtHeight, walkableFloors, type View } from "./building-view";
import type { Building } from "./building";
import { blocking, doorFor, type Door } from "./doors";
import { collectSupports, dampTo, fall, stepOnto, stepUpLimit } from "./ground";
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
};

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

export function createWalker({ camera, doors, building, view, notify }: Host) {
  let walk: State | null = null;
  let lastBlocked: string | null = null;
  const keys = new Set<string>();
  let goal: THREE.Vector3 | null = null; // tap-to-walk: the floor spot being walked to
  const caster = new THREE.Raycaster();
  const stick = { x: 0, y: 0 }; // the on-screen stick: x right, y forward, -1..1

  const aim = () => {
    if (!walk) return;
    camera.position.set(walk.pos.x, walk.eyeY, walk.pos.z);
    camera.lookAt(
      camera.position.x - Math.sin(walk.yaw) * Math.cos(walk.pitch),
      camera.position.y + Math.sin(walk.pitch),
      camera.position.z - Math.cos(walk.yaw) * Math.cos(walk.pitch),
    );
  };

  /** Walk straight towards the floor spot under `ray` (no path finding: the first obstruction ends it).
   *  False when the first thing the ray meets is not a floor below eye height. */
  const goTo = (ray: THREE.Ray): boolean => {
    if (!walk) return false;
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
      const pick = pickElement(models, ray);
      const opening: OpeningData | undefined = pick?.opening ?? (pick?.mesh.userData.type === "opening_part" ? pick.mesh.userData.opening : undefined);
      if (!pick || !opening) return void goTo(ray);
      let root: THREE.Object3D = pick.mesh;
      while (root.parent && !root.userData.floorRoot) root = root.parent;
      const pool = doors.filter((d) => d.root === root);
      // an open doorway is a way through: the floor seen through its empty aperture wins over the door
      if (pick.opening && doorFor(pool, opening.id)?.open && goTo(ray)) return;
      onOpening(opening, pool);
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
      aim();
      return true;
    },
    /** Ends the walk and returns the view it started from; null when not walking. */
    exit() {
      if (!walk) return null;
      const { saved } = walk;
      walk.restore();
      walk = null;
      this.release();
      return saved;
    },
    /** `key` is `KeyboardEvent.key` in lower case. */
    keyDown(key: string) {
      goal = null;
      if (walk) keys.add(key);
    },
    keyUp(key: string) {
      keys.delete(key); // always, or a key released after Esc sticks
    },
    /** The on-screen stick; (0, 0) at rest. A part-way push walks slower. */
    move(x: number, y: number) {
      goal = null;
      stick.x = walk ? x : 0;
      stick.y = walk ? y : 0;
    },
    /** Stop moving: focus lost while input is held, so no release arrives. */
    release() {
      keys.clear();
      stick.x = stick.y = 0;
      goal = null;
    },
    /** Any other manual input ends a tap-to-walk. */
    stop() {
      goal = null;
    },
    /** Turn by a pointer drag of (dx, dy) px. */
    look(dx: number, dy: number) {
      if (!walk) return;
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
      const f = stick.y + (keys.has("w") || keys.has("arrowup") ? 1 : 0) - (keys.has("s") || keys.has("arrowdown") ? 1 : 0);
      const r = stick.x + (keys.has("d") || keys.has("arrowright") ? 1 : 0) - (keys.has("a") || keys.has("arrowleft") ? 1 : 0);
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
      moveWithCollision(walk.pos, d, walk.floorY, [...walk.colliders, ...blocking(doors)]);
      const step = stepOnto(walk.pos.x, walk.pos.z, walk.floorY, from.distanceTo(walk.pos), walk.supports, walk.baseY, walk.stepUp);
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
