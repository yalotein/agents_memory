"""Acceptance-suite stack: secrets, read-only preflight, allowlisted child envs, booted processes.

Every child process gets an explicit environment from :func:`child_env`; nothing from
``secrets.env`` is exported into the operator's shell.
"""

from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import httpx

from scripts.acceptance.kit import ROOT, Ctx, assert_loopback_qa, started_at

# NO_PROXY keeps loopback calls direct: without it httpx on macOS uses the system proxy.
ALWAYS = frozenset({"PATH", "HOME", "LANG", "NO_PROXY", "no_proxy"})
# The platform provisions workspace tenants (P10-5) with the operator's embedding profile. The
# DashScope embedding names are allowlisted here; chat-model names still need ``llm=True``.
TENANT_NAMES = frozenset(
    {
        "AM_RAGFLOW_TOKEN_KEYS",
        "AM_RAGFLOW_TENANT_SALT",
        "RAGFLOW_PROVISIONER_EMAIL",
        "RAGFLOW_PROVISIONER_PASSWORD",
        "RAGFLOW_ADMIN_URL",
        "RAGFLOW_EMBED_PROVIDER",
        "DASHSCOPE_BASE_URL",
        "DASHSCOPE_API_KEY",
        "DASHSCOPE_EMBED_MODEL",
    }
)
CHILD_KINDS: dict[str, frozenset[str]] = {
    "platform": frozenset(
        {
            "AGENTS_MEMORY_DSN",
            "RAGFLOW_BASE_URL",
            "RAGFLOW_API_KEY",
            "AGENTS_MEMORY_AGENT_MODE",
            "AGENTS_MEMORY_AGENT_DEADLINE_S",
            "A2A_WEB_PEERS_JSON",
            "A2A_WEB_CALLER_ID",
            "AGENT_PORT",
            "AGENT_HOST",
        }
    )
    | TENANT_NAMES,
    "gateway": frozenset(
        {
            "AGENTS_MEMORY_DSN",
            "AM_PLATFORM_URL",
            "RAGFLOW_BASE_URL",
            "RAGFLOW_API_KEY",
            "AM_RAGFLOW_WEB_DIST",
            "AM_COOKIE_SECURE",
            "AM_RAGFLOW_TOKEN_KEYS",
        }
    ),
    "stdio": frozenset(
        {"AGENTS_MEMORY_DSN", "AGENTS_MEMORY_API_KEY", "RAGFLOW_BASE_URL", "RAGFLOW_API_KEY"}
    ),
    "cli": frozenset(
        {
            "AGENTS_MEMORY_DSN",
            "AGENTS_MEMORY_API_KEY",
            "AGENTS_MEMORY_ORCHESTRATOR_URL",
            "AM_PROFILE",
            "AGENTS_MEMORY_WORKSPACE_ID",
            "AM_WORKSPACE",
            "AM_LANG",
            "XDG_CONFIG_HOME",
        }
    ),
    # move_projections and ragflow_tenants_cli run over the maintenance DSN (am_maint, else the
    # owner DSN) and route active workspaces through their own tenants.
    "maintenance": frozenset(
        {
            "AGENTS_MEMORY_MAINT_DSN",
            "AGENTS_MEMORY_MIGRATE_DSN",
            "RAGFLOW_BASE_URL",
            "RAGFLOW_API_KEY",
        }
    )
    | TENANT_NAMES,
    # The selftest mints and removes its throwaway key over the owner DSN (P12-5).
    "skill": frozenset(
        {
            "AGENTS_MEMORY_DSN",
            "AGENTS_MEMORY_MIGRATE_DSN",
            "AGENTS_MEMORY_API_KEY",
            "RAGFLOW_BASE_URL",
            "RAGFLOW_API_KEY",
        }
    ),
    # Docker client knobs (not secrets) let the old host Compose build through a shim;
    # USER is needed by the Docker Desktop credential helper.
    "fleet": frozenset(
        {
            "A2A_ALPHA_KEY",
            "A2A_BETA_KEY",
            "A2A_GAMMA_KEY",
            "A2A_WEB_KEY",
            "A2A_FLEET_PG_PASSWORD",
            "DOCKER_HOST",
            "DOCKER_CONFIG",
            "DOCKER_BUILDKIT",
            "COMPOSE_BAKE",
            "USER",
        }
    ),
}
LLM_PREFIXES = ("OPENAI_", "RAGFLOW_LLM_", "DASHSCOPE_")
LLM_NAMES = frozenset({"AGENTS_MEMORY_RECALL_MODEL"})
READY_TIMEOUT_S = 30
# Every suite request comes from one loopback address: the platform's default 50/min per-IP
# limit would throttle the suite itself (parse polling). Sign-in throttling is separate.
SUITE_RATE_LIMITS = {"RATE_LIMIT_PER_MINUTE": "6000", "RATE_LIMIT_IP_PER_MINUTE": "6000"}


