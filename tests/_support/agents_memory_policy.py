"""Repo-wide pytest policy, loaded as a plugin by ``addopts = ["-p", "agents_memory_policy"]``
in pyproject.toml, so it applies to every test path.

Isolation policy: credential-endpoint tests open a DB connection even when
keymint is mocked. They must never infer write permission from ``secrets.env``
or a generic ``AGENTS_MEMORY_DSN``. Database-backed credential tests therefore
run only when the caller supplies the explicit QA-only
``AGENTS_MEMORY_TEST_QA_DSN``. The test module validates that target is
loopback and has a QA/test database name. Auth-gate, DSN-unset, and mocked
magic-link tests remain runnable without any database.
"""

from __future__ import annotations

import os
import re
import socket

import pytest
from sqlalchemy.engine import make_url

from agents_memory.memory import _dsn as _memory_dsn
from agents_memory.memory._dsn import APP_DSN_ENV, MAINT_DSN_ENV, MIGRATE_DSN_ENV

_TEST_QA_DSN_ENV = "AGENTS_MEMORY_TEST_QA_DSN"
_DB_DSN_ENV_KEYS = frozenset({APP_DSN_ENV, MIGRATE_DSN_ENV, MAINT_DSN_ENV})
_TEST_QA_DSN = os.environ.get(_TEST_QA_DSN_ENV, "").strip()


def _parse_loopback_qa_dsn(raw_dsn: str, *, variable: str):
    try:
        parsed = make_url(raw_dsn)
    except Exception as exc:
        raise RuntimeError(f"{variable} is not a valid SQLAlchemy URL") from exc
    if parsed.host not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError(f"{variable} must point to loopback")
    if not re.search(
        r"(?:^|[_-])(qa|test)(?:$|[_-])",
        parsed.database or "",
        re.IGNORECASE,
    ):
        raise RuntimeError(f"{variable} must use a database named with qa/test")
    return parsed


if _TEST_QA_DSN:
    _test_qa_url = _parse_loopback_qa_dsn(
        _TEST_QA_DSN,
        variable=_TEST_QA_DSN_ENV,
    )
    # A generic DSN cannot override the explicit QA target during tests.
    os.environ[APP_DSN_ENV] = _TEST_QA_DSN
    for _dsn_env in (MIGRATE_DSN_ENV, MAINT_DSN_ENV):
        _other_dsn = os.environ.get(_dsn_env, "").strip()
        if _other_dsn:
            _other_url = _parse_loopback_qa_dsn(_other_dsn, variable=_dsn_env)
            if (
                _other_url.host,
                _other_url.port,
                _other_url.database,
            ) != (_test_qa_url.host, _test_qa_url.port, _test_qa_url.database):
                raise RuntimeError(f"{_dsn_env} must target the same QA database")
else:
    # Ordinary pytest must never inherit writable DB credentials from the
    # environment or secrets.env. DB-backed gates opt in with the validated QA
    # variable above; all other DB-backed tests collect as skipped.
    for _dsn_env in _DB_DSN_ENV_KEYS:
        os.environ.pop(_dsn_env, None)

_original_read_secrets_env = _memory_dsn.read_secrets_env


def _no_ambient_test_database(key: str) -> str | None:
    if key in _DB_DSN_ENV_KEYS:
        return None
    return _original_read_secrets_env(key)


_memory_dsn.read_secrets_env = _no_ambient_test_database

# Tests in test_provision_key.py that pass WITHOUT a configured DSN.
_PROVISION_KEY_DSN_FREE = frozenset(
    {
        "test_provision_key_requires_auth",
        "test_provision_key_rejects_invalid_token",
        "test_list_keys_requires_auth",
        "test_revoke_key_requires_auth",
        "test_provision_key_returns_500_when_dsn_is_unset",
        "test_list_keys_returns_500_when_dsn_is_unset",
        "test_magic_link_returns_sent_ack",
        "test_magic_link_returns_error_on_auth_failure",
    }
)


def _explicit_qa_dsn_configured() -> bool:
    return bool(_TEST_QA_DSN)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if _explicit_qa_dsn_configured():
        return
    skip = pytest.mark.skip(
        reason=f"requires explicit loopback QA target in {_TEST_QA_DSN_ENV}"
    )
    for item in items:
        if (
            item.module is not None
            and item.module.__name__.endswith("test_provision_key")
            and item.name.split("[")[0] not in _PROVISION_KEY_DSN_FREE
        ):
            item.add_marker(skip)


@pytest.fixture
def free_port() -> int:
    """A loopback port that was free a moment ago: a real closed port for unreachable-service tests."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# DB-gated skips are counted in every run; AGENTS_MEMORY_REQUIRE_DB=1 makes any of them fatal.
_REQUIRE_DB_ENV = "AGENTS_MEMORY_REQUIRE_DB"
_DB_SKIP_RE = re.compile(r"QA (database|target)|AGENTS_MEMORY_TEST_QA_DSN")
_db_skips: list[str] = []


def _require_db() -> bool:
    return os.environ.get(_REQUIRE_DB_ENV, "").strip() == "1"


def pytest_configure(config: pytest.Config) -> None:
    if _require_db() and not _TEST_QA_DSN:
        raise pytest.UsageError(f"{_REQUIRE_DB_ENV}=1 needs {_TEST_QA_DSN_ENV}")


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.skipped and _DB_SKIP_RE.search(str(report.longrepr)):
        _db_skips.append(report.nodeid)


def pytest_sessionfinish(session: pytest.Session) -> None:
    if _require_db() and _db_skips:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter) -> None:
    if not _db_skips:
        return
    terminalreporter.write_line(
        f"agents_memory: {len(_db_skips)} DB-backed test(s) skipped (set {_TEST_QA_DSN_ENV})"
    )
    if _require_db():
        terminalreporter.write_line(f"{_REQUIRE_DB_ENV}=1: failing the session")
