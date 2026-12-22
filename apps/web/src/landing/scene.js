// Shared 3D: baked lightmaps on four meshes, flying furniture, plan lines, room overlays, approved camera.
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { DRACOLoader } from 'three/examples/jsm/loaders/DRACOLoader.js';

// SET is null for the hero and 'sample' for the table scene; each call is its own instance
export function makeScene(SET, { CAMERA, PLAN, PIECES }) {
const DIR = SET ? `/landing/${SET}/` : '/landing/';
// default is the pen; ?lines=r6 is the flowing flight, ?lines=r3 the older one (hero only)
const OLD = new URLSearchParams(location.search).get('lines');
const DRAW = SET || !['r3', 'r6'].includes(OLD) ? 1 : 0;
let pens;  // CSS line colours, re-read after a theme switch
document.addEventListener('theme', () => { pens = null; });
const readPens = () => {
  const day = getComputedStyle(document.documentElement), eve = getComputedStyle(document.querySelector('.force-eve') ?? document.body);
  const c = (s, name) => new THREE.Color(s.getPropertyValue(name).trim());
  return { ink: c(day, '--plan-ink'), eveInk: c(eve, '--ink'), dot: c(day, '--pen-day'), eveDot: c(day, '--pen-eve') };
};

const V3 = (x, y, z) => new THREE.Vector3(x, y, z);
const at = (xmm, ymm, y = 0) => V3(xmm / 1000, y, -ymm / 1000);
const STAIR_ROOM = 'room-004';  // service stair to the roof deck (demo)
const lerp = THREE.MathUtils.lerp;
const PALE = new THREE.Color(0xf4f1ea);
const smooth = (a, b, v) => THREE.MathUtils.smoothstep(v, a, b);

// Blender (x, y, z) -> three (x, z, -y): same viewpoint as the approved still.
const TARGET = V3(CAMERA.target[0], CAMERA.target[2], -CAMERA.target[1]);
const REST = V3(CAMERA.position[0], CAMERA.position[2], -CAMERA.position[1]).sub(TARGET);
const [BX, BY, BZ] = CAMERA.bounds ?? [[-0.1, 16.1], [-0.3, 1.35], [0.1, -12.1]];
const PHI0 = new THREE.Spherical().setFromVector3(REST).phi;
const BOUNDS = BX.flatMap((x) => BY.flatMap((y) => BZ.map((z) => V3(x, y, z))));

// close view, pulled back 12 % along the view ray (texel density)
const END_LOOK = V3(8.75, 0.6, -9);
const END_POS = V3(5, 9, -14).sub(END_LOOK).multiplyScalar(1.12).add(END_LOOK);

// Staged lamp starts: R1 living, Y1 majlis, Y2 kitchen, then the table and floor lamps.
const TABLE_LAMPS = 14;
// demo walk starts that the clear-corner rule gets wrong: [plan mm, yaw, pitch]; the living room is seen from the sofa's front
const WALK_STARTS = { 'room-008': [[10500, 10800], 2.45, -0.2] };
const LAMPS = [
  ...[6687.5, 8062.5, 9437.5, 10812.5].flatMap((x) => [7375, 10125].map((y) => [x, y, 3.4])),
  ...[1000, 3000, 5000].flatMap((x) => [7375, 10125].map((y) => [x, y, 3.55])),
  ...[1250, 3750].flatMap((x) => [1000, 3000].map((y) => [x, y, 3.7])),
  ...[[7150, 4200], [5250, 3500], [9725, 350], [11875, 350], [4800, 5775], [11500, 5775], [15675, 10300],
    [10600, 8600], [600, 6500], [5500, 6500], [6900, 8400], [13900, 9700], [2825, 420], [14225, 2200]]
    .map(([x, y]) => [x, y, 3.85]),
].map(([x, y, t]) => new THREE.Vector3(x / 1000, -y / 1000, t));

const VERT = `varying vec2 vUv; varying vec3 vW;
void main(){ vUv = uv; vec4 w = modelMatrix * vec4(position,1.); vW = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }`;
// Each furniture piece glides in from beyond a top corner; pure function of uFurn, so it reverses exactly.
const FURN_VERT = `attribute float _piece;  // GLTFLoader lower-cases _PIECE
uniform highp sampler2D uPieces; uniform float uFurn;
varying vec2 vUv; varying vec3 vW; varying float vCls;
void main(){
  vUv = uv;
  int i = int(_piece + .5);
  vCls = texelFetch(uPieces, ivec2(i, 2), 0).x;  // row 2: the piece's class, for finishes
  vec4 a = texelFetch(uPieces, ivec2(i, 0), 0), b = texelFetch(uPieces, ivec2(i, 1), 0);
  float k = clamp((uFurn - b.w) / .45, 0., 1.), e = 1. - pow(1. - k, 3.), u = 1. - e;
  if (uFurn >= 1.) { k = 1.; e = 1.; u = 0.; }
  vec3 F = b.xyz, S = a.xyz, C = vec3(F.x, S.y, F.z);
  vec3 P = u*u*S + 2.*u*e*C + e*e*F;
  float x = clamp((k - .80) / .20, 0., 1.);
  P.y -= .02 * 16. * x * x * (1. - x) * (1. - x);  // settle dip, zero slope at both ends
  float r = a.w * .6 * u * u;
  vec3 l = position - F; l.xz = mat2(cos(r), -sin(r), sin(r), cos(r)) * l.xz;
  vec4 w = modelMatrix * vec4(P + l, 1.); vW = w.xyz;
  gl_Position = k > 0. ? projectionMatrix * viewMatrix * w : vec4(2., 2., 2., 1.);  // not yet launched: never peek in
}`;
// Each group (a boundary edge, or one door's arc and leaf) flies in as a flowing line and settles exactly rigid.
// position = (s along the segment, side, end cap). Pure function of uDraw, so it reverses exactly.
const SUB = 48;
const FLOW = OLD === 'r3' ? 0 : 1;
const EXTENT = [0, 1].map((i) => { const v = PLAN.boundaries.flat().map((q) => q[i] / 1000); return [Math.min(...v), Math.max(...v) - Math.min(...v)]; });
const W = EXTENT[0][1];
// vortices: plan-extent fractions (x, y), spin in rad, radius in m
const VORTICES = [[0.22, 0.30, 2.6, 0.30], [0.74, 0.62, -2.1, 0.34], [0.48, 1.15, 1.6, 0.45]].map(([fx, fy, G, s]) =>
  `vortex(Q.xz, vec2(${(EXTENT[0][0] + fx * EXTENT[0][1]).toFixed(3)}, ${(-(EXTENT[1][0] + fy * EXTENT[1][1])).toFixed(3)}), ${G.toFixed(2)} * w, ${(s * W).toFixed(3)});`).join('\n    ');
const LINE_VERT = `#define FLOW ${FLOW}
#define DRAW ${DRAW}
attribute vec3 iA, iB, iD, iN; attribute float iDelay, iDoor, iS0, iS1, iLen, iLead;
uniform float uDraw, uPx; uniform vec2 uRes;
varying float vA;
float k, gW, gTail, gTwist;
#if FLOW
// 2D simplex noise gradient, after psrdnoise2 (c) 2021 Stefan Gustavson and Ian McEwan, MIT licence.
vec3 m289(vec3 x){ return x - floor(x / 289.) * 289.; }
vec3 noise(vec2 v){  // (value, d/dx, d/dy)
  vec2 uv = vec2(v.x + v.y * .5, v.y), i0 = floor(uv), f0 = uv - i0;
  float c = step(f0.y, f0.x);
  vec2 o1 = vec2(c, 1. - c);
  vec2 v0 = vec2(i0.x - i0.y * .5, i0.y), v1 = v0 + vec2(o1.x - o1.y * .5, o1.y), v2 = v0 + vec2(.5, 1.);
  vec2 x0 = v - v0, x1 = v - v1, x2 = v - v2;
  vec3 h = m289(vec3(i0.x, i0.x + o1.x, i0.x + 1.));
  h = m289((h * 51. + 2.) * h + vec3(i0.y, i0.y + o1.y, i0.y + 1.));
  h = m289((h * 34. + 10.) * h) * .07482;
  vec2 g0 = vec2(cos(h.x), sin(h.x)), g1 = vec2(cos(h.y), sin(h.y)), g2 = vec2(cos(h.z), sin(h.z));
  vec3 w = max(.8 - vec3(dot(x0, x0), dot(x1, x1), dot(x2, x2)), 0.), w3 = w * w * w, w4 = w3 * w;
  vec3 gx = vec3(dot(g0, x0), dot(g1, x1), dot(g2, x2)), dw = -8. * w3 * gx;
  return 10.9 * vec3(dot(w4, gx), w4.x * g0 + dw.x * x0 + w4.y * g1 + dw.y * x1 + w4.z * g2 + dw.z * x2);
}
vec2 curl(vec2 v){ vec3 n = noise(v); return vec2(n.z, -n.y); }
void vortex(inout vec2 q, vec2 c, float G, float s){
  vec2 d = q - c;
  float th = G * exp(-dot(d, d) / (s * s)), cs = cos(th), sn = sin(th);
  q = c + mat2(cs, sn, -sn, cs) * d;
}
#endif
vec4 along(float s){
  vec3 X = mix(iA, iB, s), P = X;
  float u = mix(iS0, iS1, s), ul = mix(u, 1. - u, iLead);
  gW = 0.; gTail = 0.; gTwist = 1.;
#if !DRAW
  if (k < 1.) {
#if FLOW
    float ks = clamp((k - .45 * ul) / .55, 0., 1.), r = pow(1. - ks, 3.), w = pow(1. - ks, 2.);
    gW = w; gTail = (1. - ks) * ul; gTwist = .45 + .55 * abs(cos(3.1 * u + 4. * (1. - ks)));
    vec3 Q = X + iD * r;
    ${VORTICES}
    const float f = .16;
    Q.xz += 1.4 * .35 * w * (curl(Q.xz * f + vec2(0., 1.9 * k)) + .25 * curl(Q.xz * 2. * f + vec2(3.1, -2.3 * k)));
    Q.y += .6 * w * noise(Q.xz * f + vec2(7.7, 1.3 * k)).x;
    P = Q;
#else
    float ks = clamp((k - .30 * ul) / .70, 0., 1.), e = 1. - pow(1. - ks, 3.);
    float amp = min(.18 * iLen, .55) * pow(1. - k, 2.);
    float wave = amp * sin(6.2832 * (1.25 * u - 1.6 * k)) * sin(3.1416 * u);
    P += iD * (1. - e) + iN * wave + vec3(0., .35 * pow(1. - e, 2.) * sin(3.1416 * u), 0.);
#endif
  }
#endif
  return projectionMatrix * viewMatrix * vec4(P, 1.);
}
void main(){
#if DRAW
  // iLen carries the group's duration here; only the part the pen has reached exists
  k = clamp((uDraw - iDelay) / iLen, 0., 1.);
  float kk = clamp((k - .12) / .80, 0., 1.), e = .5 - .5 * cos(3.14159265 * kk);  // dot lands, line grows, dot leaves
  float sMax = clamp((e - iS0) / max(iS1 - iS0, 1e-4), 0., 1.);
  float s = min(position.x, sMax), d = .5 / ${SUB}.;
#else
  k = uDraw >= 1. ? 1. : clamp((uDraw - iDelay) / .45, 0., 1.);
  float s = position.x, d = .5 / ${SUB}.;
#endif
  vec4 a = along(s - d), b = along(s + d), p = along(s);
  vec2 dir = normalize((b.xy / b.w - a.xy / a.w) * uRes);
  float width = mix(1.6, 1.2, iDoor) * uPx;
  // ribbon: twist and tail taper, both exactly 1 at landing
  width *= mix(1., gTwist, gW);
  width *= mix(1., .55, gTail);
  vec2 push = vec2(-dir.y, dir.x) * position.y * width + dir * position.z * width * .5;
  p.xy += push / uRes * p.w;
#if DRAW
  vA = sMax <= 0. ? 0. : mix(.92, .7, iDoor);
#else
  vA = smoothstep(0., .2, k) * mix(.92, .7, iDoor) * mix(1., .30, gTail);
#endif
  gl_Position = p;
}`;
const LINE_FRAG = `uniform vec3 uColor; uniform float uAlpha; varying float vA;
void main(){ gl_FragColor = vec4(uColor, vA * uAlpha);
  #include <colorspace_fragment>
}`;
const FRAG = `uniform sampler2D uDay, uEve, uBare; uniform float uStaged, uDusk, uIntro, uTime, uOpacity, uPlain, uGlow; uniform vec3 uLamps[${LAMPS.length}];
varying vec2 vUv; varying vec3 vW;
#ifdef FURN
varying float vCls; uniform vec4 uCls[3];
#else
uniform sampler2D uTint; uniform vec4 uBox;
#endif
void main(){
  float reveal = 0.;
  for (int i = 0; i < ${LAMPS.length}; i++) {
    float k = clamp((uTime - uLamps[i].z) / .8, 0., 1.);
    float r = 4. * (1. - pow(1. - k, 3.));
    if (r > 0.) reveal = max(reveal, 1. - smoothstep(r, r + .6, distance(vW.xz, uLamps[i].xy)));
  }
  float f = max(uDusk, uIntro * reveal);
  float bias = uPlain * 4.;  // textures off: a blurred, desaturated bake keeps the light and drops the grain
  vec3 c = mix(mix(texture2D(uBare, vUv, bias).rgb, texture2D(uDay, vUv, bias).rgb, uStaged), texture2D(uEve, vUv, bias).rgb, f);
  c += 0.012 * (1. - f) * pow(1. - c, vec3(8.));  // diffuse-only bake crushes dark leather and wood
  float L = dot(c, vec3(.2126, .7152, .0722));
  c = mix(c, vec3(L), .8 * uPlain);
#ifdef FURN
  vec4 t = uCls[int(vCls + .5)];
#else
  vec4 t = texture2D(uTint, (vec2(vW.x, -vW.z) - uBox.xy) / uBox.zw);
#endif
  c = mix(c, t.rgb * (L / .55), t.a);  // finish: the swatch, lit by the bake
  float pool = 0.;  // demo evening: warm pools around the table and floor lamps (the bake alone reads flat)
  if (uGlow * uDusk > 0.) for (int i = ${LAMPS.length - TABLE_LAMPS}; i < ${LAMPS.length}; i++) { vec2 d = vW.xz - uLamps[i].xy; pool += exp(-dot(d, d) * 1.6); }
  c += uGlow * uDusk * min(pool, 1.) * (c * vec3(.9, .55, .2) + vec3(.07, .035, .008));
  gl_FragColor = vec4(c, uOpacity);
  #include <colorspace_fragment>
}`;
const GROUND_FRAG = `uniform sampler2D uDay, uEve; uniform float uDusk, uOpacity; varying vec2 vUv;
void main(){ gl_FragColor = vec4(0.,0.,0., uOpacity * 0.6 * mix(texture2D(uDay,vUv).r, texture2D(uEve,vUv).r, uDusk)); }`;

function planLines(y) {
  const segs = [], groups = [];
  const group = (points, door) => {
    points.forEach((v) => v.setY(y));
    const lengths = points.slice(1).map((v, i) => v.distanceTo(points[i]));
    const len = lengths.reduce((a, b) => a + b, 0);
    const chord = points.at(-1).clone().sub(points[0]).normalize();
    const g = { len, door, N: V3(-chord.z, 0, chord.x), A: points[0], B: points.at(-1) };
    g.mid = points.length === 2 ? points[0].clone().add(points[1]).multiplyScalar(0.5) : points[Math.floor(points.length / 2)].clone();
    let run = 0;
    lengths.forEach((l, i) => { segs.push({ a: points[i], b: points[i + 1], g, s0: run / len, s1: (run + l) / len }); run += l; });
    groups.push(g);
  };
  const doors = PLAN.openings.filter((o) => o.hinge && o.toward).map((o) => {
    const [h, far] = o.hinge === 'start' ? [o.start, o.end] : [o.end, o.start];
    const w = Math.hypot(far[0] - h[0], far[1] - h[1]);
    const u = [(far[0] - h[0]) / w, (far[1] - h[1]) / w];
    const v = [0, 0];
    v[o.toward.endsWith('x') ? 0 : 1] = o.toward[0] === '-' ? -1 : 1;
    const arc = (a) => [h[0] + w * (u[0] * Math.cos(a) + v[0] * Math.sin(a)), h[1] + w * (u[1] * Math.cos(a) + v[1] * Math.sin(a))];
    // arc, then the leaf back to the hinge: one continuous path (plan mm)
    return [...Array.from({ length: 17 }, (_, i) => arc((i / 16) * Math.PI / 2)), h];
  });
  const stroke = (mm, door) => group(mm.map((q) => at(...q)), door);
  if (DRAW) penStrokes(stroke, doors);
  else {
    for (const poly of PLAN.boundaries) poly.forEach((v, i) => stroke([v, poly[(i + 1) % poly.length]], 0));
    for (const d of doors) stroke(d, 1);
  }
  if (DRAW) {
    // one pen: strokes follow each other by length, slightly overlapped
    const drawn = SET ? groups.slice(1) : groups;
    const L = drawn.reduce((a, g) => a + g.len, 0);
    let cum = 0, T = 0;
    for (const g of drawn) {
      Object.assign(g, { delay: cum / L, span: Math.max(2.2 * g.len / L, 0.025) });
      cum += g.len;
      T = Math.max(T, g.delay + g.span);
    }
    for (const g of drawn) {
      g.delay /= T;
      g.span /= T;
      if (SET) Object.assign(g, { delay: 0.10 + 0.30 * g.delay, span: 0.30 * g.span });
    }
    if (SET) Object.assign(groups[0], { delay: 0, span: 0.15 });  // border and title block first
  }
  const n = segs.length;
  const g = new THREE.InstancedBufferGeometry();
  g.instanceCount = n;
  const verts = [];
  for (let i = 0; i < SUB; i++) {
    const a = i / SUB, b = (i + 1) / SUB, ca = i === 0 ? -1 : 0, cb = i === SUB - 1 ? 1 : 0;
    verts.push(a, -1, ca, b, -1, cb, b, 1, cb, a, -1, ca, b, 1, cb, a, 1, ca);
  }
  g.setAttribute('position', new THREE.Float32BufferAttribute(verts, 3));
  const inst = (name, size, fill) => {
    const a = new THREE.InstancedBufferAttribute(new Float32Array(n * size), size);
    segs.forEach((s, i) => a.array.set(fill(s), i * size));
    g.setAttribute(name, a);
    return a;
  };
  inst('iA', 3, (s) => s.a.toArray());
  inst('iB', 3, (s) => s.b.toArray());
  inst('iN', 3, (s) => s.g.N.toArray());
  inst('iS0', 1, (s) => [s.s0]);
  inst('iS1', 1, (s) => [s.s1]);
  inst('iLen', 1, (s) => [DRAW ? s.g.span : s.g.len]);
  inst('iDoor', 1, (s) => [s.g.door]);
  const entry = { iD: inst('iD', 3, () => [0, 0, 0]), iDelay: inst('iDelay', 1, (s) => [s.g.delay ?? 0]), iLead: inst('iLead', 1, () => [0]) };
  const mesh = new THREE.Mesh(g, new THREE.ShaderMaterial({
    uniforms: { uDraw: { value: 1 }, uAlpha: { value: 0 }, uPx: { value: 1 }, uRes: { value: new THREE.Vector2(1, 1) }, uColor: { value: new THREE.Color(0x2b2722) } },
    vertexShader: LINE_VERT, fragmentShader: LINE_FRAG, transparent: true, depthTest: false, depthWrite: false, side: THREE.DoubleSide,
  }));
  mesh.frustumCulled = false;
  mesh.renderOrder = 2;
  return { mesh, segs, groups, entry, dots: DRAW ? penDots(groups, segs) : null };
}

// Pen order. Each shape is walked once round its perimeter from the vertex nearest the pen; shared edges are drawn once.
// shortcut: collinear partial overlaps (T-junctions) are not merged, only edges with the same two ends.
function penStrokes(stroke, doors) {
  const key = (q) => `${Math.round(q[0] / 10)},${Math.round(q[1] / 10)}`;
  const edge = (a, b) => [key(a), key(b)].sort((p, q) => p.localeCompare(q)).join('|');
  const drawn = new Set();
  const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  const shapes = (SET ? PLAN.faces : PLAN.boundaries).map((s) => (key(s[0]) === key(s.at(-1)) ? s.slice(0, -1) : s));
  let pen;
  if (SET) {
    const border = PLAN.sheet.flat();
    stroke(border, -1);
    border.slice(1).forEach((q, i) => drawn.add(edge(border[i], q)));
    pen = border.at(-1);
  } else pen = shapes.flat().reduce((m, q) => (q[0] < m[0] || (q[0] === m[0] && q[1] > m[1]) ? q : m));  // drawing's top left
  while (shapes.length) {
    let best = [Infinity, 0, 0];
    shapes.forEach((s, i) => s.forEach((q, j) => { const d = dist(q, pen); if (d < best[0]) best = [d, i, j]; }));
    const [shape] = shapes.splice(best[1], 1);
    const walk = [...shape.slice(best[2]), ...shape.slice(0, best[2]), shape[best[2]]];
    let run = [];
    const flush = () => { if (run.length > 1) { stroke(run, 0); pen = run.at(-1); } run = []; };
    walk.slice(1).forEach((b, i) => {
      const a = walk[i], k = edge(a, b);
      if (drawn.has(k)) return flush();
      drawn.add(k);
      if (!run.length) run.push(a);
      run.push(b);
    });
    flush();
  }
  const left = [...doors];
  while (left.length) {
    const i = left.reduce((m, d, j) => (dist(d[0], pen) < dist(left[m][0], pen) ? j : m), 0);
    const [door] = left.splice(i, 1);
    stroke(door, 1);
    pen = door.at(-1);
  }
}

// One dot per stroke at the pen tip; a pure function of uDraw.
function penDots(groups, segs) {
  const paths = groups.map((g) => segs.filter((s) => s.g === g));
  const geo = new THREE.BufferGeometry();
  const attr = (name, size) => {
    const a = new THREE.BufferAttribute(new Float32Array(groups.length * size), size).setUsage(THREE.DynamicDrawUsage);
    geo.setAttribute(name, a);
    return a;
  };
  const pos = attr('position', 3), size = attr('aSize', 1), alpha = attr('aAlpha', 1), ring = attr('aRing', 1);
  const points = new THREE.Points(geo, new THREE.ShaderMaterial({
    uniforms: { uColor: { value: new THREE.Color() }, uAlpha: { value: 0 } },
    vertexShader: `attribute float aSize, aAlpha, aRing; varying float vAlpha, vRing;
void main(){ vAlpha = aAlpha; vRing = aRing; gl_PointSize = aSize; gl_Position = projectionMatrix * viewMatrix * vec4(position, 1.); }`,
    fragmentShader: `uniform vec3 uColor; uniform float uAlpha; varying float vAlpha, vRing;
void main(){ float d = length(gl_PointCoord - .5) * 2.;
  float core = 1. - smoothstep(.40, .48, d), ring = (1. - smoothstep(.06, .10, abs(d - .85))) * vRing;
  gl_FragColor = vec4(uColor, max(core, ring) * vAlpha * uAlpha);
  #include <colorspace_fragment>
}`,
    transparent: true, depthTest: false, depthWrite: false,
  }));
  points.frustumCulled = false;
  points.renderOrder = 3;
  const v = new THREE.Vector3();
  const update = (uDraw, px) => {
    groups.forEach((g, i) => {
      const k = Math.min(1, Math.max(0, (uDraw - g.delay) / g.span));
      const e = 0.5 - 0.5 * Math.cos(Math.PI * Math.min(1, Math.max(0, (k - 0.12) / 0.80)));
      const path = paths[i];
      const s = path.find((q) => e <= q.s1) ?? path.at(-1);
      v.lerpVectors(s.a, s.b, Math.min(1, Math.max(0, (e - s.s0) / Math.max(s.s1 - s.s0, 1e-4))));
      pos.setXYZ(i, v.x, v.y, v.z);
      let scale = 1;
      if (k < 0.12) { const x = k / 0.12 - 1; scale = 1 + 2.4 * x * x * x + 1.4 * x * x; }  // ease out back
      else if (k > 0.92) scale = 1 - Math.pow((k - 0.92) / 0.08, 3);
      const live = k > 0 && k < 1;
      size.setX(i, live ? Math.max(0, scale) * px : 0);
      alpha.setX(i, live ? 1 : 0);
      ring.setX(i, 0.35 * (1 - smooth(0.12, 0.30, k)));
    });
    pos.needsUpdate = size.needsUpdate = alpha.needsUpdate = ring.needsUpdate = true;
  };
  return { points, update };
}

async function createViewer(canvas, opts = {}) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'high-performance' });
  try {
    return await buildViewer(renderer, canvas, opts);
  } catch (e) { // a failed model or texture load must not leave the renderer and its context behind
    renderer.dispose();
    renderer.forceContextLoss();
    throw e;
  }
}