def read_secrets(path: Path) -> dict[str, str]:
    """``KEY=value`` pairs of ``secrets.env`` (empty when the file is absent)."""
    from scripts.platform_deploy import parse_env

    return parse_env(path.read_text()) if path.is_file() else {}


def _placeholder(value: str | None) -> bool:
    """Empty or a template marker; the same markers as ``scripts/secrets.sh``."""
    v = (value or "").lower()
    return not v or any(m in v for m in ("changeme", "your-", "<", "example", "placeholder"))


def derive(env: Mapping[str, str]) -> dict[str, str]:
    """``env`` plus the defaults ``scripts/secrets.sh`` derives, so the suite runs from secrets.env alone."""
    out = dict(env)
    if _placeholder(out.get("OPENAI_API_KEY")) and not _placeholder(out.get("RAGFLOW_LLM_API_KEY")):
        out["OPENAI_API_KEY"] = out["RAGFLOW_LLM_API_KEY"]
        if out.get("RAGFLOW_LLM_BASE_URL"):  # the key and its base URL travel as a pair
            out["OPENAI_BASE_URL"] = out["RAGFLOW_LLM_BASE_URL"]
    if not out.get("AM_ACCEPT_LLM_MODEL") and not _placeholder(out.get("OPENROUTER_CHAT_MODEL")):
        out["AM_ACCEPT_LLM_MODEL"] = out["OPENROUTER_CHAT_MODEL"]
    out["RAGFLOW_BASE_URL"] = out.get("RAGFLOW_BASE_URL") or "http://127.0.0.1:9380"
    return out


def _is_llm(name: str) -> bool:
    return name in LLM_NAMES or name.startswith(LLM_PREFIXES)


def child_env(
    kind: str, overrides: Mapping[str, str], *, base: Mapping[str, str], llm: bool = False
) -> dict[str, str]:
    """The allowlisted environment for one child kind; LLM names pass only with ``llm=True``."""
    allowed = CHILD_KINDS[kind] | ALWAYS
    env = {k: v for k, v in base.items() if v and (k in allowed or (llm and _is_llm(k)))}
    env.update(overrides)
    return env


def preflight_problems(
    *,
    applied: set[str],
    files: set[str],
    projections: Mapping[str, int],
    ragflow: Mapping[str, Any],
    env: Mapping[str, str],
    tenancy: Mapping[str, Any] | None = None,
) -> list[str]:
    """One line per gap between the stack and a runnable suite; never includes a value.

    ``tenancy`` (the facts of :func:`_tenancy`) is ``None`` when the tenancy names are unset.
    """
    problems = []
    if tenancy is not None:
        if tenancy.get("admin_ping") != 0:
            problems.append(
                "RAGFlow admin server GET /api/v1/admin/ping on RAGFLOW_ADMIN_URL did not answer code 0"
            )
        if not tenancy.get("configured"):
            problems.append(
                "RagflowTenants.from_env is None (AM_RAGFLOW_TOKEN_KEYS or AM_RAGFLOW_TENANT_SALT)"
            )
        if tenancy.get("migrating") != 0:
            problems.append("ragflow_tenants_cli status --json does not report migrating == 0")
    if applied != files:
        problems.append(
            f"applied migrations differ from the shipped set (missing {len(files - applied)},"
            f" unexpected {len(applied - files)})"
        )
    over = [k for k in ("moved", "deleted_stale", "failures") if projections.get(k, 0) > 0]
    if over:
        problems.append("move_projections --json reports pending work: " + ", ".join(over))
    for name in ("AGENTS_MEMORY_MIGRATE_DSN", "AGENTS_MEMORY_DSN"):
        if not env.get(name):
            problems.append(f"{name} is unset")
            continue
        try:
            assert_loopback_qa(env[name], name)
        except RuntimeError as exc:
            problems.append(str(exc))
    if ragflow.get("ping") != "pong":
        problems.append("RAGFlow /system/ping did not answer pong")
    if ragflow.get("datasets_code") != 0:
        problems.append("RAGFlow GET /datasets?page_size 1 did not return code 0")
    if not ragflow.get("embedding"):
        problems.append("RAGFlow /models/default has no embedding model")
    if (env.get("A2A_AGENT_LLM") or "0") != "0":
        problems.append("A2A_AGENT_LLM is set and not 0")
    return problems


