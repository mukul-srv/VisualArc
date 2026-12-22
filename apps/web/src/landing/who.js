// "Who it's for": a blueprint on a table becomes the furnished sample home. One damped, reversible beat over the pin.
const section = document.querySelector('#who');
const canvas = section.querySelector('canvas');
const chip = section.querySelector('.chip.sample');
const skip = section.querySelector('.skip-who');
const cards = [...section.querySelectorAll('.whocards li')];
const root = document.documentElement;
import { clamp01 as clamp } from './math.js';
const lin = (p, a, b) => clamp((p - a) / (b - a));
const win = (p, a, b) => { const x = lin(p, a, b); return x * x * x * (x * (6 * x - 15) + 10); };
const phone = () => innerWidth <= 900;
const swaps = matchMedia('(max-width: 900px), (max-height: 759px)');  // one card slot (sections.css)

const hasGl = () => {
  const gl = document.createElement('canvas').getContext('webgl2');
  gl?.getExtension('WEBGL_lose_context')?.loseContext();
  return !!gl;
};

if (!matchMedia('(prefers-reduced-motion: reduce)').matches && hasGl()) start();

function start() {
  root.classList.add('pinwho');
  let viewer, visible = false, dirty = true, held = null, ps = 0, vel = 0, dusk = 0, evening;
  const progress = () => {
    const r = section.getBoundingClientRect();
    return clamp(-r.top / (r.height - innerHeight));
  };
  const loadEvening = () => {
    if (viewer && dusk > 0) evening ??= viewer.loadEvening().then(() => { dirty = true; });
  };
  document.addEventListener('dusk', (e) => {
    if (e.detail === dusk) return;
    dusk = e.detail;
    dirty = true;
    loadEvening();
  });

  function copy(p) {
    cards.forEach((li, i) => {
      let o;
      if (swaps.matches) {
        // each takes a third; the last stays
        o = (i ? win(p, i * 0.33 - 0.01, i * 0.33 + 0.03) : 1) * (i < 2 ? 1 - win(p, (i + 1) * 0.33 - 0.05, (i + 1) * 0.33 - 0.01) : 1);
      } else o = win(p, 0.2 + i * 0.2 - 0.04, 0.2 + i * 0.2 + 0.03);
      Object.assign(li.style, { opacity: o, visibility: o > 0 ? 'visible' : 'hidden', translate: `0 ${16 * (1 - o)}px` });
    });
    chip.style.opacity = win(p, 0.86, 0.92);
    skip.style.visibility = p >= 0.86 ? 'hidden' : 'visible';
  }

  function draw(p) {
    copy(p);
    if (!viewer) return;
    viewer.apply({
      draw: p,
      lineAlpha: 1 - win(p, 0.45, 0.60),
      floor: win(p, 0.38, 0.50),
      walls: win(p, 0.40, 0.62),
      furn: lin(p, 0.58, 0.86),
      staged: win(p, 0.62, 0.86),
      dusk,
    });
    viewer.render();
  }

  document.addEventListener('theme', () => { dirty = true; });
  skip.onclick = () => {
    const next = document.querySelector('#try');
    scrollTo({ top: next.getBoundingClientRect().top + scrollY, behavior: 'instant' });
    next.querySelector('h2').focus({ preventScroll: true });
  };

  const fail = (e) => {
    console.error(e);
    viewer = null;
    section.classList.add('failed');  // the finished still stands in
  };

  async function load() {
    try {
      const [{ makeScene }, { CAMERA }, { PLAN }, { PIECES }] = await Promise.all([import('./scene.js'), import('./data/sample/camera.js'), import('./data/sample/plan.js'), import('./data/sample/pieces.js')]);
      const { createViewer } = makeScene('sample', { CAMERA, PLAN, PIECES });
      const v = await createViewer(canvas, {
        rect: (w, h) => {
          if (phone()) return { x: 6, y: 68, w: w - 12, h: 0.5 * h };
          const column = Math.min(500, w * 0.35);
          return { x: column + 40, y: 96, w: w - column - 80, h: h - 192 };
        },
      });
      canvas.addEventListener('webglcontextlost', () => fail('table scene: WebGL context lost'));
      viewer = v;
      if (!phone()) v.view.zoom = 1.08;  // the sheet is wide and low: let it use the margins
      window.__who.viewer = v;
      window.__who.ready = true;
      dirty = true;
      loadEvening();
    } catch (e) { fail(e); }
  }

  dusk = document.body.dataset.light === 'eve' ? 1 : 0;
  new IntersectionObserver(([e], io) => { if (e.isIntersecting) { io.disconnect(); void load(); } }, { rootMargin: '200% 0px' }).observe(section);
  new IntersectionObserver(([e]) => {
    visible = e.isIntersecting;
    if (!visible && held === null) { ps = progress(); vel = 0; }
    dirty = true;
  }).observe(section);
  addEventListener('resize', () => {
    if (viewer) { viewer.view.zoom = phone() ? 1 : 1.08; viewer.resize(); }
    dirty = true;
  });

  // test hook
  window.__who = {
    ready: false, viewer: null, get ps() { return ps; }, get v() { return vel; },
    setP(p) { held = p; if (p !== null) { ps = p; vel = 0; dirty = false; draw(ps); } },
  };

  // critically damped follow, as in landing.js
  const T = matchMedia('(pointer: coarse)').matches ? 0.12 : 0.22;
  let before = performance.now();
  const loop = (now = before) => {
    const dt = Math.min(Math.max(now - before, 0) / 1000, 1 / 30);
    before = now;
    if (visible) {
      const p = held ?? progress();
      if (p !== ps || vel !== 0 || dirty) {
        const w = 2 / T, x = w * dt, ex = 1 / (1 + x + 0.48 * x * x + 0.235 * x * x * x);
        const d = ps - p, t = (vel + w * d) * dt;
        vel = (vel - w * t) * ex;
        ps = p + (d + t) * ex;
        if (Math.abs(ps - p) < 2e-5 && Math.abs(vel) < 2e-4) { ps = p; vel = 0; }
        dirty = false;
        draw(clamp(ps));
      }
    }
    requestAnimationFrame(loop);
  };
  ps = progress();
  copy(ps);
  loop();
}
export {}; // loaded for its side effects
