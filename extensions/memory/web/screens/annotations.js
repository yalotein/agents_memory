// Annotations: the current workspace's documents by file name, their annotations, and a New annotation dialog.
// The address holds the choice: #/w/<workspace>/annotations?dataset=<id>&document=<id>.
import { callTool, state } from '../api.js';
import { currentLanguage, t } from '../i18n.js';
import {
  confirmDialog, el, emptyState, field, formCard, hashQuery, inWorkspace, localError, setTitle, showAlert, submitButton, table, toast,
} from '../ui.js';
import { displayName } from './datasets.js';

let selected = null; // the chosen document_id, read from the address on every render
let datasetId = ''; // the chosen dataset_id; '' means all datasets

// Imported lazily: app.js boots the page on import, and buildLocator must stay importable under node.
async function go(hash) {
  (await import('../app.js')).navigate(hash);
}
const rerender = () => go(location.hash);
const choose = (changes) => go(inWorkspace('annotations', { dataset: datasetId, document: selected, ...changes }));

// A document-service outage arrives as a success with one of these warnings (0.3.0: no degraded flag).
const UNAVAILABLE = new Set(['RAGFLOW_UNAVAILABLE', 'RAGFLOW_UNCONFIGURED', 'DATASET_UNAVAILABLE', 'WORKSPACE_PREPARING']);
const unavailable = (result) => (result?.warnings || []).map((w) => w.code).find((code) => UNAVAILABLE.has(code));

