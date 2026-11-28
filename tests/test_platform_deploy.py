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
    check_prerequisites,
    compose_project_name,
    compose_version,
    initialize,
    parse_env,
    render_ragflow_env,
)

# Placeholders only: the preflight checks presence, never the values (P10-12).
TENANCY = {
    "AM_RAGFLOW_TOKEN_KEYS": "k1:placeholder",
    "AM_RAGFLOW_TENANT_SALT": "placeholder",
    "RAGFLOW_PROVISIONER_EMAIL": "prov@example.invalid",
    "RAGFLOW_PROVISIONER_PASSWORD": "placeholder",
}
TENANCY_ENV = "".join(f"{k}={v}\n" for k, v in TENANCY.items())


def test_compose_project_name_default_and_override():
    assert compose_project_name() == DEFAULT_PROJECT_NAME
    assert compose_project_name("isolated-qa_1") == "isolated-qa_1"


@pytest.mark.parametrize("name", ["", "Upper", "../escape", "has space", "_leading"])
def test_invalid_compose_project_name_is_rejected(name):
    with pytest.raises(ValueError, match="AM_COMPOSE_PROJECT_NAME"):
        compose_project_name(name)


def test_up_waits_for_healthy_services_and_uses_isolated_project(tmp_path, monkeypatch):
    (tmp_path / "secrets.env").write_text("QA_ONLY=true\n" + TENANCY_ENV)
    monkeypatch.setattr(platform_deploy, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["platform_deploy.py", "up"])
    monkeypatch.setenv(PROJECT_NAME_ENV, "isolated-qa")
    observed = {}

    def fake_run(command, cwd, check):
        observed.update(command=command, cwd=cwd, check=check)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(platform_deploy.subprocess, "run", fake_run)
    monkeypatch.setattr(platform_deploy, "compose_version", lambda: (2, 29, 7))
    assert platform_deploy.main() == 0
    assert "isolated-qa" in observed["command"]
    assert observed["command"][-6:] == ["up", "-d", "--build", "--wait", "--wait-timeout", "180"]


def test_ragflow_network_override_is_opt_in(tmp_path, monkeypatch):
    (tmp_path / "secrets.env").write_text(
        "AM_RAGFLOW_DOCKER_NETWORK=ragflow_private\n" + TENANCY_ENV
    )
    monkeypatch.setattr(platform_deploy, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["platform_deploy.py", "check"])
    monkeypatch.delenv(PROJECT_NAME_ENV, raising=False)
    observed = {}

    def fake_run(command, cwd, check):
        observed.update(command=command, cwd=cwd, check=check)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(platform_deploy.subprocess, "run", fake_run)
    monkeypatch.setattr(platform_deploy, "compose_version", lambda: (2, 29, 7))
    assert platform_deploy.main() == 0
    override = ["-f", str(tmp_path / "deploy/docker-compose.platform.ragflow.yml")]
    assert any(
        observed["command"][i : i + 2] == override for i in range(len(observed["command"]) - 1)
    )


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
    assert {
        "!ragflow/LICENSE",
        "!ragflow/web/",
        "!ragflow/docs/",
        "ragflow/web/node_modules",
        "ragflow/web/dist",
    } <= set(rules)
    assert not [r for r in rules if r.startswith("!ragflow/web/dist")]
    assert (
        "COPY --from=web /src/ragflow/web/dist ./ragflow/web/dist"
        in (platform_deploy.ROOT / "deploy/Dockerfile.platform").read_text()
    )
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
    monkeypatch.setattr(platform_deploy, "compose_version", lambda: (2, 29, 7))
    assert platform_deploy.main() == 0
    assert observed["command"][-3:] == ["run", "--rm", "retention"]


# --- P6-2 deploy preflight ---------------------------------------------------

ROOT = platform_deploy.ROOT


def test_old_compose_is_an_error():
    errors, _ = check_prerequisites(ROOT, TENANCY, (2, 15, 1))
    assert errors == ["Docker Compose 2.20.0 or newer is required (found 2.15.1)"]


def test_missing_compose_is_an_error():
    errors, _ = check_prerequisites(ROOT, {}, None)
    assert "Docker Compose v2 was not found" in errors[0]


def test_native_needs_built_ui(tmp_path):
    errors, _ = check_prerequisites(tmp_path, {}, (2, 29, 7), native=True)
    assert any("ragflow/web/dist/index.html" in e and "22.12" in e for e in errors)