def _applied(env: Mapping[str, str]) -> set[str] | None:
    from agents_memory.memory import db

    dsn = env.get("AGENTS_MEMORY_DSN", "")
    try:
        assert_loopback_qa(dsn, "AGENTS_MEMORY_DSN")
        engine = db.create_engine(dsn)
        try:
            with engine.connect() as conn:
                rows = conn.exec_driver_sql("SELECT filename FROM agents_memory.schema_migrations")
                return {r[0] for r in rows}
        finally:
            engine.dispose()
    except Exception:  # reported as one problem line, no detail can leak a DSN
        return None


def _projections(env: Mapping[str, str]) -> dict[str, int] | None:
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "agents_memory.memory.move_projections", "--json"],
            cwd=ROOT,
            env=child_env("maintenance", {}, base=env),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except (subprocess.TimeoutExpired, IndexError, ValueError):
        return None


def _tenancy(env: Mapping[str, str]) -> dict[str, Any] | None:
    """Admin ping code, whether tenants are configured and the ``migrating`` count; ``None`` when unused."""
    from agents_memory.memory.ragflow_admin import DEFAULT_ADMIN_URL
    from agents_memory.memory.token_vault import TokenVault

    if not any(env.get(n) for n in ("RAGFLOW_PROVISIONER_EMAIL", "AM_RAGFLOW_TOKEN_KEYS")):
        return None
    facts: dict[str, Any] = {"admin_ping": None, "configured": False, "migrating": None}
    admin = (env.get("RAGFLOW_ADMIN_URL") or DEFAULT_ADMIN_URL).rstrip("/")
    try:
        facts["admin_ping"] = httpx.get(f"{admin}/api/v1/admin/ping", timeout=10).json().get("code")
    except (httpx.HTTPError, ValueError, AttributeError):
        pass
    try:
        facts["configured"] = TokenVault.from_env(env) is not None and bool(
            env.get("AM_RAGFLOW_TENANT_SALT")
        )
    except ValueError:  # a malformed key ring
        pass
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "agents_memory.memory.ragflow_tenants_cli", "status", "--json"],
            cwd=ROOT,
            env=child_env("maintenance", {}, base=env),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        facts["migrating"] = json.loads(proc.stdout.strip().splitlines()[-1]).get("migrating")
    except (subprocess.TimeoutExpired, IndexError, ValueError, AttributeError):
        pass
    return facts


def _ragflow(env: Mapping[str, str]) -> dict[str, Any]:
    base = env.get("RAGFLOW_BASE_URL", "").rstrip("/")
    auth = {"Authorization": f"Bearer {env.get('RAGFLOW_API_KEY', '')}"}
    facts: dict[str, Any] = {"ping": None, "datasets_code": None, "embedding": ""}
    try:
        facts["ping"] = httpx.get(f"{base}/api/v1/system/ping", timeout=10).text.strip()
        body = httpx.get(
            f"{base}/api/v1/datasets", params={"page_size": 1}, headers=auth, timeout=10
        ).json()
        facts["datasets_code"] = body.get("code")
        models = httpx.get(f"{base}/api/v1/models/default", headers=auth, timeout=10).json()
        rows = ((models.get("data") or {}).get("models") or []) if isinstance(models, dict) else []
        facts["embedding"] = next(
            (m.get("model_name") or "" for m in rows if m.get("model_type") == "embedding"), ""
        )
    except (httpx.HTTPError, ValueError, AttributeError):
        pass
    return facts


def check_rls_roles(app_dsn: str, owner_dsn: str) -> list[str]:
    """Empty when RLS binds the app role and not the owner (0019 applied, kill switch not pulled)."""
    from agents_memory.memory import db
    from agents_memory.memory.rls import RLS_ROLES_SQL

    facts: dict[str, tuple[bool, bool] | None] = {}
    for name, dsn in (("app", app_dsn), ("owner", owner_dsn)):
        try:
            engine = db.create_engine(dsn)
            try:
                with engine.connect() as conn:
                    facts[name] = tuple(conn.exec_driver_sql(RLS_ROLES_SQL).one())
            finally:
                engine.dispose()
        except Exception:  # one problem line; the detail could carry a DSN
            facts[name] = None
    problems = [
        f"RLS role check could not query the {n} DSN" for n, f in facts.items() if f is None
    ]
    if facts["app"] and not facts["app"][0]:
        problems.append(
            "row-level security is not active for AGENTS_MEMORY_DSN on agents_memory.memories"
        )
    if facts["app"] and facts["app"][1]:
        problems.append("the AGENTS_MEMORY_DSN role has BYPASSRLS")
    if facts["owner"] and facts["owner"][0]:
        problems.append(
            "row-level security is active for AGENTS_MEMORY_MIGRATE_DSN (owner) on agents_memory.memories"
        )
    return problems


