// A planned tour (plan mm) put into the viewer's world: the floor model's position moves it (as in doors.ts),
// and each crossing gets that floor's door leaf (opening ids repeat from floor to floor).
import * as THREE from "three";
import type { Door } from "./doors";
import { floorTop } from "./furniture";
import { planTour, type Tour, type TourFloor } from "./tour";
import { yawTo, type Waypoint } from "./walk-controller";

export type WorldTour = Tour & {
  path: Waypoint[];
  y: number; // the floor the walker stands on
  stand: (stop: number) => { feet: THREE.Vector3; yaw: number };
};

export function worldTour(floor: TourFloor, root: THREE.Object3D, doors: Door[]): WorldTour {
  const tour = planTour(floor);
  const y = floorTop(root);
  const path = tour.points.map(({ at, door }) => ({
    x: at[0] / 1000 + root.position.x,
    z: -at[1] / 1000 + root.position.z,
    door: door === undefined ? undefined : doors.find((d) => d.root === root && d.opening.id === door),
  }));
  const stand = (stop: number) => {
    const i = tour.stops[stop].index;
    const feet = new THREE.Vector3(path[i].x, y, path[i].z);
    const ahead = path[i + 1] ?? path[i - 1]; // face the way the tour goes on
    return { feet, yaw: ahead ? yawTo(path[i], ahead) : 0 };
  };
  return { ...tour, path, y, stand };
}
