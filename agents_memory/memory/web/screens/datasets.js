// Documents (a tab of the workspace home): the workspace's document datasets. Members open them in
// RAGFlow; owners also create, rename and delete.
import { api, loadAccount, state } from '../api.js';
import { t } from '../i18n.js';
import {
  button, dangerButton, el, emptyState, field, formDialog, inWorkspace, openDialog, setTitle, showAlert, table, toast,
} from '../ui.js';

export function displayName(dataset) {
  return dataset.name ?? t('datasets.default');
}

const pathOf = (workspace, datasetId) => `/am/v1/workspaces/${encodeURIComponent(workspace.workspace_id)}/datasets`
  + (datasetId ? `/${encodeURIComponent(datasetId)}` : '');

// Imported lazily: app.js boots the page on import, and annotations.js (which imports this) must stay importable under node.
async function rerender() {
  await loadAccount(); // the Annotations dataset picker reads the directory's datasets
  (await import('../app.js')).navigate(location.hash);
}

// One name field; submit runs save(name). Used for Create and Rename.
function nameDialog(title, value, save) {
  formDialog(title, [field(t('datasets.name'), { name: 'name', required: true, maxlength: 64, autocomplete: 'off', value })],
    title, async ({ name }) => { await save(name.trim()); return rerender; });
}

// Typed-name confirmation; focus starts on Cancel and Delete stays disabled until the name matches.
function deleteDialog(workspace, dataset) {
  const cancel = el('button', { text: t('common.cancel'), attrs: { type: 'button' } });
  const input = el('input', { attrs: { autocomplete: 'off', spellcheck: 'false' },
    on: { input: () => { confirm.disabled = input.value.trim() !== dataset.name; } } });
  const body = el('div', { className: 'stack' }, [
    el('h2', { text: t('datasets.deleteTitle', { name: dataset.name }) }),
    el('p', { text: t('datasets.deleteBody') }),
    el('label', { text: t('datasets.deleteType') }, [input]),
  ]);
  const confirm = dangerButton(t('datasets.delete'), async () => {
    confirm.disabled = true;
    try {
      await api(pathOf(workspace, dataset.dataset_id), { method: 'DELETE', body: { confirm_name: input.value.trim() } });
      dialog.close();
      toast(t('datasets.deleted', { name: dataset.name }));
      rerender();
    } catch (error) {
      showAlert(body, error);
      confirm.disabled = false;
    }
  });
  confirm.disabled = true;
  body.append(el('div', { className: 'actions' }, [cancel, confirm]));
  const dialog = openDialog([body], { className: 'confirm', focus: cancel });
  cancel.addEventListener('click', () => dialog.close());
}

// Opening goes through the gateway, which points the RAGFlow session at this workspace and dataset.
async function open(workspace, dataset, container) {
  try {
    state.session = await api('/workbench/session', {
      method: 'PUT', body: { workspace_id: workspace.workspace_id, dataset_id: dataset.dataset_id },
    });
    location.assign(`/dataset/files/${encodeURIComponent(dataset.dataset_id)}`);
  } catch (error) {
    showAlert(container, error);
  }
}

export async function render(main) {
  setTitle('workspace.tab.documents');
  const workspace = state.workspaces.find((w) => w.workspace_id === state.workspaceId);
  const owner = Boolean(workspace && workspace.role === 'owner');
  const section = el('section', { className: 'card stack' });
  const { datasets } = await api(pathOf(workspace || { workspace_id: state.workspaceId }));
  const create = owner ? button(t('datasets.create'), 'primary', () => nameDialog(t('datasets.create'), '', async (name) => {
    await api(pathOf(workspace), { method: 'POST', body: { name } });
    toast(t('datasets.created', { name }));
  })) : null;
  const actions = (d) => el('div', { className: 'actions start' }, [
    state.gateway ? button(t('workspaces.openRagflow'), '', () => open(workspace, d, section), 'external-link') : null,
    owner ? button(t('datasets.rename'), '', () => nameDialog(t('datasets.rename'), d.name || '', async (name) => {
      await api(pathOf(workspace, d.dataset_id), { method: 'PATCH', body: { name } });
      toast(t('datasets.renamed', { name }));
    })) : null,
    owner && !d.is_default ? dangerButton(t('datasets.delete'), () => deleteDialog(workspace, d)) : null,
  ]);
  section.append(datasets.length ? table([
    { label: t('datasets.name'), render: displayName },
    { label: t('team.actions'), render: actions },
  ], datasets) : emptyState(t('datasets.empty'), create));
  main.append(...[
    el('div', { className: 'screen-head' }, [el('h2', { text: t('datasets.title') }), datasets.length ? create : null]),
    state.gateway ? null : el('p', { className: 'note', text: t('workspaces.gatewayRequired') }),
    section,
    el('p', {}, [el('a', { text: t('datasets.annotations'), attrs: { href: inWorkspace('annotations') } })]),
  ].filter(Boolean));
}
