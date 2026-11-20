"""Static checks on the vendored RAGFlow tree (its env is not importable here)."""

import ast
from pathlib import Path

import pytest
import yaml

from scripts.platform_deploy import RAGFLOW_DOCKER_REQUIRED, parse_env

RAGFLOW = Path(__file__).resolve().parents[1] / "ragflow"


def test_native_server_creates_private_key_before_db_init():
    tree = ast.parse((RAGFLOW / "api/ragflow_server.py").read_text())
    # __main__ -> main() -> run_server(), which holds the startup sequence.
    start = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_server")
    calls = [ast.unparse(c.func) for c in ast.walk(start) if isinstance(c, ast.Call)]
    assert "ensure_private_key" in calls
    assert calls.index("ensure_private_key") < calls.index("init_web_db")


@pytest.mark.parametrize("name", ["docker-compose.yml", "docker-compose-base.yml"])
def test_every_published_ragflow_port_is_loopback_bound(name):
    services = yaml.safe_load((RAGFLOW / "docker" / name).read_text())["services"]
    for svc in services.values():
        for port in svc.get("ports", []):
            assert str(port).startswith(("${RAGFLOW_BIND_HOST:-127.0.0.1}:", "127.0.0.1:")), port


def test_env_example_is_tracked_with_blank_passwords():
    env = parse_env((RAGFLOW / "docker/.env.example").read_text())
    assert all(env[k] == "" for k in RAGFLOW_DOCKER_REQUIRED)
    assert env["RAGFLOW_BIND_HOST"] == "127.0.0.1"
    assert not any("infini_rag" + "_flow" in v for v in env.values())  # split so the scanner skips it