def test_warnings_for_empty_service_key_and_host_gateway():
    _, warnings = check_prerequisites(ROOT, {"RAGFLOW_API_KEY": ""}, (2, 29, 7))
    assert [w.split(":")[0] for w in warnings] == [
        "RAGFLOW_API_KEY",
        "AM_PLATFORM_RAGFLOW_URL",
        "MAIL_BACKEND",
    ]


def test_docker_network_silences_the_host_gateway_warning():
    env = {
        "RAGFLOW_API_KEY": "x",
        **TENANCY,
        "AM_RAGFLOW_DOCKER_NETWORK": "docker_ragflow",
        "AM_PLATFORM_RAGFLOW_URL": "http://ragflow-cpu:9380",
    }
    assert check_prerequisites(
        ROOT, env | {"MAIL_BACKEND": "smtp", "SMTP_HOST": "mx", "MAIL_FROM": "a@b.c"}, (2, 20, 0)
    ) == ([], [])


@pytest.mark.parametrize(
    "mail",
    [
        {"MAIL_BACKEND": "sendgrid"},
        {"MAIL_BACKEND": "resend", "MAIL_FROM": "a@b.c"},
        {"MAIL_BACKEND": "smtp", "MAIL_FROM": "a@b.c"},
    ],
)
def test_bad_mail_config_is_an_error(mail):
    errors, _ = check_prerequisites(ROOT, mail, (2, 29, 7))
    assert any(e.startswith("MAIL_BACKEND") for e in errors)


def test_mail_none_warns():
    _, warnings = check_prerequisites(ROOT, {"RAGFLOW_API_KEY": "x"}, (2, 29, 7))
    assert "MAIL_BACKEND: none, invites and password resets need am accounts link" in warnings


def test_parse_env_reads_exports_and_quotes():
    assert parse_env("# c\nexport A_B='x y'\nC=\"z\"\nlower=1\n") == {"A_B": "x y", "C": "z"}


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("2.29.7\n", (2, 29, 7)),
        ("v2.20.0", (2, 20, 0)),
        ("2.29.7-desktop.1", (2, 29, 7)),
        ("garbage", None),
    ],
)
def test_compose_version_parsing(monkeypatch, raw, expected):
    def fake_run(command, **kwargs):
        assert command == ["docker", "compose", "version", "--short"]
        return subprocess.CompletedProcess(command, 0, stdout=raw, stderr="")

    monkeypatch.setattr(platform_deploy.subprocess, "run", fake_run)
    assert compose_version() == expected


def test_compose_version_none_when_docker_missing(monkeypatch):
    def fake_run(command, **kwargs):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(platform_deploy.subprocess, "run", fake_run)
    assert compose_version() is None


def test_check_exits_1_before_compose_on_errors(tmp_path, monkeypatch, capsys):
    (tmp_path / "secrets.env").write_text("QA_ONLY=true\n")
    monkeypatch.setattr(platform_deploy, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["platform_deploy.py", "check"])
    monkeypatch.setattr(platform_deploy, "compose_version", lambda: (2, 15, 1))

    def fake_run(*args, **kwargs):
        raise AssertionError("compose must not run")

    monkeypatch.setattr(platform_deploy.subprocess, "run", fake_run)
    assert platform_deploy.main() == 1
    err = capsys.readouterr().err
    assert err.startswith("error: Docker Compose 2.20.0 or newer is required (found 2.15.1)")


