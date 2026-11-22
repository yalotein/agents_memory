"""MinerU env auto-provisioning is retired in the vendored RAGFlow tree.

Even when MINERU_* variables are set in the environment, no code path may
create a MinerU provider for a tenant. This runs against an isolated local QA
RAGFlow Postgres: it snapshots the
tenant's MinerU rows, calls both env-provisioning entry points with dummy
MINERU_* variables set, and asserts nothing came back and nothing was written.
The upstream parser code itself stays in the tree for upstream syncs; it only
runs when a tenant still has an explicit MinerU provider row.

Skips unless a disposable QA DSN and explicit opt-in are supplied.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from ragflow_qa_support import disposable_ragflow_qa_target

# Match how restart_ragflow.sh launches the services, so the vendored peewee
# layer resolves the same Postgres as the running system. Must be set before
# the vendored modules are imported (they read it at import time).
os.environ.setdefault("DB_TYPE", "postgres")
os.environ.setdefault("DOC_ENGINE", "elasticsearch")
os.environ.setdefault("STORAGE_IMPL", "AWS_S3")

ROOT = Path(__file__).resolve().parents[1]
RAGFLOW = ROOT / "ragflow"

DUMMY_ENV = {
    "MINERU_API_TOKEN": "dummy-token-that-must-be-ignored",
    "MINERU_API_BASE": "https://mineru.net",
    "MINERU_MODEL_VERSION": "vlm",
}


@pytest.fixture
def ragflow_qa_target(monkeypatch):
    return disposable_ragflow_qa_target(monkeypatch=monkeypatch)


@pytest.fixture
def tenant_id(ragflow_qa_target) -> str:
    pytest.importorskip("psycopg2", reason="requires psycopg2")
    pytest.importorskip("peewee", reason="needs the vendored RAGFlow tree importable")
    import psycopg2

    conn = psycopg2.connect(ragflow_qa_target["dsn"])
    try:
        with conn.cursor() as cur:
            cur.execute(
                "select t.id from tenant t join tenant_llm l on l.tenant_id=t.id "
                "where t.embd_id is not null limit 1"
            )
            row = cur.fetchone()
            if not row:
                cur.execute("select id from tenant limit 1")
                row = cur.fetchone()
            assert row, "no tenant in the database"
            return row[0]
    finally:
        conn.close()


@pytest.fixture
def db_conn(tenant_id, ragflow_qa_target):
    import psycopg2

    conn = psycopg2.connect(ragflow_qa_target["dsn"])
    yield conn
    conn.close()


SNAPSHOT_SQL = {
    # table -> (column holding the provider link, provider filter join)
    "tenant_model": ("provider_id", "join tenant_model_provider p on t.provider_id=p.id"),
    "tenant_model_instance": ("provider_id", "join tenant_model_provider p on t.provider_id=p.id"),
    "tenant_model_provider": ("id", ""),
}
LEGACY_SQL = "select llm_name from tenant_llm t where t.tenant_id=%s and t.llm_factory='MinerU'"


def _mineru_ids(conn, tenant_id: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    with conn.cursor() as cur:
        for table, (col, join) in SNAPSHOT_SQL.items():
            if join:
                cur.execute(
                    f"select t.id from {table} t {join} "
                    "where p.tenant_id=%s and p.provider_name='MinerU'",
                    (tenant_id,),
                )
            else:
                cur.execute(
                    f"select id from {table} where tenant_id=%s and provider_name='MinerU'",
                    (tenant_id,),
                )
            out[table] = {r[0] for r in cur.fetchall()}
        cur.execute(LEGACY_SQL, (tenant_id,))
        out["tenant_llm"] = {r[0] for r in cur.fetchall()}
    return out


def _drop_new_rows(conn, tenant_id: str, before: dict[str, set[str]]) -> None:
    """Remove only new rows belonging to the tenant isolated by this test."""
    with conn.cursor() as cur:
        cur.execute(
            "select id from tenant_model_provider where tenant_id=%s and provider_name='MinerU'",
            (tenant_id,),
        )
        new_providers = {r[0] for r in cur.fetchall()} - before["tenant_model_provider"]
        for pid in new_providers:
            cur.execute("delete from tenant_model where provider_id=%s", (pid,))
            cur.execute("delete from tenant_model_instance where provider_id=%s", (pid,))
            cur.execute("delete from tenant_model_provider where id=%s", (pid,))
        cur.execute(
            "select llm_name from tenant_llm where tenant_id=%s and llm_factory='MinerU' and "
            "llm_name like 'mineru-from-env%%'",
            (tenant_id,),
        )
        for (name,) in cur.fetchall():
            if name not in before["tenant_llm"]:
                cur.execute(
                    "delete from tenant_llm where tenant_id=%s and llm_factory='MinerU' and llm_name=%s",
                    (tenant_id, name),
                )
    conn.commit()


@pytest.mark.ragflow
def test_env_provisioning_creates_no_mineru_provider(tenant_id, db_conn, monkeypatch):
    for key, value in DUMMY_ENV.items():
        monkeypatch.setenv(key, value)
    sys.path.insert(0, str(RAGFLOW))
    try:
        from api.db.joint_services.tenant_model_service import ensure_mineru_from_env
        from api.db.services.tenant_llm_service import TenantLLMService
    finally:
        sys.path.remove(str(RAGFLOW))

    before = _mineru_ids(db_conn, tenant_id)
    try:
        joint = ensure_mineru_from_env(tenant_id)
        assert joint is None, f"joint ensure_mineru_from_env provisioned: {joint}"
        legacy = TenantLLMService.ensure_mineru_from_env(tenant_id)
        assert legacy is None, f"legacy ensure_mineru_from_env provisioned: {legacy}"
        after = _mineru_ids(db_conn, tenant_id)
        assert after == before, f"new MinerU rows: { {k: after[k] - before[k] for k in after} }"
    finally:
        _drop_new_rows(db_conn, tenant_id, before)


def test_mineru_cleanup_never_deletes_another_tenants_provider():
    class Cursor:
        def __init__(self):
            self.rows = []
            self.deletes = []

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def execute(self, sql, params=None):
            if sql.startswith("select id from tenant_model_provider"):
                # Model both possible query behaviors so the assertion catches
                # a regression that removes the tenant predicate.
                self.rows = (
                    [("new-current-tenant",)]
                    if "tenant_id=%s" in sql
                    else [("existing-other-tenant",), ("new-current-tenant",)]
                )
            elif sql.startswith("select llm_name from tenant_llm"):
                self.rows = []
            elif sql.startswith("delete from"):
                self.deletes.append((sql, params))

        def fetchall(self):
            return self.rows

    class Connection:
        def __init__(self):
            self.cursor_instance = Cursor()
            self.committed = False

        def cursor(self):
            return self.cursor_instance

        def commit(self):
            self.committed = True

    conn = Connection()
    _drop_new_rows(conn, "current-tenant", {"tenant_model_provider": set(), "tenant_llm": set()})
    provider_deletes = [
        p
        for sql, p in conn.cursor_instance.deletes
        if sql == "delete from tenant_model_provider where id=%s"
    ]
    assert provider_deletes == [("new-current-tenant",)]
    assert conn.committed


def test_constants_declare_no_mineru_env_keys():
    sys.path.insert(0, str(RAGFLOW))
    try:
        from common.constants import MINERU_ENV_KEYS
    finally:
        sys.path.remove(str(RAGFLOW))
    assert MINERU_ENV_KEYS == [], (
        "MINERU_ENV_KEYS must be empty so no environment can auto-provision MinerU"
    )
