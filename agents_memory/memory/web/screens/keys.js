// Access keys: list, create (optionally pinned), rotate and revoke. A new plaintext shows once, in a
// dialog that closes only on "I saved it" (MUI-09); app.js holds navigation and re-renders until then.
import { api, state } from '../api.js';
import { navigate } from '../app.js';
import { formatDate, t } from '../i18n.js';
import {
  button, confirmDialog, copyButton, copyRow, dangerButton, el, emptyState, field, formDialog, openDialog, setTitle,
  showAlert, table, toast, workspaceLabel,
} from '../ui.js';

const teams = () => state.workspaces.filter((w) => w.kind === 'team');

// Ready-to-paste lines that read the key from AGENTS_MEMORY_API_KEY, so the key itself never lands in
// shell history or a config file: the single quotes keep the shell from expanding it, and Claude Code
// expands ${VAR} in a saved header when it connects.
export function connectLines(origin, workspaceId) {
  const workspace = workspaceId ? ` --workspace ${workspaceId}` : '';
  return {
    cli: `AGENTS_MEMORY_ORCHESTRATOR_URL=${origin} am${workspace} workspaces list`,
    mcp: `claude mcp add --transport http agents-memory ${origin}/am/v1/mcp/ --header 'Authorization: Bearer \${AGENTS_MEMORY_API_KEY}'`,
  };
}

// The plaintext lives only in this dialog. Escape and the browser's close are refused: it closes on "I saved it".
export function showOnce(created, onSaved) {
  let saved = false;
  const box = copyRow(created.api_key, t('keys.once'));
  const lines = connectLines(location.origin, created.pinned_workspace_id);
  const done = el('button', { text: t('keys.saved'), className: 'primary', attrs: { type: 'button' } });
  const dialog = openDialog([
    el('h2', { text: t('keys.createdTitle') }),
    el('p', { text: t('keys.once') }), box,
    el('p', { className: 'muted', text: t('keys.connect') }),
    el('p', { className: 'label', text: t('keys.cli') }), copyRow(lines.cli, t('keys.cli')),
    el('p', { className: 'label', text: t('keys.mcp') }), copyRow(lines.mcp, t('keys.mcp')),
    el('div', { className: 'actions' }, [done]),
  ], { className: 'once', focus: box.querySelector('input') });
  dialog.addEventListener('cancel', (event) => event.preventDefault());
  // A close forced past the cancel event (a repeated Escape) reopens it; the close listener of openDialog removed it.
  dialog.addEventListener('close', () => {
    if (saved) return void onSaved();
    document.body.append(dialog);
    dialog.showModal();
  });
  done.addEventListener('click', () => {
    saved = true;
    box.querySelector('input').value = '';
    dialog.close();
  });
  box.querySelector('input').select?.();
  return dialog;
}

// Minting and rotating ask for the password every time (the platform checks it on each call).
function keyDialog(title, fields, submitLabel, send) {
  formDialog(title, [
    ...fields,
    field(t('signin.password'), { name: 'password', type: 'password', required: true, autocomplete: 'current-password' }),
  ], submitLabel, send);
}

function createDialog(onCreated) {
  const here = teams().some((w) => w.workspace_id === state.workspaceId) && /^#\/w\//.test(location.hash) ? state.workspaceId : '';
  keyDialog(t('keys.create'), [
    field(t('keys.name'), { name: 'label', required: true, maxlength: 256, autocomplete: 'off' }),
    el('label', { text: t('keys.pinned') }, [el('select', { attrs: { name: 'workspace_id' } }, [
      el('option', { text: t('keys.notPinned'), attrs: { value: '' } }),
      ...teams().map((w) => el('option', { text: workspaceLabel(w), attrs: { value: w.workspace_id, selected: w.workspace_id === here } })),
    ])]),
    el('label', { text: t('keys.expires') }, [el('select', { attrs: { name: 'expires_days' } }, [
      el('option', { text: t('keys.never'), attrs: { value: '' } }),
      ...[30, 90, 365].map((n) => el('option', { text: t('keys.days', { n }), attrs: { value: String(n) } })),
    ])]),
  ], t('keys.create'), async ({ label, workspace_id: workspaceId, expires_days: days, password }) => {
    const created = await api('/am/v1/keys', { method: 'POST', body: {
      label: label.trim(), workspace_id: workspaceId || undefined, expires_days: days ? Number(days) : undefined, password,
    } });
    return () => onCreated({ ...created, pinned_workspace_id: workspaceId || null }, label.trim());
  });
}

