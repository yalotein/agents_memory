"""Safety checks shared by tests that can mutate a RAGFlow database."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

import pytest
import yaml


def disposable_ragflow_qa_target(*, monkeypatch, require_api: bool = False) -> dict[str, str]:
    """Require a loopback QA database and matching isolated RAGFlow config.

    ``secrets.env`` and the checkout's ``ragflow/conf/local.service_conf.yaml``
    are deliberately never accepted as test targets.
    """
    if os.environ.get("AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS") != "1":
        pytest.skip("requires explicit disposable RAGFlow QA opt-in")
    dsn = os.environ.get("AGENTS_MEMORY_TEST_RAGFLOW_DSN", "").strip()
    if not dsn:
        pytest.skip("requires AGENTS_MEMORY_TEST_RAGFLOW_DSN")

    pytest.importorskip("psycopg2", reason="requires psycopg2")
    import psycopg2

    parsed = psycopg2.extensions.parse_dsn(dsn)
    host = parsed.get("host", "127.0.0.1")
    database = parsed.get("dbname", "")
    if host not in {"localhost", "127.0.0.1"} or not re.search(
        r"(?:^|[_-])(qa|test)(?:$|[_-])", database, re.IGNORECASE
    ):
        pytest.fail("mutating RAGFlow tests require loopback and a database named with qa/test")

    project_base_value = os.environ.get("RAG_PROJECT_BASE", "").strip()
    if not project_base_value:
        pytest.skip("requires RAG_PROJECT_BASE pointing to an isolated RAGFlow QA config")
    project_base = Path(project_base_value).resolve()
    repo_root = Path(__file__).resolve().parent
    try:
        project_base.relative_to(repo_root)
    except ValueError:
        pass
    else:
        pytest.fail("RAG_PROJECT_BASE must be outside the repository checkout")

    conf_dir = project_base / "conf"
    if not (conf_dir / "service_conf.yaml").is_file():
        pytest.fail("isolated RAG_PROJECT_BASE is missing conf/service_conf.yaml")
    local_conf_path = conf_dir / "local.service_conf.yaml"
    if not local_conf_path.is_file():
        pytest.fail("isolated RAG_PROJECT_BASE is missing conf/local.service_conf.yaml")
    try:
        local_conf = yaml.safe_load(local_conf_path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        pytest.fail(f"cannot load isolated RAGFlow QA config: {type(exc).__name__}")
    pg_conf = local_conf.get("postgres")
    if not isinstance(pg_conf, dict):
        pytest.fail("isolated RAGFlow QA config must define a postgres section")

    expected = {
        "host": host,
        "port": int(parsed.get("port", "5432")),
        "name": database,
        "user": parsed.get("user", ""),
        "password": parsed.get("password", ""),
    }
    for key, value in expected.items():
        if pg_conf.get(key) != value:
            pytest.fail(f"isolated RAGFlow QA postgres {key} does not match the explicit QA DSN")

    if "common.settings" in sys.modules:
        pytest.fail(
            "RAGFlow settings were imported before QA isolation was established; run this suite separately"
        )
    monkeypatch.setenv("RAG_PROJECT_BASE", str(project_base))

    result = {"dsn": dsn, "project_base": str(project_base)}
    if require_api:
        base_url = os.environ.get("AGENTS_MEMORY_TEST_RAGFLOW_BASE_URL", "").strip()
        if not base_url:
            pytest.skip("requires AGENTS_MEMORY_TEST_RAGFLOW_BASE_URL")
        if urlparse(base_url).hostname not in {"localhost", "127.0.0.1"}:
            pytest.fail("mutating RAGFlow tests require a loopback QA API")
        result["base_url"] = base_url.rstrip("/")
    return result
