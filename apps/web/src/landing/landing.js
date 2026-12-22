// Scroll drives everything: progress -> beats -> scene state, captions, rail. Every beat is a pure function of ps, so it reverses.
import { makeScene } from './scene.js';
import { lightToggle, setLight, startsDark } from './toggle.js';
import { CAMERA } from './data/hero/camera.js';
import { PLAN } from './data/hero/plan.js';
import { PIECES } from './data/hero/pieces.js';

const { createViewer, orbit, smooth, tween, DRAW } = makeScene(null, { CAMERA, PLAN, PIECES });

const $ = (s) => document.querySelector(s);
const root = document.documentElement;
const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
const section = $('#sequence');
const canvas = $('canvas');
const below = $('#about') ?? $('#after');
const captions = [...document.querySelectorAll('.captions li')];
const BEATS = [[0.115, 0.27], [0.27, 0.40], [0.40, 0.585], [0.585, 0.74], [0.74, 0.93]];
const START = BEATS[0][0];
const END = 0.93;
import { clamp01 as clamp } from './math.js';
const lin = (p, a, b) => clamp((p - a) / (b - a));
const S = (x) => x * x * x * (x * (6 * x - 15) + 10);  // smootherstep: zero velocity and acceleration at both ends
const win = (p, a, b) => S(lin(p, a, b));
const mobile = () => innerWidth <= 900;
const fadeTo = (el, o) => { el.style.opacity = o; el.style.visibility = o > 0 ? 'visible' : 'hidden'; };

// phone: the model rect grows from the rest rect (above the hero) to the build rect (above the captions)
let tops = { hero: 0, caption: 0 };
const measure = () => {
  tops = { hero: $('.hero').offsetTop, caption: innerHeight - 68 - Math.max(...captions.map((li) => li.offsetHeight)) };
};
const phoneRect = (w, mix) => {
  const rest = Math.max(120, tops.hero - 128), built = Math.max(120, tops.caption - 128);
  return { x: 6, y: 68, w: w - 12, h: rest + (built - rest) * mix };
};

$('.facts').textContent = 'Shown: the ground floor of a sample villa';
if (new URLSearchParams(location.search).get('vig') === '0') $('.vignette').remove();

root.classList.add('live');
if (still) {
  root.classList.add('still');
  section.append($('.captions'));  // listed under the stage, not clipped inside it
}
$('.status').textContent = 'Loading the 3D model';

let viewer;
await document.fonts.ready;
measure();
try {
  viewer = await createViewer(canvas, {
    rect: (w, h, mix) => {
      if (mobile()) return phoneRect(w, mix);
      const left = Math.min(500, w * 0.35);
      return { x: left, y: 90, w: w - left - 40, h: h - 200 };
    },
    onProgress: (p) => { $('.bar i').style.width = `${Math.min(1, p) * 100}%`; },
  });
} catch (e) {
  console.error(e);
  root.classList.remove('live', 'still');
  $('.status').textContent = 'The 3D view could not start in this browser, so here is a still picture instead.';
}
try {
  if (viewer) { start(); root.classList.add('viewed'); }
} finally {
  // the loader lifts even if the sequence fails, but not before its drawing has finished once (1.2 s)
  setTimeout(() => root.classList.add('booted'), matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : Math.max(0, 1200 - performance.now()));
}