// The bakes cut the walls at 1.35 m, below a 1.6 m eye, and carry their own open door leaves. The walking copy raises the
// cut to door height and drops those leaves and their knobs: every loose part lying wholly within a door's swing.
const WALK_WALL = 2.1;
function walkWalls(source, doors) {
  const geo = source.clone(), pos = geo.getAttribute('position'), index = [...geo.index.array];
  geo.computeBoundingBox();
  const cut = geo.boundingBox.max.y;
  const key = (v) => `${pos.getX(v).toFixed(3)},${pos.getY(v).toFixed(3)},${pos.getZ(v).toFixed(3)}`;
  const up = new Map(), find = (k) => { while (up.has(k)) k = up.get(k); return k; };
  for (let i = 0; i < index.length; i += 3) for (const j of [1, 2]) {
    const a = find(key(index[i])), b = find(key(index[i + j]));
    if (a !== b) up.set(a, b);
  }
  const parts = Map.groupBy(Array.from({ length: index.length / 3 }, (_, i) => i * 3), (i) => find(key(index[i])));
  const shell = Math.max(...[...parts.values()].map((t) => t.length));
  const leaf = (tris) => tris.length < shell && doors.some((d) => tris.every((i) => [0, 1, 2].every((j) => {
    const v = index[i + j];
    return Math.hypot(pos.getX(v) * 1000 - d.h[0], -pos.getZ(v) * 1000 - d.h[1]) <= d.w + 60;
  })));
  geo.setIndex([...parts.values()].filter((t) => !leaf(t)).flatMap((t) => t.flatMap((i) => index.slice(i, i + 3))));
  for (let v = 0; v < pos.count; v++) if (pos.getY(v) > cut - 0.005) pos.setY(v, WALK_WALL);
  geo.computeBoundingSphere();
  geo.computeBoundingBox();
  return geo;
}