function pinnedLabel(id) {
  if (!id) return t('keys.notPinned');
  const workspace = state.workspaces.find((w) => w.workspace_id === id);
  return workspace ? workspaceLabel(workspace) : id;
}

export async function render(main, [workspace] = []) {
  setTitle('keys.title');
  const list = el('section', { className: 'card stack' });
  const act = async (run) => {
    try {
      await run();
    } catch (error) {
      showAlert(list, error);
    }
  };
  // The key shows before the list reloads; the screen re-renders (language included) once it is saved.
  const created = (key, name) => {
    showOnce(key, () => { toast(t('keys.ready', { name })); navigate(location.hash); });
    act(reload);
  };
  // A key sign-in cannot mint keys (SESSION_REQUIRED), so it gets neither Create nor Rotate (ruling F13).
  const canMint = !(state.me && state.me.auth_method === 'key');
  const create = canMint ? button(t('keys.create'), 'primary', () => createDialog(created)) : null;
  const head = el('div', { className: 'screen-head' }, [el(workspace ? 'h2' : 'h1', { text: t('keys.title'), attrs: { tabindex: -1 } })]);
  const actions = (key) => el('div', { className: 'actions start' }, [
    canMint && button(t('keys.rotate'), '', () => keyDialog(
      t('keys.rotateTitle', { name: key.label }), [el('p', { text: t('keys.rotateBody') })], t('keys.rotate'),
      async ({ password }) => {
        const made = await api(`/am/v1/keys/${encodeURIComponent(key.key_id)}/rotate`, { method: 'POST', body: { password } });
        return () => created({ ...made, pinned_workspace_id: key.pinned_workspace_id }, key.label);
      },
    )),
    dangerButton(t('keys.revoke'), () => act(async () => {
      if (!await confirmDialog({
        title: t('keys.revokeTitle', { name: key.label }), body: t('keys.revokeBody'), confirmLabel: t('keys.revoke'), requireText: key.label || null,
      })) return;
      await api(`/am/v1/keys/${encodeURIComponent(key.key_id)}`, { method: 'DELETE' });
      toast(t('keys.revoked', { name: key.label }));
      await reload();
    })),
  ]);
  // The one primary action sits in the head, or in the empty state when there is no key yet.
  async function reload() {
    const { keys } = await api('/am/v1/keys?limit=200');
    if (create && keys.length) head.append(create);
    list.replaceChildren(keys.length ? table([
      { label: t('keys.name'), render: (k) => k.label || '' },
      { label: t('keys.pinned'), render: (k) => pinnedLabel(k.pinned_workspace_id) },
      { label: t('keys.created'), render: (k) => formatDate(k.created_at) },
      { label: t('keys.expires'), render: (k) => (k.expires_at ? formatDate(k.expires_at, { time: false }) : t('keys.never')) },
      { label: t('team.actions'), render: actions },
    ], keys) : emptyState(t('keys.empty'), create, 'key-round'));
  }

  await reload();
  const me = (state.me && state.me.user_id) || '';
  main.append(
    head,
    el('p', { className: 'muted', text: t('keys.intro') }),
    list,
    el('details', {}, [
      el('summary', { text: t('common.details') }),
      el('p', { text: `${t('keys.accountId')}: ${me}` }),
      copyButton(() => me),
    ]),
  );
}
