"""Initialize and deploy the platform foundation, preserving existing secrets.

This is the memory/API/workbench foundation, not full RAGFlow acceptance.
Passwords stay in git-ignored secrets.env; subprocess argv contains file paths only.
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PASSWORDS = ("AM_POSTGRES_PASSWORD", "AM_APP_PASSWORD", "AM_MIGRATE_PASSWORD")
PROJECT_NAME_ENV = "AM_COMPOSE_PROJECT_NAME"
DEFAULT_PROJECT_NAME = "agents-memory-platform"


def compose_project_name(value: str | None = None) -> str:
    """Return a valid Compose project name, optionally overridden by the operator."""
    name = DEFAULT_PROJECT_NAME if value is None else value
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        raise ValueError(f"{PROJECT_NAME_ENV} must match [a-z0-9][a-z0-9_-]*")
    return name


def initialize(root: Path = ROOT) -> None:
    path = root / "secrets.env"
    if path.is_symlink():
        raise RuntimeError("Refusing to edit a symlinked secrets.env")
    existing = path.read_text() if path.exists() else ""
    values = {}
    for line in existing.splitlines():
        match = re.match(r"\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=(.*)$", line)
        if match:
            values[match[1]] = match[2].strip().strip("'\"")
    missing = []
    for name in PASSWORDS:
        if name in values:
            if not re.fullmatch(r"[a-zA-Z0-9_-]{24,}", values[name]):
                raise RuntimeError(f"{name} must contain at least 24 URL-safe characters")
        else:
            missing.append(name)
    if missing:
        with path.open("a") as output:
            if existing and not existing.endswith("\n"):
                output.write("\n")
            output.write("\n# Isolated platform deployment credentials\n")
            for name in missing:
                output.write(f"{name}={secrets.token_hex(32)}\n")
    os.chmod(path, 0o600)
    print(f"Platform credentials initialized ({len(missing)} new fields; values not printed).")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "check", "up", "status", "down", "retention"])
    args = parser.parse_args()
    if args.action == "init":
        initialize()
        return 0
    if not (ROOT / "secrets.env").is_file():
        parser.error("run init first")
    try:
        project_name = compose_project_name(os.environ.get(PROJECT_NAME_ENV))
    except ValueError as exc:
        parser.error(str(exc))
    secrets_text = (ROOT / "secrets.env").read_text()
    command = ["docker", "compose", "--project-name", project_name,
               "--env-file", str(ROOT / "secrets.env"),
               "-f", str(ROOT / "docker-compose.platform.yml")]
    if re.search(r"^\s*(?:export\s+)?AM_RAGFLOW_DOCKER_NETWORK\s*=\s*\S+", secrets_text, re.MULTILINE):
        command += ["-f", str(ROOT / "docker-compose.platform.ragflow.yml")]
    actions = {"check": ["config", "--quiet"],
               "up": ["up", "-d", "--build", "--wait", "--wait-timeout", "180"],
               "status": ["ps"], "down": ["down"],
               "retention": ["run", "--rm", "retention"]}
    return subprocess.run(command + actions[args.action], cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
