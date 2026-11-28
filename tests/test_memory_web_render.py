"""Workbench boot and router under node, with a minimal DOM stub (no browser)."""

from _web_render_support import PRELUDE, WALK, _run, _screen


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


def test_key_sign_in_gets_no_create_or_rotate():  # NEW-015, ruling F13
    got = _run(
        WALK
        + """
state.credential = 'k'; state.me = { user_id: 'u1', auth_method: 'key' }; location.hash = '#/keys';
globalThis.fetch = async () => reply(200, { keys: [{ key_id: 'k1', label: 'cli' }] });
await render();
const buttons = texts(document.getElementById('view'), 'button');
state.me = { user_id: 'u1', auth_method: 'session' };
await render();
console.log(JSON.stringify({ key: buttons, session: texts(document.getElementById('view'), 'button') }));
"""
    )
    assert (
        "keys.create" not in got["key"]
        and "keys.rotate" not in got["key"]
        and "keys.revoke" in got["key"]
    )
    assert {"keys.create", "keys.rotate"} <= set(got["session"])


def test_session_required_is_not_lost_access():  # a 403 SESSION_REQUIRED keeps the user on the screen
    got = _run(
        WALK
        + """
state.credential = 'k'; state.me = { user_id: 'u1' }; location.hash = '#/keys';
globalThis.fetch = async () => reply(403, { error: { code: 'SESSION_REQUIRED', message: 'm' } });
await render();
console.log(JSON.stringify({ hash: location.hash, alert: texts(document.getElementById('view'), 'p') }));
"""
    )
    assert got["hash"] == "#/keys" and got["alert"]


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
    assert member["calls"][0] == [
        "recall_memory",
        {
            "namespace": "agent",
            "thread_id": "t1",
            "kind": "fact",
            "limit": 20,
            "workspace_id": "team_a",
        },
    ]
    assert (
        "Showing 2 of 45" in member["text"]
        and "agent / t1" in member["text"]
        and "topic: pricing" in member["text"]
    )
    assert (
        member["buttons"].count("Delete…") == 1 and "Load more" in member["buttons"]
    )  # only the member's own note
    assert got["owner"].count("Delete…") == 2  # a team owner may forget any note
    assert got["ownerCall"] == [
        "recall_memory",
        {"all_threads": True, "limit": 40, "workspace_id": "team_a"},
    ]


def test_investigation_shows_blocks_sources_quotes_and_stance_in_both_languages():
    got = _screen("""
const out = {};
for (const lang of ['en', 'zh']) {
  await setLanguage(lang);
  await show('#/w/team_a/memory/investigations/inv1');
  out[lang] = { text: view().textContent, h3: texts(view(), 'h3'), quotes: texts(view(), 'blockquote'),
    calls: [...calls] };
}
console.log(JSON.stringify(out));
""")
    en, zh = got["en"], got["zh"]
    assert en["h3"] == [
        "What matters now",
        "Still open",
        "Decided",
        "Ruled out",
        "Summary of reasons",
        "Other sources",
    ]
    assert zh["h3"][:2] == ["当前重点", "尚未解决"]
    assert en["quotes"] == ["flat prices"]  # under its claim, matched case-insensitively
    for needle in (
        "Contradicts Q3 report · q3.pdf · at page: 4",
        "Contested",
        "No source recorded yet",
        "Free tier: too costly",
        "3 items not shown",
        "Quote removed",
        "unrelated claim",
    ):
        assert needle in en["text"], needle
    assert "反对 Q3 report" in zh["text"] and "3 项未显示" in zh["text"]
    calls = dict(en["calls"])
    assert calls["get_provenance"] == {
        "investigation_id": "inv1",
        "workspace_id": "team_a",
    }  # every claim at once
    assert (
        calls["recall_investigation"]["budget_chars"] >= 1000000
    )  # NEW-058: nothing dropped for size
    assert (
        calls["recall_investigation"]["with_items"] is True
    )  # NEW-067: agents get no items unless they ask


