// Workspace shell: room selection, inspector, issues. All values come from data/plan.js.
import { makeScene } from '../landing/scene.js';
import { downloadClip, MAX_MS, recordCanvas } from '../lib/record-clip';
import { lightToggle, setLight } from '../landing/toggle.js';
import { PLAN } from '../landing/data/hero/plan.js';
import { CAMERA } from '../landing/data/hero/camera.js';
import { PIECES } from '../landing/data/hero/pieces.js';

const { createViewer, orbit, walk, tween } = makeScene(null, { CAMERA, PLAN, PIECES });

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const el = (tag, text, cls) => Object.assign(document.createElement(tag), { textContent: text ?? '', className: cls ?? '' });
const WORDS = { source_extracted: 'from your drawing', user_provided: 'set by you', defaulted: 'typical value', inferred: 'worked out by us' };
const mark = (source) => el('i', '', `mk ${source}`);
const roomIssue = (r) => (r.nameSource === 'defaulted' ? 'No label inside; name assumed' : r.name === 'TRAY B' ? '2 labels found: TRAY B, HALL' : '');

let selected = 'room-008';
let viewer, redraw = () => {}, stickRest = () => {};

// Finishes: a curated palette applied live; state lives in memory only (viewer.finish owns the pixels).
const SWATCHES = {
  walls: ['Walls', [['Warm white', '#f1ece2'], ['Sage', '#a9b8a0'], ['Clay', '#c98f73'], ['Sky', '#9db4c8'], ['Charcoal', '#4a4d52']]],
  floor: ['Floor', [['Oak', '#c9a26b'], ['Walnut', '#6b4a32'], ['Pale stone', '#d6d1c6'], ['Slate', '#5b6068']]],
  1: ['Furniture', [['Navy', '#2f4160'], ['Olive', '#6b7048'], ['Terracotta', '#b5593c'], ['Sand', '#cdb99a']]],
  2: ['Casework', [['Walnut', '#6b4a32'], ['White', '#eeeae2'], ['Graphite', '#3a3c40']]],
  0: ['Rugs', [['Rust', '#a4502f'], ['Slate blue', '#5d7391'], ['Cream', '#e4dccb']]],
};
const freshFinish = () => ({ scope: 'all', walls: { all: null, rooms: {} }, floor: { all: null, rooms: {} }, 0: null, 1: null, 2: null, furn: true });
const fin = freshFinish();
const surface = (key) => (key === 'walls' || key === 'floor');
const finCurrent = (key) => (surface(key) ? (fin.scope === 'room' ? fin[key].rooms[selected] ?? fin[key].all : fin[key].all) : fin[key]);
const orig = (v) => (v === 'original' ? null : v);
function syncFinishes() {
  for (const b of $$('#finishes [data-key]')) {
    const key = surface(b.dataset.key) ? b.dataset.key : Number(b.dataset.key);
    b.setAttribute('aria-pressed', (orig(finCurrent(key)) ?? '') === b.dataset.hex);
  }
  for (const b of $$('#finishes .seg button')) b.setAttribute('aria-pressed', b.dataset.scope === fin.scope);
  const room = $('#finishes [data-scope=room]');
  if (room) room.textContent = `This room (${PLAN.rooms.find((q) => q.id === selected).name})`;
}
function buildFinishes(finish) {
  const host = $('#finishes');
  const apply = (key, hex) => {
    if (surface(key)) {
      const t = fin[key];
      if (fin.scope === 'room') t.rooms[selected] = hex ?? 'original'; else { t.all = hex; t.rooms = {}; }
      finish.surface(key, fin.scope === 'room' ? selected : null, hex);
    } else { fin[key] = hex; finish.furniture(key, hex); }
    syncFinishes();
    redraw();
  };
  const seg = el('div', '', 'seg');
  seg.setAttribute('role', 'group');
  seg.setAttribute('aria-label', 'Apply surface finishes to');
  for (const [scope, label] of [['all', 'All rooms'], ['room', 'This room']]) {
    const b = el('button', label);
    b.type = 'button';
    b.dataset.scope = scope;
    b.onclick = () => { fin.scope = scope; syncFinishes(); };
    seg.append(b);
  }
  host.replaceChildren(el('h3', 'Finishes'), seg);
  for (const [key, [label, list]] of Object.entries(SWATCHES)) {
    const group = el('div');
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', label);
    host.append(el('h3', label), group);
    for (const [name, hex] of [['Original', ''], ...list]) {
      const b = el('button', '', hex ? 'sw' : 'sw orig');
      b.type = 'button';
      b.title = name;
      b.setAttribute('aria-label', `${label} ${name}`);
      b.dataset.key = key;
      b.dataset.hex = hex;
      b.style.setProperty('--c', hex);
      b.onclick = () => apply(surface(key) ? key : Number(key), hex || null);
      group.append(b);
    }
  }
  const switches = el('div');
  for (const [label, change] of [['Textures', (v) => finish.plain(!v)], ['Show furniture', (v) => { fin.furn = v; }]]) {
    const l = el('label');
    const c = el('input');
    c.type = 'checkbox';
    c.checked = true;
    c.onchange = () => { change(c.checked); redraw(); };
    l.append(c, label);
    switches.append(l);
  }
  const reset = el('button', 'Reset finishes', 'reset');
  reset.type = 'button';
  reset.onclick = () => {
    finish.reset();
    Object.assign(fin, freshFinish());
    for (const c of $$('#finishes input')) c.checked = true;
    syncFinishes();
    redraw();
  };
  host.append(el('h3', 'Display'), switches, reset);
  host.hidden = false;
  syncFinishes();
}

