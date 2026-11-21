// Datasets dialog (no route): a workspace's document datasets. Members open; owners also create, rename, delete.
import { api, state } from '../api.js';
import { t } from '../i18n.js';
import { el, field, formCard, showAlert, submitButton, table } from '../ui.js';

export function displayName(dataset) {
  return dataset.name ?? t('datasets.default');
}

const pathOf = (workspace, datasetId) => `/am/v1/workspaces/${encodeURIComponent(workspace.workspace_id)}/datasets`
  + (datasetId ? `/${encodeURIComponent(datasetId)}` : '');

// Imported lazily: app.js boots the page on import, and annotations.js (which imports this) must stay importable under node.
async function rerender() {
  (await import('../app.js')).navigate(location.hash);
}

function modal(children, focus) {
  const dialog = el('dialog', {}, children);
  dialog.addEventListener('close', () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  (focus || dialog.querySelector('input'))?.focus();
  return dialog;
}

const cancelButton = () => el('button', { text: t('common.cancel'), attrs: { type: 'button' } });

// One name field; submit runs save(name). Used for Create and Rename.
function nameDialog(title, label, value, save) {
  const cancel = cancelButton();
  const dialog = modal([formCard([
    el('h2', { text: title }),
    field(t('datasets.name'), { name: 'name', required: true, maxlength: 64, autocomplete: 'off', value }),
    el('div', { className: 'actions' }, [cancel, submitButton(label)]),
  ], async ({ name }) => {
    await save(name.trim());
    dialog.close();
  }, 'stack')]);
  cancel.addEventListener('click', () => dialog.close());
}

// Typed-name confirmation; focus starts on Cancel and Delete stays disabled until the name matches.
function deleteDialog(workspace, dataset, done) {
  const cancel = cancelButton();
  const confirm = el('button', { text: t('datasets.delete'), className: 'danger', attrs: { type: 'button', disabled: true } });
  const input = el('input', { attrs: { autocomplete: 'off', spellcheck: 'false' },
    on: { input: () => { confirm.disabled = input.value.trim() !== dataset.name; } } });
  const body = el('div', { className: 'stack' }, [
    el('h2', { text: t('datasets.deleteTitle', { name: dataset.name }) }),
    el('p', { text: t('datasets.deleteBody') }),
    el('label', { text: t('datasets.deleteType') }, [input]),
    el('div', { className: 'actions' }, [cancel, confirm]),
  ]);
  const dialog = modal([body], cancel);
  dialog.className = 'confirm';
  cancel.addEventListener('click', () => dialog.close());
  confirm.addEventListener('click', async () => {
    confirm.disabled = true;
    try {
      await api(pathOf(workspace, dataset.dataset_id), { method: 'DELETE', body: { confirm_name: input.value.trim() } });
      dialog.close();
      done();
    } catch (error) {
      showAlert(body, error);
      confirm.disabled = false;
    }
  });
}

async function open(workspace, dataset, container) {
  try {
    state.session = await api('/workbench/session', {
      method: 'PUT', body: { workspace_id: workspace.workspace_id, dataset_id: dataset.dataset_id },
    });
    state.workspaceId = workspace.workspace_id;
    location.assign(`/dataset/files/${encodeURIComponent(dataset.dataset_id)}`);
  } catch (error) {
    showAlert(container, error);
  }
}

export async function openDatasetsDialog(workspace, role) {
  const owner = role === 'owner';
  let changed = false;
  const listBox = el('div', { className: 'stack' });
  const close = el('button', { text: t('common.close'), attrs: { type: 'button' } });
  const create = owner ? el('button', { text: t('datasets.create'), className: 'primary', attrs: { type: 'button' } }) : null;
  const body = el('div', { className: 'stack' }, [
    el('h2', { text: t('datasets.title') }),
    listBox,
    el('div', { className: 'actions' }, [close, create]),
  ]);
  const dialog = modal([body], close);
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => { if (changed) rerender(); });

  const button = (text, onClick, className = '') => el('button', { text, className, attrs: { type: 'button' }, on: { click: onClick } });
  async function load() {
    try {
      const { datasets } = await api(pathOf(workspace));
      listBox.querySelector(':scope > .alert')?.remove();
      const actions = (d) => el('div', { className: 'actions start' }, [
        state.gateway ? button(t('workspaces.open'), () => open(workspace, d, listBox), 'primary') : null,
        owner ? button(t('datasets.rename'), () => nameDialog(t('datasets.rename'), t('datasets.rename'), d.name || '', async (name) => {
          await api(pathOf(workspace, d.dataset_id), { method: 'PATCH', body: { name } });
          changed = true;
          load();
        })) : null,
        owner && !d.is_default ? button(t('datasets.delete'), () => deleteDialog(workspace, d, () => {
          changed = true;
          load();
        }), 'danger') : null,
      ]);
      listBox.replaceChildren(table([
        { label: t('datasets.name'), render: displayName },
        { label: t('team.actions'), render: actions },
      ], datasets));
    } catch (error) {
      showAlert(listBox, error);
    }
  }
  create?.addEventListener('click', () => nameDialog(t('datasets.create'), t('datasets.create'), '', async (name) => {
    await api(pathOf(workspace), { method: 'POST', body: { name } });
    changed = true;
    load();
  }));
  await load();
}
