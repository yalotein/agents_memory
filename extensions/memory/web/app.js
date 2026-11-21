// Boot and hash router. Screen modules export `async function render(main, params)`.
import { ApiError, api, loadAccount, probeDocuments, probeGateway, saveLanguage, state } from './api.js';
import { currentLanguage, errorText, initI18n, setLanguage, t } from './i18n.js';
import { currentTheme, initTheme, setTheme } from './theme.js';
import { el, fillWorkspaceSelect, inWorkspace, showAlert, toast } from './ui.js';

const ROUTES = [
  [/^#\/signin$/, './screens/signin.js', { public: true }],
  [/^#\/password(\?.*)?$/, './screens/password.js', { public: true }],
  [/^#\/auth\/(magic|reset|invite)(?:\?.*)?$/, './screens/signin.js', { public: true, entry: 'renderLink' }],
  [/^#\/workspaces$/, './screens/workspaces.js'],
  [/^#\/teams\/([^/]+)$/, './screens/team.js'],
  // Screens inside a workspace keep it in the address (MUI-05); the bare forms redirect there.
  [/^#\/(annotations|memory)$/, null, { redirect: true }],
  [/^#\/w\/([^/?]+)\/annotations(?:\?.*)?$/, './screens/annotations.js', { workspace: true }],
  [/^#\/w\/([^/?]+)\/memory(?:\/(notes|investigations)(?:\/([^/?]+))?)?(?:\?.*)?$/, './screens/memory.js', { workspace: true }],
  [/^#\/keys$/, './screens/keys.js'],
];
const byId = (id) => document.getElementById(id);
const REFRESH_MS = 20000;
// An opened investigation is not reloaded: each load reruns recall (a model call when one is configured).
const REFRESHED = /^#\/(workspaces|teams\/[^/]+|w\/[^/]+\/memory(?:\/(?:notes|investigations))?(?:\?.*)?)$/;
let renderCount = 0;

const signedIn = () => Boolean(state.gateway ? state.session : state.credential);

export function navigate(hash) {
  if (location.hash === hash) render();
  else location.hash = hash;
}

function renderHeader() {
  const on = signedIn();
  byId('nav').hidden = !on;
  byId('nav').querySelector('a[data-section="annotations"]').hidden = !state.documents;
  // Workspace screens link straight to the chosen workspace, so Back never meets a redirect.
  for (const link of byId('nav').querySelectorAll('a[data-workspace]')) {
    link.setAttribute('href', state.workspaceId ? inWorkspace(link.dataset.section) : `#/${link.dataset.section}`);
  }
  const switcher = byId('workspace');
  switcher.hidden = !on || !state.workspaces.length;
  if (!switcher.hidden) fillWorkspaceSelect(switcher);
  byId('sign-out').hidden = !on;
  const who = (state.me && (state.me.email || state.me.user_id)) || '';
  byId('identity').textContent = who;
  byId('identity').hidden = !on || !who;
  const section = (/^#\/(?:w\/[^/]+\/)?([a-z]+)/.exec(location.hash) || [])[1];
  for (const link of byId('nav').querySelectorAll('a')) {
    if (link.dataset.section === section) link.setAttribute('aria-current', 'page');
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
    || (error.status === 403 && !['OWNER_REQUIRED', 'SESSION_REQUIRED'].includes(error.code));
  if (!lost || location.hash === '#/workspaces') return false;
  state.workspaceId = null; // the Workspaces screen picks the account's current one again
  toast(t('error.lostAccess'));
  navigate('#/workspaces');
  return true;
}

// A background refresh (quiet) renders off-screen and swaps in, so nothing flickers.
export async function render(options) {
  const quiet = options && options.quiet === true;
  const found = ROUTES.map(([re, module, opts]) => [re.exec(location.hash), module, opts || {}])
    .find(([match]) => match);
  if (!found) return navigate('#/workspaces');
  const [match, module, opts] = found;
  if (!opts.public && !signedIn()) return navigate('#/signin');
  if (opts.redirect) {
    if (!state.workspaceId) return navigate('#/workspaces');
    return location.replace(inWorkspace(match[1]));
  }
  if (opts.workspace) {
    try {
      state.workspaceId = decodeURIComponent(match[1]);
    } catch {
      return navigate('#/workspaces');
    }
  }
  renderHeader();
  const view = byId('view');
  const ticket = ++renderCount;
  if (!quiet) view.replaceChildren(el('p', { text: t('common.loading'), className: 'muted' }));
  let screen;
  try {
    screen = await import(module);
  } catch {
    if (ticket === renderCount) view.replaceChildren(el('p', { text: t('error.screenLoad'), className: 'alert', attrs: { role: 'alert' } }));
    return undefined;
  }
  if (ticket !== renderCount) return undefined;
  // Every render builds a detached node; only the newest one reaches the page (MUI-03).
  const target = el('div');
  try {
    await screen[opts.entry || 'render'](target, match.slice(1));
  } catch (error) {
    if (leaveOnError(error) || ticket !== renderCount) return undefined;
    showAlert(quiet ? view : target, error);
    if (quiet) return undefined;
  }
  // Insert the node itself, not its children: screens keep `main` for later swaps.
  if (ticket === renderCount) view.replaceChildren(target);
  return undefined;
}

// Workspaces, Team and the Memory lists reload every 20 s and when the tab shows again, unless the user is mid-edit.
function refresh() {
  if (document.hidden || !REFRESHED.test(location.hash) || !signedIn()) return;
  if (document.querySelector('dialog[open]') || document.activeElement?.closest('form')) return;
  render({ quiet: true });
}

// The app-bar switcher: a workspace screen moves to the same section of the new workspace.
function switchWorkspace(id) {
  state.workspaceId = id;
  const here = /^#\/w\/[^/]+\/(annotations|memory(?:\/(?:notes|investigations))?)/.exec(location.hash);
  if (here) navigate(inWorkspace(here[1]));
  else renderHeader();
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
  [state.gateway, state.documents] = await Promise.all([probeGateway(), probeDocuments()]);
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
  byId('language').addEventListener('change', async (event) => {
    await setLanguage(event.target.value);
    if (signedIn()) await saveLanguage(currentLanguage());
  });
  byId('theme').addEventListener('change', (event) => setTheme(event.target.value));
  byId('workspace').addEventListener('change', (event) => switchWorkspace(event.target.value));
  byId('sign-out').addEventListener('click', signOut);
  window.addEventListener('hashchange', () => render());
  setInterval(refresh, REFRESH_MS);
  document.addEventListener('visibilitychange', refresh);
  document.addEventListener('am:languagechange', () => render());
  window.addEventListener('unhandledrejection', (event) => {
    if (leaveOnError(event.reason)) event.preventDefault();
  });
  await render();
}

boot();
