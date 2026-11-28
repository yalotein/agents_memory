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
import sys
import unicodedata
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PASSWORDS = ("AM_POSTGRES_PASSWORD", "AM_APP_PASSWORD", "AM_MIGRATE_PASSWORD", "AM_MAINT_PASSWORD")
PROJECT_NAME_ENV = "AM_COMPOSE_PROJECT_NAME"
DEFAULT_PROJECT_NAME = "agents-memory-platform"
MIN_COMPOSE: tuple[int, int, int] = (2, 20, 0)
RAGFLOW_DOCKER_REQUIRED = ("ELASTIC_PASSWORD", "MYSQL_PASSWORD", "MINIO_PASSWORD", "REDIS_PASSWORD")
# Values the compose .env parser reads literally: no spaces, quotes, comments or interpolation.
SAFE_COMPOSE_VALUE = re.compile(r"[^\s'\"#$\\]+")


def compose_project_name(value: str | None = None) -> str:
    """Return a valid Compose project name, optionally overridden by the operator."""
    name = DEFAULT_PROJECT_NAME if value is None else value
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        raise ValueError(f"{PROJECT_NAME_ENV} must match [a-z0-9][a-z0-9_-]*")
    return name


def parse_env(text: str) -> dict[str, str]:
    """Parse KEY=value lines (optional `export`, surrounding quotes stripped)."""
    values = {}
    for line in text.splitlines():
        match = re.match(r"\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=(.*)$", line)
        if match:
            values[match[1]] = match[2].strip().strip("'\"")
    return values


def valid_email(email: str) -> bool:
    """The ``agents_memory.memory.accounts.normalize_email`` rules, stdlib-only so a fresh host can run this."""
    value = unicodedata.normalize("NFC", email.strip().casefold())
    local, at, domain = value.partition("@")
    return bool(at and local and domain and "@" not in domain and len(value) <= 254)


def create_user_command(email: str) -> list[str]:
    """Compose argv suffix that creates an account and prints its one-time set-password link."""
    return ["exec", "-T", "platform", "am", "admin", "users", "create", "--email", email]


def compose_version() -> tuple[int, int, int] | None:
    """Return the Docker Compose v2 version, or None when it is missing or unparseable."""
    try:
        out = subprocess.run(
            ["docker", "compose", "version", "--short"], capture_output=True, text=True, check=False
        )
    except OSError:
        return None
    match = re.match(r"v?(\d+)\.(\d+)\.(\d+)", out.stdout.strip())
    return (int(match[1]), int(match[2]), int(match[3])) if out.returncode == 0 and match else None


TENANCY_VARS = (
    "AM_RAGFLOW_TOKEN_KEYS",
    "AM_RAGFLOW_TENANT_SALT",
    "RAGFLOW_PROVISIONER_EMAIL",
    "RAGFLOW_PROVISIONER_PASSWORD",
)


