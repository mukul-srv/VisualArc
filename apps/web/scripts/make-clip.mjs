#!/usr/bin/env node
// Renders the 20 s showcase clip of /demo, frame by frame (no wall-clock animation), and encodes it with ffmpeg.
// Needs a running web app (npm run dev) and ffmpeg on PATH. Usage:
//   node scripts/make-clip.mjs [--url http://localhost:3000/demo] [--out ../../docs/clips/edifeye-walkthrough.mp4] [--frames <dir>]
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import { chromium } from "@playwright/test";

const here = dirname(fileURLToPath(import.meta.url));
const { values: args } = parseArgs({ options: { url: { type: "string" }, out: { type: "string" }, frames: { type: "string" } } });
const url = args.url ?? "http://localhost:3000/demo";
const out = resolve(args.out ?? join(here, "../../../docs/clips/edifeye-walkthrough.mp4"));
const frames = args.frames ? resolve(args.frames) : mkdtempSync(join(tmpdir(), "clip-"));
const FPS = 30, W = 1920, H = 1080, PI = Math.PI;

// Choreography of the sample villa, plan millimetres. yaw 0 looks along +y, -PI/2 along +x; eye = floor height under the walker.
// Each shot: keys of [seconds, values]; values are linear between keys and then smoothed over half a second inside the shot.
const walk = (t, x, y, yaw, pitch, door = 0, dusk = 0, eye = 0, up = 0) => [t, { x, y, yaw, pitch, door, dusk, eye, up }];
const shots = [
  { kind: "orbit", keys: [[0, { az: -0.55, el: 0.02, zoom: 1, dusk: 0 }], [4, { az: 0.2, el: -0.06, zoom: 1.18, dusk: 0 }]] },
  { kind: "walk", keys: [  // hall, the living room door opens, walk through
    walk(4, 6900, 5100, -1.25, -0.04), walk(5.4, 8200, 5050, -0.45, -0.06), walk(6, 8500, 5000, 0, -0.06),
    walk(7.2, 8520, 5200, 0, -0.06, 1), walk(9, 8600, 6350, -0.4, -0.14, 1)] },
  { kind: "walk", keys: [  // evening falls in the living room
    walk(9, 8600, 6350, -0.4, -0.14, 1, 0), walk(10, 10700, 7700, 0.5, -0.17, 1, 0),  // round the sofa to its front
    walk(11.4, 10850, 9300, 1.5, -0.2, 1, 1), walk(12.4, 10500, 10800, 2.45, -0.2, 1, 1), walk(13, 10450, 10850, 2.45, -0.2, 1, 1)] },
];
// the stair shot is written in the stair's own frame (s along the run, t across) and resolved in the page
const stairKeys = [
  [13, { s: 100, t: 375, yaw: PI / 2, pitch: -0.2 }], [14.6, { s: 2250, t: 330, yaw: PI / 2, pitch: 0.05 }],
  [15.2, { s: 2350, t: 750, yaw: PI, pitch: 0.05 }], [15.7, { s: 2250, t: 1170, yaw: 1.5 * PI, pitch: 0.05 }],
  [16.4, { s: 1100, t: 1170, yaw: 1.55 * PI, pitch: -0.05 }], [17.2, { s: -230, t: 1125, yaw: 1.95 * PI, pitch: -0.12 }],
];
const deckKeys = [  // plan mm, on the roof: step out, sweep round, look back down the lit stair opening
  [18, { x: 15600, y: 2500, yaw: 2.15 * PI, pitch: -0.14 }], [19, { x: 14700, y: 3300, yaw: 2.65 * PI, pitch: -0.28 }],
  [19.6, { x: 14000, y: 3400, yaw: 3 * PI, pitch: -0.48 }], [20, { x: 14000, y: 3400, yaw: 3.04 * PI, pitch: -0.48 }],
];

const lerp = (a, b, k) => a + (b - a) * k;
const sample = (keys, t) => {
  const i = Math.max(1, keys.findIndex(([at]) => at >= t));
  const [t0, a] = keys[i - 1], [t1, b] = keys[t > keys.at(-1)[0] ? keys.length - 1 : i];
  const k = t1 > t0 ? Math.min(1, Math.max(0, (t - t0) / (t1 - t0))) : 1;
  return Object.fromEntries(Object.keys(a).map((n) => [n, lerp(a[n], b[n], k)]));
};
const smooth = (keys, t) => {  // moving average of the linear path: round corners, never past a key (so never into a wall)
  const from = keys[0][0], to = keys.at(-1)[0], parts = [];
  const half = Math.min(0.3, t - from, to - t);
  for (let i = -7; i <= 7; i++) parts.push(sample(keys, t + (i / 7) * Math.max(0, half)));
  return Object.fromEntries(Object.keys(parts[0]).map((n) => [n, parts.reduce((s, p) => s + p[n], 0) / parts.length]));
};

