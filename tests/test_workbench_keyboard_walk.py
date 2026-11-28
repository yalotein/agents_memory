"""Keyboard walk of the Workbench in Chromium (review F5), run by the gate's js step.

The static app runs against a mocked API (``_workbench_walk_support``) in en and zh, light and
dark, at 1440 and 390 px. On every screen: Tab reaches every visible control and each one shows
a focus ring, text meets WCAG AA contrast, and no raw locale key shows. The new-key dialog opens
from the keyboard, refuses Escape, keeps focus inside and closes only on "I saved it", after
which the key is gone from the page. A missing Playwright or Chromium fails; it never skips.
"""

from __future__ import annotations

import json
import re

import pytest
from _workbench_walk_support import NEW_KEY, ORIGIN, TEAM, WEB, MockApi

pytestmark = pytest.mark.browser

INSTALL = "run: .venv/bin/python -m playwright install chromium"
COMBOS = [
    (lang, theme, width)
    for lang in ("en", "zh")
    for theme in ("light", "dark")
    for width in (1440, 390)
]
SCREENS = [
    "#/workspaces",
    f"#/w/{TEAM}/members",
    f"#/w/{TEAM}/documents",
    f"#/w/{TEAM}/annotations",
    f"#/w/{TEAM}/memory/notes",
    f"#/w/{TEAM}/memory/investigations",
    f"#/w/{TEAM}/memory/investigations/inv1",
    f"#/w/{TEAM}/keys",
    "#/keys",
]
FOCUSABLE = "a[href], button, select, input:not([type=hidden]), textarea, summary"

# Numbers the controls a keyboard user must reach inside `root`: enabled and shown (not hidden,
# not inside a closed <details>); returns that count and the page's, the most Tabs a pass needs.
MARK = """([root, selector]) => {
  const shown = (e) => !e.disabled && e.checkVisibility({ visibilityProperty: true });
  const all = [...document.querySelectorAll(selector)].filter(shown);
  const list = [...document.querySelector(root).querySelectorAll(selector)].filter(shown);
  document.querySelectorAll('[data-walk]').forEach((e) => e.removeAttribute('data-walk'));
  list.forEach((e, i) => e.setAttribute('data-walk', String(i)));
  return [list.length, all.length];
}"""
FOCUSED = """() => {
  const a = document.activeElement;
  if (!a || a === document.body) return null;
  const s = getComputedStyle(a);
  const ring = (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) >= 2) || s.boxShadow !== 'none';
  return { walk: a.getAttribute('data-walk'), ring, inDialog: Boolean(a.closest('dialog[open]')),
    what: `${a.tagName.toLowerCase()} ${(a.textContent || a.getAttribute('aria-label') || '').trim().slice(0, 40)}` };
}"""
# WCAG 2.x contrast of every shown text against its composited background (AA: 4.5, large text 3).
CONTRAST = """(root) => {
  const rgba = (c) => { const m = (c.match(/[\\d.]+/g) || []).map(Number); return m.length === 3 ? [...m, 1] : m; };
  const over = (top, under) => under.map((v, i) => v * (1 - top[3]) + top[i] * top[3]);
  const background = (e) => {
    const layers = [];
    for (let n = e; n; n = n.parentElement) {
      const c = rgba(getComputedStyle(n).backgroundColor);
      if (c[3] > 0) { layers.push(c); if (c[3] >= 1) break; }
    }
    return layers.reverse().reduce((under, top) => over(top, under), [255, 255, 255]);
  };
  const lin = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  const lum = (rgb) => rgb.slice(0, 3).map(lin).reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  const bad = [];
  for (const e of document.querySelectorAll(`${root} *`)) {
    const text = [...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join('').trim();
    const box = e.getBoundingClientRect();
    if (!text || !box.width || !box.height || getComputedStyle(e).visibility === 'hidden') continue;
    const s = getComputedStyle(e);
    const bg = background(e);
    const fg = over(rgba(s.color), bg);
    const [hi, lo] = [lum(fg), lum(bg)].sort((a, b) => b - a);
    const ratio = (hi + 0.05) / (lo + 0.05);
    const size = parseFloat(s.fontSize);
    const large = size >= 24 || (size >= 18.66 && Number(s.fontWeight) >= 700);
    if (ratio < (large ? 3 : 4.5)) bad.push(`${text.slice(0, 30)}: ${ratio.toFixed(2)}`);
  }
  return bad;
}"""
SHOWN_TEXT = """() => [document.title, document.body.innerText,
  ...[...document.querySelectorAll('[aria-label], [title], [placeholder]')].flatMap((e) =>
    ['aria-label', 'title', 'placeholder'].map((a) => e.getAttribute(a) || ''))].join('\\n')"""


def words(lang: str) -> dict:
    return json.loads((WEB / "locales" / f"{lang}.json").read_text())


KEYS = set(words("en"))


@pytest.fixture(scope="module")
def browser():
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:  # pragma: no cover - the dev extra pins it
        pytest.fail(f"Playwright is not installed: uv sync --extra dev, then {INSTALL}")
    with sync_playwright() as p:
        try:
            launched = p.chromium.launch()
        except Error as exc:
            pytest.fail(
                f"Chromium for Playwright is missing ({INSTALL}): {str(exc).splitlines()[0]}"
            )
        yield launched
        launched.close()


def open_workbench(browser, lang, theme, width):
    api = MockApi()
    context = browser.new_context(viewport={"width": width, "height": 900})
    lng = "zh-Hans" if lang == "zh" else "en"
    context.add_init_script(
        f"localStorage.setItem('lng', '{lng}'); localStorage.setItem('ragflow-ui-theme', '{theme}');"
    )
    context.route(f"{ORIGIN}/**", api.handle)
    page = context.new_page()
    page.goto(f"{ORIGIN}/workbench/#/signin")
    page.locator("#view h1").wait_for()
    return context, page, api


