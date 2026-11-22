"""Shared helpers and fixtures for the split ``test_auth_app.py`` suites (pure move)."""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn

# The sk_am_ auth tests exercise the REAL Postgres api_keys store (minted rows
# are deleted in fixture teardown). Skip cleanly when no DSN is configured.
try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)


class _EmptyRetentionIndex:
    is_noop = False

    def list_corpus_documents(self, _team: str, bind: bool = True) -> dict:
        return {"dataset_id": "qa-empty-dataset", "documents": []}

    def delete_memory(self, _team: str, _event_id: str) -> bool:
        return True

    def delete_corpus_document(self, _dataset: str, _document: str) -> bool:
        return True


def _cleanup_retention_api_fixture(engine: sa.Engine, team: str, users: list[str]) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.text("DELETE FROM agents_memory.investigation_events WHERE tenant=:t"), {"t": team}
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.team_policies WHERE tenant=:t"), {"t": team}
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.api_keys WHERE tenant = ANY(:users)"),
            {"users": users},
        )
        conn.execute(sa.text("DELETE FROM agents_memory.memberships WHERE tenant=:t"), {"t": team})
        conn.execute(sa.text("DELETE FROM agents_memory.teams WHERE tenant=:t"), {"t": team})
        conn.execute(
            sa.text("DELETE FROM agents_memory.membership_events WHERE tenant=:t"), {"t": team}
        )
        conn.execute(
            sa.text("DELETE FROM agents_memory.accounts WHERE user_id = ANY(:users)"),
            {"users": users},
        )


def _mint(*, sub: str = "user-123") -> str:
    """A native session token that :func:`_fake_session` resolves to ``sub``."""
    return f"ams_tok-{sub}"


def _fake_session(credential: str) -> tuple:
    """``live_principal._resolve_session`` without Postgres: ``ams_tok-<sub>`` is ``sub``."""
    from agents_memory.auth.principal import principal_from_account
    from agents_memory.platform.auth import live_principal

    if not credential.startswith("ams_tok-"):
        raise live_principal._unauthorized("session")
    sub = credential.removeprefix("ams_tok-")
    return principal_from_account(sub), {
        "sub": sub,
        "email": "user@example.com",
        "am_session": True,
    }


class _FakeRepo:
    """Minimal in-memory stand-in for the MemoryRepo seam behind /agent."""

    def __init__(self) -> None:
        self.memories: list[dict] = []

    def recall_memories(self, scope, *, query=None, kind=None, limit=10):
        return [
            {"memory_id": m["memory_id"], "kind": m["kind"], "content": m["content"]}
            for m in self.memories
        ][:limit]

    def record_memory(self, scope, content, *, kind="note", tags=None, **kw):
        memory = {
            "memory_id": f"mem-{len(self.memories) + 1}",
            "kind": kind,
            "content": content,
        }
        self.memories.append(memory)
        return memory


def _fake_repo_factory():
    """Return a factory returning ONE shared fake repo per test (stateful)."""
    shared = _FakeRepo()
    return lambda: shared
