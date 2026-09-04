"""Repo-root pytest policy hooks.

DSN-down behavior: the credential-endpoint tests in
``extensions/custom_services/langchain_agent/test_provision_key.py`` exercise
the real endpoints, which open a DB connection *before* calling the (mocked)
keymint — so even the "mocked" tests need a configured ``AGENTS_MEMORY_DSN`` to
pass. When no DSN is configured (fresh checkout, lint-only environments), skip
exactly those tests instead of failing. The auth-gate tests, the two tests
that assert the DSN-unset error envelope, and the magic-link tests do not
touch the DB and still run; the full-DB integration test guards itself with
its own ``requires_db`` skip marker.
"""

from __future__ import annotations

import pytest

from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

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
        # Guards itself with the module-level requires_db skip marker.
        "test_provision_key_integration_creates_verifiable_key",
    }
)


def _dsn_configured() -> bool:
    try:
        resolve_dsn(APP_DSN_ENV)
    except RuntimeError:
        return False
    return True


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if _dsn_configured():
        return
    skip = pytest.mark.skip(
        reason=f"{APP_DSN_ENV} not configured (env or secrets.env); set it to run"
    )
    for item in items:
        if (
            item.module is not None
            and item.module.__name__.endswith("test_provision_key")
            and item.name.split("[")[0] not in _PROVISION_KEY_DSN_FREE
        ):
            item.add_marker(skip)