def check_prerequisites(
    root: Path,
    env: Mapping[str, str],
    compose: tuple[int, int, int] | None,
    *,
    native: bool = False,
) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for a deploy; native mode skips the Compose checks."""
    errors: list[str] = []
    warnings: list[str] = []
    if not native:
        if compose is None:
            errors.append(
                "Docker Compose v2 was not found (`docker compose version` failed); "
                "install Docker Compose 2.20.0 or newer"
            )
        elif compose < MIN_COMPOSE:
            errors.append(
                "Docker Compose 2.20.0 or newer is required (found {}.{}.{})".format(*compose)
            )
    elif not (root / "ragflow/web/dist/index.html").is_file():
        errors.append(
            "ragflow/web/dist/index.html is missing; the native gateway serves the built UI. "
            "Build it with Node ^20.19 || >=22.12: cd ragflow/web && npm ci && npm run build"
        )
    mail = env.get("MAIL_BACKEND") or "none"
    if mail not in ("resend", "smtp", "none"):
        errors.append(f"MAIL_BACKEND: {mail!r} is not one of resend, smtp, none")
    for backend, needed in (
        ("resend", ("RESEND_API_KEY", "MAIL_FROM")),
        ("smtp", ("SMTP_HOST", "MAIL_FROM")),
    ):
        empty = [name for name in needed if not env.get(name)]
        if mail == backend and empty:
            errors.append(f"MAIL_BACKEND: {backend} needs {' and '.join(empty)} set")
    # Per-workspace RAGFlow tenants (ARCH-02): without these no workspace can open its documents.
    for name in TENANCY_VARS:
        if not env.get(name):
            errors.append(f"{name}: empty, workspaces cannot open their RAGFlow tenants")
    if not env.get("RAGFLOW_API_KEY"):
        warnings.append("RAGFLOW_API_KEY: empty, workspaces cannot open RAGFlow")
    url = env.get("AM_PLATFORM_RAGFLOW_URL", "")
    if (
        not native
        and not env.get("AM_RAGFLOW_DOCKER_NETWORK")
        and (not url or "host.docker.internal" in url)
    ):
        warnings.append(
            "AM_PLATFORM_RAGFLOW_URL: a loopback-bound dockerized RAGFlow is unreachable via "
            "host.docker.internal; set AM_RAGFLOW_DOCKER_NETWORK=docker_ragflow and "
            "AM_PLATFORM_RAGFLOW_URL=http://ragflow-cpu:9380"
        )
    if mail == "none":
        warnings.append("MAIL_BACKEND: none, invites and password resets need am accounts link")
    return errors, warnings


def initialize(root: Path = ROOT) -> None:
    path = root / "secrets.env"
    if path.is_symlink():
        raise RuntimeError("Refusing to edit a symlinked secrets.env")
    existing = path.read_text() if path.exists() else ""
    values = parse_env(existing)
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


def render_ragflow_env(root: Path = ROOT) -> Path:
    """Write ragflow/docker/.env (mode 0600) from .env.example plus secrets.env passwords."""
    path = root / "ragflow/docker/.env"
    if path.exists() or path.is_symlink():
        raise RuntimeError("ragflow/docker/.env exists; move it away to render a new one")
    source = root / "secrets.env"
    env = parse_env(source.read_text()) if source.is_file() else {}
    usable = {k: v for k, v in env.items() if v and not v.startswith("CHANGEME")}
    missing = [name for name in RAGFLOW_DOCKER_REQUIRED if name not in usable]
    if missing:
        raise RuntimeError(
            f"secrets.env must set {', '.join(missing)} (run scripts/gen_secrets.sh)"
        )
    lines = []
    for line in (path.parent / ".env.example").read_text().splitlines():
        match = re.fullmatch(r"([A-Z][A-Z0-9_]*_PASSWORD)=", line)
        if match and match[1] in usable:
            if not SAFE_COMPOSE_VALUE.fullmatch(usable[match[1]]):
                raise RuntimeError(
                    f"{match[1]} must not contain whitespace, quotes, #, $ or backslash"
                )
            line += usable[match[1]]
        lines.append(line)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as output:
        output.write("\n".join(lines) + "\n")
    return path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "init",
            "check",
            "up",
            "status",
            "down",
            "retention",
            "ragflow-env",
            "create-user",
        ],
    )
    parser.add_argument(
        "--native",
        action="store_true",
        help="check: preflight a native (non-Compose) gateway; needs no secrets.env",
    )
    parser.add_argument(
        "--email",
        metavar="ADDRESS",
        help="create-user: the account's email; prints its set-password link once",
    )
    return parser


def preflight(env: Mapping[str, str], *, native: bool = False) -> bool:
    """Print errors and warnings to stderr; return False when any error was found."""
    errors, warnings = check_prerequisites(
        ROOT, env, None if native else compose_version(), native=native
    )
    for line in errors:
        print(f"error: {line}", file=sys.stderr)
    for line in warnings:
        print(f"warning: {line}", file=sys.stderr)
    return not errors


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.native and args.action != "check":
        parser.error("--native applies to check only")
    if (args.action == "create-user") != (args.email is not None):
        parser.error("--email is required by create-user and applies to it only")
    if args.email is not None and not valid_email(args.email):
        parser.error("--email: invalid email address")
    if args.action == "init":
        initialize()
        return 0
    if args.action == "ragflow-env":
        try:
            print(
                f"Wrote {render_ragflow_env().relative_to(ROOT)} (mode 0600; values not printed)."
            )
        except RuntimeError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        return 0
    if args.native:
        path = ROOT / "secrets.env"
        return (
            0
            if preflight(parse_env(path.read_text() if path.is_file() else ""), native=True)
            else 1
        )
    if not (ROOT / "secrets.env").is_file():
        parser.error("run init first")
    try:
        project_name = compose_project_name(os.environ.get(PROJECT_NAME_ENV))
    except ValueError as exc:
        parser.error(str(exc))
    env = parse_env((ROOT / "secrets.env").read_text())
    if args.action in ("check", "up") and not preflight(env):
        return 1
    command = [
        "docker",
        "compose",
        "--project-name",
        project_name,
        "--env-file",
        str(ROOT / "secrets.env"),
        "-f",
        str(ROOT / "deploy/docker-compose.platform.yml"),
    ]
    if env.get("AM_RAGFLOW_DOCKER_NETWORK"):
        command += ["-f", str(ROOT / "deploy/docker-compose.platform.ragflow.yml")]
    actions = {
        "check": ["config", "--quiet"],
        "up": ["up", "-d", "--build", "--wait", "--wait-timeout", "180"],
        "status": ["ps"],
        "down": ["down"],
        "retention": ["run", "--rm", "retention"],
    }
    suffix = (
        create_user_command(args.email) if args.action == "create-user" else actions[args.action]
    )
    # stdout is inherited, never captured: the one-time link reaches the terminal only.
    return subprocess.run(command + suffix, cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