async function buildViewer(renderer, canvas, { rect, accent = 0x8a4b12, onProgress, doors: withDoors = false } = {}) {
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(20, 1, 1, 300);
  const textures = new THREE.TextureLoader();
  const size = innerWidth <= 600 ? 1024 : 2048;

  const tex = async (name, srgb = true) => {
    let t = await textures.loadAsync(`${DIR}lightmaps/${name}`);
    if (size === 1024 && t.image.width > 1024) {
      const c = Object.assign(document.createElement('canvas'), { width: 1024, height: 1024 });
      c.getContext('2d').drawImage(t.image, 0, 0, 1024, 1024);
      t.dispose();
      t = new THREE.CanvasTexture(c);
    }
    t.flipY = false;
    t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
    t.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
    return t;
  };

  const draco = new DRACOLoader().setDecoderPath('/landing/draco/');
  const gltf = await new GLTFLoader().setDRACOLoader(draco).loadAsync(`${DIR}${SET ? 'sample.glb' : 'villa-hero.glb'}`, (e) => onProgress?.(e.loaded / (e.total || 1.4e6)));
  draco.dispose();
  const geometry = Object.fromEntries(['floor', 'walls', 'furn', 'ground'].map((n) => [n, gltf.scene.getObjectByName(`bake_${n}`).geometry]));
  const names = ['floor', 'walls', 'furn', 'ground'];
  // the hero's ground is a shadow mask; a set's ground (table and sheet) is a coloured picture
  const map = (n, state) => (n === 'ground' && !SET ? tex(`ground_${state}.png`, false) : tex(`${n}_${state}.webp`));
  const day = await Promise.all(names.map((n) => map(n, 'day')));

  const bare = { floor: await tex('floor_bare_day.webp'), walls: await tex('walls_bare_day.webp') };
  if (SET) bare.ground = await tex('ground_bare_day.webp');
  const shared = { uPlain: { value: 0 }, uDusk: { value: 0 }, uIntro: { value: 0 }, uTime: { value: 0 }, uLamps: { value: LAMPS }, uGlow: { value: withDoors ? 1 : 0 } };
  const parts = {};
  const pieceData = new Float32Array(PIECES.length * 12);  // rows: start, finish + delay, class
  PIECES.forEach(([id, cls]) => { pieceData[(2 * PIECES.length + id) * 4] = cls; });
  const pieceTex = new THREE.DataTexture(pieceData, PIECES.length, 3, THREE.RGBAFormat, THREE.FloatType);
  // finishes: one colour map per surface over the plan extent (alpha 0 = keep the bake)
  const PPM = 40, box = new THREE.Vector4(EXTENT[0][0] - 1, EXTENT[1][0] - 1, EXTENT[0][1] + 2, EXTENT[1][1] + 2);
  const tints = Object.fromEntries(['floor', 'walls'].map((n) => {
    const canvas = Object.assign(document.createElement('canvas'), { width: Math.ceil(box.z * PPM), height: Math.ceil(box.w * PPM) });
    const tex = new THREE.CanvasTexture(canvas);
    Object.assign(tex, { flipY: false, colorSpace: THREE.SRGBColorSpace, generateMipmaps: false, minFilter: THREE.LinearFilter });
    return [n, { canvas, tex, all: null, rooms: {} }];
  }));
  names.forEach((name, i) => {
    const mat = new THREE.ShaderMaterial({
      defines: name === 'furn' ? { FURN: '' } : {},
      uniforms: { ...shared, uTint: { value: (tints[name] ?? tints.floor).tex }, uBox: { value: box }, uCls: { value: [0, 1, 2].map(() => new THREE.Vector4(0, 0, 0, 0)) }, uDay: { value: day[i] }, uEve: { value: day[i] }, uBare: { value: bare[name] ?? day[i] }, uStaged: { value: 1 }, uOpacity: { value: 1 } },
      vertexShader: name === 'furn' ? FURN_VERT : VERT, fragmentShader: name === 'ground' && !SET ? GROUND_FRAG : FRAG,
      side: name === 'furn' ? THREE.DoubleSide : THREE.FrontSide,
    });
    // floor and ground stay in the transparent list for good: flipping it at opacity 1 popped
    if (name === 'floor' || (name === 'ground' && !SET)) mat.transparent = true;
    if (name === 'ground' && !SET) mat.depthWrite = false;
    if (name === 'furn') Object.assign(mat.uniforms, { uPieces: { value: pieceTex }, uFurn: { value: 1 } });
    const node = new THREE.Mesh(geometry[name], mat);
    node.frustumCulled = name !== 'furn';  // pieces leave the static bounds
    if (name === 'ground') node.renderOrder = -1;
    scene.add(node);
    parts[name] = { node, mat };
  });
  geometry.floor.computeBoundingBox();
  const floorTop = geometry.floor.boundingBox.max.y;

  geometry.ground.computeBoundingBox();
  const plan = planLines((SET ? geometry.ground.boundingBox.max.y : floorTop) + 0.002);
  const lines = plan.mesh;
  scene.add(lines);
  if (plan.dots) scene.add(plan.dots.points);

  const overlays = PLAN.rooms.map((r) => {
    const shape = new THREE.Shape(r.polygon.map(([x, y]) => new THREE.Vector2(x / 1000, y / 1000)));
    const mesh = new THREE.Mesh(new THREE.ShapeGeometry(shape).rotateX(-Math.PI / 2),
      new THREE.MeshBasicMaterial({ color: accent, transparent: true, opacity: 0, depthWrite: false }));
    const edge = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(r.polygon.map(([x, y]) => at(x, y, 0.004))),
      new THREE.LineBasicMaterial({ color: accent, transparent: true, depthTest: false }));
    edge.visible = false;
    mesh.position.y = floorTop + 0.03;
    mesh.userData.id = r.id;
    mesh.add(edge);
    mesh.renderOrder = 1;  // above the (transparent) floor
    mesh.visible = false;  // raycast ignores visibility, so picking still works
    scene.add(mesh);
    return { id: r.id, mesh, edge };
  });

  // Openable door leaves (demo walk only, not in the bakes): hinged at the hinge end, closed until toggled. Plan mm; t = swing 0..1.
  const doors = withDoors ? PLAN.openings.filter((o) => o.hinge && o.toward).map((o) => {
    const [h, far] = o.hinge === 'start' ? [o.start, o.end] : [o.end, o.start];
    const w = Math.hypot(far[0] - h[0], far[1] - h[1]), u = [(far[0] - h[0]) / w, (far[1] - h[1]) / w];
    const v = o.toward.endsWith('x') ? [o.toward[0] === '-' ? -1 : 1, 0] : [0, o.toward[0] === '-' ? -1 : 1];
    const leaf = new THREE.Mesh(new THREE.BoxGeometry(w / 1000, WALK_WALL, 0.04).translate(w / 2000, WALK_WALL / 2, 0), new THREE.MeshBasicMaterial({ color: 0xc9b08c }));
    const pivot = new THREE.Group();
    pivot.add(leaf);
    pivot.position.copy(at(h[0], h[1]));
    const a0 = Math.atan2(u[1], u[0]), d = Math.atan2(v[1], v[0]) - a0;
    const swing = Math.atan2(Math.sin(d), Math.cos(d));  // shortest way round: +-90 deg
    pivot.rotation.y = a0;
    scene.add(pivot);
    leaf.userData.door = o;
    return { o, h, u, v, w, leaf, open: false, t: 0, set(t) { this.t = t; pivot.rotation.y = a0 + swing * t; } };
  }) : [];
  const walls = withDoors ? { orbit: geometry.walls, walk: walkWalls(geometry.walls, doors) } : null;

  // Service stair to a roof deck (demo walk only, not in the bakes). U-turn in STAIR_ROOM: flight 1 on the door side, landing at the far end,
  // flight 2 back to the foot end, where it meets the deck at RISE. Local frame (s along the room's long axis from the foot end, t across from the door wall).
  const stair = !withDoors ? null : (() => {
    const RISE = 2800, N = 8, TREAD = 250, TW = 750, LAND = 750, M = 200, EDGE = 150;  // mm
    const poly = PLAN.rooms.find((r) => r.id === STAIR_ROOM).polygon;
    const lo = [0, 1].map((k) => Math.min(...poly.map((p) => p[k])) + M), hi = [0, 1].map((k) => Math.max(...poly.map((p) => p[k])) - M);
    const a = hi[0] - lo[0] >= hi[1] - lo[1] ? 0 : 1, b = 1 - a;  // a = long axis
    // the opening on a long wall of the room says which side the stair starts from and which end is the foot
    const door = PLAN.openings.map((o) => o.start.map((c, k) => (c + o.end[k]) / 2)).find((m) => m[a] > lo[a] && m[a] < hi[a] && [lo[b], hi[b]].some((e) => Math.abs(m[b] - e) <= 150 + M));
    if (!door) throw new Error(`no door on a long wall of ${STAIR_ROOM}`);
    const sr = door[a] > (lo[a] + hi[a]) / 2 ? -1 : 1, sl = door[b] > (lo[b] + hi[b]) / 2 ? -1 : 1;
    const SL0 = N * TREAD + LAND, O = []; O[a] = (sr < 0 ? hi[a] : lo[a]) + sr * (hi[a] - lo[a] - SL0); O[b] = sl < 0 ? hi[b] : lo[b];  // spare length goes to the deck exit at the foot end
    const r = []; r[a] = sr; r[b] = 0; const l = []; l[a] = 0; l[b] = sl;
    const FL = N * TREAD, SL = FL + LAND, half = RISE / 2, riser = half / N;
    if (SL > hi[a] - lo[a] || 2 * TW > hi[b] - lo[b]) throw new Error(`${STAIR_ROOM} is too small for the stair`);
    const loc = ([x, y]) => [(x - O[0]) * r[0] + (y - O[1]) * r[1], (x - O[0]) * l[0] + (y - O[1]) * l[1]];
    const rect = ([s0, s1, t0, t1]) => [[s0, t0], [s1, t0], [s1, t1], [s0, t1]].map(([s, t]) => [O[0] + s * r[0] + t * l[0], O[1] + s * r[1] + t * l[1]]);
    // eye base height (mm) on the stair at local (s, t)
    const height = (s, t) => (s >= FL ? half : t < TW ? half * s / FL : half + half * (FL - s) / FL);
    const col = (day, eve) => ({ m: new THREE.MeshBasicMaterial({ color: day, side: THREE.DoubleSide, vertexColors: true }), day: new THREE.Color(day), eve: new THREE.Color(eve) });
    const tones = { deck: col(0xd9d4ca, 0x55526a), rail: col(0xc4beb2, 0x8d7378), step: col(0xcdc6b8, 0x6f6874), tread: col(0xa98a66, 0x6e5650) };
    // unlit materials: each face gets its own brightness by the way it looks, so solids read as solids
    const shade = (geo) => {
      const n = geo.getAttribute('normal');
      const c = Array.from({ length: n.count }, (_, i) => (n.getY(i) > 0.5 ? 1 : n.getY(i) < -0.5 ? 0.55 : Math.abs(n.getX(i)) > 0.5 ? 0.82 : 0.68));
      return geo.setAttribute('color', new THREE.Float32BufferAttribute(c.flatMap((k) => [k, k, k]), 3));
    };
    const ink = new THREE.LineBasicMaterial({ color: 0x4a443c });  // unlit boxes read as one blob without their edges
    const outline = (m) => m.add(new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry), ink));
    const group = new THREE.Group();
    const box = (s0, s1, t0, t1, top, tone, y0 = 0) => {
      const m = new THREE.Mesh(shade(new THREE.BoxGeometry((s1 - s0) / 1000, (top - y0) / 1000, (t1 - t0) / 1000)), tones[tone].m);
      const c = at(O[0] + (s0 + s1) / 2 * r[0] + (t0 + t1) / 2 * l[0], O[1] + (s0 + s1) / 2 * r[1] + (t0 + t1) / 2 * l[1], (y0 + top) / 2000);
      m.position.copy(c);
      m.rotation.y = Math.atan2(r[1], r[0]);
      outline(m);
      group.add(m);
    };
    for (let i = 0; i < N; i++) {
      box(i * TREAD, (i + 1) * TREAD, 0, TW, (i + 1) * riser, 'step');  // flight 1 climbs away from the foot end
      box(FL - (i + 1) * TREAD, FL - i * TREAD, TW, 2 * TW, half + (i + 1) * riser, 'step', half + (i - 1) * riser);  // flight 2 climbs back toward it, open underneath
      box(i * TREAD, (i + 1) * TREAD, TW - 20, TW + 20, (i + 1) * riser + 250, 'rail');  // low stringer wall between the flights
      const y1 = (i + 1) * riser, y2 = half + y1;  // timber treads with a nosing over each riser
      box(i * TREAD - 30, (i + 1) * TREAD, 0, TW, y1 + 8, 'tread', y1 - 40);
      box(FL - (i + 1) * TREAD, FL - i * TREAD + 30, TW, 2 * TW, y2 + 8, 'tread', y2 - 40);
    }
    box(FL, SL, 0, 2 * TW, half, 'step');  // landing
    const ring = PLAN.boundaries.flat(), D = [0, 1].map((k) => [Math.min(...ring.map((p) => p[k])) - 100, Math.max(...ring.map((p) => p[k])) + 100]);
    const shape = new THREE.Shape([[D[0][0], D[1][0]], [D[0][1], D[1][0]], [D[0][1], D[1][1]], [D[0][0], D[1][1]]].map(([x, y]) => new THREE.Vector2(x / 1000, y / 1000)));
    shape.holes.push(new THREE.Path(rect([0, SL, 0, 2 * TW]).map(([x, y]) => new THREE.Vector2(x / 1000, y / 1000))));
    // opening over the whole stair footprint; the slab has a visible thickness, its top at RISE
    const slab = new THREE.Mesh(shade(new THREE.ExtrudeGeometry(shape, { depth: 0.2, bevelEnabled: false }).rotateX(-Math.PI / 2)), tones.deck.m);
    slab.position.y = RISE / 1000 - 0.2;
    outline(slab);
    group.add(slab);
    const hole = rect([0, SL, 0, 2 * TW]), span = [0, 1].map((k) => [Math.min(...hole.map((p) => p[k])), Math.max(...hole.map((p) => p[k]))]);
    const joints = [];  // paving joints every 1.2 m, broken at the opening
    for (const k of [0, 1]) for (let v = D[k][0] + 1200; v < D[k][1]; v += 1200) {
      const o = 1 - k, cuts = v > span[k][0] && v < span[k][1] ? [[D[o][0], span[o][0]], [span[o][1], D[o][1]]] : [D[o]];
      for (const ends of cuts) for (const e of ends) { const q = []; q[k] = v; q[o] = e; joints.push(at(q[0], q[1], RISE / 1000 + 0.003)); }
    }
    group.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(joints), new THREE.LineBasicMaterial({ color: 0x4a443c, transparent: true, opacity: 0.35 })));
    // guard rail round the opening, open where flight 2 arrives
    const post = (s, t) => box(s - 20, s + 20, t - 20, t + 20, RISE + 1000, 'tread', RISE);
    for (const [s0, s1, t0, t1] of [[0, SL, 0, 0], [0, SL, 2 * TW, 2 * TW], [SL, SL, 0, 2 * TW], [0, 0, 0, TW]]) {
      const n = Math.ceil(Math.max(s1 - s0, t1 - t0) / 500);
      for (let i = 0; i <= n; i++) post(s0 + (s1 - s0) * i / n, t0 + (t1 - t0) * i / n);
      box(s0 - 30, s1 + 30, t0 - 30, t1 + 30, RISE + 1050, 'tread', RISE + 990);
    }
    for (const [x0, x1, y0, y1] of [[D[0][0], D[0][1], D[1][0], D[1][0] + 100], [D[0][0], D[0][1], D[1][1] - 100, D[1][1]], [D[0][0], D[0][0] + 100, D[1][0], D[1][1]], [D[0][1] - 100, D[0][1], D[1][0], D[1][1]]]) {  // parapet, 1 m
      const m = new THREE.Mesh(shade(new THREE.BoxGeometry((x1 - x0) / 1000, 1, (y1 - y0) / 1000)), tones.rail.m);
      m.position.copy(at((x0 + x1) / 2, (y0 + y1) / 2, RISE / 1000 + 0.5));
      outline(m);
      const coping = new THREE.Mesh(shade(new THREE.BoxGeometry((x1 - x0) / 1000 + 0.08, 0.06, (y1 - y0) / 1000 + 0.08)), tones.deck.m);
      coping.position.copy(at((x0 + x1) / 2, (y0 + y1) / 2, RISE / 1000 + 1.03));
      outline(coping);
      group.add(m, coping);
    }
    // the pieces drawn in the stair's room stand where the stair is: the walking copy drops them while the stair shows
    const xs = poly.map((p) => p[0]), ys = poly.map((p) => p[1]);
    const under = new Set(PIECES.filter(([, , , x0, , z0, x1, , z1]) => {
      const x = (x0 + x1) * 500, y = -(z0 + z1) * 500;
      return x > Math.min(...xs) && x < Math.max(...xs) && y > Math.min(...ys) && y < Math.max(...ys);
    }).map(([id]) => id));
    const full = geometry.furn, piece = full.getAttribute('_piece'), index = full.index.array, cleared = full.clone();
    cleared.setIndex(Array.from(index).filter((_, i) => !under.has(Math.round(piece.getX(index[i - i % 3])))));
    const foot = [rect([60, 60, TW / 2, TW / 2])[0], Math.atan2(-r[0], r[1]), -0.2];  // walk start: bottom of flight 1, looking up it
    group.visible = false;  // shown while the walker is on the stair or deck: the ground storey keeps its open sky
    scene.add(group);
    const bounds = [D[0][0] + EDGE, D[1][0] + EDGE, D[0][1] - EDGE, D[1][1] - EDGE];
    const plan = (s, t) => [O[0] + s * r[0] + t * l[0], O[1] + s * r[1] + t * l[1]];
    return { TW, FL, SL, RISE, loc, plan, height, group, tones, bounds, foot, furn: { full, cleared } };
  })();

  // az/el are offsets from the approved view (radians), zoom scales the framing, dolly blends to the LIVING close view
  const view = { az: 0, el: 0, zoom: 1, dolly: 0, top: 0, mix: 0, pan: V3(0, 0, 0), walk: null, free: false, elMin: PHI0 - 1.35, elMax: PHI0 - 0.2 };  // free: full orbit, pan, deeper zoom (demo)  // mix: rest rect -> build rect (phone)
  let w = 1, h = 1;

  function orbitPosition() {
    const s = new THREE.Spherical().setFromVector3(REST);
    s.theta += view.az * (1 - view.top);
    s.phi = lerp(THREE.MathUtils.clamp(s.phi - view.el, view.free ? 0.2 : 0.35, view.free ? 1.35 : Math.max(0.87, s.phi)), 0.012, view.top);
    return new THREE.Vector3().setFromSpherical(s).add(TARGET);
  }

  function frame() {
    if (stair) {
      stair.group.visible = !!view.walk?.up;
      parts.furn.node.geometry = stair.group.visible ? stair.furn.cleared : stair.furn.full;
    }
    if (walls) parts.walls.node.geometry = view.walk ? walls.walk : walls.orbit;
    for (const d of doors) d.leaf.visible = !!view.walk;  // from above the bakes' own open leaves are enough
    camera.near = view.walk ? 0.05 : 1;
    camera.far = view.walk ? 100 : 300;
    if (view.walk) {  // first person: eye at 1.6 m, no framing
      camera.position.set(view.walk.x, 1.6 + view.walk.y / 1000, view.walk.z);
      camera.rotation.set(view.walk.pitch, view.walk.yaw, 0, 'YXZ');
      camera.aspect = w / h;
      camera.fov = 70;
      camera.clearViewOffset();
      camera.updateProjectionMatrix();
      camera.updateMatrixWorld();
      return;
    }
    const r = rect ? rect(w, h, view.mix) : { x: 0, y: 0, w, h };
    camera.position.copy(orbitPosition());
    camera.lookAt(TARGET);
    camera.clearViewOffset();
    camera.aspect = w / h;
    camera.fov = 20;
    const bbox = () => {
      camera.updateProjectionMatrix();
      camera.updateMatrixWorld();
      const b = new THREE.Box2();
      for (const c of BOUNDS) { const q = c.clone().project(camera); b.expandByPoint(new THREE.Vector2((q.x + 1) / 2 * w, (1 - q.y) / 2 * h)); }
      return b;
    };
    const s = bbox().getSize(new THREE.Vector2());
    const k = Math.min(r.w / s.x, r.h / s.y) * view.zoom;
    camera.fov = 2 * Math.atan(Math.tan(THREE.MathUtils.degToRad(10)) / k) * 180 / Math.PI;
    const c = bbox().getCenter(new THREE.Vector2());
    let ox = c.x - (r.x + r.w / 2), oy = c.y - (r.y + r.h / 2);
    const d = view.dolly;
    if (d > 0) {
      camera.position.lerp(END_POS, d);
      camera.lookAt(TARGET.clone().lerp(END_LOOK, d));
      camera.fov = lerp(camera.fov, w < h ? 62 : 40, d);
      ox *= 1 - d;
      oy = lerp(oy, w < h ? h * 0.14 : 0, d);
    }
    camera.position.add(view.pan);  // after framing: a pure shift, so the fit is not undone
    camera.setViewOffset(w, h, ox, oy, w, h);
    camera.updateMatrixWorld();
  }

  const raycaster = new THREE.Raycaster();
  const toScreen = (v) => { const q = v.clone().project(camera); return { x: (q.x + 1) / 2 * w, y: (1 - q.y) / 2 * h }; };
  const onPlane = (px, py, y) => {
    raycaster.setFromCamera(new THREE.Vector2(px / w * 2 - 1, 1 - py / h * 2), camera);
    const { origin, direction } = raycaster.ray;
    return origin.clone().addScaledVector(direction, (y - origin.y) / direction.y);
  };

  // Where each piece and plan line starts. Flights are measured at the rest rect, lines at the build rect.
  function recompute() {
    if (SET) return drops();
    const { dolly, mix } = view;
    view.dolly = 0;
    view.mix = 1;
    frame();
    const built = camera.clone();
    // the pen needs no start points; only the old flights do
    if (!DRAW) {
    plan.groups.forEach((g) => {
      const s = toScreen(g.mid);
      const edges = [[s.x, -80, s.y, 0], [w - s.x, w + 80, s.y, 1], [s.y, s.x, -80, 2], [h - s.y, s.x, h + 80, 3]];
      const [dist, ex, ey, side] = edges.reduce((m, e) => (e[0] < m[0] ? e : m), edges[0]);
      const away = (v) => { const q = toScreen(v); return [q.x, w - q.x, q.y, h - q.y][side]; };
      Object.assign(g, { dist, off: onPlane(ex, ey, g.mid.y).sub(g.mid), lead: away(g.B) < away(g.A) ? 1 : 0 });
    });
    [...plan.groups].sort((a, b) => a.dist - b.dist).forEach((g, rank) => {
      const k = rank / (plan.groups.length - 1);
      g.delay = 0.55 * k * k * k * (k * (6 * k - 15) + 10);
    });
    plan.segs.forEach(({ g }, i) => {
      plan.entry.iD.array.set(g.off.toArray(), i * 3);
      plan.entry.iDelay.array[i] = g.delay;
      plan.entry.iLead.array[i] = g.lead;
    });
    for (const a of Object.values(plan.entry)) a.needsUpdate = true;
    }

    view.mix = 0;
    frame();
    const flights = PIECES.map(([id, cls, , x0, y0, z0, x1, y1, z1]) => {
      const F = V3((x0 + x1) / 2, y0, (z0 + z1) / 2);
      const s = toScreen(F);
      const left = Math.hypot(s.x, s.y) <= Math.hypot(w - s.x, s.y);
      // push the start outward until the whole piece is above the screen under both rects
      const box = [x0, x1].flatMap((x) => [y0, y1].flatMap((y) => [z0, z1].map((z) => V3(x, y, z).sub(F))));
      const above = (S, cam) => box.every((c) => c.clone().add(S).project(cam).y > 1);
      let S, push = 1;
      do {
        S = onPlane(left ? -0.12 * w * push : w + 0.12 * w * push, -0.18 * h * push, 4.2);
        push += 0.25;
      } while (push < 5 && !(above(S, camera) && above(S, built)));
      return { id, cls, F, S, far: Math.hypot(s.x - (left ? 0 : w), s.y) };
    });
    const order = { 0: 0, 2: 1, 1: 2 };  // rugs, tall casework, the rest
    flights.sort((a, b) => order[a.cls] - order[b.cls] || a.far - b.far);
    flights.forEach((f, rank) => {
      pieceData.set([f.S.x, f.S.y, f.S.z, rank % 2 ? -1 : 1], f.id * 4);
      pieceData.set([f.F.x, f.F.y, f.F.z, 0.55 * rank / (flights.length - 1)], (PIECES.length + f.id) * 4);
    });
    pieceTex.needsUpdate = true;
    Object.assign(view, { dolly, mix });
  }

  // table scene: each room's furniture falls straight down 1.5 m together, room by room from the back.
  // Together, because a rug's baked colour is dark wherever something stands on it.
  function drops() {
    const list = PIECES.map(([id, , room, x0, y0, z0, x1, , z1]) => ({ id, room, F: V3((x0 + x1) / 2, y0, (z0 + z1) / 2) }));
    const rooms = PLAN.rooms.map((r, i) => ({ i, k: r.polygon.reduce((a, [x, y]) => a + x - y, 0) })).sort((a, b) => a.k - b.k).map((r) => r.i);
    list.forEach(({ id, room, F }) => {
      pieceData.set([F.x, F.y + 1.5, F.z, 0], id * 4);
      pieceData.set([F.x, F.y, F.z, 0.55 * rooms.indexOf(room) / (rooms.length - 1)], (PIECES.length + id) * 4);
    });
    pieceTex.needsUpdate = true;
  }

  function resize() {
    w = canvas.clientWidth; h = canvas.clientHeight;
    const ratio = Math.min(devicePixelRatio, innerWidth <= 600 ? 1.5 : 2);
    renderer.setPixelRatio(ratio);
    renderer.setSize(w, h, false);
    lines.material.uniforms.uPx.value = ratio;
    lines.material.uniforms.uRes.value.set(w * ratio, h * ratio);
    recompute();
  }

  const fade = (part, o) => {
    part.node.visible = o > 0;
    part.mat.uniforms.uOpacity.value = o;
  };

  function apply({ draw = 1, lineAlpha = 0, floor = 1, walls = 1, furn = 1, staged = furn, dusk = 0, intro = 0, time = 0 } = {}) {
    lines.material.uniforms.uDraw.value = draw;
    lines.material.uniforms.uAlpha.value = lineAlpha;
    pens ??= readPens();
    // ink on paper, pale at evening; the table's sheet is blue, so its ink stays pale and its dot light
    lines.material.uniforms.uColor.value.copy(SET ? PALE : pens.ink).lerp(SET ? PALE : pens.eveInk, dusk);
    lines.visible = lineAlpha > 0 && draw > 0;
    if (plan.dots) {
      const { points, update } = plan.dots, u = points.material.uniforms;
      points.visible = lines.visible && draw < 1;
      if (points.visible) update(draw, (innerWidth <= 900 ? 10 : 12) * lines.material.uniforms.uPx.value);
      u.uAlpha.value = lineAlpha;
      u.uColor.value.copy(SET ? pens.eveDot : pens.dot).lerp(pens.eveDot, dusk);
    }
    fade(parts.floor, floor);
    parts.walls.node.visible = walls > 0;
    parts.walls.node.scale.y = Math.max(walls, 1e-4);
    parts.furn.node.visible = furn > 0;
    parts.furn.mat.uniforms.uFurn.value = furn;
    parts.floor.mat.uniforms.uStaged.value = parts.walls.mat.uniforms.uStaged.value = staged;  // contact shadows arrive with the furniture
    if (SET) parts.ground.mat.uniforms.uStaged.value = walls;  // its shadows rise with the walls
    else fade(parts.ground, floor);
    if (stair) for (const t of Object.values(stair.tones)) t.m.color.copy(t.day).lerp(t.eve, dusk);
    shared.uDusk.value = dusk; shared.uIntro.value = intro; shared.uTime.value = time;
  }

  const render = () => { frame(); renderer.render(scene, camera); };

  function paint(t, walls) {
    const ctx = t.canvas.getContext('2d');
    ctx.clearRect(0, 0, t.canvas.width, t.canvas.height);
    if (t.all) { ctx.fillStyle = t.all; ctx.fillRect(0, 0, t.canvas.width, t.canvas.height); }
    for (const r of PLAN.rooms) {
      if (!t.rooms[r.id]) continue;
      ctx.beginPath();
      r.polygon.forEach(([x, y], i) => ctx[i ? 'lineTo' : 'moveTo']((x / 1000 - box.x) * PPM, (y / 1000 - box.y) * PPM));
      ctx.closePath();
      ctx.globalCompositeOperation = t.rooms[r.id] === 'original' ? 'destination-out' : 'source-over';
      ctx.fillStyle = ctx.strokeStyle = t.rooms[r.id] === 'original' ? '#000' : t.rooms[r.id];
      ctx.fill();
      if (walls) { ctx.lineWidth = 0.2 * PPM; ctx.stroke(); }  // walls sit in the gap between room polygons
      ctx.globalCompositeOperation = 'source-over';
    }
    t.tex.needsUpdate = true;
  }
  // target: 'walls' | 'floor'; room null = every room (clears per-room picks); hex null = original
  const finish = {
    surface(target, room, hex) {
      const t = tints[target];
      if (room) t.rooms[room] = hex ?? 'original'; else { t.all = hex; t.rooms = {}; }  // 'original' punches the room back to the bake
      paint(t, target === 'walls');
    },
    furniture(cls, hex) { parts.furn.mat.uniforms.uCls.value[cls].set(...(hex ? [...new THREE.Color(hex).toArray(), 1] : [0, 0, 0, 0])); },
    plain(on) { shared.uPlain.value = on ? 1 : 0; },
    reset() {
      for (const [n, t] of Object.entries(tints)) { t.all = null; t.rooms = {}; paint(t, n === 'walls'); }
      for (const c of [0, 1, 2]) finish.furniture(c, null);
      finish.plain(false);
    },
  };

  let evening;
  const loadEvening = () => (evening ??= Promise.all(names.map((n) => map(n, 'eve')))
    .then((e) => { names.forEach((n, i) => { parts[n].mat.uniforms.uEve.value = e[i]; renderer.initTexture(e[i]); }); return true; })
    .catch(() => { evening = undefined; return false; })); // a failed load can be tried again

  function pickRoom(px, py) {
    raycaster.setFromCamera(new THREE.Vector2(px / w * 2 - 1, 1 - py / h * 2), camera);
    return raycaster.intersectObjects(overlays.map((o) => o.mesh), false)[0]?.object.userData.id;
  }
  const project = (roomId, y = 1) => {
    const r = PLAN.rooms.find((q) => q.id === roomId);
    const xs = r.polygon.map((p) => p[0]), ys = r.polygon.map((p) => p[1]);
    const q = at((Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2, y).project(camera);
    return { x: (q.x + 1) / 2 * w, y: (1 - q.y) / 2 * h };
  };
  const pickDoor = (px, py) => {
    raycaster.setFromCamera(new THREE.Vector2(px / w * 2 - 1, 1 - py / h * 2), camera);
    const hit = raycaster.intersectObjects(doors.map((d) => d.leaf), false)[0];
    return doors.find((d) => d.leaf === hit?.object);
  };
  const highlight = (id, alpha, outline = false) => overlays.forEach((o) => {
    const on = o.id === id;
    o.mesh.material.opacity = on ? alpha : 0;
    o.mesh.visible = on && (alpha > 0.001 || outline);
    o.edge.visible = on && outline && !view.walk;  // drawn without depth test: in first person it cuts across walls and furniture
  });

  resize();
  // compile and upload the line program now, not as a hitch when the lines first appear
  apply({ draw: 0.5, lineAlpha: 0.001 });
  render();
  apply({});
  const screen = (xmm, ymm, y = floorTop) => toScreen(at(xmm, ymm, y));
  return { renderer, camera, pieceData, view, finish, strokes: plan.groups, apply, render, resize, loadEvening, pickRoom, pickDoor, doors, stair, project, screen, highlight };
}

