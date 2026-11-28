"""Row 10.3 (RC-49): the restyled Workbench's behaviour, under node with a DOM stub."""

from _web_render_support import PRELUDE, WALK, _run, _screen


def test_a_new_key_dialog_closes_only_on_i_saved_it_and_its_lines_hold_no_key():  # MUI-09
    got = _run(
        WALK
        + """
const { showOnce, connectLines } = await import('./screens/keys.js');
location.origin = 'https://am.example.test';
let saved = 0;
const dialog = showOnce({ api_key: 'sk_am_throwaway_value', pinned_workspace_id: 'team_a' }, () => { saved += 1; });
const escape = dialog.fire('cancel');
dialog.close();  // a close forced past the cancel event
const forced = { open: dialog.open, shown: dialog.shown, saved };
const inputs = (n) => [...(n.tag === 'input' ? [n.attrs.value] : []),
  ...(n.kids || []).flatMap((k) => (k.kids ? inputs(k) : []))];
const find = (n, text) => (n.tag === 'button' && n.textContent === text
  ? n : (n.kids || []).map((k) => k.kids && find(k, text)).find(Boolean));
find(dialog, 'keys.saved').fire('click');
console.log(JSON.stringify({ escape: Boolean(escape.prevented), forced, open: dialog.open, saved,
  value: dialog.querySelector('input').value, lines: inputs(dialog).slice(1),
    personal: connectLines('https://x', null).cli }));
"""
    )
    assert got["escape"] and got["forced"] == {"open": True, "shown": 2, "saved": 0}
    assert (got["open"], got["saved"], got["value"]) == (False, 1, "")
    cli, mcp = got["lines"]
    assert (
        cli
        == "AGENTS_MEMORY_ORCHESTRATOR_URL=https://am.example.test am --workspace team_a workspaces list"
    )
    assert "https://am.example.test/am/v1/mcp/" in mcp and mcp.endswith(
        " --header 'Authorization: Bearer ${AGENTS_MEMORY_API_KEY}'"
    )
    assert "sk_am_" not in cli + mcp and "--workspace" not in got["personal"]


def test_navigation_and_language_wait_while_a_new_key_is_shown():  # MUI-09
    got = _run(
        WALK
        + """
state.credential = 'k'; state.me = { user_id: 'u1' }; location.hash = '#/keys';
globalThis.fetch = async () => reply(200, { keys: [] });
await render();
document.querySelector = (sel) => (sel === 'dialog.once[open]' ? {} : null);
sent.length = 0;
location.hash = '#/workspaces';
window.on.hashchange.forEach((fn) => fn());
document.on['am:languagechange'].forEach((fn) => fn());
await settle();
console.log(JSON.stringify({ hash: location.hash, replaced: history.replaced, calls: sent.length }));
"""
    )
    assert got == {"hash": "#/keys", "replaced": ["#/keys"], "calls": 0}


def test_workspace_home_redirects_and_its_tabs():  # MUI-08
    got = _screen("""
await setLanguage('en');
state.documents = true;
const homes = {};
for (const hash of ['#/w/team_a', '#/w/u1', '#/teams/team_a']) { await show(hash); homes[hash] = location.hash; }
await show('#/w/team_a/memory/notes');
const tabs = [];
const walk = (n) => { if (n.tag === 'a' && n.attrs.id?.startsWith('wtab-')) tabs.push([n.attrs.href,
  n.attrs['aria-current'] || null]); (n.kids || []).forEach((k) => k.kids && walk(k)); };
walk(view());
const team = [...tabs];
const head = { h1: texts(view(), 'h1'), tags: texts(view(), 'span').filter((x) => ['Team workspace',
  'Member'].includes(x)) };
tabs.length = 0; state.documents = false;
await show('#/w/u1/memory/notes'); walk(view());
console.log(JSON.stringify({ homes, head, team, personal: tabs }));
""")
    assert got["homes"] == {
        "#/w/team_a": "#/w/team_a/members",
        "#/w/u1": "#/w/u1/memory",
        "#/teams/team_a": "#/w/team_a/members",
    }
    assert got["head"] == {"h1": ["A"], "tags": ["Team workspace", "Member"]}
    assert got["team"] == [
        ["#/w/team_a/members", None],
        ["#/w/team_a/memory", "page"],
        ["#/w/team_a/documents", None],
        ["#/w/team_a/keys", None],
    ]
    assert [href for href, _ in got["personal"]] == [
        "#/w/u1/memory",
        "#/w/u1/keys",
    ]  # no members, no documents


