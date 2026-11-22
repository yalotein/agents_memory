"""Every ${NAME} the compose files read is documented in config/secrets.env.example."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILES = (
    "deploy/docker-compose.platform.yml",
    "deploy/docker-compose.platform.ragflow.yml",
    "deploy/docker-compose.test.yml",
)
MAIL_VARS = (
    "MAIL_BACKEND",
    "MAIL_FROM",
    "RESEND_API_KEY",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USERNAME",
    "SMTP_PASSWORD",
    "AM_PUBLIC_URL",
    "AM_AUTH_LINK_BASE",
)


def compose_variables(root: Path) -> set[str]:
    names: set[str] = set()
    for name in COMPOSE_FILES:
        names.update(re.findall(r"\$\{([A-Z0-9_]+)", (root / name).read_text()))
    return names


def _service_env(service: str) -> dict:
    compose = yaml.safe_load((ROOT / "deploy/docker-compose.platform.yml").read_text())
    return compose["services"][service].get("environment") or {}


def _section(path: Path, number: int) -> str:
    match = re.search(
        rf"^### {number}\. .*?(?=^### |\Z)", path.read_text(), re.MULTILINE | re.DOTALL
    )
    assert match, f"section {number} missing from {path.name}"
    return match.group(0)


def test_every_compose_variable_is_documented_in_secrets_example():
    example = (ROOT / "config/secrets.env.example").read_text()
    missing = {
        n for n in compose_variables(ROOT) if not re.search(rf"^#?\s*{n}=", example, re.MULTILINE)
    }
    assert missing == set()


def test_service_key_is_blank_in_the_example():
    assert re.search(
        r"^RAGFLOW_API_KEY=$", (ROOT / "config/secrets.env.example").read_text(), re.MULTILINE
    )


def test_mail_vars_reach_platform_only_and_are_in_section_6():
    platform, gateway = _service_env("platform"), _service_env("gateway")
    section6 = _section(ROOT / "config/secrets.env.example", 6)
    assert [n for n in MAIL_VARS if n not in platform or n in gateway] == []
    assert [n for n in MAIL_VARS if not re.search(rf"^#?\s*{n}=", section6, re.MULTILINE)] == []


ACCEPTANCE_NAMES = {
    "A2A_WEB_KEY",
    "AM_RAGFLOW_SERVICE_EMAIL",
    "AM_RAGFLOW_SERVICE_PASSWORD",
    "RAGFLOW_REDIS_HOST",
    "RAGFLOW_REDIS_PORT",
    "RAGFLOW_REDIS_DB",
    "RAGFLOW_REDIS_PASSWORD",
    "AM_ACCEPT_LLM_MODEL",
    "AM_ACCEPT_ES_URL",
}


def test_acceptance_names_documented_and_secrets_generated():
    example = (ROOT / "config/secrets.env.example").read_text()
    assert {
        n for n in ACCEPTANCE_NAMES if not re.search(rf"^#?\s*{n}=", example, re.MULTILINE)
    } == set()
    gen = (ROOT / "scripts/gen_secrets.sh").read_text()
    assert "AM_RAGFLOW_SERVICE_PASSWORD" in gen and "A2A_WEB_KEY" in gen


TENANCY_SECRETS = ("AM_RAGFLOW_TOKEN_KEYS", "AM_RAGFLOW_TENANT_SALT")


def test_tenancy_secrets_are_templated_and_generated():
    section2 = _section(ROOT / "config/secrets.env.example", 2)
    gen = (ROOT / "scripts/gen_secrets.sh").read_text()
    assert [n for n in TENANCY_SECRETS if not re.search(rf"^{n}=$", section2, re.MULTILINE)] == []
    assert [n for n in TENANCY_SECRETS if f"_maybe_set {n} " not in gen] == []


def test_provisioner_names_are_templated_in_section_3():
    section3 = _section(ROOT / "config/secrets.env.example", 3)
    assert re.search(r"^RAGFLOW_ADMIN_URL=http://127\.0\.0\.1:9381$", section3, re.MULTILINE)
    blank = ("RAGFLOW_PROVISIONER_EMAIL", "RAGFLOW_PROVISIONER_PASSWORD")
    assert [n for n in blank if not re.search(rf"^{n}=$", section3, re.MULTILINE)] == []


def test_fleet_has_no_env_file_and_only_a2a_keys():
    c = yaml.safe_load((ROOT / "deploy/docker-compose.test.yml").read_text())
    assert all("env_file" not in s for s in c["services"].values())
    env = c["services"]["agent-alpha"]["environment"]
    names = {e.split("=", 1)[0] for e in env} if isinstance(env, list) else set(env)
    assert not {n for n in names if re.search(r"RAGFLOW|OPENAI|DASHSCOPE|AGENTS_MEMORY_DSN", n)}
    assert {"A2A_ALPHA_KEY", "A2A_BETA_KEY", "A2A_GAMMA_KEY", "A2A_WEB_KEY"} <= names


TENANT_ENV = (
    "AM_RAGFLOW_TOKEN_KEYS",
    "AM_RAGFLOW_TENANT_SALT",
    "RAGFLOW_PROVISIONER_EMAIL",
    "RAGFLOW_PROVISIONER_PASSWORD",
    "RAGFLOW_ADMIN_URL",
)


def test_ragflow_tenants_service_and_tenancy_env():
    compose = yaml.safe_load((ROOT / "deploy/docker-compose.platform.yml").read_text())
    svc = compose["services"]["ragflow-tenants"]
    assert svc["profiles"] == ["ops"] and svc["restart"] == "no"
    assert svc["command"] == [
        "python",
        "-m",
        "agents_memory.memory.ragflow_tenants_cli",
        "reconcile",
    ]
    assert (
        svc["build"] == compose["services"]["retention"]["build"] and "migrate" in svc["depends_on"]
    )
    for name in ("platform", "ragflow-tenants"):
        env = _service_env(name)
        assert [n for n in TENANT_ENV if n not in env] == []
        assert (
            env["RAGFLOW_ADMIN_URL"]
            == "${AM_PLATFORM_RAGFLOW_ADMIN_URL:-http://host.docker.internal:9381}"
        )
    gateway = _service_env("gateway")
    assert [n for n in TENANT_ENV if n in gateway] == ["AM_RAGFLOW_TOKEN_KEYS"]
    # retention deletes workspace documents with the tenant token, so it needs the key ring and salt
    assert [n for n in TENANCY_SECRETS if n not in _service_env("retention")] == []
    assert "AM_RAGFLOW_ES_URL" in _service_env(
        "ragflow-tenants"
    )  # reconcile's retire drops the index


def test_maintenance_services_use_the_maint_dsn():
    """Cross-tenant ops jobs run as am_maint (BYPASSRLS, no DDL), never as the owner or am_app."""
    assert _service_env("provision")["AM_MAINT_PASSWORD"].startswith("${AM_MAINT_PASSWORD:?")
    for name in ("retention", "ragflow-tenants", "index-outbox"):
        env = _service_env(name)
        assert env["AGENTS_MEMORY_MAINT_DSN"].startswith("postgresql://am_maint:")
        assert "AGENTS_MEMORY_DSN" not in env and "AGENTS_MEMORY_MIGRATE_DSN" not in env


MODEL_ENV = (
    "DASHSCOPE_API_KEY",
    "DASHSCOPE_BASE_URL",
    "DASHSCOPE_EMBED_MODEL",
    "RAGFLOW_LLM_API_KEY",
    "RAGFLOW_LLM_BASE_URL",
    "RAGFLOW_LLM_FACTORY",
    "OPENROUTER_CHAT_MODEL",
)


def test_platform_and_reconcile_share_the_tenant_model_profile():
    # model_profile_from_env must yield one profile in both, or reconcile and the platform re-apply in turn.
    platform, tenants = _service_env("platform"), _service_env("ragflow-tenants")
    assert [n for n in MODEL_ENV if n not in platform or platform[n] != tenants.get(n)] == []


def test_every_service_that_calls_ragflow_joins_its_docker_network():
    """A dockerized RAGFlow is reachable only on its network: every RAGFlow caller must join it."""
    base = yaml.safe_load((ROOT / "deploy/docker-compose.platform.yml").read_text())["services"]
    override = yaml.safe_load((ROOT / "deploy/docker-compose.platform.ragflow.yml").read_text())[
        "services"
    ]
    callers = {
        name
        for name, svc in base.items()
        if any("RAGFLOW" in key for key in (svc.get("environment") or {}))
    }
    assert callers - {"gateway"} <= set(override), sorted(callers - set(override))
    for name in callers & set(override):
        assert "ragflow" in override[name]["networks"]


def test_rate_limit_and_proxy_settings_reach_their_containers():
    """MTO-03: a documented limit that never reaches the container leaves the operator's choice unused."""
    platform = _service_env("platform")
    names = (
        "RATE_LIMIT_PER_SECOND",
        "RATE_LIMIT_PER_MINUTE",
        "RATE_LIMIT_BURST_SIZE",
        "RATE_LIMIT_IP_PER_MINUTE",
    )
    assert [n for n in names if platform.get(n, "").split(":-")[0] != "${" + n] == []
    assert "AM_GATEWAY_TRUSTED_PROXIES" in _service_env("gateway")