def preflight(env: Mapping[str, str]) -> dict:
    """Read-only checks of the database, projections, RAGFlow and deploy prerequisites."""
    from agents_memory.memory.migrate import _discover
    from scripts.platform_deploy import check_prerequisites

    problems: list[str] = []
    files = {r.name for r in _discover()}
    applied = _applied(env)
    if applied is None:
        problems.append("schema_migrations is not readable through AGENTS_MEMORY_DSN")
        applied = files
    projections = _projections(env)
    if projections is None:
        problems.append("move_projections --json did not report a summary")
        projections = {}
    problems += preflight_problems(
        applied=applied,
        files=files,
        projections=projections,
        ragflow=_ragflow(env),
        env=env,
        tenancy=_tenancy(env),
    )
    if env.get("AGENTS_MEMORY_DSN") and env.get("AGENTS_MEMORY_MIGRATE_DSN"):
        problems += check_rls_roles(env["AGENTS_MEMORY_DSN"], env["AGENTS_MEMORY_MIGRATE_DSN"])
    errors, _warnings = check_prerequisites(ROOT, env, None, native=True)
    problems += [f"prerequisite: {e}" for e in errors]
    return {"ok": not problems, "problems": problems}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _boot(
    ctx: Ctx, name: str, argv: list[str], env: dict[str, str], port: int, health: str
) -> tuple[subprocess.Popen, str]:
    url = f"http://127.0.0.1:{port}"
    log = ctx.run_dir / f"{name}-{port}.log"
    log.touch(mode=0o600)
    with log.open("ab") as out:
        proc = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT)
    ctx.registry.add_process(
        name, proc.pid, started_at(proc.pid)
    )  # cleanup --resume stops it after a kill -9
    deadline = time.monotonic() + READY_TIMEOUT_S
    while time.monotonic() < deadline and proc.poll() is None:
        try:
            if httpx.get(url + health, timeout=2).status_code == 200:
                return proc, url
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    stop(proc)
    raise RuntimeError(f"{name} on port {port} did not answer {health} (see {log.name})")


def boot_platform(
    ctx: Ctx, env: Mapping[str, str], *, llm: bool = False
) -> tuple[subprocess.Popen, str]:
    """Start the platform on a free loopback port; waits up to 30 s for /ready."""
    port = free_port()
    child = child_env(
        "platform",
        {"AGENT_PORT": str(port), "AGENT_HOST": "127.0.0.1", **SUITE_RATE_LIMITS},
        base=env,
        llm=llm,
    )
    return _boot(
        ctx, "platform", [sys.executable, "-m", "agents_memory.platform"], child, port, "/ready"
    )


def boot_gateway(
    ctx: Ctx, platform_url: str, env: Mapping[str, str]
) -> tuple[subprocess.Popen, str]:
    """Start the gateway on a free loopback port in front of ``platform_url``; waits for /healthz."""
    port = free_port()
    argv = [
        sys.executable,
        "-m",
        "uvicorn",
        "--factory",
        "agents_memory.platform.gateway.app:create_app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    return _boot(
        ctx,
        "gateway",
        argv,
        child_env("gateway", {"AM_PLATFORM_URL": platform_url}, base=env),
        port,
        "/healthz",
    )


def stop(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def fleet_preexisting(env: Mapping[str, str]) -> bool:
    """True when any ``test_*`` container exists (or the container list is unreadable)."""
    names = subprocess.run(
        ["docker", "ps", "-a", "--format", "{{.Names}}"],
        env=child_env("fleet", {}, base=env),
        capture_output=True,
        text=True,
        check=False,
    )
    return names.returncode != 0 or any(re.match(r"test_", n) for n in names.stdout.split())


def fleet(action: Literal["up", "down"], env: Mapping[str, str]) -> bool:
    """Bring the A2A test fleet up (refused while any ``test_*`` container exists) or down."""
    compose = [
        "docker",
        "compose",
        "--env-file",
        str(ROOT / "secrets.env"),
        "-f",
        str(ROOT / "deploy/docker-compose.test.yml"),
    ]
    child = child_env("fleet", {}, base=env)
    if action == "up":
        if fleet_preexisting(env):
            return False
        argv = [*compose, "up", "-d", "--build"]
    else:
        argv = [*compose, "down", "-v"]
    return (
        subprocess.run(argv, cwd=ROOT, env=child, capture_output=True, check=False).returncode == 0
    )