def test_dates_follow_the_chosen_language():  # NEW-069 (all Workbench date/time sites), MUI-14
    got = _screen("""
process.env.TZ = 'UTC';
const answer = { '/am/v1/keys?limit=200': { keys: [{ key_id: 'k1', label: 'cli',
  created_at: '2026-11-21T15:02:00Z', expires_at: '2026-12-31T00:00:00Z' }] },
  '/am/v1/teams/team_a': { team_id: 'team_a', name: 'A', role: 'member', retention_days: 30 },
  '/am/v1/teams/team_a/members?limit=200': { members: [{ user_id: 'u1', role: 'member',
    added_at: '2026-11-21T15:02:00Z' }] } };
TOOLS.recall_memory = () => ({ total: 1, memories: [{ memory_id: 'm1', content: 'mine', kind: 'fact',
  namespace: 'agent', thread_id: 't1', tags: {}, author_user_id: 'u1', created_at: '2026-11-21T15:02:00Z' }] });
TOOLS.list_documents = () => ({ documents: [{ document_id: 'doc1', name: 'a.txt' }] });
TOOLS.list_annotations = () => ({ annotations: [{ annotation_id: 'a1', quote: 'q', body: 'b',
  visibility: 'team', author_user_id: 'u1', created_at: '2026-11-21T15:02:00Z' }] });
const tools = globalThis.fetch;
globalThis.fetch = async (path, init) => (answer[path] ? reply(200, answer[path]) : tools(path, init));
const timeLocales = [];
const origTime = Date.prototype.toLocaleTimeString;
Date.prototype.toLocaleTimeString = function toLocaleTimeString(loc, ...rest) {
  timeLocales.push(loc ?? null);
  return origTime.call(this, loc, ...rest);
};
const out = {};
for (const lang of ['en', 'zh']) {
  timeLocales.length = 0;
  await setLanguage(lang);
  await show('#/keys'); const keys = view().textContent;
  await show('#/w/team_a/members'); const team = view().textContent;
  await show('#/w/team_a/memory/notes'); const notes = view().textContent;
  await show('#/w/team_a/memory/investigations/inv1'); const inv = view().textContent;
  await show('#/w/team_a/annotations'); const annotations = view().textContent;
  out[lang] = { keys, team, notes, inv, annotations, timeLocales: [...timeLocales] };
}
console.log(JSON.stringify(out));
""")
    en, zh = got["en"], got["zh"]
    assert "21 Nov 2026, 15:02" in en["keys"] and "31 Dec 2026" in en["keys"]
    assert "21 Nov 2026" in en["team"]
    assert "21 Nov 2026, 15:02" in en["notes"] and "Updated " in en["notes"]
    assert "(1 Nov 2026)" in en["inv"]
    assert "21 Nov 2026, 15:02" in en["annotations"]
    assert en["timeLocales"] == ["en-GB", "en-GB"]
    assert "2026年11月21日 15:02" in zh["keys"] and "2026年12月31日" in zh["keys"]
    assert "2026年11月21日" in zh["team"]
    assert "2026年11月21日 15:02" in zh["notes"] and "更新于 " in zh["notes"]
    assert "(2026年11月1日)" in zh["inv"]
    assert "2026年11月21日 15:02" in zh["annotations"]
    assert zh["timeLocales"] == ["zh-CN", "zh-CN"]


def test_malformed_timestamp_does_not_hide_healthy_rows():
    got = _screen("""
process.env.TZ = 'UTC';
const answer = { '/am/v1/keys?limit=200': { keys: [
  { key_id: 'k1', label: 'good-key', created_at: '2026-11-21T15:02:00Z', expires_at: '2026-12-31T00:00:00Z' },
  { key_id: 'k2', label: 'bad-ts-key', created_at: 'not-a-date', expires_at: 'also-bad' },
] } };
const tools = globalThis.fetch;
globalThis.fetch = async (path, init) => (answer[path] ? reply(200, answer[path]) : tools(path, init));
await setLanguage('en');
await show('#/keys');
console.log(JSON.stringify({ text: view().textContent }));
""")
    text = got["text"]
    assert "good-key" in text and "21 Nov 2026, 15:02" in text and "31 Dec 2026" in text
    assert "bad-ts-key" in text and "not-a-date" in text and "also-bad" in text
    assert "unavailable" not in text.lower()


def test_one_toast_pattern_and_counts_take_a_plural():  # MUI-13, MUI-14
    got = _screen("""
await setLanguage('en');
const { toast } = await import('./ui.js');
const { t } = await import('./i18n.js');
const timers = [];
globalThis.setTimeout = (fn, ms) => { timers.push(ms); return 0; };
const ok = toast('Saved');
const bad = toast('Broke', 'error');
console.log(JSON.stringify({ ok: [ok.attrs.role, ok.textContent], bad: [bad.attrs.role, bad.textContent,
  bad.count('button')],
  timers, one: t('workspaces.members', { n: 1 }), many: t('workspaces.members', { n: 3 }) }));
""")
    assert got["ok"] == ["status", "Saved"] and got["bad"] == ["alert", "ErrorBroke", 1]
    assert got["timers"] == [5000]  # the error toast stays until closed
    assert (got["one"], got["many"]) == ("1 member", "3 members")


def test_refresh_waits_while_focus_sits_on_a_control_it_could_not_find_again():  # MUI-10
    tick = PRELUDE.replace(
        "globalThis.setInterval = () => 0;",
        "globalThis.setInterval = (fn) => { globalThis.tick = fn; return 0; };",
    )
    got = _screen(
        """
await show('#/w/team_a/memory/notes');
document.getElementById('view').contains = () => true;
const refreshed = async (focused) => {
  document.activeElement = focused; calls.length = 0; globalThis.tick(); await settle();
  return calls.length > 0;
};
const plain = Object.assign(new Node('button'), { id: '', closest: () => null });
const tab = Object.assign(new Node('a'), { id: 'tab-notes', closest: () => null });
console.log(JSON.stringify({ plain: await refreshed(plain), tab: await refreshed(tab) }));
""",
        prelude=tick,
    )
    assert got == {"plain": False, "tab": True}


def test_a_malformed_escape_in_the_address_goes_to_workspaces():  # a shared or hand-edited link
    got = _screen("""
const out = {};
for (const hash of ['#/w/%E0', '#/w/team_a/memory/investigations/%ZZ']) {
  await show(hash); await settle(); out[hash] = location.hash;
}
console.log(JSON.stringify(out));
""")
    assert got == dict.fromkeys(["#/w/%E0", "#/w/team_a/memory/investigations/%ZZ"], "#/workspaces")
