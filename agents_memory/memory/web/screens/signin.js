// Sign in: email and password first, one-time email links, and an access-key fallback.
import { api, loadAccount, saveLanguage, state } from '../api.js';
import { navigate } from '../app.js';
import { currentLanguage, t } from '../i18n.js';
import { el, errorBlock, field, formCard as form, localError, setTitle, showAlert, submitButton as submit } from '../ui.js';

export const PASSWORD = { type: 'password', minlength: 12, maxlength: 256, required: true, autocomplete: 'new-password' };

// Gateway: trade the credential for the httpOnly session cookie, then forget it.
// Without a gateway: keep it in memory for this tab only.
async function startSession(credential) {
  state.credential = credential;
  try {
    if (state.gateway) {
      state.session = await api('/workbench/session', { method: 'PUT', body: {} });
      state.credential = null;
      state.workspaceId = state.session.workspace_id || null;
    }
    await loadAccount();
  } catch (error) {
    state.credential = null;
    throw error;
  }
  navigate('#/workspaces');
}

export async function signInWithPassword(email, password) {
  const session = await api('/am/v1/auth/session', { method: 'POST', body: { email, password } });
  await startSession(session.access_token);
}

export async function signInWithKey(key) {
  await startSession(key.trim());
}

function linkForm(main, purpose) {
  const path = purpose === 'reset' ? '/am/v1/auth/password-reset' : '/am/v1/auth/magic-link';
  const sent = el('p', { className: 'muted', attrs: { role: 'status' } });
  const back = el('button', { text: t('signin.back'), className: 'link', attrs: { type: 'button' } });
  back.addEventListener('click', () => render(main));
  return form([
    el('h2', { text: t(purpose === 'reset' ? 'signin.forgot' : 'signin.magic') }),
    field(t('signin.email'), { name: 'email', type: 'email', required: true, autocomplete: 'email' }),
    el('div', { className: 'actions' }, [back, submit(t('signin.sendLink'))]), sent,
  ], async ({ email }) => {
    await api(path, { method: 'POST', body: { email } });
    sent.textContent = t('signin.linkSent');
  });
}

export async function render(main) {
  setTitle('signin.title');
  main.replaceChildren();
  const swap = (purpose) => main.replaceChildren(el('h1', { text: t('signin.title'), attrs: { tabindex: -1 } }), linkForm(main, purpose));
  const linkButton = (key, purpose) => el('button', {
    text: t(key), className: 'link', attrs: { type: 'button' }, on: { click: () => swap(purpose) },
  });
  const keyForm = form([
    field(t('signin.key'), { name: 'key', type: 'password', required: true, autocomplete: 'off' }),
    el('div', { className: 'actions' }, [submit(t('signin.keySubmit'), '')]), // Sign in stays the one primary
  ], ({ key }) => signInWithKey(key));
  main.append(
    el('h1', { text: t('signin.title'), attrs: { tabindex: -1 } }),
    form([
      field(t('signin.email'), { name: 'email', type: 'email', required: true, autocomplete: 'email' }),
      field(t('signin.password'), { name: 'password', type: 'password', required: true, autocomplete: 'current-password' }),
      el('div', { className: 'actions' }, [submit(t('signin.submit'))]),
      el('p', { className: 'links' }, [linkButton('signin.forgot', 'reset'), linkButton('signin.magic', 'magic')]),
    ], ({ email, password }) => signInWithPassword(email, password)),
    el('details', { className: 'disclosure' }, [el('summary', { text: t('signin.useKey') }), keyForm]),
  );
}

function backLink() {
  return el('p', {}, [el('a', { text: t('signin.back'), attrs: { href: '#/signin' } })]);
}

// #/auth/magic|reset|invite?token=: the token leaves the address bar before any call.
export async function renderLink(main, [purpose]) {
  const token = new URLSearchParams(location.hash.split('?')[1] || '').get('token');
  history.replaceState(null, '', `${location.pathname}${location.search}#/auth/${purpose}`);
  setTitle(purpose === 'magic' ? 'signin.title' : 'signin.setPassword');
  if (!token) {
    main.append(errorBlock(t('signin.linkMissing')), backLink());
    return;
  }
  if (purpose === 'magic') {
    try {
      const session = await api('/am/v1/auth/magic-link/redeem', { method: 'POST', body: { token } });
      await startSession(session.access_token);
    } catch (error) {
      showAlert(main, error);
      main.append(backLink());
    }
    return;
  }
  main.append(el('h1', { text: t('signin.setPassword'), attrs: { tabindex: -1 } }), form([
    field(t('signin.newPassword'), { name: 'password', ...PASSWORD }),
    field(t('signin.confirmPassword'), { name: 'confirm', ...PASSWORD }),
    el('div', { className: 'actions' }, [submit(t('signin.setPassword'))]),
  ], async ({ password, confirm }, node) => {
    if (password !== confirm) throw localError('signin.mismatch');
    try {
      const session = await api('/am/v1/auth/password-reset/confirm', { method: 'POST', body: { token, password } });
      await startSession(session.access_token);
      if (purpose === 'invite') await saveLanguage(currentLanguage()); // a first password: keep the language it was set in
    } catch (error) {
      if (error.code === 'LINK_INVALID' && !node.nextElementSibling) node.after(backLink());
      throw error;
    }
  }));
}
