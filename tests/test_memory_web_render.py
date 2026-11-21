"""Workbench boot and router under node, with a minimal DOM stub (no browser)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).parents[1] / "extensions" / "memory" / "web"

# Just enough DOM for app.js to boot and for screens to build nodes. The browser
# language is English; the /am/v1/keys reply waits until the script releases it.
PRELUDE = """
class Node {
  constructor(tag) { Object.assign(this, { tag, kids: [], attrs: {}, dataset: {}, className: '', hidden: false }); }
  get textContent() { return this._text ?? this.kids.map((k) => (typeof k === 'string' ? k : k.textContent)).join(''); }
  set textContent(v) { this._text = v; this.kids = []; }
  append(...c) { this.kids.push(...c); }
  prepend(...c) { this.kids.unshift(...c); }
  replaceChildren(...c) { this._text = undefined; this.kids = [...c]; }
  setAttribute(k, v) { this.attrs[k] = v; }
  getAttribute(k) { return this.attrs[k] ?? null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener() {}
  querySelector() { return new Node('stub'); }
  querySelectorAll() { return []; }
  count(tag) { return (this.tag === tag ? 1 : 0) + this.kids.reduce((n, k) => n + (k.count ? k.count(tag) : 0), 0); }
}
const ids = {};
globalThis.document = {
  createElement: (tag) => new Node(tag), getElementById: (id) => (ids[id] ||= new Node(id)),
  documentElement: new Node('html'), cookie: '', hidden: false, activeElement: null,
  addEventListener() {}, dispatchEvent() {}, querySelector: () => null, querySelectorAll: () => [],
};
globalThis.window = { addEventListener() {} };
globalThis.localStorage = { getItem: () => null, setItem() {} };
Object.defineProperty(globalThis, 'navigator', { value: { language: 'en-US' } });
globalThis.matchMedia = () => ({ matches: false, addEventListener() {} });
globalThis.location = { hash: '' };
globalThis.setInterval = () => 0;
const sent = [];
const waiting = [];
const reply = (status, body) => ({ ok: status < 300, status, json: async () => body });
globalThis.fetch = (path, init = {}) => {
  sent.push({ path, language: (init.headers || {})['Accept-Language'] || null });
  if (path.startsWith('/am/v1/keys')) return new Promise((resolve) => waiting.push(() => resolve(reply(200, { keys: [] }))));
  if (path === '/ready') return Promise.resolve(reply(200, { mode: 'memory_only' }));
  if (path === '/am/v1/me') return Promise.resolve(reply(200, { user_id: 'u1' }));
  return Promise.resolve(reply(404, {}));
};
const settle = () => new Promise((r) => setTimeout(r, 20));
const { render } = await import('./app.js');
const { api, state } = await import('./api.js');
const { setLanguage } = await import('./i18n.js');
await settle();
"""


def _run(body: str, prelude: str = PRELUDE):
    node = shutil.which("node") or pytest.fail("node is required")
    out = subprocess.run([node, "--input-type=module", "-e", prelude + body], cwd=WEB,
                         check=True, capture_output=True, text=True)
    return json.loads(out.stdout)


def test_two_overlapping_renders_leave_one_copy():
    # Render 1 is waiting on its data when render 2 starts; the old router let both write into the view.
    got = _run("""
state.credential = 'k'; location.hash = '#/keys';
const first = render(); await settle();
const second = render(); await settle();
waiting[1](); await second; waiting[0](); await first;
const view = document.getElementById('view');
console.log(JSON.stringify({ children: view.kids.length, headings: view.count('h1') }));
""")
    assert got == {"children": 1, "headings": 1}


def test_language_picked_in_the_workbench_beats_the_browser_header():
    got = _run("""
await setLanguage('zh');
await api('/am/v1/me');
console.log(JSON.stringify(sent.filter((s) => s.path === '/am/v1/me').map((s) => s.language)));
""")
    assert got == ["zh"]


def test_saved_account_language_applies_without_a_local_choice_and_the_switch_saves_it():  # NEW-059
    got = _run("""
const { currentLanguage } = await import('./i18n.js');
const { loadAccount, saveLanguage } = await import('./api.js');
const patched = [];
globalThis.fetch = async (path, init = {}) => {
  if (path === '/am/v1/me' && init.method === 'PATCH') { patched.push(JSON.parse(init.body)); return reply(200, {}); }
  if (path === '/am/v1/me') return reply(200, { user_id: 'u1', language: 'zh' });
  if (path === '/am/v1/workspaces') return reply(200, { workspaces: [] });
  return reply(404, {});
};
await loadAccount();
const fresh = currentLanguage();
await setLanguage('en');
let stored = 'en';
localStorage.getItem = () => stored;  // this browser now holds its own choice
await loadAccount();
const local = currentLanguage();
await saveLanguage('en');
console.log(JSON.stringify({ fresh, local, patched, saved: state.me.language }));
""")
    assert got == {"fresh": "zh", "local": "en", "patched": [{"language": "en"}], "saved": "en"}


WALK = """
globalThis.Node = Node; Node.prototype.remove = function remove() {};  // ui.table and showAlert need both
const texts = (n, tag) => [...(n.tag === tag ? [n.textContent] : []), ...(n.kids || []).flatMap((k) => texts(k, tag))];
"""


def test_key_sign_in_gets_no_create_or_rotate():  # NEW-015, ruling F13
    got = _run(WALK + """
state.credential = 'k'; state.me = { user_id: 'u1', auth_method: 'key' }; location.hash = '#/keys';
globalThis.fetch = async () => reply(200, { keys: [{ key_id: 'k1', label: 'cli' }] });
await render();
const buttons = texts(document.getElementById('view'), 'button');
state.me = { user_id: 'u1', auth_method: 'session' };
await render();
console.log(JSON.stringify({ key: buttons, session: texts(document.getElementById('view'), 'button') }));
""")
    assert "keys.create" not in got["key"] and "keys.rotate" not in got["key"] and "keys.revoke" in got["key"]
    assert {"keys.create", "keys.rotate"} <= set(got["session"])


def test_session_required_is_not_lost_access():  # a 403 SESSION_REQUIRED keeps the user on the screen
    got = _run(WALK + """
state.credential = 'k'; state.me = { user_id: 'u1' }; location.hash = '#/keys';
globalThis.fetch = async () => reply(403, { error: { code: 'SESSION_REQUIRED', message: 'm' } });
await render();
console.log(JSON.stringify({ hash: location.hash, alert: texts(document.getElementById('view'), 'p') }));
""")
    assert got["hash"] == "#/keys" and got["alert"]


# Row 8.5 (RC-48): the Memory screen. Tools answer from TOOLS; the locales are the real files.
SCREEN = WALK + """
const LOCALES = %s;
const calls = [];
const TOOLS = {
  recall_memory: () => ({ total: 45, memories: [
    { memory_id: 'm1', content: 'mine', kind: 'fact', namespace: 'agent', thread_id: 't1', tags: { topic: 'pricing' }, author_user_id: 'u1' },
    { memory_id: 'm2', content: 'theirs', kind: 'fact', namespace: 'agent', thread_id: 't1', tags: {}, author_user_id: 'u2' }] }),
  list_memory_threads: () => ({ summaries: [{ namespace: 'agent', thread_id: 't1' }], next_cursor: null }),
  list_investigations: () => ({ investigations: [{ id: 'inv1', title: 'Pricing' }], next_cursor: 'c2' }),
  recall_investigation: () => ({ why: 'reasons', budget: { dropped: { decided: 1, items: 2 } }, items: {
    what_matters_now: [{ summary: 'Price rises', tags: ['contested'] }],
    still_open: [{ summary: 'Churn grows', gap: 'no_provenance' }],
    decided: [{ summary: 'Market is small', kind: 'finding' }, { summary: 'old door', kind: 'ruled_out' }], overflow: 0 } }),
  list_ruled_out: () => ({ ruled_out: [{ direction: 'Free tier', reason: 'too costly', created_at: '2026-11-01T00:00:00Z' }] }),
  get_provenance: () => ({ claim_id: null, truncated: false, provenance: [
    { claim: 'price rises', stance: 'contradict', source_title: 'Q3 report', source_ref: 'q3.pdf', locator: { page: 4 }, quote: 'flat prices', redacted: false },
    { claim: 'unrelated claim', stance: 'support', source_ref: 'memo.md', quote: null, redacted: true }] }),
};
globalThis.fetch = async (path, init = {}) => {
  if (path.startsWith('/workbench/locales/')) return reply(200, LOCALES[path.slice(19, 21)]);
  if (!path.startsWith('/am/v1/tools/')) return reply(404, {});
  const name = path.slice(13);
  calls.push([name, JSON.parse(init.body)]);
  return reply(200, TOOLS[name]());
};
location.replace = (hash) => { location.hash = hash; };
state.credential = 'k'; state.me = { user_id: 'u1' };
state.workspaces = [{ workspace_id: 'u1', kind: 'personal', role: 'owner' }, { workspace_id: 'team_a', kind: 'team', role: 'member', name: 'A' }];
const view = () => document.getElementById('view');
const show = async (hash) => { calls.length = 0; location.hash = hash; await render(); };
"""


def _screen(body: str, prelude: str = PRELUDE):
    locales = {lang: json.loads((WEB / "locales" / f"{lang}.json").read_text()) for lang in ("en", "zh")}
    return _run(SCREEN % json.dumps(locales) + body, prelude)


def test_notes_show_count_thread_tags_filters_and_delete_only_where_allowed():
    got = _screen("""
await setLanguage('en');
await show('#/w/team_a/memory/notes?kind=fact&ns=agent&thread=t1');
const member = { calls: [...calls], text: view().textContent, buttons: texts(view(), 'button') };
state.workspaces[1].role = 'owner';
await show('#/w/team_a/memory/notes?n=40');
console.log(JSON.stringify({ member, owner: texts(view(), 'button'), ownerCall: calls[0] }));
""")
    member = got["member"]
    assert member["calls"][0] == ["recall_memory", {"namespace": "agent", "thread_id": "t1", "kind": "fact",
                                                    "limit": 20, "workspace_id": "team_a"}]
    assert "Showing 2 of 45" in member["text"] and "agent / t1" in member["text"] and "topic: pricing" in member["text"]
    assert member["buttons"].count("Delete…") == 1 and "Load more" in member["buttons"]  # only the member's own note
    assert got["owner"].count("Delete…") == 2  # a team owner may forget any note
    assert got["ownerCall"] == ["recall_memory", {"all_threads": True, "limit": 40, "workspace_id": "team_a"}]


def test_investigation_shows_blocks_sources_quotes_and_stance_in_both_languages():
    got = _screen("""
const out = {};
for (const lang of ['en', 'zh']) {
  await setLanguage(lang);
  await show('#/w/team_a/memory/investigations/inv1');
  out[lang] = { text: view().textContent, h3: texts(view(), 'h3'), quotes: texts(view(), 'blockquote'), calls: [...calls] };
}
console.log(JSON.stringify(out));
""")
    en, zh = got["en"], got["zh"]
    assert en["h3"] == ["What matters now", "Still open", "Decided", "Ruled out", "Summary of reasons", "Other sources"]
    assert zh["h3"][:2] == ["当前重点", "尚未解决"]
    assert en["quotes"] == ["flat prices"]  # under its claim, matched case-insensitively
    for needle in ("Contradicts Q3 report · q3.pdf · at page: 4", "Contested", "No source recorded yet",
                   "Free tier: too costly", "3 items not shown", "Quote removed", "unrelated claim"):
        assert needle in en["text"], needle
    assert "反对 Q3 report" in zh["text"] and "3 项未显示" in zh["text"]
    calls = dict(en["calls"])
    assert calls["get_provenance"] == {"investigation_id": "inv1", "workspace_id": "team_a"}  # every claim at once
    assert calls["recall_investigation"]["budget_chars"] >= 1000000  # NEW-058: nothing dropped for size
    assert calls["recall_investigation"]["with_items"] is True  # NEW-067: agents get no items unless they ask


def test_a_source_goes_only_under_its_own_claim_and_capped_lists_say_so():
    # 安全 (safe) is inside 不安全 (unsafe): the contradicting source must not land under 安全.
    got = _screen("""
await setLanguage('en');
TOOLS.recall_investigation = () => ({ why: '', budget: { dropped: {}, fetch: { findings: { limit: 70, returned: 3 },
  ruled_out: { limit: 70, returned: 1 } } }, items: { what_matters_now: [], still_open: [], overflow: 0,
  decided: [{ summary: '安全', kind: 'finding' }] } });
TOOLS.get_provenance = () => ({ truncated: false, provenance: [{ claim: '不安全', stance: 'contradict', source_ref: 'r.md', quote: 'leaks' }] });
await show('#/w/team_a/memory/investigations/inv1');
const after = (title) => {  // the text of the list that follows the block's heading
  const find = (n) => (n.kids || []).find((k) => k.tag === 'h3' && k.textContent === title) ? n : (n.kids || []).map(find).find(Boolean);
  const kids = find(view()).kids;
  return kids[kids.findIndex((k) => k.tag === 'h3' && k.textContent === title) + 1].textContent;
};
const first = { decided: after('Decided'), other: after('Other sources'), text: view().textContent };
TOOLS.list_ruled_out = () => ({ ruled_out: [], next_cursor: 'c2' });
await show('#/w/team_a/memory/investigations/inv1');
console.log(JSON.stringify({ ...first, capped: view().textContent }));
""")
    assert "leaks" not in got["decided"] and "leaks" in got["other"]
    assert "Only the newest" not in got["text"] and "Only the newest" in got["capped"]


def test_address_holds_workspace_and_the_bare_routes_redirect():
    got = _screen("""
state.workspaceId = 'u1';
await show('#/memory'); await settle();
const redirected = location.hash;
await show('#/w/team_a/memory/investigations?cursor=c2');
const listed = { ws: state.workspaceId, call: calls[0], links: [] };
const walk = (n) => { if (n.tag === 'a') listed.links.push(n.attrs.href); (n.kids || []).forEach((k) => k.kids && walk(k)); };
walk(view());
console.log(JSON.stringify({ redirected, listed }));
""")
    assert got["redirected"] == "#/w/u1/memory"
    assert got["listed"]["ws"] == "team_a"
    assert got["listed"]["call"] == ["list_investigations", {"limit": 20, "cursor": "c2", "workspace_id": "team_a"}]
    assert "#/w/team_a/memory/investigations/inv1" in got["listed"]["links"]
    assert "#/w/team_a/memory/investigations" in got["listed"]["links"]  # first page
    assert "#/w/team_a/memory/investigations?cursor=c2" in got["listed"]["links"]


def test_memory_screen_refreshes_and_says_when():
    tick = PRELUDE.replace("globalThis.setInterval = () => 0;", "globalThis.setInterval = (fn) => { globalThis.tick = fn; return 0; };")
    got = _screen("""
await setLanguage('en');
await show('#/w/team_a/memory/notes');
calls.length = 0;
globalThis.tick(); await settle();
console.log(JSON.stringify({ refreshed: calls.map(([name]) => name), updated: texts(view(), 'p').filter((p) => p.startsWith('Updated ')) }));
""", prelude=tick)
    assert "recall_memory" in got["refreshed"] and len(got["updated"]) == 1


def test_an_opened_investigation_is_not_reloaded():
    # Each load reruns recall_investigation, a model call when one is configured.
    tick = PRELUDE.replace("globalThis.setInterval = () => 0;", "globalThis.setInterval = (fn) => { globalThis.tick = fn; return 0; };")
    got = _screen("""
await setLanguage('en');
await show('#/w/team_a/memory/investigations/inv1');
calls.length = 0;
globalThis.tick(); await settle();
console.log(JSON.stringify(calls.map(([name]) => name)));
""", prelude=tick)
    assert got == []


def test_annotations_read_dataset_and_document_from_the_address_and_the_app_bar_has_the_switcher():
    got = _screen("""
state.documents = true;
state.workspaces[1].datasets = [{ dataset_id: 'd1', name: 'Specs' }];
TOOLS.list_documents = () => ({ documents: [{ document_id: 'doc1', name: 'a.txt' }, { document_id: 'doc2', name: 'b.txt' }] });
TOOLS.list_annotations = () => ({ annotations: [] });
await show('#/w/team_a/annotations?dataset=d1&document=doc2');
const switcher = document.getElementById('workspace');
console.log(JSON.stringify({ calls, hidden: switcher.hidden, options: switcher.kids.map((o) => o.attrs.value),
  chosen: switcher.value, combos: view().count('select') }));
""")
    assert got["calls"] == [["list_documents", {"limit": 100, "dataset_id": "d1", "workspace_id": "team_a"}],
                            ["list_annotations", {"document_id": "doc2", "limit": 50, "dataset_id": "d1",
                                                  "workspace_id": "team_a"}]]
    assert (got["hidden"], got["options"], got["chosen"]) == (False, ["u1", "team_a"], "team_a")
    assert got["combos"] == 2  # dataset and document; the workspace switcher lives in the app bar only