function start() {
  $('.bar').hidden = true;
  $('.status').textContent = '';
  let evening = 0;          // the user's Day/Evening choice, 0..1
  let ps = 0;
  let vel = 0;              // progress per second, carried through reversals
  let held = null;          // test hook: setP bypasses the damping
  let dirty = true;
  const redraw = () => { dirty = true; };
  const progress = () => {
    const r = section.getBoundingClientRect();
    return clamp(-r.top / (r.height - innerHeight));
  };

  const railButtons = BEATS.map(([a, b], i) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.style.top = `calc(${((a - START) / (END - START)) * 100}% - 22px)`;
    button.innerHTML = `<span>${captions[i].dataset.name}</span>`;
    button.setAttribute('aria-label', captions[i].dataset.name);
    button.onclick = () => scrollToP(a + (b - a) * 0.6);
    $('.rail').append(button);
    return button;
  });
  function scrollToP(p) {
    scrollTo({ top: section.offsetTop + p * (section.offsetHeight - innerHeight), behavior: still ? 'instant' : 'smooth' });
  }

  // Watch it build: scroll the page itself, so everything stays in step with a hand scroll
  const player = $('.player'), playBtn = $('.player .play');
  let run = null;           // { p0, t, D, paused, last, y }
  const topOf = (p) => section.offsetTop + p * (section.offsetHeight - innerHeight);
  const ACC = 1.2 / 30, DEC = 1.8 / 30, V = 1 / (1 - ACC / 2 - DEC / 2);
  const profile = (x) => (x < ACC ? V * x * x / (2 * ACC) : x <= 1 - DEC ? V * (x - ACC / 2) : 1 - V * (1 - x) ** 2 / (2 * DEC));
  const showLeft = () => {
    const s = Math.ceil(run.D - run.t - 1e-6);
    $('.player .left').textContent = `0:${String(Math.max(0, s)).padStart(2, '0')}`;
  };
  const leg = (p0) => ({ p0, t: 0, D: Math.max(4, 30 * (END - p0) / END), paused: false, last: null, y: scrollY });
  const setPaused = (paused) => {
    player.classList.toggle('paused', paused);
    playBtn.setAttribute('aria-label', paused ? 'Resume' : 'Pause');
  };
  const stop = (message = '') => {
    if (!run) return;
    run = null;
    root.classList.remove('playing');
    root.style.scrollBehavior = '';
    player.classList.remove('on');
    setTimeout(() => { if (!run) player.hidden = true; }, 300);
    $('.status').textContent = message;
  };
  const step = (now) => {
    if (!run) return;
    if (Math.abs(scrollY - run.y) > 3) return stop();  // scrollbar drag
    const dt = run.last === null ? 0 : Math.min((now - run.last) / 1000, 1 / 30);
    run.last = now;
    if (!run.paused && !document.hidden) {
      run.t = Math.min(run.D, run.t + dt);
      scrollTo({ top: topOf(run.p0 + (END - run.p0) * profile(run.t / run.D)), behavior: 'instant' });
      run.y = scrollY;
      showLeft();
      if (run.t >= run.D) {
        stop('Build finished.');
        draw(END);
        ps = END; vel = 0;
        header();
        $('.head-auth')?.focus({ preventScroll: true });
        return;
      }
    }
    requestAnimationFrame(step);
  };
  $('.watch').onclick = (e) => {
    if (still) {
      const first = $('.captions li');
      first.scrollIntoView({ behavior: 'instant', block: 'start' });
      first.focus({ preventScroll: true });
      return;
    }
    let p0 = progress();
    if (p0 >= END) { p0 = 0; scrollTo({ top: topOf(0), behavior: 'instant' }); }
    root.style.scrollBehavior = 'auto';
    const idle = !run;
    run = leg(p0);
    root.classList.add('playing');
    player.hidden = false;
    setPaused(false);
    showLeft();
    void player.offsetWidth;  // start the entry transition from the hidden state
    player.classList.add('on');
    if (e.detail === 0) playBtn.focus({ preventScroll: true });
    if (idle) requestAnimationFrame(step);
  };
  playBtn.onclick = () => {
    if (!run) return;
    if (run.paused) run = leg(progress()); else run.paused = true;
    setPaused(run.paused);
  };
  $('.player .stop').onclick = () => stop();
  for (const type of ['wheel', 'touchstart', 'pointerdown']) {
    addEventListener(type, (e) => { if (!player.contains(e.target)) stop(); }, { passive: true });
  }
  addEventListener('keydown', (e) => {
    if (e.key === 'Escape') return stop();
    if (e.key === 'Tab' || e.key === 'Shift' || player.contains(document.activeElement)) return;
    stop();
  });
  const skip = (e) => {
    e.preventDefault();
    scrollTo({ top: below.offsetTop, behavior: 'instant' });
    below.querySelector('h2').focus({ preventScroll: true });
  };
  $('.skip').onclick = skip;
  $('.skip-link').onclick = skip;

  const pins = ['LIVING', 'MAJLIS', 'KITCHEN'].map((name) => {
    const room = PLAN.rooms.find((r) => r.name === name);
    const el = Object.assign(document.createElement('p'), { className: 'pin', textContent: room.name });
    el.append(Object.assign(document.createElement('span'), { textContent: room.area }));
    $('.pins').append(el);
    return { id: room.id, el };
  });
  const placePin = ({ id, el }, o) => {
    fadeTo(el, o);
    if (o <= 0) return;
    const at = viewer.project(id);
    el.style.translate = `calc(${at.x}px - 50%) calc(${at.y}px - 50%)`;
  };

  // room names and the floor-boundary extent, laid out once per viewport at the rest camera
  let notesStale = true;
  function layoutNotes() {
    notesStale = false;
    const range = (points, i) => [Math.min(...points.map((v) => v[i])), Math.max(...points.map((v) => v[i]))];
    const [x0, x1] = range(PLAN.boundaries.flat(), 0), [y0, y1] = range(PLAN.boundaries.flat(), 1);
    const names = (mobile() ? [] : PLAN.rooms).map((r) => {
      const [a, b] = range(r.polygon, 0), [c, d] = range(r.polygon, 1);
      const at = viewer.screen((a + b) / 2, (c + d) / 2);
      const el = Object.assign(document.createElement('span'), { textContent: r.name });
      Object.assign(el.style, { left: `${at.x}px`, top: `${at.y}px` });
      return el;
    });
    const svg0 = $('.notes svg');
    svg0.innerHTML = extents();
    $('.notes').replaceChildren(svg0, ...names);
  }

  // the floor-boundary extent, dimensioned at the current camera
  function extents(far = 700) {
    const range = (points, i) => [Math.min(...points.map((v) => v[i])), Math.max(...points.map((v) => v[i]))];
    const [x0, x1] = range(PLAN.boundaries.flat(), 0), [y0, y1] = range(PLAN.boundaries.flat(), 1);
    const line = (a, b) => `<line pathLength="1" x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}"/>`;
    const gap = 700;
    const dim = (a, b, mm) => {
      const angle = Math.atan2(b.y - a.y, b.x - a.x);
      const tick = (c) => {
        const dx = Math.cos(angle + Math.PI / 4) * 6, dy = Math.sin(angle + Math.PI / 4) * 6;
        return line({ x: c.x - dx, y: c.y - dy }, { x: c.x + dx, y: c.y + dy });
      };
      let turn = angle * 180 / Math.PI;
      if (turn > 90) turn -= 180;
      if (turn < -90) turn += 180;
      const mid = `${(a.x + b.x) / 2} ${(a.y + b.y) / 2}`;
      return `${line(a, b)}${tick(a)}${tick(b)}<text transform="translate(${mid}) rotate(${turn})" y="-6">${(mm / 1000).toFixed(2)} m floor boundary</text>`;
    };
    return dim(viewer.screen(x0, y0 - far), viewer.screen(x1, y0 - far), x1 - x0)
      + dim(viewer.screen(x0 - gap, y0), viewer.screen(x0 - gap, y1), y1 - y0);
  }

  let penned = false, drawn = '';
  function setOut(o) {
    fadeTo($('.setout'), o);
    if (o <= 0) return;
    const next = extents(2600);  // clear of the standing walls on the far side
    if (next !== drawn) $('.setout svg').innerHTML = drawn = next;  // new nodes would restart the pen
    // after the first stroke, redraws on orbit and resize must not replay it
    if (!penned) { penned = true; setTimeout(() => $('.setout').classList.add('drawn'), 2500); }
  }

  function draw(p) {
    const q = BEATS.map(([a, b]) => lin(p, a, b));
    const [, , , q4, q5] = q;
    const lit = smooth(0.15, 0.55, q4) * (1 - smooth(0.75, 1, q4));
    const dusk = Math.max(lit, evening);
    const furn = 1 - lin(p, 0, 0.075) + lin(p, 0.40, 0.58);
    const uDraw = DRAW ? lin(p, 0.105, 0.285) : lin(p, 0.115, 0.27);  // the pen gets a little more scroll
    const mix = win(p, 0.06, 0.13);
    viewer.view.mix = mix;
    viewer.view.dolly = q5 < 0.5 ? 4 * q5 ** 3 : 1 - Math.pow(-2 * q5 + 2, 3) / 2;
    viewer.apply({
      draw: uDraw,
      lineAlpha: 1 - win(p, 0.36, 0.41),
      floor: 1 - win(p, 0.07, 0.13) + win(p, 0.27, 0.325),
      walls: 1 - win(p, 0.04, 0.105) + win(p, 0.29, 0.40),
      furn,
      staged: p < 0.2 ? S(furn) : win(p, 0.50, 0.585),
      time: q4 > 0 ? 3.4 + clamp(q4 / 0.55) * 1.4 : 0,
      intro: q4 > 0 ? 1 - smooth(0.75, 1, q4) : 0,
      dusk,
    });
    const living = win(p, 0.87, 0.90);
    viewer.highlight('room-008', 0.12 * living);
    viewer.render();
    shade(dusk);

    const hero = $('.hero');
    const gone = win(p, 0, 0.045);
    fadeTo(hero, 1 - gone);
    hero.style.translate = `0 ${-24 * gone}px`;
    $('.sheet dl').style.opacity = 1 - gone;
    setOut(1 - win(p, 0, 0.02));

    // captions crossfade: the next starts 0.010 before its beat; the last stays (phone: it makes room for the end card)
    captions.forEach((li, i) => {
      const [a, b] = BEATS[i];
      const enter = win(p, a - 0.01, a + 0.015);
      const leave = i < 4 ? win(p, b - 0.025, b) : win(p, 0.905, 0.93);
      fadeTo(li, enter * (1 - leave));
      li.style.translate = `0 calc(${mobile() ? '0px' : '-62%'} + ${12 * (1 - enter) - 12 * leave}px)`;
    });
    fadeTo($('.skip'), 1 - win(p, 0.90, 0.93));
    fadeTo($('.cue'), 1 - win(p, 0, 0.012));
    fadeTo($('.rail'), 1 - win(p, 0.915, 0.935));
    $('.track i').style.height = `${lin(p, START, END) * 100}%`;
    const current = BEATS.findLastIndex(([a]) => p > a);
    railButtons.forEach((b, i) => (i === current ? b.setAttribute('aria-current', 'step') : b.removeAttribute('aria-current')));

    const notes = win(p, 0.235, 0.275) * (1 - win(p, 0.36, 0.41));
    fadeTo($('.notes'), notes);
    if (notes > 0 && notesStale) layoutNotes();

    // three rest pins (desktop), then the LIVING pin alone inside
    const rest = mobile() ? 0 : 1 - win(p, 0, 0.02);
    pins.forEach((pin, i) => placePin(pin, i === 0 ? rest + living : rest));
  }

  function shade(dusk) {
    $('.dusk').style.opacity = dusk;
    const [paper, night] = $('.grid').children;
    paper.style.opacity = 1 - dusk;
    night.style.opacity = dusk;
    const [day, eve] = $('.vignette')?.children ?? [];
    if (day) { day.style.opacity = 1 - dusk; eve.style.opacity = dusk; }
    setLight(dusk);
    document.dispatchEvent(new CustomEvent('dusk', { detail: dusk }));
  }

  const footer = $('.band footer');
  function header() {
    drawMark(footer.getBoundingClientRect().top + scrollY, innerHeight, scrollY);
  }
  // footer wordmark: drawn letter by letter with the scroll, then the pupils open. Static without motion.
  const mark = $('.wm-lg');
  let markKey = '';
  function drawMark(footerTop, vh, y) {
    if (still) return;
    // a short page end must still finish the drawing: pull the whole run up if needed
    const max = document.documentElement.scrollHeight - vh;
    const lead = Math.max(0, footerTop - 0.45 * vh + 0.28 * vh - max);
    const q = Array.from({ length: 7 }, (_, i) => win(y, footerTop - vh + i * 0.04 * vh - lead, footerTop - 0.45 * vh + i * 0.04 * vh - lead));
    const open = [4, 6].map((i) => { const end = footerTop - 0.45 * vh + i * 0.04 * vh - lead; return win(y, end, end + 0.04 * vh); });
    const unit = 144 / (mark.clientHeight || 144);  // user units per screen px: dashes need scaling strokes
    const key = `${q}${open}${unit}`;
    if (key === markKey) return;
    markKey = key;
    mark.style.setProperty('--ve', 'none');
    mark.style.setProperty('--wm-w', `${1.25 * unit}px`);
    mark.style.setProperty('--dash', '1 2');
    q.forEach((v, i) => mark.style.setProperty(`--o${i}`, v >= 1 ? 0 : 1.01 - 1.01 * v));
    [4, 6].forEach((n, i) => mark.style.setProperty(`--p${n}`, open[i]));
  }
  new IntersectionObserver(([e]) => { $('header').toggleAttribute('data-tone', false); if (e.isIntersecting) $('header').dataset.tone = 'dark'; },
    { rootMargin: '0px 0px -94% 0px' }).observe($('#after'));

  function drawStill() {
    // reduced motion: the finished model at the approved view, in the chosen light
    viewer.apply({ dusk: evening });
    viewer.render();
    shade(evening);
    setOut(1);
  }

  let visible = true;
  new IntersectionObserver(([e]) => {
    visible = e.isIntersecting;
    // one last frame at the true position, so nothing freezes mid-fade
    if (!visible && !still && held === null) { ps = progress(); vel = 0; draw(ps); }
    redraw();
  }).observe(section);
  addEventListener('resize', () => { measure(); viewer.resize(); notesStale = true; redraw(); });

  lightToggle($('.light'), async (eve) => {
    if (eve && !(await viewer.loadEvening())) return false;
    const from = evening;
    tween(600, (k) => { evening = from + (Number(eve) - from) * k; if (!visible) shade(evening); redraw(); });
  }, startsDark());
  orbit(canvas, viewer, redraw);
  document.addEventListener('theme', () => { redraw(); if (!visible) shade(evening); });

  // test and perf hook
  window.__demo = {
    ready: false, viewer, get ps() { return ps; }, get v() { return vel; },
    setP(p) { held = p; if (p !== null) { ps = p; vel = 0; dirty = false; draw(ps); header(); } },
  };

  // critically damped follow (SmoothDamp): frame-rate independent, no velocity step on a wheel notch
  const T = matchMedia('(pointer: coarse)').matches ? 0.12 : 0.22;
  let before = performance.now();
  const loop = (now = before) => {
    const dt = Math.min(Math.max(now - before, 0) / 1000, 1 / 30);
    before = now;
    if (still) {
      if (dirty) { dirty = false; drawStill(); }
    } else if (visible) {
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
    header();
    requestAnimationFrame(loop);
  };
  ps = progress();
  loop();
  (window.requestIdleCallback ?? setTimeout)(async () => { await viewer.loadEvening(); redraw(); window.__demo.ready = true;
    if (!(innerWidth < 700 || navigator.connection?.saveData)) window.requestIdleCallback?.(() => fetch('/landing/sample/sample.glb').catch(() => {}));  // warm the table scene
  }, { timeout: 2000 });
}
