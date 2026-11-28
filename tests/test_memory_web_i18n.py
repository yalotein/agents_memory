"""Workbench shell contract: EN/ZH dictionaries, glossary, safe and importable JS modules."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).parents[1] / "agents_memory" / "memory" / "web"
JS = sorted(p for p in WEB.rglob("*.js"))


def _d(lang):
    return json.loads((WEB / "locales" / f"{lang}.json").read_text())


def _node_eval(module, function, args):
    """``[module.function(a) for a in args]`` evaluated by node, as JSON."""
    node = shutil.which("node") or pytest.fail("node is required")
    script = (
        f"const m = await import({json.dumps((WEB / module).as_uri())});"
        f"console.log(JSON.stringify({json.dumps(args)}.map((a) => m.{function}(a))));"
    )
    out = subprocess.run(
        [node, "--input-type=module", "-e", script], check=True, capture_output=True, text=True
    )
    return json.loads(out.stdout)


def test_locale_key_parity_and_no_empty_values():
    en, zh = _d("en"), _d("zh")
    assert en.keys() == zh.keys() and all(v.strip() for v in [*en.values(), *zh.values()])


def test_every_t_key_and_data_i18n_key_exists():
    used = set(re.findall(r"""\bt\(\s*'([\w.-]+)'""", "".join(p.read_text() for p in JS)))
    used |= set(
        re.findall(
            r'data-i18n(?:-placeholder|-aria-label)?="([\w.-]+)"', (WEB / "index.html").read_text()
        )
    )
    assert used and used <= _d("en").keys(), sorted(used - _d("en").keys())


def test_glossary_holds():
    assert not re.search(r"工作空间|工作区|文档集|调查工作台|邀请", " ".join(_d("zh").values()))
    assert not re.search(
        r"corpus|Workbench|\bSpace\b|Disconnect|[Ii]nvite", " ".join(_d("en").values())
    )
    # The mail templates and the error catalog use the same words (I18N-11).
    from agents_memory.memory.error_catalog import CATALOG, WARNINGS

    mails = sorted((WEB.parent / "mail_templates").glob("*.txt"))
    zh = [p.read_text() for p in mails if ".zh." in p.name] + [
        r["zh"] + r["hint_zh"] for r in CATALOG.values()
    ]
    en = [p.read_text() for p in mails if ".en." in p.name] + [
        r["en"] + r["hint_en"] for r in CATALOG.values()
    ]
    zh += [z for _, z in WARNINGS.values()]
    assert len(mails) == 6 and not re.search(r"工作空间|工作区|召回|人为干预|代理人", " ".join(zh))
    assert not re.search(r"\btenant\b|\bSpace\b", " ".join(en))


def test_js_has_no_cjk_no_html_sinks_and_stays_small():
    for p in JS:
        src = p.read_text()
        assert not re.search(r"[㐀-鿿]", src), p
        assert not re.search(
            r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|DOMParser|srcdoc|eval\(|new Function",
            src,
        ), p
        assert len(src.splitlines()) <= 500, p


def test_modules_pass_node_check():
    node = shutil.which("node") or pytest.fail("node is required")
    for p in JS:
        subprocess.run([node, "--check", str(p)], check=True)


def test_language_resolution_order():
    cases = [
        ({"cookie": "am_ui_language=en", "lng": "zh-Hans"}, "en"),
        ({"cookie": "", "lng": "zh-Hant"}, "zh"),
        ({"cookie": "", "lng": "ja", "navigatorLanguage": "zh-CN"}, "zh"),
        ({"cookie": "", "lng": None, "navigatorLanguage": "fr"}, "en"),
    ]
    assert _node_eval("i18n.js", "resolveLanguage", [c for c, _ in cases]) == [
        want for _, want in cases
    ]


SECTIONS = ["signin", "workspaces", "team", "ragflow", "annotations", "memory", "keys", "language"]


def test_guide_is_csp_safe_bilingual_and_matches_the_screens():
    html = (WEB / "guide.html").read_text()
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)
    assert '<script type="module" src="/workbench/guide.js"></script>' in html
    for lang in ("en", "zh"):
        assert re.findall(rf'id="guide-{lang}-([a-z]+)"', html) == SECTIONS
    assert not re.search(
        r"MCP tools|更多 MCP|console|控制台|[Ii]nvite|邀请|工作空间|工作区|文档集|Workbench", html
    )


def test_ragflow_choice_survives_a_workbench_reload():
    # RAGFlow picked English: the cookie says en, and the Workbench never overwrites it at boot
    assert _node_eval(
        "i18n.js", "resolveLanguage", [{"cookie": "am_ui_language=en", "lng": "en"}]
    ) == ["en"]
    # after the cookie is deleted: zh-Hant reads as zh; ja falls through to the browser language
    assert _node_eval(
        "i18n.js",
        "resolveLanguage",
        [
            {"cookie": "", "lng": "zh-Hant", "navigatorLanguage": "en-US"},
            {"cookie": "", "lng": "ja", "navigatorLanguage": "en-US"},
        ],
    ) == ["zh", "en"]
    src = (WEB / "app.js").read_text() + (WEB / "i18n.js").read_text()
    assert (
        "method: 'PUT'" in src
        and "method: 'POST'" not in src
        and "addEventListener('storage'" in src
    )


def test_shared_ragflow_note_in_both_locales():
    for lang in ("en", "zh"):
        assert _d(lang)["team.sharedRagflowNote"]
    assert "team.sharedRagflowNote" in (WEB / "screens" / "team.js").read_text()


def test_guide_no_longer_says_hidden():
    g = (WEB / "guide.html").read_text()
    assert "are hidden" not in g and "已隐藏" not in g


def test_dataset_keys_in_both_locales():
    from agents_memory.memory.error_catalog import DEFAULT_DATASET_NAME

    for k in [
        "datasets.title",
        "datasets.count",
        "datasets.default",
        "datasets.create",
        "datasets.name",
        "datasets.rename",
        "datasets.delete",
        "datasets.deleteTitle",
        "datasets.deleteBody",
        "datasets.deleteType",
        "annotations.dataset",
        "annotations.allDatasets",
    ]:
        assert k in _d("en") and k in _d("zh"), k
    assert (_d("en")["datasets.default"], _d("zh")["datasets.default"]) == (
        DEFAULT_DATASET_NAME["en"],
        DEFAULT_DATASET_NAME["zh"],
    )