// Not set up and preparing are not outages: only a real outage says "try again" and offers Retry.
export function unavailableNotice(code) {
  if (code === 'RAGFLOW_UNCONFIGURED') {
    return el('p', { className: 'note', text: `${t('annotations.unconfigured')} ` }, [
      el('a', { text: t('nav.guide'), attrs: { href: '/workbench/guide.html', target: '_blank', rel: 'noreferrer' } }),
    ]);
  }
  if (code === 'WORKSPACE_PREPARING') {
    setTimeout(() => { if (/^#\/w\/[^/]+\/annotations/.test(location.hash)) rerender(); }, 5000);
    return el('p', { className: 'note', text: t('annotations.preparing') });
  }
  return el('div', { className: 'alert stack', attrs: { role: 'alert' } }, [
    el('p', { text: t('error.unavailable') }),
    el('button', { text: t('common.retry'), attrs: { type: 'button' }, on: { click: rerender } }),
  ]);
}

const toInt = (value) => (value === undefined || value === null || String(value).trim() === ''
  ? null : Number.parseInt(String(value), 10));

export function buildLocator({ page, start_offset: start, end_offset: end } = {}) {
  const [p, s, e] = [page, start, end].map(toInt);
  if ((s === null) !== (e === null)) throw new Error('annotations.offsetsTogether');
  if (s !== null && !(s < e)) throw new Error('annotations.offsetsOrder');
  const out = {};
  if (p !== null) out.page = p;
  if (s !== null) Object.assign(out, { start_offset: s, end_offset: e });
  return Object.keys(out).length ? out : null;
}

const textArea = (text, name, attrs = {}) => el('label', { text }, [el('textarea', { attrs: { name, rows: 3, ...attrs } })]);
const number = (text, name) => field(text, { name, type: 'number', min: 0, step: 1, inputmode: 'numeric' });

function newAnnotationDialog(documents, team) {
  const cancel = el('button', { text: t('common.cancel'), attrs: { type: 'button' } });
  const dialog = el('dialog', {}, [formCard([
    el('h2', { text: t('annotations.new') }),
    el('label', { text: t('annotations.document') }, [el('select', { attrs: { name: 'document' } }, documents.map((d) => el('option', {
      text: d.name, attrs: { value: d.document_id, selected: d.document_id === selected },
    })))]),
    textArea(t('annotations.quote'), 'quote'),
    textArea(t('annotations.comment'), 'comment'),
    team ? el('label', { text: t('annotations.visibility') }, [el('select', { attrs: { name: 'visibility' } }, [
      el('option', { text: t('annotations.team'), attrs: { value: 'team', selected: true } }),
      el('option', { text: t('annotations.private'), attrs: { value: 'private' } }),
    ])]) : null,
    el('fieldset', {}, [
      el('legend', { text: t('annotations.position') }),
      number(t('annotations.page'), 'page'), number(t('annotations.start'), 'start_offset'), number(t('annotations.end'), 'end_offset'),
    ]),
    el('div', { className: 'actions' }, [cancel, submitButton(t('annotations.new'))]),
  ], async (values) => {
    let locator;
    try {
      locator = buildLocator(values);
    } catch (error) {
      throw localError(error.message);
    }
    const saved = await callTool('create_annotation', {
      document_id: values.document,
      dataset_id: datasetId || undefined,
      quote: values.quote.trim() || undefined,
      body: values.comment.trim() || undefined,
      locator: locator || undefined,
      visibility: values.visibility || undefined,
    });
    if (unavailable(saved)) throw localError('error.unavailable');
    dialog.close();
    choose({ document: values.document });
  }, 'stack')]);
  cancel.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  dialog.querySelector('select').focus();
}

function deleteButton(row, section) {
  return el('button', { text: t('common.delete'), className: 'danger', attrs: { type: 'button' }, on: { click: async () => {
    if (!await confirmDialog({
      title: t('annotations.deleteTitle'), body: t('annotations.deleteBody'), confirmLabel: t('common.delete'),
    })) return;
    try {
      await callTool('delete_annotation', { annotation_id: row.annotation_id });
      const name = (row.quote || row.body || '').slice(0, 60);
      toast(t('annotations.deleted', { name }));
      rerender();
    } catch (error) {
      showAlert(section, error);
    }
  } } });
}

export async function render(main) {
  setTitle('annotations.title');
  const workspace = state.workspaces.find((w) => w.workspace_id === state.workspaceId);
  const team = workspace ? workspace.kind === 'team' : false;
  const owner = Boolean(workspace && workspace.role === 'owner');
  const me = state.me && state.me.user_id;
  const datasets = (workspace && workspace.datasets) || [];
  datasetId = hashQuery().get('dataset') || '';
  selected = hashQuery().get('document');
  if (!datasets.some((d) => d.dataset_id === datasetId)) datasetId = '';
  const scope = { dataset_id: datasetId || undefined };
  const listed = await callTool('list_documents', { limit: 100, ...scope }); // RAGFlow caps page_size at 100
  const documents = listed.documents || [];
  const datasetPicker = el('select', { attrs: { 'aria-label': t('annotations.dataset') } }, [
    el('option', { text: t('annotations.allDatasets'), attrs: { value: '' } }),
    ...datasets.map((d) => el('option', { text: displayName(d), attrs: { value: d.dataset_id, selected: d.dataset_id === datasetId } })),
  ]);
  datasetPicker.addEventListener('change', () => choose({ dataset: datasetPicker.value, document: undefined }));
  const head = el('div', { className: 'screen-head' }, [
    el('h1', { text: t('annotations.title') }), el('div', { className: 'actions start' }, [datasetPicker]),
  ]);
  main.append(head);
  const code = unavailable(listed);
  if (code) return void main.append(unavailableNotice(code));
  if (!documents.length) return void main.append(emptyState(t('annotations.noDocuments')));
  if (!documents.some((d) => d.document_id === selected)) selected = documents[0].document_id;

  const picker = el('select', { attrs: { 'aria-label': t('annotations.document') } }, documents.map((d) => el('option', {
    text: d.name, attrs: { value: d.document_id, selected: d.document_id === selected },
  })));
  picker.addEventListener('change', () => choose({ document: picker.value }));
  head.append(el('div', { className: 'actions start' }, [
    picker,
    el('button', { text: t('annotations.new'), className: 'primary', attrs: { type: 'button' }, on: { click: () => newAnnotationDialog(documents, team) } }),
  ]));

  const { annotations } = await callTool('list_annotations', { document_id: selected, limit: 50, ...scope });
  const section = el('section', { className: 'card stack' });
  const deletable = (a) => a.author_user_id === me || (a.visibility === 'team' && owner);
  section.append(annotations.length ? table([
    { label: t('annotations.quote'), render: (a) => a.quote || '' },
    { label: t('annotations.comment'), render: (a) => a.body || '' },
    { label: t('annotations.visibility'), render: (a) => t(a.visibility === 'team' ? 'annotations.team' : 'annotations.private') },
    { label: t('keys.created'), render: (a) => (a.created_at ? new Date(a.created_at).toLocaleString(currentLanguage()) : '') },
    { label: t('team.actions'), render: (a) => (deletable(a) ? deleteButton(a, section) : '') },
  ], annotations) : emptyState(t('annotations.empty')));
  main.append(section);
  return undefined;
}
