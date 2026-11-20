"""README.md and README_zh.md keep the same heading structure and quick-start tiers (P6-9)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
README_ZH = (ROOT / "README_zh.md").read_text(encoding="utf-8")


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


def _tiers(text: str) -> list[str]:
    return [m[1] for h in _headings(text) if (m := re.match(r"### [(（]([a-z])[)）]", h))]


def test_en_and_zh_have_the_same_heading_structure():
    assert _levels(README) == _levels(README_ZH)
    assert _tiers(README) == _tiers(README_ZH) == ["a", "b", "c", "d"]