function select(id) {
  selected = id;
  const r = PLAN.rooms.find((q) => q.id === id);
  $('.crumbs b').textContent = r.name;
  for (const b of $$('.rooms button')) {
    if (b.dataset.id === id) b.setAttribute('aria-current', 'true');
    else b.removeAttribute('aria-current');
  }
  const h = el('h4', r.name);
  h.append(el('span', 'room'));
  const dl = el('dl');
  for (const [label, value, source] of [
    ['Name', r.name, r.nameSource], ['Area', r.area, 'inferred'], ['Source entities', r.labels.join(', ') || 'none'],
  ]) {
    const row = el('div');
    row.append(el('dt', label), el('dd', value));
    if (source) {
      const dd = el('dd', '', 'src');
      dd.append(mark(source), WORDS[source]);
      row.append(dd);
    }
    dl.append(row);
  }
  $('#props').replaceChildren(h, dl, ...(roomIssue(r) ? [el('p', `⚠ ${roomIssue(r)}`, 'issue')] : []));
  $('.pin').replaceChildren(r.name, el('span', r.area));
  redraw(true);
  syncFinishes();
}

for (const list of $$('.rooms')) {
  for (const r of PLAN.rooms) {
    const li = el('li');
    const b = el('button');
    b.type = 'button';
    b.dataset.id = r.id;
    b.append(el('span', r.name));
    if ('area' in list.dataset) b.append(el('span', r.area, 'area'));
    b.onclick = () => { select(r.id); if (list.dataset.depth) closeSheets(); };
    li.append(b);
    list.append(li);
  }
}
for (const [source, count] of Object.entries(PLAN.provenance)) {
  const li = el('li');
  li.append(mark(source), WORDS[source], el('b', count));
  $('#prov').append(li);
}
const warnings = PLAN.issues.filter((i) => i.severity === 'warning').length;
const blocking = PLAN.issues.filter((i) => i.severity === 'blocking').length;
$('.summary').textContent = `${blocking} blocking · ${warnings} warnings`;
$('.counts').textContent = `Level 0 · ${PLAN.rooms.length} rooms · ${PLAN.walls} walls · ${PLAN.doors} doors`;
for (const [code, list] of Map.groupBy(PLAN.issues, (i) => i.code)) {
  const d = el('details');
  const s = el('summary');
  s.append(el('code', code), el('b', list.length), el('span', list[0].message));
  d.append(s, ...list.map((i) => el('p', `${i.message} [${i.sources.join(', ') || 'no source'}]`)));
  $('#issues').append(d);
}

for (const b of $$('[data-off]')) b.title = 'Not available in the free demo';

for (const list of $$('[role="tablist"]')) {
  const tabs = [...list.querySelectorAll('[role="tab"]')];
  list.style.setProperty('--n', tabs.length);
  const pick = (tab) => tabs.forEach((t, i) => {
    if (t === tab) list.style.setProperty('--i', i);
    t.setAttribute('aria-selected', t === tab);
    t.tabIndex = t === tab ? 0 : -1;
    document.getElementById(t.getAttribute('aria-controls')).hidden = t !== tab;
  });
  tabs.forEach((t) => (t.onclick = () => pick(t)));
  list.onkeydown = (e) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!step) return;
    const next = tabs[(tabs.indexOf(e.target) + step + tabs.length) % tabs.length];
    next.focus();
    pick(next);
  };
  pick(tabs[0]);
}

