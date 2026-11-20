// Boot and hash router. Screen modules export `async function render(main, params)`.
import { ApiError, api, loadAccount, probeGateway, state } from './api.js';
import { currentLanguage, errorText, initI18n, setLanguage, t } from './i18n.js';
import { currentTheme, initTheme, setTheme } from './theme.js';
import { el, showAlert, toast } from './ui.js';

const ROUTES = [
  [/^#\/signin$/, './screens/signin.js', { public: true }],
  [/^#\/password(\?.*)?$/, './screens/password.js', { public: true }],
  [/^#\/workspaces$/, './screens/workspaces.js'],
  [/^#\/teams\/([^/]+)$/, './screens/team.js'],
  [/^#\/annotations$/, './screens/annotations.js'],
  [/^#\/memory$/, './screens/memory.js'],
  [/^#\/keys$/, './screens/keys.js'],
];
const byId = (id) => document.getElementById(id);
let renderCount = 0;

const signedIn = () => Boolean(state.gateway ? state.session : state.credential);

export function navigate(hash) {
  if (location.hash === hash) render();
  else location.hash = hash;
}

function renderHeader() {
  const on = signedIn();
  byId('nav').hidden = !on;
  byId('sign-out').hidden = !on;
  const who = (state.me && (state.me.email || state.me.user_id)) || '';
  byId('identity').textContent = who;
  byId('identity').hidden = !on || !who;
  for (const link of byId('nav').querySelectorAll('a')) {
    if (location.hash.startsWith(link.getAttribute('href'))) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  byId('language').value = currentLanguage();
  byId('theme').value = currentTheme();
}

// True when the error was handled by leaving the screen.
function leaveOnError(error) {
  if (!(error instanceof ApiError)) return false;
  if (error.status === 401) {
    Object.assign(state, { credential: null, session: null, me: null, workspaces: [], workspaceId: null });
    navigate('#/signin');
    return true;
  }
  const lost = (error.code === 'WORKSPACE_NOT_AVAILABLE' && state.workspaceId)
    || (error.status === 403 && error.code !== 'OWNER_REQUIRED');
  if (!lost || location.hash === '#/workspaces') return false;
  toast(t('error.lostAccess'));
  navigate('#/workspaces');
  return true;
}

export async function render() {
  const found = ROUTES.map(([re, module, opts]) => [re.exec(location.hash), module, opts || {}])
    .find(([match]) => match);
  if (!found) return navigate('#/workspaces');
  const [match, module, opts] = found;
  if (!opts.public && !signedIn()) return navigate('#/signin');
  renderHeader();
  const view = byId('view');
  const ticket = ++renderCount;
  view.replaceChildren(el('p', { text: t('common.loading'), className: 'muted' }));
  let screen;
  try {
    screen = await import(module);
  } catch {
    if (ticket === renderCount) view.replaceChildren(el('p', { text: t('error.screenLoad'), className: 'alert', attrs: { role: 'alert' } }));
    return undefined;
  }
  if (ticket !== renderCount) return undefined;
  view.replaceChildren();
  try {
    await screen.render(view, match.slice(1));
  } catch (error) {
    if (!leaveOnError(error)) showAlert(view, error);
  }
  return undefined;
}

async function signOut() {
  if (state.gateway) {
    try {
      await api('/workbench/session', { method: 'DELETE' });
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) return showAlert(byId('view'), error);
    }
  }
  Object.assign(state, { credential: null, session: null, me: null, workspaces: [], workspaceId: null });
  return navigate('#/signin');
}

async function boot() {
  initTheme();
  await initI18n();
  state.gateway = await probeGateway();
  try {
    if (state.gateway) {
      state.session = await api('/workbench/session');
      state.workspaceId = state.session.workspace_id || null;
    }
    if (signedIn()) await loadAccount();
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) state.session = null;
    else toast(errorText(error));
  }
  byId('language').addEventListener('change', (event) => setLanguage(event.target.value));
  byId('theme').addEventListener('change', (event) => setTheme(event.target.value));
  byId('sign-out').addEventListener('click', signOut);
  window.addEventListener('hashchange', render);
  document.addEventListener('am:languagechange', render);
  window.addEventListener('unhandledrejection', (event) => {
    if (leaveOnError(event.reason)) event.preventDefault();
  });
  await render();
}

boot();
