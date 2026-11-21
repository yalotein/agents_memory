// Light, dark or system theme, stored under the key RAGFlow uses so both apps match.
export const THEME_KEY = 'ragflow-ui-theme';
const VALUES = ['light', 'dark', 'system'];
const LIGHT_QUERY = '(prefers-color-scheme: light)';

export function currentTheme() {
  const value = localStorage.getItem(THEME_KEY);
  return VALUES.includes(value) ? value : 'dark'; // RAGFlow's defaultTheme is dark
}

function apply() {
  const value = currentTheme();
  const light = value === 'system' ? matchMedia(LIGHT_QUERY).matches : value === 'light';
  document.documentElement.dataset.theme = light ? 'light' : 'dark';
}

export function initTheme() {
  apply();
  matchMedia(LIGHT_QUERY).addEventListener('change', apply);
  window.addEventListener('storage', (event) => { if (event.key === THEME_KEY) apply(); });
}

export function setTheme(value) {
  localStorage.setItem(THEME_KEY, VALUES.includes(value) ? value : 'dark');
  apply();
}
