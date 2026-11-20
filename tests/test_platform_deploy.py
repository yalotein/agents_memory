"""Deployment initialization must never replace the owner's existing secrets."""

import stat
import subprocess
import sys

import pytest

from scripts import platform_deploy
from scripts.platform_deploy import (
    DEFAULT_PROJECT_NAME,
    PASSWORDS,
    PROJECT_NAME_ENV,
    compose_project_name,
    initialize,
)


def test_compose_project_name_default_and_override():
    assert compose_project_name() == DEFAULT_PROJECT_NAME
    assert compose_project_name("isolated-qa_1") == "isolated-qa_1"


@pytest.mark.parametrize("name", ["", "Upper", "../escape", "has space", "_leading"])
def test_invalid_compose_project_name_is_rejected(name):
    with pytest.raises(ValueError, match="AM_COMPOSE_PROJECT_NAME"):
        compose_project_name(name)


def test_up_waits_for_healthy_services_and_uses_isolated_project(tmp_path, monkeypatch):
    (tmp_path / "secrets.env").write_text("QA_ONLY=true\n")
    monkeypatch.setattr(platform_deploy, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["platform_deploy.py", "up"])
    monkeypatch.setenv(PROJECT_NAME_ENV, "isolated-qa")
    observed = {}

    def fake_run(command, cwd, check):
        observed.update(command=command, cwd=cwd, check=check)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(platform_deploy.subprocess, "run", fake_run)
    assert platform_deploy.main() == 0
    assert "isolated-qa" in observed["command"]
    assert observed["command"][-6:] == [
        "up", "-d", "--build", "--wait", "--wait-timeout", "180"
    ]


def test_ragflow_network_override_is_opt_in(tmp_path, monkeypatch):
    (tmp_path / "secrets.env").write_text(
        "AM_RAGFLOW_DOCKER_NETWORK=ragflow_private\n"
    )
    monkeypatch.setattr(platform_deploy, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["platform_deploy.py", "check"])
    monkeypatch.delenv(PROJECT_NAME_ENV, raising=False)
    observed = {}

    def fake_run(command, cwd, check):
        observed.update(command=command, cwd=cwd, check=check)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(platform_deploy.subprocess, "run", fake_run)
    assert platform_deploy.main() == 0
    override = ["-f", str(tmp_path / "docker-compose.platform.ragflow.yml")]
    assert any(observed["command"][i : i + 2] == override for i in range(len(observed["command"]) - 1))


def test_initialization_preserves_existing_values_and_is_repeatable(tmp_path):
    p = tmp_path / "secrets.env"
    original = "RAGFLOW_LLM_API_KEY=private-existing-value\nAGENTS_MEMORY_DSN=existing-dsn"
    p.write_text(original)
    initialize(tmp_path)
    first = p.read_text()
    assert first.startswith(original)
    assert all(first.count(name + "=") == 1 for name in PASSWORDS)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    initialize(tmp_path)
    assert p.read_text() == first


def test_invalid_existing_password_fails_without_partial_writes(tmp_path):
    p = tmp_path / "secrets.env"
    p.write_text("AM_APP_PASSWORD=short\n")
    with pytest.raises(RuntimeError):
        initialize(tmp_path)
    assert p.read_text() == "AM_APP_PASSWORD=short\n"


def test_initialization_refuses_symlink(tmp_path):
    target = tmp_path / "owner-config"
    target.write_text("do-not-edit")
    (tmp_path / "secrets.env").symlink_to(target)
    with pytest.raises(RuntimeError):
        initialize(tmp_path)
    assert target.read_text() == "do-not-edit"


def test_platform_docker_context_ships_web_sources_not_build_output():
    rules = (platform_deploy.ROOT / ".dockerignore").read_text().splitlines()
    assert {"!ragflow/LICENSE", "!ragflow/web/", "!ragflow/docs/", "ragflow/web/node_modules", "ragflow/web/dist"} <= set(rules)
    assert not [r for r in rules if r.startswith("!ragflow/web/dist")]
    assert "COPY --from=web /src/ragflow/web/dist ./ragflow/web/dist" in (platform_deploy.ROOT / "Dockerfile.platform").read_text()
    assert (platform_deploy.ROOT / "ragflow" / "LICENSE").is_file()


def test_retention_runs_the_profiled_service(tmp_path, monkeypatch):
    (tmp_path / "secrets.env").write_text("QA_ONLY=true\n")
    monkeypatch.setattr(platform_deploy, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["platform_deploy.py", "retention"])
    monkeypatch.delenv(PROJECT_NAME_ENV, raising=False)
    observed = {}

    def fake_run(command, cwd, check):
        observed.update(command=command, cwd=cwd, check=check)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(platform_deploy.subprocess, "run", fake_run)
    assert platform_deploy.main() == 0
    assert observed["command"][-3:] == ["run", "--rm", "retention"]
