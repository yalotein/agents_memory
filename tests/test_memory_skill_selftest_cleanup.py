"""The Skill selftest's cleanup statements: the test-only, identity-scoped DELETE contract
(``scripts/ci/memory_skill_selftest_support.py``). Hermetic; the transcript runner and the live
round-trip are in test_memory_skill_selftest.py."""

from __future__ import annotations

import uuid

import pytest

from scripts.ci import memory_skill_selftest_support as support

INV_ID = str(uuid.uuid4())
CONTENT_ID = str(uuid.uuid4())


def test_cleanup_statements_scope_and_order():
    stmts = support._cleanup_statements("selftest", "selftest-run", INV_ID, [CONTENT_ID])
    assert stmts, "cleanup must produce statements"
    tables = [sql.split()[2] for sql, _ in stmts]
    # claim_provenance first (its content_id/source_id FKs would otherwise block
    # the rows it points at), then memories (it also references claim_content,
    # so it must be deleted before the collected quote rows), then claim_content,
    # then the other projections, then the event log; api_keys is keyed by key id.
    assert tables.index("agents_memory.claim_provenance") < tables.index(
        "agents_memory.claim_content"
    )
    assert tables.index("agents_memory.memories") < tables.index("agents_memory.claim_content")
    for child in (
        "agents_memory.claim_provenance",
        "agents_memory.claim_content",
        "agents_memory.findings",
        "agents_memory.ruled_out",
        "agents_memory.sources",
        "agents_memory.memories",
    ):
        assert tables.index(child) < tables.index("agents_memory.investigation_events")
    assert tables[-1] == "agents_memory.api_keys"
    # Scope contract: every statement is identity-scoped, directly (tenant/user
    # in the SQL) or through the content ids collected under the same scope.
    for sql, params in stmts:
        assert params["tenant"] == "selftest"
        assert params["user_id"] == "selftest-run"
        if "claim_content" in sql:
            assert ":content_ids" in sql
            assert params["content_ids"] == [CONTENT_ID]
        else:
            assert ":tenant" in sql and ":user_id" in sql
    # investigation scope on the investigation-scoped data tables
    prov_sql = next(sql for sql, _ in stmts if "claim_provenance" in sql)
    assert "investigation_id = :investigation_id" in prov_sql
    # the memories delete and the memory-verb event delete are identity-scoped
    # (a memory's event-group id is a uuid5, never the investigation UUID)
    memories_sql = next(sql for sql, _ in stmts if sql.split()[2] == "agents_memory.memories")
    assert "investigation_id" not in memories_sql
    memory_event_stmts = [
        sql
        for sql, _ in stmts
        if sql.split()[2] == "agents_memory.investigation_events" and "verb IN" in sql
    ]
    assert memory_event_stmts and "investigation_id" not in memory_event_stmts[0]
    assert "'memory_recorded'" in memory_event_stmts[0]
    assert "'memory_forgotten'" in memory_event_stmts[0]
    # the api_keys row is keyed by the minted key id (bound at execution time)
    keys_sql = next(sql for sql, _ in stmts if sql.split()[2] == "agents_memory.api_keys")
    assert "id = :key_id" in keys_sql


def test_content_id_select_is_scoped():
    sql, params = support._content_id_select("selftest", "selftest-run", INV_ID)
    assert ":tenant" in sql and ":user_id" in sql
    assert "p.investigation_id = :investigation_id" in sql
    # both provenance citations and general memories reference claim_content
    assert "FROM agents_memory.claim_provenance" in sql
    assert "FROM agents_memory.memories" in sql
    assert "UNION" in sql
    assert params == {"tenant": "selftest", "user_id": "selftest-run", "investigation_id": INV_ID}
    with pytest.raises(ValueError):
        support._content_id_select("pilot", "owner", INV_ID)


def test_cleanup_statements_refuse_non_selftest_tenant():
    with pytest.raises(ValueError):
        support._cleanup_statements("pilot", "owner", INV_ID, [])


def test_cleanup_statements_without_investigation_id():
    # A failed start still leaves the key row; data deletes widen to the
    # (run-unique) identity so nothing lingers.
    stmts = support._cleanup_statements("selftest", "selftest-run", None, [])
    tables = [sql.split()[2] for sql, _ in stmts]
    assert "agents_memory.claim_content" not in tables  # nothing collected
    assert "agents_memory.memories" in tables
    assert "agents_memory.investigation_events" in tables
    assert all("investigation_id" not in sql for sql, _ in stmts)
