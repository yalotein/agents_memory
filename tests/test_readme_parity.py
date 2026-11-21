"""README.md and docs/README_zh.md keep the same heading structure and the same code blocks."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
README_ZH = (ROOT / "docs/README_zh.md").read_text(encoding="utf-8")


def _headings(text: str) -> list[str]:
    """Heading lines outside ``` fences, in order."""
    out, fenced = [], False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and re.match(r"#{1,6} ", line):
            out.append(line)
    return out


def _levels(text: str) -> list[int]:
    return [len(h.split(" ", 1)[0]) for h in _headings(text)]


def _code_blocks(text: str) -> list[str]:
    """Shell and config blocks with comments stripped; translations only change comments."""
    blocks = re.findall(r"```[a-z]*\n(.*?)```", text, re.DOTALL)
    return [re.sub(r"\s+#.*", "", b).strip() for b in blocks if "flowchart" not in b]


def test_en_and_zh_have_the_same_heading_structure():
    assert _levels(README) == _levels(README_ZH)


def test_en_and_zh_give_the_same_commands():
    assert _code_blocks(README) == _code_blocks(README_ZH)
