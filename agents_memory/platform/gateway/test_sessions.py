"""PgSessionStore and the seal helpers against the real QA Postgres (migrated to 0015)."""

from __future__ import annotations

import hashlib
import secrets
import time

import _repo_test_support as _support
import pytest
import sqlalchemy as sa
from _repo_test_support import requires_db

from agents_memory.memory.db import create_engine
from agents_memory.platform.gateway.sessions import PgSessionStore, seal, unseal


@pytest.fixture(scope="module")
def engine():
    eng = create_engine(_support._APP_URL)
    yield eng
    with eng.begin() as conn:
        conn.execute(sa.text("DELETE FROM gateway_sessions WHERE account_id LIKE 'acct\\_%'"))
    eng.dispose()


def _session(account: str) -> dict:
    return {
        "account_id": account,
        "account_label": f"{account}@example.test",
        "workspace_id": "team_t",
        "workspace_name": "Team T",
        "workspace_kind": "team",
        "dataset_id": "ds_1",
        "credential_kind": "personal_key",
        "credential": "sk_am_" + "k" * 40,
        "expires_at": time.time() + 60,
    }


def _raw(engine, account: str):
    with engine.connect() as conn:
        return conn.execute(
            sa.text(
                "SELECT session_hash, sealed_credential FROM gateway_sessions WHERE account_id = :a"
            ),
            {"a": account},
        ).one()


def test_seal_round_trip_binds_to_session_id():
    sealed = seal("sid-A" * 8, "sk_am_" + "a" * 40)
    assert b"sk_am_" not in sealed and unseal("sid-A" * 8, sealed) == "sk_am_" + "a" * 40
    with pytest.raises(ValueError):
        unseal("sid-B" * 8, sealed)
    with pytest.raises(ValueError):
        unseal("sid-A" * 8, sealed[:-1] + bytes([sealed[-1] ^ 1]))


@requires_db
def test_put_get_survives_a_new_store_instance(engine):  # a fresh instance == restart
    sid = secrets.token_urlsafe(32)
    PgSessionStore(engine).put(sid, _session(account="acct_t1"), ttl_s=60)
    got = PgSessionStore(engine).get(sid)
    assert got["dataset_id"] == "ds_1" and got["credential"] == "sk_am_" + "k" * 40
    assert got["account_label"] == "acct_t1@example.test" and got["expires_at"] > time.time()
    row = _raw(engine, "acct_t1")
    assert row.session_hash == hashlib.sha256(sid.encode()).hexdigest()
    assert b"sk_am_" not in bytes(row.sealed_credential)
    PgSessionStore(engine).delete(sid)
    assert PgSessionStore(engine).get(sid) is None


@requires_db
def test_per_account_cap_keeps_the_newest_five(engine):
    store = PgSessionStore(engine)
    sids = [secrets.token_urlsafe(32) for _ in range(6)]
    for s in sids:
        store.put(s, _session(account="acct_cap"), ttl_s=60)
    assert store.get(sids[0]) is None and store.get(sids[5]) is not None
    assert all(store.get(s) is not None for s in sids[1:])


@requires_db
def test_expired_rows_go_on_get_and_on_sweep(engine):
    store = PgSessionStore(engine)
    store.put("e1" * 22, _session(account="acct_exp"), ttl_s=-1)
    store.put("e2" * 22, _session(account="acct_exp"), ttl_s=-1)
    assert store.get("e1" * 22) is None and store.sweep() >= 1
