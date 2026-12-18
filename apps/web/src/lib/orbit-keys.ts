import * as THREE from "three";

const STEP = Math.PI / 24; // 7.5 degrees per key press
const ZOOM = 1.15;
const MIN_POLAR = 0.05;

/** The camera offset from its orbit target after one key, or null when the key does nothing. Arrows orbit, +/- dolly. */
export function orbitKey(offset: THREE.Vector3, key: string): THREE.Vector3 | null {
  const s = new THREE.Spherical().setFromVector3(offset);
  switch (key) {
    case "ArrowLeft": s.theta -= STEP; break;
    case "ArrowRight": s.theta += STEP; break;
    case "ArrowUp": s.phi -= STEP; break;
    case "ArrowDown": s.phi += STEP; break;
    case "+": case "=": s.radius /= ZOOM; break;
    case "-": case "_": s.radius *= ZOOM; break;
    default: return null;
  }
  s.phi = Math.min(Math.PI - MIN_POLAR, Math.max(MIN_POLAR, s.phi));
  return new THREE.Vector3().setFromSpherical(s);
}
