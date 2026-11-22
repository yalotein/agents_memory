"""Shared node harness for the Workbench render tests: a minimal DOM stub, no browser."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).parents[2] / "agents_memory" / "memory" / "web"

# Just enough DOM for app.js to boot and for screens to build nodes. The browser
# language is English; the /am/v1/keys reply waits until the script releases it.
PRELUDE = """
class Node {
  constructor(tag) {
    Object.assign(this, { tag, kids: [], attrs: {}, dataset: {}, className: '', hidden: false, on: {} });
    this.classList = { toggle() {}, remove() {} };
  }
  get textContent() { return this._text ?? this.kids.map((k) => (typeof k === 'string' ? k : k.textContent)).join(''); }
  set textContent(v) { this._text = v; this.kids = []; }
  append(...c) { this.kids.push(...c); }
  prepend(...c) { this.kids.unshift(...c); }
  replaceChildren(...c) { this._text = undefined; this.kids = [...c]; }
  setAttribute(k, v) { this.attrs[k] = v; }
  getAttribute(k) { return this.attrs[k] ?? null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(type, fn) { (this.on[type] ||= []).push(fn); }
  fire(type, event = {}) {
    for (const fn of this.on[type] || []) fn({ preventDefault() { event.prevented = true; }, ...event });
    return event;
  }
  contains() { return false; }
  focus() {}
  // A bare tag name finds the first such descendant; anything else answers a stub.
  querySelector(sel) {
    if (!/^[a-z0-9]+$/.test(sel)) return new Node('stub');
    for (const k of this.kids) if (k instanceof Node) {
      const hit = k.tag === sel ? k : k.querySelector(sel);
      if (hit) return hit;
    }
    return null;
  }
  showModal() { this.open = true; this.shown = (this.shown || 0) + 1; }
  close() { this.open = false; this.fire('close'); }
  querySelectorAll() { return []; }
  count(tag) { return (this.tag === tag ? 1 : 0) + this.kids.reduce((n, k) => n + (k.count ? k.count(tag) : 0), 0); }
}
const ids = {};
globalThis.document = {
  createElement: (tag) => new Node(tag), createElementNS: (ns, tag) => new Node(tag),
    getElementById: (id) => (ids[id] ||= new Node(id)),
  body: new Node('body'),
  documentElement: new Node('html'), cookie: '', hidden: false, activeElement: null,
  on: {}, addEventListener(type, fn) { (this.on[type] ||= []).push(fn); }, dispatchEvent() {},
  querySelector: () => null, querySelectorAll: () => [],
};
globalThis.window = { on: {}, addEventListener(type, fn) { (this.on[type] ||= []).push(fn); } };
globalThis.history = { replaced: [], replaceState(a, b, hash) { this.replaced.push(hash); location.hash = hash; } };
globalThis.localStorage = { getItem: () => null, setItem() {} };
Object.defineProperty(globalThis, 'navigator', { value: { language: 'en-US' } });
globalThis.matchMedia = () => ({ matches: false, addEventListener() {} });
globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' });
globalThis.location = { hash: '' };
globalThis.setInterval = () => 0;
const sent = [];
const waiting = [];
const reply = (status, body) => ({ ok: status < 300, status, json: async () => body });
globalThis.fetch = (path, init = {}) => {
  sent.push({ path, language: (init.headers || {})['Accept-Language'] || null });
  if (path.startsWith('/am/v1/keys')) return new Promise((resolve) => waiting.push(() => resolve(reply(200,
    { keys: [] }))));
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
    out = subprocess.run(
        [node, "--input-type=module", "-e", prelude + body],
        cwd=WEB,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(out.stdout)


WALK = """
globalThis.Node = Node; Node.prototype.remove = function remove() {};  // ui.table and showAlert need both
const texts = (n, tag) => [...(n.tag === tag ? [n.textContent] : []), ...(n.kids || []).flatMap((k) => texts(k, tag))];
"""


# Row 8.5 (RC-48): the Memory screen. Tools answer from TOOLS; the locales are the real files.
SCREEN = (
    WALK
    + """
const LOCALES = %s;
const calls = [];
const TOOLS = {
  recall_memory: () => ({ total: 45, memories: [
    { memory_id: 'm1', content: 'mine', kind: 'fact', namespace: 'agent', thread_id: 't1',
      tags: { topic: 'pricing' }, author_user_id: 'u1' },
    { memory_id: 'm2', content: 'theirs', kind: 'fact', namespace: 'agent', thread_id: 't1', tags: {},
      author_user_id: 'u2' }] }),
  list_memory_threads: () => ({ summaries: [{ namespace: 'agent', thread_id: 't1' }], next_cursor: null }),
  list_investigations: () => ({ investigations: [{ id: 'inv1', title: 'Pricing' }], next_cursor: 'c2' }),
  recall_investigation: () => ({ why: 'reasons', budget: { dropped: { decided: 1, items: 2 } }, items: {
    what_matters_now: [{ summary: 'Price rises', tags: ['contested'] }],
    still_open: [{ summary: 'Churn grows', gap: 'no_provenance' }],
    decided: [{ summary: 'Market is small', kind: 'finding' }, { summary: 'old door', kind: 'ruled_out' }],
      overflow: 0 } }),
  list_ruled_out: () => ({ ruled_out: [{ direction: 'Free tier', reason: 'too costly',
    created_at: '2026-11-01T00:00:00Z' }] }),
  get_provenance: () => ({ claim_id: null, truncated: false, provenance: [
    { claim: 'price rises', stance: 'contradict', source_title: 'Q3 report', source_ref: 'q3.pdf',
      locator: { page: 4 }, quote: 'flat prices', redacted: false },
    { claim: 'unrelated claim', stance: 'support', source_ref: 'memo.md', quote: null, redacted: true }] }),
};
globalThis.fetch = async (path, init = {}) => {
  if (path.startsWith('/workbench/locales/')) return reply(200, LOCALES[path.slice(19, 21)]);
  if (!path.startsWith('/am/v1/tools/')) return reply(404, {});
  const name = path.slice(13);
  calls.push([name, JSON.parse(init.body)]);
  return reply(200, TOOLS[name](JSON.parse(init.body)));
};
location.replace = (hash) => { location.hash = hash; };
state.credential = 'k'; state.me = { user_id: 'u1' };
state.workspaces = [{ workspace_id: 'u1', kind: 'personal', role: 'owner' }, { workspace_id: 'team_a',
  kind: 'team', role: 'member', name: 'A' }];
const view = () => document.getElementById('view');
const show = async (hash) => { calls.length = 0; location.hash = hash; await render(); };
"""
)


def _screen(body: str, prelude: str = PRELUDE):
    locales = {
        lang: json.loads((WEB / "locales" / f"{lang}.json").read_text()) for lang in ("en", "zh")
    }
    return _run(SCREEN % json.dumps(locales) + body, prelude)
