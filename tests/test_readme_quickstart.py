"""The README's Get started steps stay runnable as written, in English and Chinese."""

import re
from pathlib import Path

import pytest

from scripts.platform_deploy import build_parser

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=["README.md", "docs/README_zh.md"])
def readme(request):
    return (ROOT / request.param).read_text(encoding="utf-8")


def test_settings_file_is_created_before_the_platform_is_initialized(readme):
    assert readme.index("./scripts/gen_secrets.sh") < readme.index("platform_deploy.py init")


def test_quick_start_needs_no_npm_and_uses_valid_deploy_actions(readme):
    assert "npm" not in readme
    assert "platform_deploy.py create-user --email" in readme and "18081/workbench" in readme
    actions = re.findall(r"platform_deploy\.py ([a-z-]+)", readme)
    assert actions and set(actions) <= set(build_parser()._actions[1].choices)


def test_ragflow_starts_from_its_generated_env_file(readme):
    assert readme.index("platform_deploy.py ragflow-env") < readme.index(
        "docker compose -f ragflow/docker/docker-compose.yml"
    )


def test_a2a_demo_generates_secrets_before_starting_the_fleet():
    doc = (ROOT / "docs/architecture/testing-and-development.md").read_text(encoding="utf-8")
    assert doc.index("./scripts/gen_secrets.sh") < doc.index("deploy/docker-compose.test.yml up")
