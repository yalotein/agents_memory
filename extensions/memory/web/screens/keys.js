// Access keys: list, create (optionally pinned), rotate and revoke; a new plaintext shows once.
import { api, state } from '../api.js';
import { t } from '../i18n.js';
import {
  confirmDialog, el, emptyState, field, formCard, setTitle, showAlert, submitButton, table, workspaceLabel,
} from '../ui.js';

const teams = () => state.workspaces.filter((w) => w.kind === 'team');

function copyButton(read) {
  return el('button', { text: t('common.copy'), attrs: { type: 'button' }, on: { click: () => navigator.clipboard?.writeText(read()) } });
}

// The plaintext lives only in this panel's field until "Saved it" clears both.
function showOnce(slot, created) {
  let plaintext = created.api_key;
  const input = el('input', { attrs: { readonly: true, value: plaintext, 'aria-label': t('keys.once'), spellcheck: 'false' } });
  const saved = el('button', { text: t('keys.saved'), className: 'primary', attrs: { type: 'button' } });
  const panel = el('section', { className: 'note stack', attrs: { role: 'status' } }, [
    el('p', { text: t('keys.once') }), input,
    el('div', { className: 'actions start' }, [copyButton(() => input.value), saved]),
  ]);
  saved.addEventListener('click', () => {
    input.value = '';
    plaintext = null;
    panel.remove();
  });
  slot.replaceChildren(panel);
  input.select();
}

// Minting and rotating ask for the password every time (the platform checks it on each call).
function keyDialog(title, fields, submitLabel, send) {
  const cancel = el('button', { text: t('common.cancel'), attrs: { type: 'button' } });
  const dialog = el('dialog', {}, [formCard([
    el('h2', { text: title }),
    ...fields,
    field(t('signin.password'), { name: 'password', type: 'password', required: true, autocomplete: 'current-password' }),
    el('div', { className: 'actions' }, [cancel, submitButton(submitLabel)]),
  ], async (values) => {
    const done = await send(values);
    dialog.close();
    await done();
  }, 'stack')]);
  cancel.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  dialog.querySelector('input').focus();
}

function createDialog(onCreated) {
  keyDialog(t('keys.create'), [
    field(t('keys.name'), { name: 'label', required: true, maxlength: 256, autocomplete: 'off' }),
    el('label', { text: t('keys.pinned') }, [el('select', { attrs: { name: 'workspace_id' } }, [
      el('option', { text: t('keys.notPinned'), attrs: { value: '' } }),
      ...teams().map((w) => el('option', { text: workspaceLabel(w), attrs: { value: w.workspace_id } })),
    ])]),
    el('label', { text: t('keys.expires') }, [el('select', { attrs: { name: 'expires_days' } }, [
      el('option', { text: t('keys.never'), attrs: { value: '' } }),
      ...[30, 90, 365].map((n) => el('option', { text: t('keys.days', { n }), attrs: { value: String(n) } })),
    ])]),
  ], t('keys.create'), async ({ label, workspace_id: workspaceId, expires_days: days, password }) => {
    const created = await api('/am/v1/keys', { method: 'POST', body: {
      label: label.trim(), workspace_id: workspaceId || undefined, expires_days: days ? Number(days) : undefined, password,
    } });
    return () => onCreated(created);
  });
}

function pinnedLabel(id) {
  if (!id) return t('keys.notPinned');
  const workspace = state.workspaces.find((w) => w.workspace_id === id);
  return workspace ? workspaceLabel(workspace) : id;
}

export async function render(main) {
  setTitle('keys.title');
  const slot = el('div');
  const list = el('section', { className: 'card stack' });

  const act = async (run) => {
    try {
      await run();
    } catch (error) {
      showAlert(list, error);
    }
  };
  const created = async (key) => { await reload(); showOnce(slot, key); };
  // A key sign-in cannot mint keys (SESSION_REQUIRED), so it gets neither Create nor Rotate (ruling F13).
  const canMint = !(state.me && state.me.auth_method === 'key');
  const actions = (key) => el('div', { className: 'actions start' }, [
    canMint && el('button', { text: t('keys.rotate'), attrs: { type: 'button' }, on: { click: () => keyDialog(
      t('keys.rotateTitle', { name: key.label }), [el('p', { text: t('keys.rotateBody') })], t('keys.rotate'),
      async ({ password }) => {
        const made = await api(`/am/v1/keys/${encodeURIComponent(key.key_id)}/rotate`, { method: 'POST', body: { password } });
        return () => act(() => created(made));
      },
    ) } }),
    el('button', { text: t('keys.revoke'), className: 'danger', attrs: { type: 'button' }, on: { click: () => act(async () => {
      if (!await confirmDialog({ title: t('keys.revokeTitle', { name: key.label }), body: t('keys.revokeBody'), confirmLabel: t('keys.revoke') })) return;
      await api(`/am/v1/keys/${encodeURIComponent(key.key_id)}`, { method: 'DELETE' });
      await reload();
    }) } }),
  ]);
  async function reload() {
    const { keys } = await api('/am/v1/keys?limit=200');
    list.replaceChildren(keys.length ? table([
      { label: t('keys.name'), render: (k) => k.label || '' },
      { label: t('keys.pinned'), render: (k) => pinnedLabel(k.pinned_workspace_id) },
      { label: t('keys.created'), render: (k) => (k.created_at ? new Date(k.created_at).toLocaleString() : '') },
      { label: t('keys.expires'), render: (k) => (k.expires_at ? new Date(k.expires_at).toLocaleDateString() : t('keys.never')) },
      { label: t('team.actions'), render: actions },
    ], keys) : emptyState(t('keys.empty')));
  }

  await reload();
  const me = (state.me && state.me.user_id) || '';
  main.append(
    el('div', { className: 'screen-head' }, [
      el('h1', { text: t('keys.title') }),
      canMint && el('button', { text: t('keys.create'), className: 'primary', attrs: { type: 'button' }, on: { click: () => createDialog(created) } }),
    ]),
    el('p', { className: 'muted', text: t('keys.intro') }),
    slot,
    list,
    el('details', {}, [
      el('summary', { text: t('common.details') }),
      el('p', { text: `${t('keys.accountId')}: ${me}` }),
      copyButton(() => me),
    ]),
  );
}
