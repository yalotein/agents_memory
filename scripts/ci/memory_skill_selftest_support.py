"""Support for ``memory_skill_selftest.py``: the Skill client handle, the test-only
cleanup SQL scoped to the throwaway ``selftest`` identity, and the step recorders.
"""

from __future__ import annotations

import importlib.util
import os
import uuid
from pathlib import Path
from typing import Any

SKILL_CLIENT = (
    Path(__file__).resolve().parents[2]
    / "agents_memory"
    / "claude-code-skills"
    / "agents-memory"
    / "memory_client.py"
)


def _load_skill_client():
    """Import ``memory_client.py`` by file path (its parent dir has a hyphen)."""
    spec = importlib.util.spec_from_file_location("am_memory_skill_client", SKILL_CLIENT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_client = _load_skill_client()  # also puts the app root on sys.path
MemorySession = _client.MemorySession
ToolError = _client.ToolError
_content_to_obj = _client._content_to_obj
API_KEY_ENV = _client.API_KEY_ENV


def _session_env(plaintext: str) -> dict[str, str]:
    """The server subprocess environment: inherited, plus the throwaway key."""
    return {**os.environ, API_KEY_ENV: plaintext}


# The selftest's throwaway identity namespace. The cleanup guard below refuses
# to build DELETE statements for any other tenant.
SELFTEST_TENANT = "selftest"


def _resolve_app_dsn() -> str:
    """Resolve the runtime DSN (env or secrets.env). Never prints it."""
    from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn

    return resolve_dsn(APP_DSN_ENV)


def _resolve_owner_dsn() -> str:
    """The owner DSN for the test-only mint and cleanup: they write across tenants (Phase 12)."""
    from agents_memory.memory._dsn import MIGRATE_DSN_ENV, resolve_dsn

    return resolve_dsn(MIGRATE_DSN_ENV)


def _mint_selftest_key() -> tuple[str, str, str, str]:
    """Mint a throwaway ``sk_am_`` key. Returns ``(plaintext, key_id, tenant, user)``.

    The plaintext is returned to the caller for the server environment
    and is never printed. ``sub``/``tenant``/``user`` carry a
    run-unique suffix so the per-sub active-key cap can never collide across
    runs. The identity is self-consistent (``tenant == user``): the api_keys
    shared-scope trigger (migration 0005) rejects any other non-team key.
    """
    import sqlalchemy as sa

    from agents_memory.memory import keymint

    run = uuid.uuid4().hex[:12]
    tenant = user = f"{SELFTEST_TENANT}-{run}"
    engine = sa.create_engine(_resolve_owner_dsn())
    try:
        with engine.begin() as conn:
            plaintext, key_id = keymint.mint_key(
                conn,
                sub=f"{SELFTEST_TENANT}:{run}",
                tenant=tenant,
                user=user,
                label="memory-skill-selftest",
                agent_id="memory-skill-selftest",
            )
    finally:
        engine.dispose()
    return plaintext, key_id, tenant, user


def _content_id_select(
    tenant: str, user_id: str, investigation_id: str | None
) -> tuple[str, dict[str, Any]]:
    """TEST-ONLY scoped SELECT of the claim_content ids this identity's rows point
    at — from provenance citations AND general memories (``remember`` stores its
    content redactably, so a memory row also references ``claim_content``).
    ``claim_content`` has no scope columns, so its rows are reachable only through
    these scoped joins."""
    if tenant != SELFTEST_TENANT and not tenant.startswith(f"{SELFTEST_TENANT}-"):
        raise ValueError(f"refusing test cleanup for tenant {tenant!r}")
    params: dict[str, Any] = {"tenant": tenant, "user_id": user_id}
    inv = ""
    if investigation_id:
        params["investigation_id"] = investigation_id
        inv = " AND p.investigation_id = :investigation_id"
    return (
        (
            "SELECT p.content_id FROM agents_memory.claim_provenance p "
            f"WHERE p.tenant = :tenant AND p.user_id = :user_id{inv}"
            " AND p.content_id IS NOT NULL"
            " UNION SELECT m.content_id FROM agents_memory.memories m"
            " WHERE m.tenant = :tenant AND m.user_id = :user_id"
            " AND m.content_id IS NOT NULL"
        ),
        params,
    )


def _cleanup_statements(
    tenant: str, user_id: str, investigation_id: str | None, content_ids: list[str]
) -> list[tuple[str, dict[str, Any]]]:
    """TEST-ONLY, identity-scoped DELETEs for the selftest's rows.

    The store is append-only by design; this is the one sanctioned exception
    and it only ever targets the run-unique ``selftest`` identity. The guard
    refuses any other tenant. Statements are FK-ordered: provenance first (its
    ``content_id``/``source_id`` references would otherwise block the deletes
    of the rows they point at), then the general-memory rows (``memories``
    also references ``claim_content``, so it must go before the collected
    quote rows — ``claim_content`` is global, so it is only ever addressed
    through the ids selected under the same scope), then the other
    projections, the event log (investigation events scoped to the id, plus
    the identity's memory-verb events, whose event-group id is a uuid5 that
    never equals the investigation UUID), and the minted key.
    """
    if tenant != SELFTEST_TENANT and not tenant.startswith(f"{SELFTEST_TENANT}-"):
        raise ValueError(f"refusing test cleanup for tenant {tenant!r}")
    params: dict[str, Any] = {"tenant": tenant, "user_id": user_id}
    inv = ""
    if investigation_id:
        params["investigation_id"] = investigation_id
        inv = " AND investigation_id = :investigation_id"
    scope = "tenant = :tenant AND user_id = :user_id"
    stmts: list[tuple[str, dict[str, Any]]] = [
        (f"DELETE FROM agents_memory.claim_provenance WHERE {scope}{inv}", params),
        # General-memory rows have no investigation scope: their event-group id
        # is a uuid5 of (tenant, user, namespace, thread), never the inv UUID.
        (f"DELETE FROM agents_memory.memories WHERE {scope}", params),
    ]
    if content_ids:
        stmts.append(
            (
                "DELETE FROM agents_memory.claim_content WHERE id = ANY(CAST(:content_ids AS uuid[]))",
                {**params, "content_ids": [str(c) for c in content_ids]},
            )
        )
    stmts.extend(
        [
            (f"DELETE FROM agents_memory.findings WHERE {scope}{inv}", params),
            (f"DELETE FROM agents_memory.ruled_out WHERE {scope}{inv}", params),
            (f"DELETE FROM agents_memory.sources WHERE {scope}{inv}", params),
            (f"DELETE FROM agents_memory.investigation_events WHERE {scope}{inv}", params),
            (
                f"DELETE FROM agents_memory.investigation_events WHERE {scope}"
                + " AND verb IN ('memory_recorded', 'memory_forgotten')",
                params,
            ),
            (
                "DELETE FROM agents_memory.api_keys"
                + " WHERE id = :key_id AND tenant = :tenant AND user_id = :user_id",
                params,
            ),
        ]
    )
    return stmts


def _run_cleanup(tenant: str, user_id: str, investigation_id: str | None, key_id: str) -> int:
    """Execute the test-only cleanup; returns the number of rows removed."""
    import sqlalchemy as sa
    from sqlalchemy import text

    engine = sa.create_engine(_resolve_owner_dsn())
    removed = 0
    try:
        with engine.begin() as conn:
            select_sql, select_params = _content_id_select(tenant, user_id, investigation_id)
            content_ids = [str(r) for r in conn.execute(text(select_sql), select_params).scalars()]
            for sql, params in _cleanup_statements(tenant, user_id, investigation_id, content_ids):
                result = conn.execute(text(sql), {**params, "key_id": key_id})
                removed += result.rowcount or 0
    finally:
        engine.dispose()
    return removed


def _record(steps: list[tuple[str, bool, str]], name: str, ok: bool, evidence: str) -> None:
    steps.append((name, ok, evidence))
    print(f"{'PASS' if ok else 'FAIL'} {name} — {evidence}")


async def _call_step(
    steps: list[tuple[str, bool, str]],
    name: str,
    session: MemorySession,
    tool: str,
    args: dict[str, Any],
) -> dict[str, Any] | None:
    """Call a tool, recording a FAIL step on the closed envelope; else return the result."""
    try:
        return await session.call(tool, args)
    except ToolError as exc:
        _record(steps, name, False, str(exc))
        return None


def _recall_text(obj: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("what_matters_now", "decided", "still_open"):
        parts.extend(str(p) for p in (obj.get(key) or []))
    parts.append(str(obj.get("why") or ""))
    return "\n".join(parts)


def _honest_retrieval(obj: dict[str, Any]) -> tuple[bool, str]:
    """The retrieval trust contract: a degraded answer (a ``warnings[]`` code) must
    carry EMPTY results; a live answer must carry a results list (and for the
    corpus, the ``ragflow_corpus`` source tag)."""
    codes = [w.get("code") for w in obj.get("warnings") or []]
    if set(codes) & {
        "RAGFLOW_UNAVAILABLE",
        "RAGFLOW_UNCONFIGURED",
        "DATASET_UNAVAILABLE",
        "WORKSPACE_PREPARING",
    }:
        return obj.get("results") == [], f"degraded: {', '.join(codes)}"
    if "results" not in obj:
        return False, "no results key"
    if obj.get("source") not in (None, "ragflow_corpus"):
        return False, f"unexpected source {obj.get('source')!r}"
    return True, f"{len(obj.get('results') or [])} result(s)"
