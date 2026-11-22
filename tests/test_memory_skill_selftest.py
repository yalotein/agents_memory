"""Tests for the Skill selftest (``scripts/ci/memory_skill_selftest.py``), moved with it in P4-11.

Hermetic: the scoped cleanup-statement builder and the transcript runner (scripted
session). Live (DB-gated): ``cmd_selftest`` against the real QA Postgres.
"""

from __future__ import annotations

import importlib.util
import tomllib
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "agents_memory" / "claude-code-skills" / "agents-memory"


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(f"_loaded_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


selftest = _load(ROOT / "scripts/ci/memory_skill_selftest.py")
from scripts.ci import memory_skill_selftest_support as support

FAKE_KEY = "sk_am_fake_selftest_key"
INV_ID = str(uuid.uuid4())
PROV_ID = str(uuid.uuid4())
CONTENT_ID = str(uuid.uuid4())
KEY_ID = str(uuid.uuid4())
MEMORY_ID = str(uuid.uuid4())
CLAIM = "selftest claim: the coupling reads on the 2019 manual"
QUOTE = "the model Y19 employs a rotary coupling between drive and output stages"
FINDING = "selftest finding: the 2019 manual is prior art for the claim"
DIRECTION = "selftest direction: design-around via magnetic coupling"
TITLE = "selftest investigation"
NOTE = "selftest note: prefer pytest for the wedge test suite"
NOTE_NS = "selftest-ns"
NOTE_THREAD = "selftest-thread"

_LLM_ENV_VARS = (
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "RAGFLOW_LLM_API_KEY",
    "RAGFLOW_LLM_BASE_URL",
    "AGENTS_MEMORY_RECALL_MODEL",
)


@pytest.fixture(autouse=True)
def _force_heuristic_recall(monkeypatch: pytest.MonkeyPatch) -> None:
    """The live recall narrates with a real LLM when one is configured; clear the
    LLM env so recall always takes the deterministic heuristic path here."""
    for var in _LLM_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def _testpaths() -> list[str]:
    return tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["pytest"]["ini_options"][
        "testpaths"
    ]


def test_selftest_lives_outside_the_driver():
    assert not hasattr(_load(SKILL / "memory_client.py"), "cmd_selftest")
    assert hasattr(_load(ROOT / "scripts/ci/memory_skill_selftest.py"), "cmd_selftest")


def test_skill_dir_is_collected():
    assert "agents_memory/claude-code-skills/agents-memory" in _testpaths()


# ---------------------------------------------------------------------------
# Scripted stdio session (mimics MemorySession without a subprocess).
# ---------------------------------------------------------------------------


class _ScriptedSession:
    """Returns canned tool payloads; ``get_provenance`` flips after redact and
    the general-memory recall drops its note after forget."""

    def __init__(self, *, env, **kwargs):
        # The key travels only in the server environment, never as a tool argument.
        assert env[support.API_KEY_ENV] == FAKE_KEY, "selftest must use the minted throwaway key"
        self.calls: list[tuple[str, dict]] = []
        self._redacted = False
        self._note_forgotten = False
        self.responses = {
            "list_investigations": lambda a: {
                "investigations": []
                if not self._redacted
                else [
                    {
                        "id": INV_ID,
                        "title": TITLE,
                        "finding_count": 1,
                        "ruled_out_count": 1,
                        "provenance_count": 1,
                        "last_activity": "2026-09-27T00:00:00+00:00",
                    }
                ]
            },
            "start_investigation": lambda a: {
                "investigation_id": a.get("investigation_id") or INV_ID,
                "tenant": "selftest",
                "user_id": "selftest-run",
                "event_id": str(uuid.uuid4()),
                "title": a.get("title"),
            },
            "record_finding": lambda a: {
                "event_id": str(uuid.uuid4()),
                "summary": a["summary"],
                "status": a.get("status", "open"),
            },
            "record_ruled_out": lambda a: {
                "event_id": str(uuid.uuid4()),
                "direction": a["direction"],
            },
            "record_claim_provenance": lambda a: {
                "event_id": str(uuid.uuid4()),
                "claim": a["claim"],
                "stance": a.get("stance", "uncertain"),
                "provenance_id": PROV_ID,
                "content_id": CONTENT_ID,
                "source_id": str(uuid.uuid4()),
            },
            "recall_investigation": self._recall,
            "get_provenance": self._provenance,
            "redact_quote": self._redact,
            "list_ruled_out": lambda a: {
                "investigation_id": a["investigation_id"],
                "ruled_out": [{"direction": DIRECTION, "reason": "fails the torque spec"}],
            },
            "remember": self._remember,
            "recall_memory": self._recall_memories,
            "forget": self._forget,
            "list_memory_threads": self._list_my_memory,
            "search_memory": lambda a: {
                "query": a["query"],
                "results": [],
                "warnings": [{"code": "RAGFLOW_UNCONFIGURED"}],
            },
            "search_documents": lambda a: {
                "query": a["query"],
                "results": [],
                "warnings": [{"code": "RAGFLOW_UNCONFIGURED"}],
            },
            # list_workspaces: the throwaway identity belongs to no team, so only its
            # personal workspace is truth.
            "list_workspaces": lambda a: {
                "workspaces": [{"workspace_id": "selftest", "kind": "personal"}]
            },
        }

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def call(self, tool, args):
        self.calls.append((tool, dict(args)))
        assert "api_key" not in args, "credentials never ride in tool arguments"
        return self.responses[tool](args)

    def _note(self) -> dict:
        return {
            "memory_id": MEMORY_ID,
            "namespace": NOTE_NS,
            "thread_id": NOTE_THREAD,
            "kind": "note",
            "content": NOTE,
            "tags": {"origin": "selftest"},
            "status": "active",
            "event_id": str(uuid.uuid4()),
            "created_at": "2026-09-27T00:00:00+00:00",
        }

    def _remember(self, args):
        assert args["text"] == NOTE
        return {
            "memory_id": MEMORY_ID,
            "namespace": args.get("namespace", "default"),
            "thread_id": args.get("thread_id", "default"),
            "kind": args.get("kind", "note"),
            "status": "active",
        }

    def _recall_memories(self, args):
        if not args:  # no namespace/thread: the latest thread (the old recall_latest)
            return self._recall_latest(args)
        rows = [] if self._note_forgotten else [self._note()]
        if not args.get("all_threads") and (
            args.get("namespace", "default") != NOTE_NS
            or args.get("thread_id", "default") != NOTE_THREAD
        ):
            rows = []
        return {
            "namespace": args.get("namespace", "default"),
            "thread_id": args.get("thread_id", "default"),
            "memories": rows,
        }

    def _forget(self, args):
        assert args["memory_id"] == MEMORY_ID
        self._note_forgotten = True
        return {"memory_id": MEMORY_ID, "status": "forgotten"}

    def _recall_latest(self, args):
        return {
            "namespace": None if self._note_forgotten else NOTE_NS,
            "thread_id": None if self._note_forgotten else NOTE_THREAD,
            "memories": [] if self._note_forgotten else [self._note()],
        }

    def _list_my_memory(self, args):
        return {
            "summaries": [
                {
                    "namespace": NOTE_NS,
                    "thread_id": NOTE_THREAD,
                    "memory_count": 0 if self._note_forgotten else 1,
                    "last_activity": "2026-09-27T00:00:00+00:00",
                }
            ]
        }

    def _recall(self, args):
        why = "windowed delta" if args.get("since") else "because the manual shows the coupling"
        return {
            "investigation_id": args["investigation_id"],
            "what_matters_now": [FINDING],
            "decided": [],
            "still_open": [],
            "why": why,
        }

    def _provenance(self, args):
        return {
            "investigation_id": args["investigation_id"],
            "claim": args["claim"],
            "provenance": [
                {
                    "provenance_id": PROV_ID,
                    "claim": CLAIM,
                    "stance": "support",
                    "source_ref": "Y19-manual",
                    "source_version": None,
                    "locator": {"page": 12},
                    "patent_claim_no": None,
                    "confidence": 0.5,
                    "jurisdiction": None,
                    "created_at": "2026-09-27T00:00:00+00:00",
                    "quote": None if self._redacted else QUOTE,
                    "redacted": self._redacted,
                }
            ],
        }

    def _redact(self, args):
        assert args["provenance_id"] == PROV_ID
        self._redacted = True
        return {"provenance_id": PROV_ID, "content_id": CONTENT_ID, "redacted": True}


# ---------------------------------------------------------------------------
# Cleanup statement builder — the test-only, identity-scoped DELETE contract.
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Selftest transcript (scripted session, no DB).
# ---------------------------------------------------------------------------


def _patch_selftest_env(monkeypatch, cleanup_result=9, mint=None):
    """Mint + DSN + session fakes; returns recorded state."""
    state = {"cleanup_calls": [], "sessions": []}

    monkeypatch.setattr(
        selftest,
        "_resolve_app_dsn",
        lambda: "postgresql+psycopg://selftest:selftest@127.0.0.1:1/selftest",
    )
    monkeypatch.setattr(
        selftest,
        "_resolve_owner_dsn",
        lambda: "postgresql+psycopg://owner:owner@127.0.0.1:1/selftest",
    )
    monkeypatch.setattr(
        selftest,
        "_mint_selftest_key",
        mint or (lambda: (FAKE_KEY, KEY_ID, "selftest", "selftest-run")),
    )

    def _cleanup(tenant, user_id, investigation_id, key_id):
        state["cleanup_calls"].append((tenant, user_id, investigation_id, key_id))
        if isinstance(cleanup_result, Exception):
            raise cleanup_result
        return cleanup_result

    monkeypatch.setattr(selftest, "_run_cleanup", _cleanup)

    def _session_factory(**kwargs):
        session = _ScriptedSession(**kwargs)
        state["sessions"].append(session)
        return session

    monkeypatch.setattr(selftest, "MemorySession", _session_factory)
    return state


def test_selftest_pass_transcript(monkeypatch, capsys):
    state = _patch_selftest_env(monkeypatch)
    rc = selftest.cmd_selftest()
    out = capsys.readouterr().out

    assert rc == 0
    expected = [
        "list-baseline",
        "list-my-teams",
        "start",
        "record-finding",
        "record-ruled-out",
        "record-provenance",
        "remember",
        "recall",
        "recall-window",
        "provenance",
        "redact-quote",
        "provenance-after-redact",
        "ruled-out",
        "list-after",
        "recall-memories",
        "recall-cross-scope",
        "list-my-memory",
        "recall-latest",
        "search-memory",
        "search-corpus",
        "forget",
        "recall-after-forget",
        "cleanup",
    ]
    for step in expected:
        assert f"PASS {step}" in out, f"missing PASS line for {step}"
    assert "FAIL" not in out
    assert "SELFTEST: PASS" in out
    # The transcript must never contain the key material.
    assert FAKE_KEY not in out
    # Two separate stdio sessions: one for writes, one for reads.
    assert len(state["sessions"]) == 2
    assert {t for t, _ in state["sessions"][0].calls} == {
        "list_investigations",
        "list_workspaces",
        "start_investigation",
        "record_finding",
        "record_ruled_out",
        "record_claim_provenance",
        "remember",
    }
    assert {t for t, _ in state["sessions"][1].calls} == {
        "recall_investigation",
        "get_provenance",
        "redact_quote",
        "list_ruled_out",
        "list_investigations",
        "recall_memory",
        "list_memory_threads",
        "search_memory",
        "search_documents",
        "forget",
    }
    # Cleanup ran against the throwaway identity and the started investigation.
    assert state["cleanup_calls"] == [("selftest", "selftest-run", INV_ID, KEY_ID)]


def test_selftest_fail_transcript_when_recall_loses_finding(monkeypatch, capsys):
    state = _patch_selftest_env(monkeypatch)

    def _empty_recall(args):
        return {
            "investigation_id": args["investigation_id"],
            "what_matters_now": [],
            "decided": [],
            "still_open": [],
            "why": "",
        }

    original_factory = selftest.MemorySession

    def _factory(**kwargs):
        session = original_factory(**kwargs)
        session.responses["recall_investigation"] = _empty_recall
        return session

    monkeypatch.setattr(selftest, "MemorySession", _factory)
    rc = selftest.cmd_selftest()
    out = capsys.readouterr().out

    assert rc == 1
    assert "FAIL recall" in out
    assert "SELFTEST: FAIL" in out
    # A failed round-trip still cleans up its rows (no test residue).
    assert state["cleanup_calls"] == [("selftest", "selftest-run", INV_ID, KEY_ID)]


def test_selftest_cleanup_failure_marks_fail(monkeypatch, capsys):
    _patch_selftest_env(monkeypatch, cleanup_result=RuntimeError("boom"))
    rc = selftest.cmd_selftest()
    out = capsys.readouterr().out
    assert rc == 1
    assert "FAIL cleanup" in out


def test_selftest_without_dsn_exits_2(monkeypatch, capsys):
    called = {"minted": False}

    def _mint():
        called["minted"] = True
        return (FAKE_KEY, KEY_ID, "selftest", "selftest-run")

    def _no_dsn():
        raise RuntimeError("AGENTS_MEMORY_DSN requires an explicit QA test target.")

    monkeypatch.setattr(selftest, "_mint_selftest_key", _mint)
    monkeypatch.setattr(selftest, "_resolve_app_dsn", _no_dsn)
    rc = selftest.cmd_selftest()
    assert rc == 2
    assert "AGENTS_MEMORY_DSN" in capsys.readouterr().err
    assert called["minted"] is False


# ---------------------------------------------------------------------------
# Live round-trip against a real Postgres (skipped when no DSN is configured).
# ---------------------------------------------------------------------------

try:
    from agents_memory.memory._dsn import APP_DSN_ENV, resolve_dsn

    resolve_dsn(APP_DSN_ENV)
    _DSN_AVAILABLE = True
except Exception:  # pragma: no cover - depends on developer environment
    _DSN_AVAILABLE = False

requires_db = pytest.mark.skipif(
    not _DSN_AVAILABLE, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)


@requires_db
def test_live_selftest_roundtrip(capsys):
    """Real end-to-end: mint key, run server over stdio, assert, clean up."""
    rc = selftest.cmd_selftest()
    out = capsys.readouterr().out
    assert "SELFTEST: PASS" in out
    assert rc == 0
    # The transcript must never contain key material.
    assert "sk_am_" not in out
    # And the rows are actually gone (the cleanup step ran and reported rows).
    assert "PASS cleanup" in out