const narrow = matchMedia('(max-width: 900px)');
function closeSheets() {
  if (!narrow.matches) return;
  for (const p of $$('.panel')) p.classList.remove('open');
  $('.backdrop').hidden = true;
  for (const b of $$('.activity button')) b.setAttribute('aria-pressed', b.dataset.panel === 'viewer');
}
for (const button of $$('.activity button')) {
  button.onclick = () => {
    const name = button.dataset.panel;
    if (narrow.matches) {
      closeSheets();
      if (name === 'viewer') return;
      $(`.${name}`).classList.add('open');
      $('.backdrop').hidden = false;
      for (const b of $$('.activity button')) b.setAttribute('aria-pressed', b === button);
      $(`.${name} .close`).focus();
    } else {
      const off = $('.app').classList.toggle(name === 'explorer' ? 'no-ex' : 'no-in');
      button.setAttribute('aria-pressed', !off);
    }
  };
}
for (const b of $$('.close, .backdrop')) b.onclick = closeSheets;
const profile = $('.profile');
addEventListener('keydown', (e) => { if (e.key === 'Escape') { closeSheets(); profile.open = false; } });
addEventListener('pointerdown', (e) => { if (!profile.contains(e.target)) profile.open = false; });
const layout = () => {
  for (const b of $$('.activity button')) b.setAttribute('aria-pressed', narrow.matches ? b.dataset.panel === 'viewer' : !b.classList.contains('narrow'));
  $('.app').classList.remove('no-ex', 'no-in');
  closeSheets();
};
narrow.addEventListener('change', layout);
layout();
select(selected);

