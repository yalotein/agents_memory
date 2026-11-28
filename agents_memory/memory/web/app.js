// Boot and hash router. Screen modules export `async function render(main, params)`.
import { ApiError, api, loadAccount, probeDocuments, probeGateway, saveLanguage, state } from './api.js';
import { currentLanguage, errorText, initI18n, setLanguage, t } from './i18n.js';
import { currentTheme, initTheme, setTheme } from './theme.js';
import { icon } from './icons.js';
import { el, errorBlock, fillWorkspaceSelect, inWorkspace, showAlert, toast, workspaceHeader } from './ui.js';

const ROUTES = [
  [/^#\/signin$/, './screens/signin.js', { public: true }],
  [/^#\/password(\?.*)?$/, './screens/password.js', { public: true }],
  [/^#\/auth\/(magic|reset|invite)(?:\?.*)?$/, './screens/signin.js', { public: true, entry: 'renderLink' }],
  [/^#\/workspaces$/, './screens/workspaces.js'],
  // Screens inside a workspace keep it in the address (MUI-05); the bare and older forms redirect there.
  [/^#\/teams\/([^/?]+)$/, null, { redirect: ([id]) => `#/w/${id}/members` }],
  [/^#\/(annotations|memory)$/, null, { redirect: ([rest]) => state.workspaceId && inWorkspace(rest) }],
  // The workspace home opens on Members for a team and on Memory for the personal workspace (MUI-08).
  [/^#\/w\/([^/?]+)$/, null, { redirect: ([id]) => {
    const ws = decode(id);
    if (ws === null) return null;
    const team = state.workspaces.some((w) => w.workspace_id === ws && w.kind === 'team');
    return `#/w/${id}/${team ? 'members' : 'memory'}`;
  } }],
  [/^#\/w\/([^/?]+)\/members$/, './screens/team.js', { workspace: 'members' }],
  [/^#\/w\/([^/?]+)\/documents$/, './screens/datasets.js', { workspace: 'documents' }],
  [/^#\/w\/([^/?]+)\/keys$/, './screens/keys.js', { workspace: 'keys' }],
  [/^#\/w\/([^/?]+)\/annotations(?:\?.*)?$/, './screens/annotations.js', { workspace: 'documents' }],
  [/^#\/w\/([^/?]+)\/memory(?:\/(notes|investigations)(?:\/([^/?]+))?)?(?:\?.*)?$/, './screens/memory.js', { workspace: 'memory' }],
  [/^#\/keys$/, './screens/keys.js'],
];
const byId = (id) => document.getElementById(id);
const REFRESH_MS = 20000;
// An opened investigation is not reloaded: each load reruns recall (a model call when one is configured).
const REFRESHED = /^#\/(workspaces|w\/[^/]+\/(?:members|memory(?:\/(?:notes|investigations))?(?:\?.*)?))$/;
let renderCount = 0;
let shownHash = null; // the address on screen, restored when a show-once key dialog blocks navigation
// A new key's dialog closes only on "I saved it": no navigation, refresh or language re-render under it (MUI-09).
const keyShown = () => Boolean(document.querySelector('dialog.once[open]'));

const signedIn = () => Boolean(state.gateway ? state.session : state.credential);

// A malformed %-escape in a shared or hand-edited link decodes to null; callers go to #/workspaces.
export function decode(part) {
  try {
    return decodeURIComponent(part);
  } catch {
    return null;
  }
}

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
  // Members and Documents belong to the Workspaces area; the other workspace tabs have their own.
  const sub = (/^#\/w\/[^/]+\/([a-z]+)/.exec(location.hash) || [])[1];
  const section = sub ? ({ members: 'workspaces', documents: 'workspaces' }[sub] || sub) : (/^#\/([a-z]+)/.exec(location.hash) || [])[1];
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
  toast(t('error.lostAccess'), 'error');
  navigate('#/workspaces');
  return true;
}

// A background refresh (quiet) renders off-screen and swaps in, so nothing flickers. After the swap the
// focused control is found again by id; a navigation (focus) moves focus to the new page's heading (MUI-10).
export async function render(options) {
  const quiet = options && options.quiet === true;
  const found = ROUTES.map(([re, module, opts]) => [re.exec(location.hash), module, opts || {}])
    .find(([match]) => match);
  if (!found) return navigate('#/workspaces');
  const [match, module, opts] = found;
  if (!opts.public && !signedIn()) return navigate('#/signin');
  if (opts.redirect) return location.replace(opts.redirect(match.slice(1)) || '#/workspaces');
  if (opts.workspace) {
    const ws = decode(match[1]);
    if (ws === null) return navigate('#/workspaces');
    state.workspaceId = ws;
  }
  renderHeader();
  shownHash = location.hash;
  const view = byId('view');
  const focused = view.contains(document.activeElement) ? document.activeElement.id : '';
  const ticket = ++renderCount;
  if (!quiet) view.replaceChildren(el('p', { text: t('common.loading'), className: 'muted' }));
  let screen;
  try {
    screen = await import(module);
  } catch {
    if (ticket === renderCount) view.replaceChildren(errorBlock(t('error.screenLoad')));
    return undefined;
  }
  if (ticket !== renderCount) return undefined;
  // Every render builds a detached node; only the newest one reaches the page (MUI-03).
  const target = el('div');
  if (opts.workspace) target.append(workspaceHeader(opts.workspace));
  try {
    await screen[opts.entry || 'render'](target, match.slice(1));
  } catch (error) {
    if (leaveOnError(error) || ticket !== renderCount) return undefined;
    showAlert(quiet ? view : target, error);
    if (quiet) return undefined;
  }
  // Insert the node itself, not its children: screens keep `main` for later swaps.
  if (ticket !== renderCount) return undefined;
  view.replaceChildren(target);
  const again = focused && document.getElementById(focused);
  if (again && view.contains(again)) again.focus({ preventScroll: true });
  else if (options && options.focus) (target.querySelector('[data-autofocus]') || target.querySelector('h1'))?.focus();
  return undefined;
}

// Workspaces, Members and the Memory lists reload every 20 s and when the tab shows again, unless the user is mid-edit.
function refresh() {
  if (document.hidden || !REFRESHED.test(location.hash) || !signedIn()) return;
  if (document.querySelector('dialog[open]') || document.activeElement?.closest('form')) return;
  // Focus inside the view survives a swap only by id; without one, wait for the next tick.
  const focused = document.activeElement;
  if (byId('view').contains(focused) && !focused.id) return;
  render({ quiet: true });
}

// The app-bar switcher: a workspace screen moves to the same section of the new workspace.
function switchWorkspace(id) {
  state.workspaceId = id;
  const here = /^#\/w\/[^/]+\/(annotations|members|documents|keys|memory(?:\/(?:notes|investigations))?)/.exec(location.hash);
  const personal = state.workspaces.some((w) => w.workspace_id === id && w.kind === 'personal');
  if (here) navigate(inWorkspace(here[1] === 'members' && personal ? 'memory' : here[1]));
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

// The account menu closes on Escape, when focus leaves it, and on a click outside it.
function wireMenu() {
  const menu = byId('account');
  menu.addEventListener('focusout', (event) => { if (menu.open && event.relatedTarget && !menu.contains(event.relatedTarget)) menu.open = false; });
  menu.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape' || !menu.open) return;
    menu.open = false;
    menu.querySelector('summary').focus();
  });
  document.addEventListener('click', (event) => { if (menu.open && !menu.contains(event.target)) menu.open = false; });
}

async function boot() {
  initTheme();
  for (const node of document.querySelectorAll('[data-icon]')) node.prepend(icon(node.dataset.icon));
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
    else toast(errorText(error), 'error');
  }
  byId('language').addEventListener('change', async (event) => {
    await setLanguage(event.target.value);
    if (signedIn()) await saveLanguage(currentLanguage());
  });
  byId('theme').addEventListener('change', (event) => setTheme(event.target.value));
  byId('workspace').addEventListener('change', (event) => switchWorkspace(event.target.value));
  byId('sign-out').addEventListener('click', signOut);
  wireMenu();
  // "Skip to content" moves focus to the page heading; its #view address never reaches the router.
  byId('skip').addEventListener('click', (event) => {
    event.preventDefault();
    byId('view').querySelector('h1')?.focus();
  });
  window.addEventListener('hashchange', () => {
    if (keyShown()) return void history.replaceState(null, '', shownHash);
    render({ focus: true });
  });
  window.addEventListener('beforeunload', (event) => { if (keyShown()) event.preventDefault(); });
  setInterval(refresh, REFRESH_MS);
  document.addEventListener('visibilitychange', refresh);
  document.addEventListener('am:languagechange', () => { if (!keyShown()) render(); });
  window.addEventListener('unhandledrejection', (event) => {
    if (leaveOnError(event.reason)) event.preventDefault();
  });
  await render();
}

boot();
