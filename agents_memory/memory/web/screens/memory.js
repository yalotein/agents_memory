// Memory: Notes (filter, add, delete) and a read-only Investigations list whose detail shows the evidence.
// The address holds what is shown: #/w/<workspace>/memory/notes?q=&kind=&ns=&thread=&n=,
// #/w/<workspace>/memory/investigations?cursor= and #/w/<workspace>/memory/investigations/<id>.
import { callTool, state } from '../api.js';
import { decode, navigate } from '../app.js';
import { currentLanguage, formatDate, t } from '../i18n.js';
import { icon } from '../icons.js';
import {
  button, confirmDialog, dangerButton, el, emptyState, formCard, formDialog, hashQuery, inWorkspace, setTitle, showAlert,
  submitButton, table, toast,
} from '../ui.js';

const KINDS = ['preference', 'fact', 'episode', 'decision', 'note', 'summary'];
const PAGE = 20;
const MAX_LIMIT = 200; // recall_memory's own cap
// Big enough that recall drops no item; its fetch caps (70 findings, 70 ruled out) bound the size (NEW-058).
const EVIDENCE_BUDGET = 1000000;
const titles = new Map(); // investigation id -> title, from the list pages already seen
const rerender = () => navigate(location.hash);
const when = (iso, time = true) => formatDate(iso, { time });
const norm = (text) => String(text || '').trim().replace(/\s+/g, ' ').toLowerCase();

// Filters carry ids, so focus stays on the one just used after the screen re-renders (MUI-10).
function picker(id, label, options, value, onChange) {
  const node = el('select', { attrs: { id, 'aria-label': label } }, options.map(([v, text]) => el('option', {
    text, attrs: { value: v, selected: v === value },
  })));
  node.addEventListener('change', () => onChange(node.value));
  return node;
}

function addNoteDialog() {
  formDialog(t('memory.add'), [
    el('label', { text: t('memory.text') }, [el('textarea', { attrs: { name: 'text', rows: 4, required: true } })]),
    el('label', { text: t('memory.kind') }, [el('select', { attrs: { name: 'kind' } }, KINDS.map((k) => el('option', {
      text: t(`memory.kind.${k}`), attrs: { value: k, selected: k === 'note' },
    })))]),
  ], t('memory.add'), async ({ text, kind }) => {
    await callTool('remember', { text: text.trim(), kind });
    return () => { toast(t('memory.added')); rerender(); };
  });
}

function deleteButton(note, section) {
  return dangerButton(t('common.delete'), async () => {
    if (!await confirmDialog({ title: t('memory.deleteTitle'), body: t('memory.deleteBody'), confirmLabel: t('common.delete') })) return;
    try {
      await callTool('forget', { memory_id: note.memory_id });
      toast(t('memory.deleted'));
      rerender();
    } catch (error) {
      showAlert(section, error);
    }
  });
}