async function start() {
  const canvas = $('canvas');
  try {
    viewer = await createViewer(canvas, {
      doors: true,
      rect: (w, h) => (narrow.matches ? { x: 6, y: 80, w: w - 12, h: h - 190 } : { x: 20, y: 80, w: w - 40, h: h - 150 }),
    });
  } catch (e) {
    console.error(e);
    $('.loading').textContent = '3D view could not start in this browser. The room lists and issues still work.';
    $('#state').textContent = 'No 3D view';
  }

  if (viewer) {
    $('.loading').hidden = true;
    $('#state').textContent = 'Model ready';
    let dusk = 0, alpha = 0.16, queued = false;
    const draw = () => {
      queued = false;
      viewer.apply({ dusk, furn: fin.furn ? 1 : 0 });
      viewer.highlight(selected, alpha, true);
      viewer.render();
      const at = viewer.project(selected);
      $('.pin').hidden = !!viewer.view.walk;
      $('.view .pin').style.translate = `calc(${at.x}px - 50%) calc(${at.y}px - 50%)`;
    };
    let last = selected;
    redraw = () => {
      if (last !== selected) { last = selected; tween(150, (k) => { alpha = 0.16 * k; draw(); }); return; }
      if (!queued) { queued = true; requestAnimationFrame(draw); }
    };
    new ResizeObserver(() => { viewer.resize(); redraw(); }).observe(canvas);
    orbit(canvas, viewer, redraw, { wheel: true, free: true });
    buildFinishes(viewer.finish);
    const walker = walk(canvas, viewer, redraw, (text) => { $('.hint').textContent = text; $('.hint').hidden = !text; });
    const exitWalk = () => {
      if (!viewer.view.walk) return;
      walker.stop();
      $('.stick').hidden = true;
      stickRest();
      $('#walk').setAttribute('aria-pressed', false);
      $('#top').removeAttribute('aria-disabled');
    };
    $('#walk').onclick = () => {
      if (viewer.view.walk) return exitWalk();
      $('#walk').setAttribute('aria-pressed', true);
      $('#top').setAttribute('aria-disabled', true);
      if ($('#top').getAttribute('aria-pressed') === 'true') { $('#top').setAttribute('aria-pressed', false); viewer.view.top = 0; }
      walker.start(selected);
      $('.stick').hidden = false;
      canvas.focus();
    };
    addEventListener('keydown', (e) => { if (e.key === 'Escape') exitWalk(); });
    const stick = $('.stick'), knob = stick.firstElementChild;
    let finger = null;  // one pointer owns the stick; other fingers are ignored
    const aim = (e) => {
      if (!viewer.view.walk) return;
      const r = stick.getBoundingClientRect(), R = r.width / 2 - 22;
      const dx = e.clientX - (r.left + r.width / 2), dy = e.clientY - (r.top + r.height / 2), k = Math.min(1, R / Math.max(Math.hypot(dx, dy), 1));
      knob.style.setProperty('--x', `${dx * k}px`);
      knob.style.setProperty('--y', `${dy * k}px`);
      walker.move(dx * k / R, -dy * k / R);
    };
    const rest = () => { finger = null; knob.style.removeProperty('--x'); knob.style.removeProperty('--y'); walker.move(0, 0); };
    stick.addEventListener('pointerdown', (e) => { if (finger !== null) return; finger = e.pointerId; stick.setPointerCapture(e.pointerId); aim(e); });
    stick.addEventListener('pointermove', (e) => { if (e.pointerId === finger) aim(e); });
    for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) stick.addEventListener(type, (e) => { if (e.pointerId === finger) rest(); });
    stickRest = rest;

    let down;
    canvas.addEventListener('pointerdown', (e) => { if (e.isPrimary) down = [e.clientX, e.clientY]; });
    canvas.addEventListener('pointerup', (e) => {
      if (viewer.view.walk || !e.isPrimary || e.button !== 0 || !down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4) return;
      const id = viewer.pickRoom(e.offsetX, e.offsetY);
      if (id) select(id);
    });
    // Record clip: the canvas as video, up to 20 s, saved on this device; walk keys keep working
    let rec = null;
    $('#record').onclick = async () => {
      if (rec) return rec.abort();
      const ctl = rec = new AbortController(), btn = $('#record'), count = btn.firstElementChild, t0 = Date.now();  // the countdown is aria-hidden: only start and stop are announced
      const left = () => Math.max(0, Math.ceil((MAX_MS - (Date.now() - t0)) / 1000));
      btn.setAttribute('aria-pressed', true);
      count.textContent = ` · ${left()} s`;
      $('#rec-note').textContent = 'Recording started. It stops after 20 seconds, or press Record again.';
      let raf = 0;  // the demo draws on demand, and a canvas that does not change sends no frames
      const pump = () => { draw(); raf = requestAnimationFrame(pump); };
      pump();
      const tick = setInterval(() => { count.textContent = ` · ${left()} s`; }, 500);
      try {
        downloadClip(await recordCanvas(canvas, { signal: ctl.signal }), 'villa-gf');
        $('#rec-note').textContent = 'Clip saved to your downloads.';
      } catch (e) {
        $('#rec-note').textContent = e.message;
      }
      clearInterval(tick);
      cancelAnimationFrame(raf);
      rec = null;
      btn.setAttribute('aria-pressed', false);
      count.textContent = '';
    };
    $('#reset-view').onclick = () => {
      if (viewer.view.walk) $('#walk').click();
      const v = viewer.view, tau = 2 * Math.PI;
      v.az = ((((v.az + Math.PI) % tau) + tau) % tau) - Math.PI;
      const from = { az: v.az, el: v.el, zoom: v.zoom, x: v.pan.x, z: v.pan.z, top: v.top };
      $('#top').setAttribute('aria-pressed', false);
      tween(500, (k) => { v.top = from.top * (1 - k); v.az = from.az * (1 - k); v.el = from.el * (1 - k); v.zoom = from.zoom + (1 - from.zoom) * k; v.pan.set(from.x * (1 - k), 0, from.z * (1 - k)); draw(); });
    };
    $('#top').onclick = () => {
      if (viewer.view.walk) return;
      const on = $('#top').getAttribute('aria-pressed') !== 'true';
      $('#top').setAttribute('aria-pressed', on);
      const from = viewer.view.top;
      tween(900, (k) => { viewer.view.top = from + (Number(on) - from) * k; draw(); });
    };
    const slider = $('.time input'), sw = { el: null };
    let run = 0;  // a newer change cancels a running sweep
    const show = (v) => {
      dusk = v;
      slider.value = v;
      sw.el.setAttribute('aria-checked', v > 0.5);
      setLight(v);
      draw();
    };
    // ms 0 = jump; the evening bake loads before dusk leaves 0
    const goDusk = async (to, ms = 0, from = dusk) => {
      const id = ++run;
      if (to > 0 && !(await viewer.loadEvening())) { slider.value = dusk; return false; }
      if (id !== run) return true;
      if (!ms) show(to);
      else tween(ms, (k) => { if (id === run) show(from + (to - from) * k); });
      return true;
    };
    lightToggle($('.light'), (eve) => goDusk(Number(eve), 600));
    sw.el = $('.light .toggle');
    slider.oninput = () => goDusk(Number(slider.value));
    $('#play').onclick = () => goDusk(1, 6000, 0);
    setLight(0);
    window.__demo = { ready: false, viewer, draw, walker, doors: viewer.doors, setDusk: (v) => goDusk(v) };
    draw();
    (window.requestIdleCallback ?? setTimeout)(async () => { await viewer.loadEvening(); window.__demo.ready = true; }, { timeout: 2000 });
  }
}
// not before the loader's drawing has finished once (1.2 s)
start().catch((e) => console.error(e)).finally(() => setTimeout(() => document.documentElement.classList.add('booted'), matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : Math.max(0, 1200 - performance.now())));
export {};
