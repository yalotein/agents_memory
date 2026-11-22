"""Agent deadline, usage, idempotent replay and RAGFlow outage as a warning (P8-6, O5-F3..F5).

Real QA Postgres (rolled back); RAGFlow is reached at a real closed port.
"""

from __future__ import annotations

import time

import _repo_test_support as _support
import pytest
import sqlalchemy as sa
from _repo_test_support import requires_db

from agents_memory.auth.principal import Principal
from agents_memory.memory.errors import MemoryError
from agents_memory.memory.ragflow_index import RagflowIndex
from agents_memory.memory.ragflow_tenants import RagflowTenants, tenant_email
from agents_memory.memory.repo import MemoryRepo
from agents_memory.memory.token_vault import TokenVault
from agents_memory.platform import agent_graph as g
from agents_memory.platform import orchestrator as o


def test_deadline_caps_call_timeout_and_expires():
    d = g.Deadline(0.05)
    assert 0 < d.call_timeout(cap=30) <= 0.05
    time.sleep(0.06)
    with pytest.raises(g.AgentUnavailable) as e:
        d.call_timeout()
    assert e.value.reason == "timeout"


@pytest.mark.parametrize(
    "raw,want", [(None, 60.0), ("0", 1.0), ("999", 300.0), ("abc", 60.0), ("12", 12.0)]
)
def test_deadline_seconds(raw, want):
    assert (
        g.deadline_seconds({} if raw is None else {"AGENTS_MEMORY_AGENT_DEADLINE_S": raw}) == want
    )


def test_add_usage_counts_calls_without_usage_field():
    u = {"model_calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
    g.add_usage(u, None)
    g.add_usage(u, {"usage": {"prompt_tokens": 10, "completion_tokens": 5}})
    assert u == {"model_calls": 2, "prompt_tokens": 10, "completion_tokens": 5}


def test_llm_reply_recovered_by_exact_prefix():
    msg = "q\nassistant said: tricky"
    assert o.stored_reply(f"user said: {msg}\nassistant said: real answer", msg) == "real answer"
    assert o.stored_reply("user said: other\nassistant said: x", msg) is None


@pytest.fixture
def conn():
    """An owner transaction switched to am_app (row-level security applies), rolled back."""
    engine = sa.create_engine(
        _support._OWNER_URL, connect_args={"options": "-csearch_path=agents_memory"}
    )
    connection = engine.connect()
    trans = connection.begin()
    connection.execute(sa.text("SET LOCAL ROLE am_app"))
    try:
        yield connection
    finally:
        trans.rollback()
        connection.close()
        engine.dispose()


@pytest.fixture
def repo(conn):
    return MemoryRepo.bound(conn)


@pytest.fixture
def team_principal(conn):
    team = _support._seed_team(
        conn, {"sub-budget": "owner"}
    )  # a real member: the context gate admits it
    return Principal(
        principal_id="sub-budget", tenant_id=team, user_id="sub-budget", auth_method="api_key"
    )


@_support.owner_seed
def _memory_count(conn, principal) -> int:
    return conn.execute(
        sa.text("SELECT count(*) FROM agents_memory.memories WHERE tenant = :t"),
        {"t": principal.tenant_id},
    ).scalar()


@requires_db
def test_memory_mode_replay_returns_same_row_without_write(conn, repo, team_principal, monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_AGENT_MODE", "memory")
    a = o.run_agent_step(team_principal, "t1", "hello", repo, idempotency_key="agent:K")
    n = _memory_count(conn, team_principal)
    b = o.run_agent_step(team_principal, "t1", "hello", repo, idempotency_key="agent:K")
    assert (
        b["recorded_memory_id"] == a["recorded_memory_id"] and b["replayed"] and not a["replayed"]
    )
    assert _memory_count(conn, team_principal) == n == 1


@requires_db
def test_replay_with_other_message_conflicts(repo, team_principal, monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_AGENT_MODE", "memory")
    o.run_agent_step(team_principal, "t2", "one", repo, idempotency_key="agent:K2")
    with pytest.raises(MemoryError) as e:
        o.run_agent_step(team_principal, "t2", "two", repo, idempotency_key="agent:K2")
    assert (
        e.value.code.value == "CONFLICT" and e.value.detail.details["object"] == "idempotency_key"
    )


@requires_db
def test_llm_mode_replay_returns_stored_reply_without_model_call(repo, team_principal, monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_AGENT_MODE", "llm")
    first = g.run_graph_step(
        team_principal,
        "t4",
        "q",
        repo,
        reply=lambda m, mem, corpus: "first answer",
        idempotency_key="agent:K4",
    )
    monkeypatch.setattr(g, "_reply", lambda *a, **k: pytest.fail("model called on replay"))
    again = o.run_agent_step(team_principal, "t4", "q", repo, idempotency_key="agent:K4")
    assert again["response"] == "first answer" and again["replayed"]
    assert again["recorded_memory_id"] == first["recorded_memory_id"]
    assert again["usage"] == {"model_calls": 0, "prompt_tokens": 0, "completion_tokens": 0}


@requires_db
def test_llm_mode_ragflow_down_is_warning(conn, team_principal, free_port):
    index = RagflowIndex(api_key="closed-port", base_url=f"http://127.0.0.1:{free_port}")
    down = MemoryRepo.bound(conn, index=index)
    with _support.as_owner(conn):  # seeds bypass RLS
        down.bind_dataset(
            team_principal.tenant_id, "ds-behind-closed-port"
        )  # resolution succeeds, retrieval fails
    # P10-12: documents are served only from the workspace's own active tenant (same closed port).
    vault = TokenVault({"k1": b"k" * 32}, "k1")
    index.attach_tenants(
        RagflowTenants(
            down, admin=None, vault=vault, salt=b"s", api_url=index._base_url, profile=None
        )
    )
    scope = team_principal.tenant_id
    with _support.as_owner(conn):
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.ragflow_tenants (scope_id, ragflow_email, token_sealed, status)"
                " VALUES (:s, :e, :t, 'active')"
            ),
            {"s": scope, "e": tenant_email(scope, b"s"), "t": vault.seal(scope, "tok")},
        )
    out = g.run_graph_step(
        team_principal, "t3", "q", down, reply=lambda m, mem, corpus: "memory only answer"
    )
    assert out["corpus"] == [] and [w["code"] for w in out["warnings"]] == ["RAGFLOW_UNAVAILABLE"]
    assert out["response"] == "memory only answer" and out["usage"]["model_calls"] == 0