// Drag to turn, arrows for keyboard, wheel zoom only where the page does not scroll.
// free: 360 yaw, pitch limits, pan (right drag, shift drag, two fingers), pinch, +/- keys.
function orbit(canvas, viewer, redraw, { wheel = false, free = false } = {}) {
  const v = viewer.view, clamp = THREE.MathUtils.clamp;
  v.free = free;
  const turn = (dx, dy) => {
    v.az = free ? v.az + dx : clamp(v.az + dx, -0.45, 0.45);
    v.el = free ? clamp(v.el + dy, v.elMin, v.elMax) : clamp(v.el + dy, -0.18, 0.3);
    redraw();
  };
  const zoom = (f) => { v.zoom = clamp(v.zoom * f, free ? 0.5 : 0.8, free ? 4 : 2); redraw(); };
  const pan = (dx, dy) => {  // screen px: the scene follows the pointer
    const cam = viewer.camera, k = 2 * cam.position.distanceTo(TARGET) * Math.tan(THREE.MathUtils.degToRad(cam.fov / 2)) / canvas.clientHeight;
    const right = V3(1, 0, 0).applyQuaternion(cam.quaternion).setY(0).normalize();
    const ahead = V3(-right.z, 0, right.x).negate();
    v.pan.addScaledVector(right, -dx * k).addScaledVector(ahead, dy * k);
    v.pan.set(clamp(v.pan.x, -14, 14), 0, clamp(v.pan.z, -14, 14));
    redraw();
  };
  const ptrs = new Map();
  canvas.addEventListener('pointerdown', (e) => { ptrs.set(e.pointerId, e); canvas.setPointerCapture(e.pointerId); });
  const up = (e) => ptrs.delete(e.pointerId);
  canvas.addEventListener('pointerup', up);
  canvas.addEventListener('pointercancel', up);
  canvas.addEventListener('pointermove', (e) => {
    const last = ptrs.get(e.pointerId);
    if (v.walk || !last || !e.buttons) return;
    if (free && ptrs.size === 2) {
      const [a, b] = [...ptrs.values()], other = a.pointerId === e.pointerId ? b : a;
      const gap = (p, q) => Math.hypot(p.clientX - q.clientX, p.clientY - q.clientY);
      zoom(gap(e, other) / Math.max(gap(last, other), 1));
      pan((e.clientX - last.clientX) / 2, (e.clientY - last.clientY) / 2);
    } else if (free && (e.buttons & 2 || e.shiftKey)) pan(e.clientX - last.clientX, e.clientY - last.clientY);
    else turn((last.clientX - e.clientX) * 0.004, (e.clientY - last.clientY) * 0.003);
    ptrs.set(e.pointerId, e);
  });
  if (free) canvas.addEventListener('contextmenu', (e) => e.preventDefault());
  canvas.addEventListener('keydown', (e) => {
    if (v.walk) return;
    const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
    if (d && free && e.shiftKey) { e.preventDefault(); pan(-d[0] * 40, -d[1] * 40); }
    else if (d) { e.preventDefault(); turn(d[0] * 0.06, d[1] * 0.04); }
    else if (free && '+='.includes(e.key)) zoom(1.1);
    else if (free && e.key === '-') zoom(1 / 1.1);
  });
  if (wheel) canvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    if (!v.walk) zoom(Math.exp(-e.deltaY * 0.001));
  }, { passive: false });
}

