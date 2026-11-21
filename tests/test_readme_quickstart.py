"""README quick-start tiers stay runnable as written (P6-9), in English and Chinese."""

import re
from pathlib import Path

import pytest

from scripts.platform_deploy import build_parser

ROOT = Path(__file__).resolve().parents[1]
TIER_HEADING = re.compile(r"^### [(（]([a-z])[)）]", re.MULTILINE)


def readme_tiers(text: str) -> dict[str, str]:
    """Map each quick-start tier letter (``(a)`` or ``（a）`` heading) to its body up to the next heading."""
    tiers = {}
    for match in TIER_HEADING.finditer(text):
        end = re.compile(r"^#{1,3} ", re.MULTILINE).search(text, match.end())
        tiers[match[1]] = text[match.end(): end.start() if end else len(text)]
    return tiers


@pytest.fixture(params=["README.md", "README_zh.md"])
def readme(request):
    return (ROOT / request.param).read_text(encoding="utf-8")


def test_tier_a_generates_and_passes_secrets(readme):
    a = readme_tiers(readme)["a"]
    assert a.index("./scripts/gen_secrets.sh") < a.index(
        "docker compose --env-file secrets.env -f docker-compose.test.yml up")


def test_tier_d_is_npm_free_and_uses_valid_actions(readme):
    d = readme_tiers(readme)["d"]
    assert "npm" not in d and "platform_deploy.py create-user --email" in d and "18081" in d
    actions = re.findall(r"platform_deploy\.py ([a-z-]+)", readme)
    assert actions and set(actions) <= set(build_parser()._actions[1].choices)
