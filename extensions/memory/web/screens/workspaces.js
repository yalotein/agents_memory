// Workspaces: one card per workspace, personal first; a card opens its workspace home in the Workbench.
import { api, loadAccount, state } from '../api.js';
import { navigate } from '../app.js';
import { t } from '../i18n.js';
import { el, field, formDialog, setTitle, tag, toast, workspaceName } from '../ui.js';

// After "Create team" the new team's Members page opens with the Add member field focused (MUI-08).
export const afterCreate = { focusAddMember: false };

function createTeamDialog() {
  formDialog(t('workspaces.createTeam'), [
    field(t('workspaces.teamName'), { name: 'name', required: true, maxlength: 256, autocomplete: 'off' }),
  ], t('workspaces.createTeam'), async ({ name }) => {
    const team = await api('/am/v1/teams', { method: 'POST', body: { name: name.trim() } });
    return async () => {
      toast(t('workspaces.created', { name: team.name }));
      await loadAccount();
      state.workspaceId = team.team_id;
      afterCreate.focusAddMember = true;
      navigate(`#/w/${encodeURIComponent(team.team_id)}/members`);
    };
  });
}

function card(workspace, members) {
  const team = workspace.kind === 'team';
  const count = (workspace.datasets || []).length;
  return el('section', { className: 'card stack' }, [
    el('h2', {}, [el('a', { text: workspaceName(workspace), attrs: { href: `#/w/${encodeURIComponent(workspace.workspace_id)}` } })]),
    el('p', {}, [tag(t(team ? 'workspace.team' : 'workspace.personal')), tag(t(`role.${workspace.role}`))]),
    team && members !== null ? el('p', { text: t('workspaces.members', { n: members }) }) : null,
    state.documents ? el('p', { className: 'muted', text: count
      ? t('datasets.count', { n: count }) : t(workspace.dataset_id ? 'workspaces.datasetReady' : 'workspaces.datasetLater') }) : null,
  ]);
}

export async function render(main) {
  setTitle('workspaces.title');
  await loadAccount();
  const ordered = [...state.workspaces].sort((a, b) => (b.kind === 'personal') - (a.kind === 'personal'));
  // shortcut: counts the first 200 members; page through next_cursor if teams grow past that.
  const counts = await Promise.all(ordered.map((w) => (w.kind === 'team'
    ? api(`/am/v1/teams/${encodeURIComponent(w.workspace_id)}/members?limit=200`).then((r) => r.members.length, () => null)
    : null)));
  const create = el('button', { text: t('workspaces.createTeam'), className: 'primary', attrs: { type: 'button' }, on: { click: createTeamDialog } });
  main.append(
    el('div', { className: 'screen-head' }, [el('h1', { text: t('workspaces.title'), attrs: { tabindex: -1 } }), create]),
    el('div', { className: 'cards' }, ordered.map((w, i) => card(w, counts[i]))),
  );
}