const browser = await chromium.launch({ headless: false, args: ["--use-angle=d3d11", "--enable-gpu", "--ignore-gpu-blocklist", "--force_high_performance_gpu"] });
try {
  const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });
  page.on("pageerror", (e) => console.error("page:", e.message));
  await page.goto(url);
  await page.waitForFunction(() => window.__demo?.ready, null, { timeout: 120_000 });
  console.log("GPU:", await page.evaluate(() => {
    const gl = window.__demo.viewer.renderer.getContext(), info = gl.getExtension("WEBGL_debug_renderer_info");
    return gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gl.RENDERER);
  }));
  // only the 3D canvas, full frame
  await page.addStyleTag({ content: "nextjs-portal { display: none !important } body > :not(canvas) { visibility: hidden } body > canvas { position: fixed !important; inset: 0; width: 100vw !important; height: 100vh !important; max-width: none !important; z-index: 2147483647 }" });
  await page.evaluate(() => {
    document.body.append(document.querySelector("canvas"));
    const v = window.__demo.viewer;
    v.highlight(null, 0, false);
    v.highlight = () => {};  // no selected-room outline in the film
    v.resize();
  });

  const stair = await page.evaluate((keys) => {
    const st = window.__demo.viewer.stair;
    // height is taken per key and joined linearly: it matches the steps' ramp on both flights and the landing
    return keys.map(([at, k]) => { const [x, y] = st.plan(k.s, k.t); return [at, { x, y, yaw: k.yaw, pitch: k.pitch, eye: k.s < 0 ? st.RISE : st.height(Math.min(k.s, st.SL), k.t), door: 1, dusk: 1, up: 1 }]; });
  }, stairKeys);
  shots.push({ kind: "walk", keys: [...stair, ...deckKeys.map(([at, k]) => [at, { ...k, eye: 2800, door: 1, dusk: 1, up: 1 }])] });

  rmSync(frames, { recursive: true, force: true });
  mkdirSync(frames, { recursive: true });
  const total = Math.round(shots.at(-1).keys.at(-1)[0] * FPS);
  for (let f = 0; f < total; f++) {
    const t = f / FPS;
    const shot = shots.findLast((s) => s.keys[0][0] <= t + 1e-9);
    const state = smooth(shot.keys, t);
    // dip to the background around hard cuts (orbit to walk, living room to stair)
    const fade = Math.min(1, ...[4, 13].map((cut) => Math.abs(t - cut) / 0.25));
    await page.evaluate(async ({ kind, s, fade }) => {
      const d = window.__demo, v = d.viewer.view, canvas = document.querySelector("body > canvas");
      const mix = (a, b) => a.map((c, i) => Math.round(c + (b[i] - c) * s.dusk));
      const sky = `linear-gradient(rgb(${mix([214, 228, 240], [24, 30, 58])}), rgb(${mix([246, 242, 234], [112, 84, 92])}))`;
      canvas.style.background = sky;
      document.body.style.background = sky;
      canvas.style.opacity = fade;
      if (kind === "orbit") Object.assign(v, { walk: null, az: s.az, el: s.el, zoom: s.zoom });
      else v.walk = { x: s.x / 1000, z: -s.y / 1000, y: s.eye, up: s.up > 0.5, yaw: s.yaw, pitch: s.pitch };
      for (const door of d.doors) door.set(0);
      // the living room door (swings into the room from the hall) is the one the story opens
      const mine = d.doors.reduce((best, x) => (Math.hypot(x.o.start[0] - 8500, x.o.start[1] - 6000) < Math.hypot(best.o.start[0] - 8500, best.o.start[1] - 6000) ? x : best));
      mine.set(s.door ?? 0);
      await d.setDusk(s.dusk);
      d.draw();
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    }, { kind: shot.kind, s: state, fade });
    await page.screenshot({ path: join(frames, `f${String(f).padStart(4, "0")}.jpg`), type: "jpeg", quality: 95 });
    if (f % 100 === 0) console.log(`frame ${f}/${total}`);
  }
  mkdirSync(dirname(out), { recursive: true });
  execFileSync("ffmpeg", /* NOSONAR S4036: local dev script, ffmpeg comes from the operator's own PATH */ ["-y", "-loglevel", "error", "-framerate", String(FPS), "-i", join(frames, "f%04d.jpg"), "-c:v", "libx264", "-crf", "18", "-preset", "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out], { stdio: "inherit" });
  console.log("clip:", out, "\nframes:", frames);
} finally {
  await browser.close();
}
