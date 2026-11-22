// Light, dark or system theme, stored under the key RAGFlow uses so both apps match (MUI-14).
// tokens.css holds the dark values on :root and the light ones on html:not(.dark); theme-boot.js
// applies the stored choice before first paint.
export const THEME_KEY = 'ragflow-ui-theme';
const VALUES = ['light', 'dark', 'system'];
const LIGHT_QUERY = '(prefers-color-scheme: light)';

export function currentTheme() {
  const value = localStorage.getItem(THEME_KEY);
  return VALUES.includes(value) ? value : 'system'; // design 31 section 5: a new browser starts on System
}

function apply() {
  const value = currentTheme();
  // System with no reported preference is dark, the reference default.
  const light = value === 'system' ? matchMedia(LIGHT_QUERY).matches : value === 'light';
  const root = document.documentElement;
  root.classList.toggle('dark', !light);
  const bar = getComputedStyle(root).getPropertyValue('--ds-bg-secondary').trim();
  if (bar) document.querySelector('meta[name="theme-color"]')?.setAttribute('content', bar);
}

export function initTheme() {
  apply();
  matchMedia(LIGHT_QUERY).addEventListener('change', apply);
  window.addEventListener('storage', (event) => { if (event.key === THEME_KEY) apply(); });
}

export function setTheme(value) {
  localStorage.setItem(THEME_KEY, VALUES.includes(value) ? value : 'system');
  apply();
}
