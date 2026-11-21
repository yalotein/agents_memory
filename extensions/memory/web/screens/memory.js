// Memory: Notes (search, add, delete) and a read-only Investigations list with a detail view.
import { callTool } from '../api.js';
import { navigate } from '../app.js';
import { t } from '../i18n.js';
import {
  confirmDialog, el, emptyState, formCard, setTitle, showAlert, submitButton, table, workspaceSelect,
} from '../ui.js';

const KINDS = ['preference', 'fact', 'episode', 'decision', 'note', 'summary'];
const view = { tab: 'notes', query: '', investigation: null, cursor: null }; // kept across re-renders
const rerender = () => navigate(location.hash);

function addNoteDialog() {
  const cancel = el('button', { text: t('common.cancel'), attrs: { type: 'button' } });
  const dialog = el('dialog', {}, [formCard([
    el('h2', { text: t('memory.add') }),
    el('label', { text: t('memory.text') }, [el('textarea', { attrs: { name: 'text', rows: 4, required: true } })]),
    el('label', { text: t('memory.kind') }, [el('select', { attrs: { name: 'kind' } }, KINDS.map((k) => el('option', {
      text: t(`memory.kind.${k}`), attrs: { value: k, selected: k === 'note' },
    })))]),
    el('div', { className: 'actions' }, [cancel, submitButton(t('memory.add'))]),
  ], async ({ text, kind }) => {
    await callTool('remember', { text: text.trim(), kind });
    dialog.close();
    rerender();
  }, 'stack')]);
  cancel.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  dialog.querySelector('textarea').focus();
}

function deleteButton(note, section) {
  return el('button', { text: t('common.delete'), className: 'danger', attrs: { type: 'button' }, on: { click: async () => {
    if (!await confirmDialog({ title: t('memory.deleteTitle'), body: t('memory.deleteBody'), confirmLabel: t('common.delete') })) return;
    try {
      await callTool('forget', { memory_id: note.memory_id });
      rerender();
    } catch (error) {
      showAlert(section, error); // rows carry no author; the server refuses others' notes
    }
  } } });
}

// shortcut: substring search over saved notes (recall_memory contains), which needs no search index
// (memory-only mode); search_memory hits carry metadata.memory_id if ranked search is wanted later.
async function notesPanel(panel) {
  const search = formCard([
    el('input', { attrs: { name: 'query', type: 'search', value: view.query, 'aria-label': t('memory.search') } }),
    submitButton(t('memory.search'), ''),
  ], async ({ query }) => { view.query = query.trim(); rerender(); }, 'actions start');
  const add = el('button', { text: t('memory.add'), className: 'primary', attrs: { type: 'button' }, on: { click: addNoteDialog } });
  const { memories } = await callTool('recall_memory', { all_threads: true, limit: 20, contains: view.query || undefined });
  const section = el('section', { className: 'card stack' });
  section.append(memories.length ? table([
    { label: t('memory.text'), render: (m) => m.content || '' },
    { label: t('memory.kind'), render: (m) => t(`memory.kind.${m.kind}`) },
    { label: t('keys.created'), render: (m) => (m.created_at ? new Date(m.created_at).toLocaleString() : '') },
    { label: t('team.actions'), render: (m) => deleteButton(m, section) },
  ], memories) : emptyState(t('memory.empty')));
  panel.append(el('div', { className: 'screen-head' }, [search, add]), section);
}

function bulleted(items) {
  return items.length ? el('ul', {}, items) : emptyState();
}

async function investigationDetail(item) {
  const [recall, { ruled_out: ruledOut }] = await Promise.all([
    callTool('recall_investigation', { investigation_id: item.id }),
    callTool('list_ruled_out', { investigation_id: item.id }),
  ]);
  // Words come from the codes in recall.items, in the reader's language (I18N-10).
  const finding = (f, status) => el('li', {}, [
    f.summary, el('span', { text: t(`memory.status.${status}`), className: 'badge' }),
    f.gap ? el('span', { text: t(`memory.gap.${f.gap}`), className: 'muted' }) : null,
  ]);
  const { decided, still_open: open } = recall.items;
  return el('section', { className: 'card stack' }, [
    el('h2', { text: item.title || item.id }),
    el('h3', { text: t('memory.findings') }),
    bulleted([...decided.filter((f) => f.kind === 'finding').map((f) => finding(f, 'decided')), ...open.map((f) => finding(f, 'open'))]),
    el('h3', { text: t('memory.ruledOut') }),
    bulleted(ruledOut.map((r) => el('li', { text: r.reason ? `${r.direction}: ${r.reason}` : r.direction }))),
    el('h3', { text: t('memory.sources') }),
    recall.why ? el('p', { text: recall.why }) : emptyState(),
  ]);
}

async function investigationsPanel(panel) {
  const { investigations: items, next_cursor: next } = await callTool('list_investigations', { limit: 20, cursor: view.cursor || undefined });
  const page = (cursor) => { view.cursor = cursor; view.investigation = null; rerender(); };
  panel.append(el('p', { className: 'note', text: t('memory.readOnly') }));
  if (!items.length) return void panel.append(emptyState());
  const open = (item) => { view.investigation = item; rerender(); };
  panel.append(el('section', { className: 'card stack' }, [table([
    { label: t('memory.investigations'), render: (i) => el('button', {
      text: i.title || i.id, className: 'link', attrs: { type: 'button' }, on: { click: () => open(i) },
    }) },
    { label: t('memory.findings'), render: (i) => i.finding_count },
    { label: t('memory.ruledOut'), render: (i) => i.ruled_out_count },
    { label: t('memory.sources'), render: (i) => i.provenance_count },
  ], items)]));
  if (view.cursor || next) {
    panel.append(el('div', { className: 'actions start' }, [
      view.cursor ? el('button', { text: t('memory.firstPage'), attrs: { type: 'button' }, on: { click: () => page(null) } }) : null,
      next ? el('button', { text: t('memory.nextPage'), attrs: { type: 'button' }, on: { click: () => page(next) } }) : null,
    ].filter(Boolean)));
  }
  const chosen = view.investigation && items.find((i) => i.id === view.investigation.id);
  if (chosen) panel.append(await investigationDetail(chosen));
  return undefined;
}

export async function render(main) {
  setTitle('memory.title');
  const tabs = ['notes', 'investigations'].map((name) => el('button', {
    text: t(`memory.${name}`),
    className: view.tab === name ? 'primary' : '',
    attrs: { type: 'button', role: 'tab', 'aria-selected': String(view.tab === name), id: `tab-${name}` },
    on: { click: () => { view.tab = name; rerender(); } },
  }));
  const panel = el('div', { attrs: { role: 'tabpanel', 'aria-labelledby': `tab-${view.tab}` } });
  main.append(
    el('div', { className: 'screen-head' }, [el('h1', { text: t('memory.title') }), workspaceSelect(() => {
      view.investigation = null;
      view.cursor = null;
      rerender();
    })]),
    el('div', { className: 'actions start', attrs: { role: 'tablist' } }, tabs),
    panel,
  );
  await (view.tab === 'notes' ? notesPanel(panel) : investigationsPanel(panel));
}
