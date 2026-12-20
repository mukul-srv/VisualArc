// Day/Evening switch: symbol only. aria-checked is the user's choice; setLight() morphs the glyph to the effective light.
const RAYS = Array.from({ length: 8 }, (_, i) => `<path d="M12 5V3" transform="rotate(${i * 45} 12 12)"/>`).join('');
const GLYPH = `<svg viewBox="0 0 24 24" aria-hidden="true"><mask id="bite" maskUnits="userSpaceOnUse" x="-6" y="-6" width="36" height="36"><rect x="-6" y="-6" width="36" height="36" fill="#fff"/><circle class="bite" r="6.2" fill="#000"/></mask>
<g class="glyph"><g mask="url(#bite)"><circle class="core" cx="12" cy="12" r="4.4"/></g><g class="rays">${RAYS}</g></g></svg>`;

// Evening = the app's dark tokens: an explicit click shares the choice with the app (lib/theme.ts reads this key).
export const THEME_KEY = 'edifeye-theme';
export const themeChoice = (eve) => (eve ? 'dark' : 'light');

// Dark (stored choice, else the OS) opens in Evening without writing the choice back.
export const startsDark = () => {
  try { const s = localStorage.getItem(THEME_KEY); if (s === 'dark' || s === 'light') return s === 'dark'; } catch { /* storage blocked */ }
  return matchMedia('(prefers-color-scheme: dark)').matches;
};

export function lightToggle(host, pick, eve0 = false) {
  host.innerHTML = `<button type="button" class="toggle" role="switch" aria-checked="false" aria-label="Evening light">${GLYPH}</button>`;
  const button = host.firstChild;
  if (eve0) pick(true).then((r) => { if (r !== false) button.setAttribute('aria-checked', 'true'); });
  button.onclick = async () => {
    const eve = button.getAttribute('aria-checked') !== 'true';
    if ((await pick(eve)) === false) return;
    button.setAttribute('aria-checked', eve);
    try { localStorage.setItem(THEME_KEY, themeChoice(eve)); } catch { /* storage blocked: the landing still works */ }
  };
}

export function setLight(dusk) {
  const mode = dusk > 0.5 ? 'eve' : 'day';
  if (document.body.dataset.light !== mode) document.body.dataset.light = mode;
  for (const t of document.querySelectorAll('.toggle')) t.style.setProperty('--x', dusk);
}