def show(page, hash_, loading):
    """Go to ``hash_`` and wait until its screen replaced the old one and stopped loading."""
    page.evaluate(
        """(h) => { if (location.hash === h) return;  // already there: wait for its render only
          document.getElementById('view').firstElementChild?.setAttribute('data-old', '');
          location.hash = h; }""",
        hash_,
    )
    page.wait_for_function(
        """(loading) => { const v = document.getElementById('view').firstElementChild;
          return v && !v.hasAttribute('data-old') && v.textContent !== loading && v.querySelector('h1, h2'); }""",
        arg=loading,
    )


def walk(page, root="body"):
    """Tab through ``root``; returns the controls never reached and those reached without a ring."""
    count, total = page.evaluate(MARK, [root, FOCUSABLE])
    seen, ringless = set(), []
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    for _ in range(total + 3):
        page.keyboard.press("Tab")
        now = page.evaluate(FOCUSED)
        if now and now["walk"] is not None:
            seen.add(now["walk"])
            if not now["ring"]:
                ringless.append(now["what"])
        if len(seen) == count:
            break
    missed = page.evaluate(
        "(seen) => [...document.querySelectorAll('[data-walk]')].filter((e) => !seen.includes(e.dataset.walk))"
        ".map((e) => e.outerHTML.slice(0, 80))",
        sorted(seen),
    )
    return missed, sorted(set(ringless))


def raw_keys(page) -> list[str]:
    shown = page.evaluate(SHOWN_TEXT)
    return sorted(
        {k for k in re.findall(r"[a-z][a-zA-Z0-9]*(?:\.[a-zA-Z0-9]+)+", shown) if k in KEYS}
    )


def audit(page, where, problems, root="body"):
    missed, ringless = walk(page, root)
    for label, found in (
        ("not reachable by Tab", missed),
        ("no visible focus", ringless),
        ("contrast below AA", page.evaluate(CONTRAST, root)),
        ("raw locale key", raw_keys(page)),
    ):
        problems += [f"{where}: {label}: {item}" for item in found]


def new_key_dialog(page, w, where, problems):
    """Create a key by keyboard; the dialog holds until "I saved it", then the key leaves the page."""
    from playwright.sync_api import expect

    page.get_by_role("button", name=w["keys.create"]).first.focus()
    page.keyboard.press("Enter")
    page.keyboard.type("walk key")
    for _ in range(3):  # name -> pinned workspace -> expiry -> password
        page.keyboard.press("Tab")
    page.keyboard.type("walk-password-0")
    page.keyboard.press("Enter")
    once = page.locator("dialog.once[open]")
    once.wait_for()
    if once.locator("input").first.input_value() != NEW_KEY:
        problems.append(f"{where}: the new key is not in its dialog")
    for _ in range(2):  # Chromium lets a second Escape force the close; the dialog reopens at once
        page.keyboard.press("Escape")
    try:
        expect(once).to_be_visible(timeout=2000)
    except AssertionError:
        problems.append(f"{where}: Escape closed the new-key dialog")
    for _ in range(8):  # past the last control focus may go to the browser, never to the page
        page.keyboard.press("Tab")
        now = page.evaluate(FOCUSED)
        if now and not now["inDialog"]:
            problems.append(f"{where}: Tab left the new-key dialog for {now['what']}")
            break
    audit(page, f"{where} new-key dialog", problems, root="dialog.once")
    saved = once.get_by_role("button", name=w["keys.saved"])
    saved.focus()
    page.keyboard.press("Enter")
    page.locator("dialog.once").wait_for(state="detached")  # removed by its close event
    if NEW_KEY in page.content() or NEW_KEY in page.evaluate(
        "() => [...document.querySelectorAll('input, textarea')].map((e) => e.value).join(' ')"
    ):
        problems.append(f"{where}: the key is still on the page after I saved it")


@pytest.mark.parametrize(
    ("lang", "theme", "width"), COMBOS, ids=[f"{a}-{b}-{c}" for a, b, c in COMBOS]
)
def test_workbench_keyboard_walk(browser, lang, theme, width):
    w, where = words(lang), f"{lang}/{theme}/{width}"
    context, page, api = open_workbench(browser, lang, theme, width)
    problems: list[str] = []
    try:
        dark = page.evaluate("() => document.documentElement.classList.contains('dark')")
        assert dark == (theme == "dark"), f"{where}: theme not applied"
        audit(page, f"{where} #/signin", problems)
        page.get_by_label(w["signin.email"]).fill("walker@example.test")
        page.get_by_label(w["signin.password"], exact=True).fill("walk-password-0")
        page.keyboard.press("Enter")
        page.wait_for_function("() => location.hash === '#/workspaces'")
        for hash_ in SCREENS:
            show(page, hash_, w["common.loading"])
            audit(page, f"{where} {hash_}", problems)
        # The account menu: Enter opens it, its controls are reachable, Escape closes it on its button.
        page.locator("#account summary").focus()
        page.keyboard.press("Enter")
        audit(page, f"{where} account menu", problems, root="#account")
        page.locator("#account select").first.focus()
        page.keyboard.press("Escape")
        if page.evaluate(
            "() => document.getElementById('account').open || !document.activeElement.matches('#account summary')"
        ):
            problems.append(f"{where}: Escape did not close the account menu onto its button")
        show(page, "#/keys", w["common.loading"])
        new_key_dialog(page, w, where, problems)
    finally:
        context.close()
    assert not api.unexpected, api.unexpected
    assert not problems, "\n".join(problems)