def test_an_investigation_opened_by_its_address_shows_its_title():
    # Only list_investigations returns titles: page it until the id turns up, once.
    got = _screen("""
TOOLS.list_investigations = ({ cursor }) => (cursor
  ? { investigations: [{ id: 'inv9', title: 'Deep one' }], next_cursor: null }
  : { investigations: [{ id: 'inv1', title: 'Pricing' }], next_cursor: 'c2' });
const title = () => texts(view(), 'h2').at(-1);
await show('#/w/team_a/memory/investigations/inv9');
const deep = { title: title(), lists: calls.filter(([n]) => n === 'list_investigations').map(([, a]) => a) };
await show('#/w/team_a/memory/investigations/inv9');
const again = calls.filter(([n]) => n === 'list_investigations').length;
await show('#/w/team_a/memory/investigations/gone');
console.log(JSON.stringify({ deep, again, gone: title() }));
""")
    assert got["deep"] == {
        "title": "Deep one",
        "lists": [
            {"limit": 200, "workspace_id": "team_a"},
            {"limit": 200, "cursor": "c2", "workspace_id": "team_a"},
        ],
    }
    assert got["again"] == 0  # known now
    assert got["gone"] == "gone"  # not found: the id, as before


def test_a_source_goes_only_under_its_own_claim_and_capped_lists_say_so():
    # 安全 (safe) is inside 不安全 (unsafe): the contradicting source must not land under 安全.
    got = _screen("""
await setLanguage('en');
TOOLS.recall_investigation = () => ({ why: '', budget: { dropped: {}, fetch: { findings: { limit: 70, returned: 3 },
  ruled_out: { limit: 70, returned: 1 } } }, items: { what_matters_now: [], still_open: [], overflow: 0,
  decided: [{ summary: '安全', kind: 'finding' }] } });
TOOLS.get_provenance = () => ({ truncated: false, provenance: [{ claim: '不安全', stance: 'contradict',
  source_ref: 'r.md', quote: 'leaks' }] });
await show('#/w/team_a/memory/investigations/inv1');
const after = (title) => {  // the text of the list that follows the block's heading
  const find = (n) => (n.kids || []).find((k) => k.tag === 'h3' && k.textContent === title)
    ? n : (n.kids || []).map(find).find(Boolean);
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


def test_a_debate_source_goes_under_its_labelled_claim():
    # agents_debate publishes the bare claim; the finding summary carries "[A1 agreed] Lin (support): ".
    got = _screen("""
await setLanguage('en');
TOOLS.recall_investigation = () => ({ why: '', budget: { dropped: {} }, items: { what_matters_now: [],
  still_open: [], overflow: 0, decided: [{ summary: '[A1 agreed] Lin (support): Cost:  rises', kind: 'finding' }] } });
TOOLS.get_provenance = () => ({ truncated: false, provenance: [{ claim: 'cost: rises', stance: 'support',
  source_ref: 'r.md', quote: 'up 4%' }] });
await show('#/w/team_a/memory/investigations/inv1');
console.log(JSON.stringify({ h3: texts(view(), 'h3'), quotes: texts(view(), 'blockquote') }));
""")
    assert got["quotes"] == ["up 4%"]
    assert "Other sources" not in got["h3"]


def test_address_holds_workspace_and_the_bare_routes_redirect():
    got = _screen("""
state.workspaceId = 'u1';
await show('#/memory'); await settle();
const redirected = location.hash;
await show('#/w/team_a/memory/investigations?cursor=c2');
const listed = { ws: state.workspaceId, call: calls[0], links: [] };
const walk = (n) => {
  if (n.tag === 'a') listed.links.push(n.attrs.href);
  (n.kids || []).forEach((k) => k.kids && walk(k));
};
walk(view());
console.log(JSON.stringify({ redirected, listed }));
""")
    assert got["redirected"] == "#/w/u1/memory"
    assert got["listed"]["ws"] == "team_a"
    assert got["listed"]["call"] == [
        "list_investigations",
        {"limit": 20, "cursor": "c2", "workspace_id": "team_a"},
    ]
    assert "#/w/team_a/memory/investigations/inv1" in got["listed"]["links"]
    assert "#/w/team_a/memory/investigations" in got["listed"]["links"]  # first page
    assert "#/w/team_a/memory/investigations?cursor=c2" in got["listed"]["links"]


def test_memory_screen_refreshes_and_says_when():
    tick = PRELUDE.replace(
        "globalThis.setInterval = () => 0;",
        "globalThis.setInterval = (fn) => { globalThis.tick = fn; return 0; };",
    )
    got = _screen(
        """
await setLanguage('en');
await show('#/w/team_a/memory/notes');
calls.length = 0;
globalThis.tick(); await settle();
console.log(JSON.stringify({ refreshed: calls.map(([name]) => name), updated: texts(view(),
  'p').filter((p) => p.startsWith('Updated ')) }));
""",
        prelude=tick,
    )
    assert "recall_memory" in got["refreshed"] and len(got["updated"]) == 1


def test_an_opened_investigation_is_not_reloaded():
    # Each load reruns recall_investigation, a model call when one is configured.
    tick = PRELUDE.replace(
        "globalThis.setInterval = () => 0;",
        "globalThis.setInterval = (fn) => { globalThis.tick = fn; return 0; };",
    )
    got = _screen(
        """
await setLanguage('en');
await show('#/w/team_a/memory/investigations/inv1');
calls.length = 0;
globalThis.tick(); await settle();
console.log(JSON.stringify(calls.map(([name]) => name)));
""",
        prelude=tick,
    )
    assert got == []


def test_annotations_read_dataset_and_document_from_the_address_and_the_app_bar_has_the_switcher():
    got = _screen("""
state.documents = true;
state.workspaces[1].datasets = [{ dataset_id: 'd1', name: 'Specs' }];
TOOLS.list_documents = () => ({ documents: [{ document_id: 'doc1', name: 'a.txt' }, { document_id: 'doc2',
  name: 'b.txt' }] });
TOOLS.list_annotations = () => ({ annotations: [] });
await show('#/w/team_a/annotations?dataset=d1&document=doc2');
const switcher = document.getElementById('workspace');
console.log(JSON.stringify({ calls, hidden: switcher.hidden, options: switcher.kids.map((o) => o.attrs.value),
  chosen: switcher.value, combos: view().count('select') }));
""")
    assert got["calls"] == [
        ["list_documents", {"limit": 100, "dataset_id": "d1", "workspace_id": "team_a"}],
        [
            "list_annotations",
            {"document_id": "doc2", "limit": 50, "dataset_id": "d1", "workspace_id": "team_a"},
        ],
    ]
    assert (got["hidden"], got["options"], got["chosen"]) == (False, ["u1", "team_a"], "team_a")
    assert (
        got["combos"] == 2
    )  # dataset and document; the workspace switcher lives in the app bar only


def test_a_seat_name_with_a_colon_still_finds_its_claim():
    got = _screen("""
await setLanguage('en');
TOOLS.recall_investigation = () => ({ why: '', budget: { dropped: {} }, items: { what_matters_now: [],
  still_open: [], overflow: 0,
  decided: [{ summary: '[A1 agreed] Dr: Lin (oppose): Cost: rises', kind: 'finding' }] } });
TOOLS.get_provenance = () => ({ truncated: false, provenance: [{ claim: 'Cost: rises', stance: 'support',
  source_ref: 'r.md', quote: 'up 4%' }] });
await show('#/w/team_a/memory/investigations/inv1');
console.log(JSON.stringify({ h3: texts(view(), 'h3'), quotes: texts(view(), 'blockquote') }));
""")
    assert got["quotes"] == ["up 4%"]
    assert "Other sources" not in got["h3"]


def test_a_hostile_summary_does_not_stall_the_evidence_view():
    # 16k characters that made the old label pattern backtrack quadratically, once per source.
    got = _screen("""
await setLanguage('en');
const hostile = '[x] ' + '('.repeat(16000);
TOOLS.recall_investigation = () => ({ why: '', budget: { dropped: {} }, items: { what_matters_now: [],
  still_open: [], overflow: 0, decided: [{ summary: hostile, kind: 'finding' }] } });
TOOLS.get_provenance = () => ({ truncated: false, provenance: ['a', 'b', 'c'].map((claim) => ({ claim,
  stance: 'support', source_ref: 'r.md', quote: null })) });
const started = performance.now();
await show('#/w/team_a/memory/investigations/inv1');
console.log(JSON.stringify({ ms: performance.now() - started, h3: texts(view(), 'h3') }));
""")
    assert "Other sources" in got["h3"]
    assert got["ms"] < 200, got["ms"]
