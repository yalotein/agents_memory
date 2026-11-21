// Workspaces: one card per workspace, personal first; Open enters it in RAGFlow through the gateway.
import { api, loadAccount, state } from '../api.js';
import { navigate } from '../app.js';
import { t } from '../i18n.js';
import { el, field, formCard, setTitle, showAlert, submitButton, toast } from '../ui.js';
import { openDatasetsDialog } from './datasets.js';

async function open(workspace, card) {
  try {
    state.session = await api('/workbench/session', { method: 'PUT', body: { workspace_id: workspace.workspace_id } });
    state.workspaceId = workspace.workspace_id;
    location.assign(`/dataset/files/${encodeURIComponent(state.session.dataset_id)}`);
  } catch (error) {
    showAlert(card, error);
  }
}

function createTeamDialog() {
  const cancel = el('button', { text: t('common.cancel'), attrs: { type: 'button' } });
  const dialog = el('dialog', {}, [formCard([
    el('h2', { text: t('workspaces.createTeam') }),
    field(t('workspaces.teamName'), { name: 'name', required: true, maxlength: 256, autocomplete: 'off' }),
    el('div', { className: 'actions' }, [cancel, submitButton(t('workspaces.createTeam'))]),
  ], async ({ name }) => {
    const team = await api('/am/v1/teams', { method: 'POST', body: { name: name.trim() } });
    dialog.close();
    toast(t('workspaces.created', { name: team.name }));
    navigate('#/workspaces');
  }, 'stack')]);
  cancel.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  dialog.querySelector('input').focus();
}

function card(workspace, members) {
  const team = workspace.kind === 'team';
  const count = (workspace.datasets || []).length;
  const node = el('section', { className: 'card stack' }, [
    el('h2', { text: team ? workspace.name || workspace.workspace_id : t('workspace.personal') }),
    el('p', { className: 'muted', text: t('workspaces.kindRole', {
      kind: t(team ? 'workspace.team' : 'workspace.personal'), role: t(`role.${workspace.role}`),
    }) }),
    team && members !== null ? el('p', { text: t('workspaces.members', { n: members }) }) : null,
    el('p', { className: 'muted', text: count
      ? t('datasets.count', { n: count }) : t(workspace.dataset_id ? 'workspaces.datasetReady' : 'workspaces.datasetLater') }),
  ]);
  const actions = el('div', { className: 'actions start' }, [
    state.gateway && state.documents ? el('button', { text: t('workspaces.open'), className: 'primary', attrs: { type: 'button' } }) : null,
    state.documents ? el('button', { text: t('datasets.button'), attrs: { type: 'button' },
      on: { click: () => openDatasetsDialog(workspace, workspace.role).catch((error) => showAlert(node, error)) } }) : null,
    team ? el('a', { text: t('workspaces.manage'), attrs: { href: `#/teams/${encodeURIComponent(workspace.workspace_id)}` } }) : null,
  ]);
  actions.querySelector('button.primary')?.addEventListener('click', () => open(workspace, node));
  node.append(actions);
  return node;
}

export async function render(main) {
  setTitle('workspaces.title');
  await loadAccount();
  const ordered = [...state.workspaces].sort((a, b) => (b.kind === 'personal') - (a.kind === 'personal'));
  // shortcut: counts the first 200 members; page through next_cursor if teams grow past that.
  const counts = await Promise.all(ordered.map((w) => (w.kind === 'team'
    ? api(`/am/v1/teams/${encodeURIComponent(w.workspace_id)}/members?limit=200`).then((r) => r.members.length, () => null)
    : null)));
  const create = el('button', { text: t('workspaces.createTeam'), attrs: { type: 'button' }, on: { click: createTeamDialog } });
  main.append(...[
    el('div', { className: 'screen-head' }, [el('h1', { text: t('workspaces.title') }), create]),
    state.gateway ? null : el('p', { className: 'note', text: t('workspaces.gatewayRequired') }),
    el('div', { className: 'cards' }, ordered.map((w, i) => card(w, counts[i]))),
  ].filter(Boolean));
}