// First person at eye height 1.6 m. Collision uses the plan only: stand inside a room (0.2 m off its walls) or in a door's gap.
// Arrows left/right turn, W/S/up/down move, A/D strafe, drag looks; the page's on-screen stick feeds move().
function walk(canvas, viewer, redraw, onHint = () => {}) {
  const v = viewer.view, keys = new Set(), R = 200, SPEED = 1.5, GAP = 300;
  const seg = (a, b, [px, py]) => {  // distance from p to segment ab, and whether p projects inside it
    const dx = b[0] - a[0], dy = b[1] - a[1], t = ((px - a[0]) * dx + (py - a[1]) * dy) / (dx * dx + dy * dy);
    const c = Math.min(1, Math.max(0, t));
    return [Math.hypot(px - a[0] - c * dx, py - a[1] - c * dy), t >= 0 && t <= 1];
  };
  const inside = (p, [x, y]) => p.reduce((n, a, i) => { const b = p[(i + 1) % p.length]; return n ^ ((a[1] > y) !== (b[1] > y) && x < a[0] + (y - a[1]) / (b[1] - a[1]) * (b[0] - a[0])); }, 0);
  const free = (q) => PLAN.rooms.some(({ polygon: p }) => inside(p, q) && p.every((a, i) => seg(a, p[(i + 1) % p.length], q)[0] >= R))
    || PLAN.openings.some((o) => { const [d, on] = seg(o.start, o.end, q); return on && d <= GAP && (!o.hinge || !viewer.doors.some((x) => x.o === o) || viewer.doors.find((x) => x.o === o).open); });
  let at = [0, 0], last = 0, raf = 0;  // plan mm
  // Levels: ground, stair (on the U-stair, eye follows it), deck (roof, free inside the parapet). Stair entry is from the door side or the deck's top end only.
  const st = viewer.stair;
  let level = 'ground', eye = 0;  // eye = base height above the ground storey, mm
  const loc = (q) => st.loc(q), inFp = (q) => { const [s, t] = loc(q); return s >= 0 && s <= st.SL && t >= 0 && t <= 2 * st.TW; };
  const onDeck = (q) => q[0] >= st.bounds[0] && q[1] >= st.bounds[1] && q[0] <= st.bounds[2] && q[1] <= st.bounds[3];
  const tryMove = (q) => {  // the level the walker is on after moving to q, or undefined when blocked
    if (!st) return free(q) ? 'ground' : undefined;
    const [s, t] = loc(q), [s0, t0] = loc(at), fp = inFp(q), lane2 = fp && t >= st.TW;
    if (level === 'ground') return fp ? (!lane2 && (t0 < 0 || s0 < 0) ? 'stair' : undefined) : free(q) ? 'ground' : undefined;
    if (level === 'stair') {
      if (fp) return s < st.FL && s0 < st.FL && (t < st.TW) !== (t0 < st.TW) ? undefined : 'stair';  // the flights meet only at the landing
      if (s < 0 && t >= st.TW && t <= 2 * st.TW) return onDeck(q) ? 'deck' : undefined;
      return (t < 0 || (s < 0 && t < st.TW)) && free(q) ? 'ground' : undefined;
    }
    if (fp) return lane2 && s0 < 0 && s < 400 ? 'stair' : undefined;
    return onDeck(q) ? 'deck' : undefined;
  };
  const target = () => {
    if (level === 'ground') return 0;
    if (level === 'deck') return st.RISE;
    const [s, t] = loc(at);
    return st.height(Math.min(Math.max(s, 0), st.SL), t);
  };
  const stairHint = () => {
    if (!st) return '';
    const [s, t] = loc(at);
    if (level === 'ground') return Math.hypot(Math.max(0 - s, s - st.SL, 0), Math.max(-t, t - 2 * st.TW, 0)) <= 1200 ? 'Stairs up' : '';
    return level === 'deck' && s < 0 && s > -1200 && t >= st.TW && t <= 2 * st.TW ? 'Stairs down' : '';
  };
  const joy = [0, 0];  // on-screen stick: right, forward (-1..1)
  const NEAR = 1200, CLEAR = 500;
  const nearest = () => level !== 'ground' ? undefined : viewer.doors.map((d) => [seg(d.o.start, d.o.end, at)[0], d]).filter(([m]) => m <= NEAR).sort((a, b) => a[0] - b[0])[0]?.[1];
  // closing sweeps the quarter disc on the swing side: refuse while the player stands in it (or within CLEAR of the leaf)
  const inSwing = (d) => {
    const px = at[0] - d.h[0], py = at[1] - d.h[1], a = px * d.u[0] + py * d.u[1], b = px * d.v[0] + py * d.v[1];
    return a > -CLEAR && b > -CLEAR && Math.hypot(Math.max(a, 0), Math.max(b, 0)) <= d.w + CLEAR;
  };
  let shown = '';
  const toggle = (d) => {
    if (d.open && inSwing(d)) return;
    d.open = !d.open;
    const from = d.t, to = Number(d.open);
    tween(500, (k) => d.set(from + (to - from) * k));
    redraw();
  };
  const place = () => { Object.assign(v.walk, { x: at[0] / 1000, z: -at[1] / 1000, y: eye, up: level !== 'ground' }); };
  const step = (t) => {
    const dt = Math.min(0.1, (t - last) / 1000);
    last = t;
    const w = v.walk, k = (a, b) => Number([...a].some((x) => keys.has(x))) - Number([...b].some((x) => keys.has(x)));
    w.yaw += k(['ArrowLeft'], ['ArrowRight']) * 1.8 * dt;
    const f = k(['w', 'ArrowUp'], ['s', 'ArrowDown']) + joy[1], s = k(['d'], ['a']) + joy[0];
    if (f || s) {
      const sy = Math.sin(w.yaw), cy = Math.cos(w.yaw), len = Math.max(1, Math.hypot(f, s));
      // plan y runs opposite to three z: forward is (-sin, -cos) in three, (-sin, +cos) in plan
      const dx = (-sy * f + cy * s) / len * SPEED * dt * 1000, dy = (cy * f + sy * s) / len * SPEED * dt * 1000;
      for (const c of [[at[0] + dx, at[1] + dy], [at[0] + dx, at[1]], [at[0], at[1] + dy]]) {
        const lv = tryMove(c);
        if (lv) { at = c; level = lv; break; }
      }
    }
    eye += (target() - eye) * Math.min(1, dt * 10);
    place();
    const near = nearest(), hint = near && !near.open ? 'E: open door' : stairHint() || (near ? 'E: close door' : '');
    if (hint !== shown) onHint(shown = hint);
    redraw();
    raf = requestAnimationFrame(step);
  };
  const key = (down) => (e) => {
    if (!v.walk || e.target.closest?.('input, select, textarea')) return;
    const name = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    if (name === 'e') { if (down && !e.repeat && nearest()) toggle(nearest()); return; }
    if (!['w', 'a', 's', 'd', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(name)) return;
    e.preventDefault();
    down ? keys.add(name) : keys.delete(name);
  };
  addEventListener('keydown', key(true));
  addEventListener('keyup', key(false));
  addEventListener('blur', () => keys.clear());
  let look;
  const drop = (e) => { if (look?.pointerId === e.pointerId) look = null; };
  canvas.addEventListener('pointerdown', (e) => { look = e; });
  canvas.addEventListener('pointerup', (e) => {  // a tap (not a look drag) on a leaf within reach toggles it
    if (!v.walk || look?.pointerId !== e.pointerId || Math.hypot(e.clientX - look.clientX, e.clientY - look.clientY) > 4) return;
    const d = viewer.pickDoor(e.offsetX, e.offsetY);
    if (d && d === nearest()) toggle(d);
  });
  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) canvas.addEventListener(type, drop);
  canvas.addEventListener('pointermove', (e) => {
    if (!v.walk || look?.pointerId !== e.pointerId || !e.buttons) return;
    v.walk.yaw += (e.clientX - look.clientX) * 0.004;
    v.walk.pitch = THREE.MathUtils.clamp(v.walk.pitch + (e.clientY - look.clientY) * 0.004, -1.2, 1.2);
    look = e;
    redraw();
  });
  return {
    start(roomId) {
      const xs = PLAN.rooms.find((r) => r.id === roomId).polygon;
      const [x0, x1] = [Math.min(...xs.map((p) => p[0])), Math.max(...xs.map((p) => p[0]))], [y0, y1] = [Math.min(...xs.map((p) => p[1])), Math.max(...xs.map((p) => p[1]))];
      at = [(x0 + x1) / 2, (y0 + y1) / 2];
      if (!free(at)) {  // the box centre can lie outside an L-shaped room: take the walkable grid point nearest to it
        let best = Infinity;
        for (let x = x0; x <= x1; x += 100) for (let y = y0; y <= y1; y += 100) {
          const d = Math.hypot(x - (x0 + x1) / 2, y - (y0 + y1) / 2);
          if (d < best && free([x, y])) { best = d; at = [x, y]; }
        }
      }
      // a furnished room is entered from the clear corner farthest from its biggest piece, looking at the middle: the
      // middle itself is often the sofa
      const mid = [(x0 + x1) / 2, (y0 + y1) / 2], boxes = PIECES.map(([, , , bx0, , bz0, bx1, by1, bz1]) => ({ x0: bx0 * 1000, x1: bx1 * 1000, y0: -bz1 * 1000, y1: -bz0 * 1000, h: by1 }))
        .filter((b) => b.h > 0.3 && b.x1 > x0 && b.x0 < x1 && b.y1 > y0 && b.y0 < y1);
      const area = (b) => (b.x1 - b.x0) * (b.y1 - b.y0), big = boxes.sort((a, b) => area(b) - area(a))[0];
      let yaw = 0, pitch = 0;
      if (big) {
        const far = ([x, y]) => Math.hypot(x - (big.x0 + big.x1) / 2, y - (big.y0 + big.y1) / 2);
        const corner = [x0 + 500, x1 - 500].flatMap((x) => [y0 + 500, y1 - 500].map((y) => [x, y]))
          .filter((q) => free(q) && !(st && inFp(q)) && !boxes.some((b) => q[0] > b.x0 - 300 && q[0] < b.x1 + 300 && q[1] > b.y0 - 300 && q[1] < b.y1 + 300))
          .sort((a, b) => far(b) - far(a))[0];
        if (corner) { at = corner; yaw = Math.atan2(corner[0] - mid[0], mid[1] - corner[1]); pitch = -0.15; }
      }
      joy[0] = joy[1] = 0;
      const pose = !SET && (roomId === STAIR_ROOM && st ? st.foot : WALK_STARTS[roomId]);
      if (pose) [at, yaw, pitch] = pose;
      level = st && inFp(at) ? 'stair' : 'ground';  // the box centre can lie on the stair: stand on it
      v.walk = { x: 0, z: 0, y: 0, up: false, yaw, pitch };
      eye = target();
      place();
      last = performance.now();
      raf = requestAnimationFrame(step);
    },
    goto(q, to = 'ground') {  // plan mm, level 'ground' | 'stair' | 'deck'; for tests and clips
      if (!(to === 'ground' ? free(q) && !(st && inFp(q)) : to === 'deck' ? st && onDeck(q) && !inFp(q) : st && inFp(q))) return false;
      at = q; level = to; eye = target(); place();
      return true;
    },
    move(right, ahead) { joy[0] = right; joy[1] = ahead; },
    stop() { onHint(shown = ''); v.walk = null; keys.clear(); joy[0] = joy[1] = 0; cancelAnimationFrame(raf); redraw(); },
  };
}

function tween(ms, step) {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) { step(1); return; }
  const t0 = performance.now();
  const run = (t) => {
    const k = Math.min(1, (t - t0) / ms);
    step(k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);
    if (k < 1) requestAnimationFrame(run);
  };
  requestAnimationFrame(run);
}

return { DRAW, smooth, createViewer, orbit, walk, tween };
}