def test_check_native_needs_tenancy_and_runs_no_compose(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(platform_deploy, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["platform_deploy.py", "check", "--native"])

    def fake_run(*args, **kwargs):
        raise AssertionError("compose must not run")

    monkeypatch.setattr(platform_deploy.subprocess, "run", fake_run)
    assert platform_deploy.main() == 1
    assert "cd ragflow/web && npm ci && npm run build" in capsys.readouterr().err
    (tmp_path / "ragflow/web/dist").mkdir(parents=True)
    (tmp_path / "ragflow/web/dist/index.html").write_text("<html></html>")
    assert platform_deploy.main() == 1 and "AM_RAGFLOW_TOKEN_KEYS: empty" in capsys.readouterr().err
    (tmp_path / "secrets.env").write_text(TENANCY_ENV)
    assert platform_deploy.main() == 0


@pytest.mark.parametrize("name", list(TENANCY))
def test_each_tenancy_variable_is_required(name):
    errors, _ = check_prerequisites(ROOT, {**TENANCY, name: ""}, (2, 29, 7))
    assert [e.split(":")[0] for e in errors] == [name]


def test_render_ragflow_env_requires_passwords_and_never_overwrites(tmp_path):
    docker = tmp_path / "ragflow/docker"
    docker.mkdir(parents=True)
    (docker / ".env.example").write_text(
        (platform_deploy.ROOT / "ragflow/docker/.env.example").read_text()
    )
    secrets_env = tmp_path / "secrets.env"
    full = "ELASTIC_PASSWORD=e1\nMYSQL_PASSWORD=m1\nMINIO_PASSWORD=n1\nOPENSEARCH_PASSWORD=o1\n"
    secrets_env.write_text(full)
    with pytest.raises(RuntimeError, match="REDIS_PASSWORD"):
        render_ragflow_env(tmp_path)
    secrets_env.write_text(full + "REDIS_PASSWORD=CHANGEME-x\n")
    with pytest.raises(RuntimeError, match="REDIS_PASSWORD"):
        render_ragflow_env(tmp_path)
    secrets_env.write_text(full + "REDIS_PASSWORD=bad#value\n")
    with pytest.raises(RuntimeError, match="REDIS_PASSWORD"):
        render_ragflow_env(tmp_path)
    assert not (docker / ".env").exists()
    secrets_env.write_text(full + "REDIS_PASSWORD=r1\n")
    path = render_ragflow_env(tmp_path)
    assert path == docker / ".env"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    env = parse_env(path.read_text())
    assert (env["MYSQL_PASSWORD"], env["REDIS_PASSWORD"], env["OPENSEARCH_PASSWORD"]) == (
        "m1",
        "r1",
        "o1",
    )
    assert env["RAGFLOW_BIND_HOST"] == "127.0.0.1"
    with pytest.raises(RuntimeError, match="ragflow/docker/.env exists"):
        render_ragflow_env(tmp_path)
    path.unlink()
    (docker / ".env").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(RuntimeError, match="ragflow/docker/.env exists"):
        render_ragflow_env(tmp_path)
    assert not (tmp_path / "elsewhere").exists()


# --- P6-9 first owner --------------------------------------------------------


def _fake_run_recorder(observed):
    def fake_run(
        command, cwd, check
    ):  # capture_output/stdout would raise TypeError: output stays on the terminal
        observed.update(command=command, cwd=cwd, check=check)
        return subprocess.CompletedProcess(command, 0)

    return fake_run


def test_create_user_runs_cli_in_container_without_shell_or_capture(tmp_path, monkeypatch):
    (tmp_path / "secrets.env").write_text("QA_ONLY=true\n")
    monkeypatch.setattr(platform_deploy, "ROOT", tmp_path)
    monkeypatch.setattr(
        sys, "argv", ["platform_deploy.py", "create-user", "--email", "owner@example.com"]
    )
    monkeypatch.delenv(PROJECT_NAME_ENV, raising=False)
    observed = {}
    monkeypatch.setattr(platform_deploy.subprocess, "run", _fake_run_recorder(observed))
    assert platform_deploy.main() == 0
    assert observed["command"][:2] == ["docker", "compose"]
    assert observed["command"][-9:] == [
        "exec",
        "-T",
        "platform",
        "am",
        "admin",
        "users",
        "create",
        "--email",
        "owner@example.com",
    ]


@pytest.mark.parametrize(
    "bad", ["", "a b", "x;rm", "no-at", "a@b@c", "@example.com", "x" * 250 + "@a.bc"]
)
def test_create_user_rejects_bad_email(bad, tmp_path, monkeypatch):
    (tmp_path / "secrets.env").write_text("QA_ONLY=true\n")
    monkeypatch.setattr(platform_deploy, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["platform_deploy.py", "create-user", "--email", bad])
    observed = {}
    monkeypatch.setattr(platform_deploy.subprocess, "run", _fake_run_recorder(observed))
    with pytest.raises(SystemExit) as exc:
        platform_deploy.main()
    assert exc.value.code == 2 and observed == {}


def test_create_user_needs_email_and_email_needs_create_user(monkeypatch):
    for argv in (["create-user"], ["up", "--email", "owner@example.com"]):
        monkeypatch.setattr(sys, "argv", ["platform_deploy.py", *argv])
        with pytest.raises(SystemExit) as exc:
            platform_deploy.main()
        assert exc.value.code == 2


@pytest.mark.parametrize(
    "email",
    ["", "a b", "no-at", "a@b@c", "@x", "x@", " Owner@Example.COM ", "é@x.y", "x" * 250 + "@a.bc"],
)
def test_email_check_matches_accounts_normalize_email(email):
    from agents_memory.memory import accounts

    try:
        accounts.normalize_email(email)
        expected = True
    except ValueError:
        expected = False
    assert platform_deploy.valid_email(email) is expected
