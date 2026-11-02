"""Unit tests for the mutating RAGFlow integration safety gate."""

from __future__ import annotations

import sys

import pytest
import yaml

from ragflow_qa_support import disposable_ragflow_qa_target


def test_qa_target_requires_explicit_opt_in(monkeypatch):
    monkeypatch.delenv("AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS", raising=False)
    with pytest.raises(pytest.skip.Exception, match="explicit disposable RAGFlow QA opt-in"):
        disposable_ragflow_qa_target(monkeypatch=monkeypatch)


def test_qa_target_requires_database_config_to_match_explicit_dsn(monkeypatch, tmp_path):
    if "common.settings" in sys.modules:
        pytest.skip("RAGFlow settings were imported by another selected test")
    config_dir = tmp_path / "conf"
    config_dir.mkdir()
    (config_dir / "service_conf.yaml").write_text("{}\n", encoding="utf-8")
    (config_dir / "local.service_conf.yaml").write_text(
        yaml.safe_dump(
            {
                "postgres": {
                    "host": "127.0.0.1",
                    "port": 55432,
                    "name": "ragflow_qa",
                    "user": "qa_user",
                    "password": "qa_password",
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS", "1")
    monkeypatch.setenv(
        "AGENTS_MEMORY_TEST_RAGFLOW_DSN",
        "postgresql://qa_user:qa_password@127.0.0.1:55432/ragflow_qa",
    )
    monkeypatch.setenv("RAG_PROJECT_BASE", str(tmp_path))
    target = disposable_ragflow_qa_target(monkeypatch=monkeypatch)
    assert target["project_base"] == str(tmp_path.resolve())


def test_qa_target_rejects_non_qa_database(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS", "1")
    monkeypatch.setenv(
        "AGENTS_MEMORY_TEST_RAGFLOW_DSN",
        "postgresql://qa_user:qa_password@127.0.0.1:55432/postgres",
    )
    with pytest.raises(pytest.fail.Exception, match="database named with qa/test"):
        disposable_ragflow_qa_target(monkeypatch=monkeypatch)
