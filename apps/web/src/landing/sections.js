// Below the hero: reveals, counts, scrubbed parallax and the horizontal How it works. The markup is complete without this.
const root = document.documentElement;
const $$ = (s) => [...document.querySelectorAll(s)];
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
import { clamp01 as clamp } from './math.js';
const wide = matchMedia('(min-width: 901px) and (pointer: fine)');

const prov = document.querySelector('.prov');
for (const b of $$('.bar4 button')) {
  b.onpointerenter = b.onfocus = () => (prov.dataset.pick = b.dataset.source);
  b.onpointerleave = b.onblur = () => delete prov.dataset.pick;
}

for (const group of $$('.whocards, .found, .props')) [...group.children].forEach((el, i) => el.style.setProperty('--d', `${i * 60}ms`));
for (const el of $$('.props li')) el.setAttribute('data-reveal', '');
root.classList.add('fx');
if (calm) root.classList.add('calm');

// titles rise line by line, then go back to plain text so they rewrap freely
function lines(title) {
  const text = title.textContent;
  const words = text.split(' ').map((w) => Object.assign(document.createElement('span'), { textContent: w }));
  title.replaceChildren(...words.flatMap((w) => [w, ' ']));
  const rows = Map.groupBy(words, (w) => w.offsetTop);
  title.replaceChildren(...[...rows.values()].map((row, i) => {
    const outer = Object.assign(document.createElement('span'), { className: 'ln' });
    const inner = Object.assign(document.createElement('span'), { textContent: `${row.map((w) => w.textContent).join(' ')} ` });
    inner.style.setProperty('--d', `${i * 80}ms`);
    outer.append(inner);
    return outer;
  }));
  return () => (title.textContent = text);
}

// a box check, not IntersectionObserver: the hidden state is a clip, which an observer counts as not visible
const pending = new Set($$('[data-reveal], [data-lines]'));
function reveal() {
  for (const el of pending) {
    const r = el.getBoundingClientRect();
    if (r.top > innerHeight - Math.min(r.height, 400) * 0.2 || r.left > innerWidth) continue;
    pending.delete(el);
    if (el.matches('[data-lines]') && !calm) {
      const restore = lines(el);
      void el.offsetWidth;  // lay out the hidden lines before they rise
      setTimeout(restore, 1300);
    }
    el.classList.add('in');
  }
}

const how = document.querySelector('.how'), steps = document.querySelector('.steps'), panels = $$('.panel');
const READ = 360;  // x where a panel is read: just right of the heading column
let travel = 0, across = false;
const prOf = (p) => clamp((p.offsetLeft - READ) / travel);
function measure() {
  across = wide.matches && !calm;
  root.classList.toggle('across', across);
  if (!across) {
    how.style.height = steps.style.translate = '';
    for (const p of panels) p.style.opacity = p.querySelector('.visual').style.translate = '';
    document.querySelector('.cross .b').style.opacity = '';
    return;
  }
  travel = Math.max(1, steps.scrollWidth - root.clientWidth);
  how.style.height = `${innerHeight + travel}px`;
}

const ghost = document.querySelector('.ghost'), about = document.querySelector('#about'), pars = $$('[data-par]');
function scrub() {
  if (calm) return;
  const vh = innerHeight;
  const a = about.getBoundingClientRect();
  if (a.bottom > 0 && a.top < vh) ghost.style.setProperty('--draw', 1 - clamp((vh - a.top) / (a.height + vh) / 0.6));
  for (const el of pars) {
    const r = el.parentElement.getBoundingClientRect();
    if (r.bottom < 0 || r.top > vh) continue;
    const k = clamp((vh - r.top) / (vh + r.height));
    // the extra scale keeps the 6 % travel covered
    const t = Number(el.dataset.par || 6);  // travel in percent each way
    el.style.transform = `translateY(${(k - 0.5) * 2 * t}%) scale(${1 + 0.02 * t + 0.06 * (1 - k) * (t / 6)})`;
  }
  if (!across) return;
  const h = how.getBoundingClientRect();
  if (h.bottom < 0 || h.top > vh) return;
  const pr = clamp(-h.top / travel), x = -travel * pr;
  steps.style.translate = `${x}px 0`;
  let current = 0, best = Infinity;
  panels.forEach((p, i) => {
    const offset = p.offsetLeft + p.offsetWidth / 2 + x - innerWidth / 2;
    p.style.opacity = 0.55 + 0.45 * (1 - Math.min(1, Math.abs(offset) / innerWidth));
    p.querySelector('.visual').style.translate = `${Math.max(-60, Math.min(60, -0.15 * offset))}px 0`;
    const d = Math.abs(pr - prOf(p));
    if (d < best) { best = d; current = i; }
  });
  document.querySelector('.roll > span').style.translate = `0 ${-20 * current}px`;
  document.querySelector('.hair i').style.transform = `scaleX(${pr})`;
  document.querySelector('.cross .b').style.opacity = clamp((pr - 0.82) / 0.16);
}

document.querySelector('.skip-steps').onclick = () => {
  const next = document.querySelector('#provenance');
  scrollTo({ top: next.offsetTop, behavior: 'instant' });
  next.querySelector('h2').focus({ preventScroll: true });
};

how.addEventListener('focusin', (e) => {
  const p = e.target.closest('.panel');
  if (!across || !p) return;
  scrollTo({ top: how.offsetTop + prOf(p) * travel, behavior: 'instant' });
});

let queued = false;
const tick = () => {
  if (queued) return;
  queued = true;
  requestAnimationFrame(() => { queued = false; scrub(); reveal(); });
};
const relayout = () => { measure(); tick(); };
addEventListener('scroll', tick, { passive: true });
addEventListener('resize', relayout);
wide.addEventListener('change', relayout);
// the hero grows to its scroll length after load, so layout is read again when the page height changes
new ResizeObserver(tick).observe(document.body);
void document.fonts.ready.then(relayout);
relayout();
export {}; // loaded for its side effects
