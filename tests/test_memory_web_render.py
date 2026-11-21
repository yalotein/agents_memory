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
  get textContent() { return this._text ?? this.kids.map((k) => k.textContent).join(''); }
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


def _run(body: str):
    node = shutil.which("node") or pytest.fail("node is required")
    out = subprocess.run([node, "--input-type=module", "-e", PRELUDE + body], cwd=WEB,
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
