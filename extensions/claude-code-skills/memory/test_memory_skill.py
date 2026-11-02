"""Tests for the agents-memory skill driver (``memory_client.py``).

The skill directory uses a hyphen (``extensions/claude-code-skills``) so it is
not an importable package; the driver is loaded by file path, the same recipe as
``tests/test_auto_commit_porcelain.py``.

Two layers:

* **Hermetic unit tests** — parser shapes, MCP result extraction, the closed
  error-envelope check, the scoped cleanup-statement builder, and the selftest
  transcript runner (scripted fake session; no DB, no subprocess, no secrets).
* **Live round-trip** (DB-gated, self-skips without ``AGENTS_MEMORY_DSN``) —
  runs ``cmd_selftest`` for real against Postgres: mint throwaway key, two stdio
  sessions (write, then read), redact, list, then the test-only cleanup. Rows
  are removed afterwards; the plaintext key is never printed.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import uuid
from pathlib import Path

import pytest

_MODULE_PATH = Path(__file__).resolve().parent / "memory_client.py"
_APP_ROOT = Path(__file__).resolve().parents[3]

_spec = importlib.util.spec_from_file_location("memory_skill_client", _MODULE_PATH)
memory_client = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(memory_client)

# The driver's scripted-fake constants (shared with the implementation's shape).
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


# ---------------------------------------------------------------------------
# Scripted stdio session (mimics MemorySession without a subprocess).
# ---------------------------------------------------------------------------


class _ScriptedSession:
    """Returns canned tool payloads; ``provenance_for`` flips after redact and
    the general-memory recall drops its note after forget."""

    def __init__(self, **kwargs):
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
            "provenance_for": self._provenance,
            "redact_quote": self._redact,
            "what_have_we_ruled_out": lambda a: {
                "investigation_id": a["investigation_id"],
                "ruled_out": [{"direction": DIRECTION, "reason": "fails the torque spec"}],
            },
            "remember": self._remember,
            "recall": self._recall_memories,
            "forget": self._forget,
            "recall_latest": self._recall_latest,
            "list_my_memory": self._list_my_memory,
            "search_memory": lambda a: {
                "query": a["query"],
                "degraded": True,
                "reason": "ragflow_index_not_configured",
                "results": [],
            },
            "search_corpus": lambda a: {
                "query": a["query"],
                "degraded": True,
                "reason": "ragflow_not_configured: set RAGFLOW_API_KEY to search the real corpus",
                "results": [],
            },
            # list_my_teams (team discovery, registered last on the server): the
            # throwaway identity belongs to no team, so an empty list is truth.
            "list_my_teams": lambda a: {"teams": []},
        }

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def call(self, tool, args):
        self.calls.append((tool, dict(args)))
        if "api_key" not in args:
            raise AssertionError("every selftest call must carry the api key")
        if args["api_key"] != "sk_am_fake_selftest_key":
            raise AssertionError("selftest must use the minted throwaway key, not env")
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
        rows = [] if self._note_forgotten else [self._note()]
        if not args.get("cross_scope") and (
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
        if args.get("since"):
            return {
                "investigation_id": args["investigation_id"],
                "what_matters_now": [FINDING],
                "decided": [],
                "still_open": [],
                "why": "windowed delta",
            }
        return {
            "investigation_id": args["investigation_id"],
            "what_matters_now": [FINDING],
            "decided": [],
            "still_open": [],
            "why": "because the manual shows the coupling",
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
# Module bootstrap + result handling.
# ---------------------------------------------------------------------------


def test_module_puts_app_root_on_sys_path():
    assert str(_APP_ROOT) in sys.path


def test_content_to_obj_prefers_structured_content():
    result = type("R", (), {"structuredContent": {"a": 1}, "content": []})()
    assert memory_client._content_to_obj(result) == {"a": 1}


def test_content_to_obj_falls_back_to_json_text_block():
    block = type("B", (), {"text": '{"b": 2}'})()
    result = type("R", (), {"structuredContent": None, "content": [block]})()
    assert memory_client._content_to_obj(result) == {"b": 2}


def test_content_to_obj_wraps_non_json_text():
    block = type("B", (), {"text": "not json"})()
    result = type("R", (), {"structuredContent": None, "content": [block]})()
    assert memory_client._content_to_obj(result) == {"_raw_text": "not json"}


def test_check_result_raises_tool_error_on_error_envelope():
    with pytest.raises(memory_client.ToolError) as excinfo:
        memory_client._check_result(
            "recall_investigation",
            {"error": {"code": "NOT_FOUND", "message": "no investigation in scope"}},
        )
    assert excinfo.value.code == "NOT_FOUND"
    assert "recall_investigation" in str(excinfo.value)


def test_check_result_passes_success_through():
    obj = {"investigation_id": INV_ID}
    assert memory_client._check_result("start_investigation", obj) is obj


# ---------------------------------------------------------------------------
# CLI parser.
# ---------------------------------------------------------------------------


def test_parser_start_investigation():
    ns = memory_client.build_parser().parse_args(
        ["start", "--title", "FTO scan", "--api-key", "sk_am_x"]
    )
    assert ns.verb == "start"
    assert ns.title == "FTO scan"
    assert ns.api_key == "sk_am_x"
    assert ns.investigation_id is None  # empty -> server mints a fresh UUID


def test_parser_record_finding_detail_json():
    ns = memory_client.build_parser().parse_args(
        [
            "record-finding",
            "--investigation-id",
            INV_ID,
            "--summary",
            "s",
            "--detail",
            '{"risk": "high"}',
            "--status",
            "decided",
        ]
    )
    assert ns.detail == {"risk": "high"}
    assert ns.status == "decided"


def test_parser_rejects_malformed_detail_json(capsys):
    with pytest.raises(SystemExit) as excinfo:
        memory_client.build_parser().parse_args(
            ["record-finding", "--investigation-id", INV_ID, "--summary", "s", "--detail", "{no"]
        )
    assert excinfo.value.code == 2
    assert "detail" in capsys.readouterr().err


def test_parser_remember_full_flags():
    ns = memory_client.build_parser().parse_args(
        [
            "remember",
            "--text",
            "we always use pytest",
            "--kind",
            "preference",
            "--namespace",
            "project-x",
            "--thread-id",
            "session-1",
            "--tags",
            '{"team": "wedge"}',
        ]
    )
    assert ns.verb == "remember"
    assert ns.text == "we always use pytest"
    assert ns.kind == "preference"
    assert ns.namespace == "project-x"
    assert ns.thread_id == "session-1"
    assert ns.tags == {"team": "wedge"}


def test_parser_recall_memories_cross_scope():
    ns = memory_client.build_parser().parse_args(
        [
            "recall-memories",
            "--query",
            "pytest",
            "--top-k",
            "5",
            "--cross-scope",
            "--since",
            "2026-09-21",
        ]
    )
    assert ns.verb == "recall-memories"
    assert ns.query == "pytest"
    assert ns.top_k == 5
    assert ns.cross_scope is True
    assert ns.since == "2026-09-21"
    assert ns.namespace == "default" and ns.thread_id == "default"


def test_parser_forget_scoped():
    ns = memory_client.build_parser().parse_args(
        ["forget", "--memory-id", MEMORY_ID, "--namespace", "project-x"]
    )
    assert ns.verb == "forget"
    assert ns.memory_id == MEMORY_ID
    assert ns.namespace == "project-x"
    assert ns.thread_id == "default"


def test_parser_search_corpus_dataset():
    ns = memory_client.build_parser().parse_args(
        ["search-corpus", "--query", "pricing", "--dataset-id", "ds1", "--top-k", "7"]
    )
    assert ns.verb == "search-corpus"
    assert ns.dataset_id == "ds1"
    assert ns.top_k == 7


def test_parser_recall_latest_and_list_my_memory_take_window():
    ns = memory_client.build_parser().parse_args(["list-my-memory", "--until", "2026-09-28"])
    assert ns.verb == "list-my-memory"
    assert ns.until == "2026-09-28"
    ns = memory_client.build_parser().parse_args(["recall-latest"])
    assert ns.verb == "recall-latest"


def test_parser_list_my_teams():
    ns = memory_client.build_parser().parse_args(["list-my-teams", "--api-key", "sk_am_x"])
    assert ns.verb == "list-my-teams"
    assert ns.api_key == "sk_am_x"
    tool, arg_names = memory_client._VERBS["list-my-teams"]
    assert tool == "list_my_teams"
    assert arg_names == ()  # no args beyond the standard --api-key flag


def test_parser_prompt_template_verbs_map_to_mcp_tools():
    parser = memory_client.build_parser()
    assert parser.parse_args(["prompts-list"]).verb == "prompts-list"
    create = parser.parse_args(
        ["prompts-create", "--name", "Assistant", "--prompt", "Cite evidence."]
    )
    assert (create.name, create.prompt) == ("Assistant", "Cite evidence.")
    update = parser.parse_args(
        [
            "prompts-update",
            "--template-id",
            "8719c87d-80e2-4ced-86ca-f81f33c4ba6a",
            "--name",
            "Assistant v2",
            "--prompt",
            "Be concise.",
        ]
    )
    assert update.template_id == "8719c87d-80e2-4ced-86ca-f81f33c4ba6a"
    assert (
        parser.parse_args(
            ["prompts-delete", "--template-id", "8719c87d-80e2-4ced-86ca-f81f33c4ba6a"]
        ).verb
        == "prompts-delete"
    )
    assert memory_client._VERBS["prompts-list"] == ("list_prompt_templates", ())


@pytest.mark.parametrize(
    ("argv", "tool", "expected_args"),
    [
        (["prompts-list"], "list_prompt_templates", {}),
        (
            ["prompts-create", "--name", "Assistant", "--prompt", "Cite evidence."],
            "create_prompt_template",
            {"name": "Assistant", "prompt": "Cite evidence."},
        ),
        (
            [
                "prompts-update",
                "--template-id",
                "8719c87d-80e2-4ced-86ca-f81f33c4ba6a",
                "--name",
                "Assistant v2",
                "--prompt",
                "Be concise.",
            ],
            "update_prompt_template",
            {
                "template_id": "8719c87d-80e2-4ced-86ca-f81f33c4ba6a",
                "name": "Assistant v2",
                "prompt": "Be concise.",
            },
        ),
        (
            ["prompts-delete", "--template-id", "8719c87d-80e2-4ced-86ca-f81f33c4ba6a"],
            "delete_prompt_template",
            {"template_id": "8719c87d-80e2-4ced-86ca-f81f33c4ba6a"},
        ),
    ],
)
def test_prompt_template_skill_verbs_call_the_expected_mcp_tools(
    monkeypatch, capsys, argv, tool, expected_args
):
    calls = []
    monkeypatch.setattr(
        memory_client,
        "call_tool",
        lambda actual_tool, args, *, api_key: (
            calls.append((actual_tool, args, api_key)) or {"ok": True}
        ),
    )
    assert memory_client.main([*argv, "--api-key", "sk_am_test_key"]) == 0
    assert calls == [(tool, expected_args, "sk_am_test_key")]
    assert json.loads(capsys.readouterr().out) == {"ok": True}


def test_parser_api_key_env_fallback(monkeypatch):
    monkeypatch.setenv(memory_client.API_KEY_ENV, "sk_am_from_env")
    ns = memory_client.build_parser().parse_args(["list"])
    assert ns.api_key is None  # flag absent; resolution happens at runtime
    assert memory_client.resolve_api_key(ns) == "sk_am_from_env"


def test_resolve_api_key_missing(monkeypatch):
    monkeypatch.delenv(memory_client.API_KEY_ENV, raising=False)
    ns = memory_client.build_parser().parse_args(["list"])
    with pytest.raises(memory_client.ToolError) as excinfo:
        memory_client.resolve_api_key(ns)
    assert "AGENTS_MEMORY_API_KEY" in str(excinfo.value)


# ---------------------------------------------------------------------------
# Cleanup statement builder — the test-only, identity-scoped DELETE contract.
# ---------------------------------------------------------------------------


def test_cleanup_statements_scope_and_order():
    stmts = memory_client._cleanup_statements("selftest", "selftest-run", INV_ID, [CONTENT_ID])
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
    sql, params = memory_client._content_id_select("selftest", "selftest-run", INV_ID)
    assert ":tenant" in sql and ":user_id" in sql
    assert "p.investigation_id = :investigation_id" in sql
    # both provenance citations and general memories reference claim_content
    assert "FROM agents_memory.claim_provenance" in sql
    assert "FROM agents_memory.memories" in sql
    assert "UNION" in sql
    assert params == {"tenant": "selftest", "user_id": "selftest-run", "investigation_id": INV_ID}
    with pytest.raises(ValueError):
        memory_client._content_id_select("pilot", "owner", INV_ID)


def test_cleanup_statements_refuse_non_selftest_tenant():
    with pytest.raises(ValueError):
        memory_client._cleanup_statements("pilot", "owner", INV_ID, [])


def test_cleanup_statements_without_investigation_id():
    # A failed start still leaves the key row; data deletes widen to the
    # (run-unique) identity so nothing lingers.
    stmts = memory_client._cleanup_statements("selftest", "selftest-run", None, [])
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
        memory_client,
        "_resolve_app_dsn",
        lambda: "postgresql+psycopg://selftest:selftest@127.0.0.1:1/selftest",
    )
    monkeypatch.setattr(
        memory_client,
        "_mint_selftest_key",
        mint or (lambda: ("sk_am_fake_selftest_key", KEY_ID, "selftest", "selftest-run")),
    )

    def _cleanup(tenant, user_id, investigation_id, key_id):
        state["cleanup_calls"].append((tenant, user_id, investigation_id, key_id))
        if isinstance(cleanup_result, Exception):
            raise cleanup_result
        return cleanup_result

    monkeypatch.setattr(memory_client, "_run_cleanup", _cleanup)

    def _session_factory(**kwargs):
        session = _ScriptedSession(**kwargs)
        state["sessions"].append(session)
        return session

    monkeypatch.setattr(memory_client, "MemorySession", _session_factory)
    return state


def test_selftest_pass_transcript(monkeypatch, capsys):
    state = _patch_selftest_env(monkeypatch)
    rc = memory_client.cmd_selftest()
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
    assert "sk_am_fake_selftest_key" not in out
    # Two separate stdio sessions: one for writes, one for reads.
    assert len(state["sessions"]) == 2
    assert {t for t, _ in state["sessions"][0].calls} == {
        "list_investigations",
        "list_my_teams",
        "start_investigation",
        "record_finding",
        "record_ruled_out",
        "record_claim_provenance",
        "remember",
    }
    assert {t for t, _ in state["sessions"][1].calls} == {
        "recall_investigation",
        "provenance_for",
        "redact_quote",
        "what_have_we_ruled_out",
        "list_investigations",
        "recall",
        "list_my_memory",
        "recall_latest",
        "search_memory",
        "search_corpus",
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

    original_factory = memory_client.MemorySession

    def _factory(**kwargs):
        session = original_factory(**kwargs)
        session.responses["recall_investigation"] = _empty_recall
        return session

    monkeypatch.setattr(memory_client, "MemorySession", _factory)
    rc = memory_client.cmd_selftest()
    out = capsys.readouterr().out

    assert rc == 1
    assert "FAIL recall" in out
    assert "SELFTEST: FAIL" in out
    # A failed round-trip still cleans up its rows (no test residue).
    assert state["cleanup_calls"] == [("selftest", "selftest-run", INV_ID, KEY_ID)]


def test_selftest_cleanup_failure_marks_fail(monkeypatch, capsys):
    _patch_selftest_env(monkeypatch, cleanup_result=RuntimeError("boom"))
    rc = memory_client.cmd_selftest()
    out = capsys.readouterr().out
    assert rc == 1
    assert "FAIL cleanup" in out


def test_selftest_without_dsn_exits_2(monkeypatch, capsys):
    called = {"minted": False}

    def _mint():
        called["minted"] = True
        return ("sk_am_fake_selftest_key", KEY_ID, "selftest", "selftest-run")

    def _no_dsn():
        raise RuntimeError("AGENTS_MEMORY_DSN requires an explicit QA test target.")

    monkeypatch.setattr(memory_client, "_mint_selftest_key", _mint)
    monkeypatch.setattr(memory_client, "_resolve_app_dsn", _no_dsn)
    rc = memory_client.cmd_selftest()
    assert rc == 2
    assert "AGENTS_MEMORY_DSN" in capsys.readouterr().err
    assert called["minted"] is False


# ---------------------------------------------------------------------------
# Live round-trip against a real Postgres (skipped when no DSN is configured).
# ---------------------------------------------------------------------------

try:
    from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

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
    rc = memory_client.cmd_selftest()
    out = capsys.readouterr().out
    assert "SELFTEST: PASS" in out
    assert rc == 0
    # The transcript must never contain key material.
    assert "sk_am_" not in out
    # And the rows are actually gone (the cleanup step ran and reported rows).
    assert "PASS cleanup" in out
