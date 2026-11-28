"""The Workbench look (row 10.3, RC-49): the shared design tokens, their contrast check, and a
stylesheet that uses only them.
"""

import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
WEB = ROOT / "agents_memory" / "memory" / "web"
CHECK = ROOT / "scripts" / "design" / "contrast_check.py"
# Byte copies of agents_debate's docs/plans/2026-11-21-three-layer-rescue/design/{tokens.css,contrast_check.py}.
# Change them only together with the design repo's files, then update these hashes.
SHARED = {
    WEB / "tokens.css": "d709f664b28309ac8edbb218747be96271e0cf63a4825818e6b08570d3db9464",
    CHECK: "923ab3becf1fc79dd5019be7f15c63acee744a23ea58d61b59693e5b66ff3576",
}


def _block(css: str, selector: str) -> dict[str, str]:
    body = re.search(re.escape(selector) + r"\s*\{(.*?)\n\}", css, re.DOTALL).group(1)
    return dict(re.findall(r"(--ds-[\w-]+):\s*([^;]+);", body))


def test_tokens_and_contrast_script_are_the_shared_files_byte_for_byte():
    for path, digest in SHARED.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, path


def test_tokens_are_the_values_the_contrast_script_passes():
    run = subprocess.run(
        [sys.executable, "-I", str(CHECK)], capture_output=True, text=True, check=False
    )
    assert run.returncode == 0 and "failures: 0" in run.stdout, run.stdout[-500:]
    css = (WEB / "tokens.css").read_text()
    dark = _block(css, ":root")
    light = {**dark, **_block(css, "html:not(.dark)")}
    source = CHECK.read_text()
    checked = 0
    for theme, values in (("dark", dark), ("light", light)):
        table = re.search(rf'"{theme}": dict\((.*?)\n    \)', source, re.DOTALL).group(1)
        for name, hexvalue in re.findall(r'(\w+)="(#[0-9A-Fa-f]{6})"', table):
            prop = "--ds-" + re.sub(r"(?<!^)([A-Z])", r"-\1", name).lower()
            value = values[prop]
            while value.startswith(
                "var("
            ):  # stanceOppose = textPrimary, stanceNeutral = textSecondary
                value = values[value[4:-1]]
            assert value.upper() == hexvalue.upper(), (theme, prop)
            checked += 1
    assert checked >= 50


def test_stylesheet_uses_only_defined_tokens_and_square_corners():
    css = (WEB / "style.css").read_text()
    tokens = set(_block((WEB / "tokens.css").read_text(), ":root"))
    assert not re.search(
        r":[^;{}]*(#[0-9A-Fa-f]{3,8}\b|rgba?\(|hsla?\()", css
    )  # no colour outside tokens.css
    assert set(re.findall(r"var\((--ds-[\w-]+)\)", css)) <= tokens
    assert not re.search(r"border-radius:(?!\s*var\(--ds-radius\))", css)
    assert not re.search(r"opacity:", css)  # disabled is a token colour, never dimmed
    assert len(css.splitlines()) <= 500


def test_pages_apply_the_theme_before_the_first_paint():
    for page in ("index.html", "guide.html"):
        html = (WEB / page).read_text()
        assert '<html lang="en" class="dark">' in html, page
        boot = html.index('<script src="/workbench/theme-boot.js"></script>')
        assert boot < html.index("/workbench/tokens.css") < html.index("/workbench/style.css"), page
    boot = (WEB / "theme-boot.js").read_text()
    assert "'ragflow-ui-theme'" in boot and "classList.remove('dark')" in boot


def test_fonts_are_self_hosted_with_their_licence():
    css = (WEB / "style.css").read_text()
    files = re.findall(r'url\("/workbench/(fonts/[\w.-]+)"\)', css)
    assert {
        "fonts/inter-regular.woff2",
        "fonts/inter-bold.woff2",
        "fonts/space-grotesk-bold.woff2",
    } == set(files)
    assert all((WEB / f).read_bytes()[:4] == b"wOF2" for f in files)
    assert "SIL Open Font License" in (WEB / "fonts" / "OFL.txt").read_text()