const tagText = (tags) => Object.entries(tags || {})
  .map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`).join(', ');
const threadLabel = (s) => `${s.namespace} / ${s.thread_id}`;

// shortcut: substring search over saved notes (recall_memory contains) needs no search index (memory-only
// mode); Load more grows the page to recall_memory's cap of 200, after that the filters narrow it.
async function notesPanel(panel) {
  const q = hashQuery();
  const filters = { q: q.get('q') || '', kind: q.get('kind') || '', ns: q.get('ns') || '', thread: q.get('thread') || '' };
  const shown = Math.min(MAX_LIMIT, Math.max(PAGE, Number.parseInt(q.get('n'), 10) || PAGE));
  const go = (changes) => navigate(inWorkspace('memory/notes', { ...filters, ...changes }));
  const scope = filters.thread ? { namespace: filters.ns || 'default', thread_id: filters.thread } : { all_threads: true };
  const [{ memories, total }, { summaries }] = await Promise.all([
    callTool('recall_memory', { ...scope, kind: filters.kind || undefined, contains: filters.q || undefined, limit: shown }),
    callTool('list_memory_threads', { limit: MAX_LIMIT }), // shortcut: the 200 most recently active threads
  ]);
  const search = formCard([
    el('div', { className: 'search' }, [icon('search'), el('input', { attrs: {
      id: 'filter-q', name: 'query', type: 'search', value: filters.q, 'aria-label': t('memory.search'), placeholder: t('memory.searchNotes'),
    } })]),
    submitButton(t('memory.search'), ''),
  ], async ({ query }) => go({ q: query.trim() }), 'actions start');
  const kinds = picker('filter-kind', t('memory.kind'), [['', t('memory.allKinds')], ...KINDS.map((k) => [k, t(`memory.kind.${k}`)])],
    filters.kind, (kind) => go({ kind }));
  const key = (ns, thread) => JSON.stringify([ns, thread]);
  const threads = picker('filter-thread', t('memory.thread'), [['', t('memory.allThreads')], ...summaries.map((s) => [key(s.namespace, s.thread_id), threadLabel(s)])],
    filters.thread ? key(filters.ns, filters.thread) : '', (value) => {
      const [ns, thread] = value ? JSON.parse(value) : [];
      go({ ns, thread });
    });
  // Add note is the one primary action: in the head, or in the empty state when there is no note yet.
  const add = button(t('memory.add'), 'primary', addNoteDialog);
  // forget lets the author, and in a team workspace its owner, delete; nobody else sees Delete.
  const workspace = state.workspaces.find((w) => w.workspace_id === state.workspaceId);
  const owner = Boolean(workspace && workspace.kind === 'team' && workspace.role === 'owner');
  const deletable = (m) => owner || m.author_user_id === (state.me && state.me.user_id);
  const section = el('section', { className: 'card stack' });
  const filtered = Boolean(filters.q || filters.kind || filters.thread);
  section.append(memories.length ? table([
    { label: t('memory.text'), render: (m) => m.content || '' },
    { label: t('memory.kind'), render: (m) => t(`memory.kind.${m.kind}`) },
    { label: t('memory.thread'), render: threadLabel },
    { label: t('memory.tags'), render: (m) => tagText(m.tags) },
    { label: t('keys.created'), render: (m) => when(m.created_at) },
    { label: t('team.actions'), render: (m) => (deletable(m) ? deleteButton(m, section) : '') },
  ], memories) : emptyState(t(filtered ? 'memory.noMatch' : 'memory.empty'), filtered ? null : add, 'brain'));
  section.append(el('div', { className: 'actions start' }, [
    el('p', { className: 'muted', text: t('memory.showing', { n: memories.length, total }) }),
    memories.length < total && shown < MAX_LIMIT ? el('button', {
      text: t('memory.loadMore'), attrs: { type: 'button', id: 'load-more' }, on: { click: () => go({ n: shown + PAGE }) },
    }) : null,
  ]));
  const headAdd = memories.length || filtered ? add : null;
  panel.append(el('div', { className: 'screen-head' }, [search, el('div', { className: 'actions start' }, [kinds, threads, headAdd])]), section);
}

async function investigationsPanel(panel) {
  const cursor = hashQuery().get('cursor') || undefined;
  const { investigations: items, next_cursor: next } = await callTool('list_investigations', { limit: PAGE, cursor });
  for (const i of items) titles.set(i.id, i.title);
  panel.append(el('p', { className: 'note', text: t('memory.readOnly') }));
  if (!items.length && !cursor) {
    // Agents write investigations, so the one action is connecting one: an access key.
    const connect = el('a', { text: t('memory.connectAgent'), className: 'button', attrs: { href: inWorkspace('keys') } });
    return void panel.append(emptyState(t('memory.noInvestigations'), connect, 'brain'));
  }
  const link = (text, rest, params) => el('a', { text, attrs: { href: inWorkspace(rest, params) } });
  panel.append(el('section', { className: 'card stack' }, [table([
    { label: t('memory.investigations'), render: (i) => link(i.title || i.id, `memory/investigations/${encodeURIComponent(i.id)}`) },
    { label: t('memory.findings'), render: (i) => i.finding_count },
    { label: t('memory.ruledOut'), render: (i) => i.ruled_out_count },
    { label: t('memory.sources'), render: (i) => i.provenance_count },
  ], items)]));
  if (cursor || next) {
    panel.append(el('div', { className: 'actions start' }, [
      cursor ? link(t('memory.firstPage'), 'memory/investigations') : null,
      next ? link(t('memory.nextPage'), 'memory/investigations', { cursor: next }) : null,
    ]));
  }
  return undefined;
}

// One source under a claim: stance tag, title (or reference), location and the quote.
function evidence(row) {
  const name = row.source_title || row.source_ref || t('memory.unknownSource');
  const where = tagText(row.locator);
  return el('li', { className: 'stack' }, [
    el('p', {}, [
      el('span', { text: t(`memory.stance.${row.stance}`), className: 'badge' }), ` ${name}`,
      row.source_title && row.source_ref ? el('span', { text: ` · ${row.source_ref}`, className: 'muted' }) : null,
      where ? el('span', { text: ` · ${t('memory.locator', { where })}`, className: 'muted' }) : null,
    ]),
    row.redacted ? el('p', { text: t('memory.quoteRedacted'), className: 'muted' }) : null,
    row.quote ? el('blockquote', { text: row.quote }) : null,
  ]);
}

// Each source goes to the claim with the same text (claim_id's normalization), else to Other sources:
// a substring match would put the source of "unsafe" under "safe". agents_debate's summary leads with
// "[A1 agreed] Lin (support): " and its source names the bare claim, so the text after that prefix counts too.
// Bounded and anchored on the stances publish writes: a seat name may hold ':', and no input backtracks long.
const LABEL = /^\s*\[[^\]\n]{1,80}\]\s.{1,120}? \((?:support|oppose|neutral)\):\s/;
function assignSources(claims, rows) {
  const byClaim = new Map(claims.map((c) => [c, []]));
  const keys = claims.map((c) => [c, norm(c), norm(String(c || '').replace(LABEL, ''))]);
  const other = new Map();
  for (const row of rows) {
    const want = norm(row.claim);
    const hit = keys.find(([, plain, bare]) => plain === want || bare === want);
    if (hit !== undefined) byClaim.get(hit[0]).push(row);
    else other.set(row.claim, [...(other.get(row.claim) || []), row]);
  }
  return { byClaim, other };
}

const block = (title, items) => [el('h3', { text: title }), items.length ? el('ul', { className: 'stack' }, items) : emptyState()];

// Opened by its address, the title is not known yet, and only list_investigations returns it.
// shortcut: reads at most 5 pages of 200 (the 1000 most recently active); give that tool an id filter if more.
async function lookUpTitle(id) {
  let cursor;
  for (let page = 0; page < 5 && !titles.has(id); page += 1) {
    const { investigations, next_cursor: next } = await callTool('list_investigations', { limit: MAX_LIMIT, cursor });
    for (const i of investigations) titles.set(i.id, i.title);
    if (!next) return;
    cursor = next;
  }
}

async function investigationDetail(panel, id) {
  const [recall, { ruled_out: ruledOut, next_cursor: moreRuledOut }, provenance] = await Promise.all([
    callTool('recall_investigation', { investigation_id: id, budget_chars: EVIDENCE_BUDGET, with_items: true }),
    callTool('list_ruled_out', { investigation_id: id, limit: MAX_LIMIT }),
    callTool('get_provenance', { investigation_id: id }), // no claim: every source of the investigation
    titles.has(id) ? null : lookUpTitle(id),
  ]);
  const { what_matters_now: now, still_open: open, decided, overflow } = recall.items;
  const findings = decided.filter((f) => f.kind === 'finding');
  const { byClaim, other } = assignSources([...now, ...open, ...findings].map((f) => f.summary), provenance.provenance);
  // Words come from the codes in recall.items, in the reader's language (I18N-10).
  const claim = (f, extra) => el('li', { className: 'stack' }, [
    el('p', {}, [f.summary, ...extra]),
    byClaim.get(f.summary).length ? el('ul', {}, byClaim.get(f.summary).map(evidence)) : null,
  ]);
  const badge = (key) => el('span', { text: ` ${t(key)}`, className: 'badge' });
  const dropped = Object.values((recall.budget && recall.budget.dropped) || {}).reduce((a, b) => a + b, 0);
  // recall reads at most its fetch limit per table; a full fetch may have left older rows out.
  const fetched = (recall.budget && recall.budget.fetch) || {};
  const capped = Boolean(moreRuledOut) || ['findings', 'ruled_out'].some((k) => fetched[k] && fetched[k].returned >= fetched[k].limit);
  const otherItems = [...other].map(([text, rows]) => el('li', { className: 'stack' }, [el('p', { text }), el('ul', {}, rows.map(evidence))]));
  panel.append(el('section', { className: 'card stack' }, [
    el('a', { text: t('memory.backToList'), attrs: { href: inWorkspace('memory/investigations') } }),
    el('h2', { text: titles.get(id) || id, attrs: { id: 'investigation-title', tabindex: -1, 'data-autofocus': true } }),
    dropped ? el('p', { className: 'note', text: t('memory.notShown', { n: dropped }) }) : null,
    provenance.truncated ? el('p', { className: 'note', text: t('memory.sourcesTruncated') }) : null,
    capped ? el('p', { className: 'note', text: t('memory.newestOnly') }) : null,
    ...block(t('memory.whatMattersNow'), [
      ...now.map((f) => claim(f, (f.tags || []).map((tag) => badge(`memory.tag.${tag}`)))),
      ...(overflow ? [el('li', { text: t('memory.overflow', { n: overflow }), className: 'muted' })] : []),
    ]),
    ...block(t('memory.stillOpen'), open.map((f) => claim(f, f.gap ? [el('span', { text: ` ${t(`memory.gap.${f.gap}`)}`, className: 'muted' })] : []))),
    ...block(t('memory.decided'), findings.map((f) => claim(f, []))),
    ...block(t('memory.ruledOut'), ruledOut.map((r) => el('li', {
      text: `${r.reason ? `${r.direction}: ${r.reason}` : r.direction} (${when(r.created_at, false)})`,
    }))),
    ...block(t('memory.reasons'), recall.why ? [el('li', { text: recall.why })] : []),
    ...(otherItems.length ? block(t('memory.otherSources'), otherItems) : []),
  ]));
}

export async function render(main, [, tab, rawId]) {
  const id = rawId && decode(rawId);
  if (id === null) return navigate('#/workspaces');
  setTitle('memory.title');
  const current = tab === 'investigations' ? 'investigations' : 'notes';
  // Plain links (MUI-10): Tab reaches each one, and focus returns to it by id after the swap.
  const tabs = ['notes', 'investigations'].map((name) => el('a', {
    text: t(`memory.${name}`),
    attrs: { id: `tab-${name}`, href: inWorkspace(`memory/${name}`), 'aria-current': current === name ? 'page' : null },
  }));
  const panel = el('div', { attrs: { role: 'region', 'aria-labelledby': `tab-${current}` } });
  main.append(
    el('div', { className: 'screen-head' }, [
      el('h2', { text: t('memory.title') }),
      // Notes and the list reload every 20 s (app.js), an opened investigation does not; this says when it loaded.
      el('p', { className: 'muted', text: t('memory.updated', { time: new Date().toLocaleTimeString(currentLanguage() === 'zh' ? 'zh-CN' : 'en-GB') }) }),
    ]),
    el('nav', { className: 'tabs', attrs: { 'aria-label': t('memory.title') } }, tabs),
    panel,
  );
  if (current === 'notes') await notesPanel(panel);
  else if (id) await investigationDetail(panel, id);
  else await investigationsPanel(panel);
}
