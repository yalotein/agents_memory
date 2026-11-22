import json
import os
import socket
import stat
from types import SimpleNamespace

import pytest
from _repo_test_support import requires_db

from scripts.acceptance import kit, main, stack


def test_budget_hard_calls_soft_tokens_and_missing_usage():
    b = kit.Budget(max_model_calls=4, max_tokens=10_000)
    assert b.reserve(calls=4) is True
    b.charge(
        {"model_calls": 3, "prompt_tokens": 5_000, "completion_tokens": 900},
        held=4,
        missing_tokens=0,
    )
    assert b.used == {"model_calls": 3, "tokens": 5_900}
    assert b.reserve(calls=4) is False and b.reserve(calls=1) is True
    b.charge({"model_calls": 1}, held=1, missing_tokens=4_200)  # timeout: no token fields
    assert b.used["tokens"] == 10_100 and b.exhausted


def test_envelope_problems_require_contract_shape():
    good = {
        "error": {
            "code": "WORKSPACE_NOT_AVAILABLE",
            "message": "x",
            "message_zh": "此凭据无法访问该空间。",
            "request_id": "r1",
            "details": {},
        }
    }
    assert (
        kit.envelope_problems(404, good, code="WORKSPACE_NOT_AVAILABLE", status_expected=404) == []
    )
    assert (
        kit.envelope_problems(
            200, {"status": "failed"}, code="PEER_CALL_FAILED", status_expected=502
        )
        != []
    )


def test_redaction_flags_shapes_and_runtime_secrets_not_urls(tmp_path):
    p = tmp_path / "e.json"
    p.write_text(
        json.dumps(
            {
                "a": "sk_am_0123456789abcdef",
                "b": "Bearer eyJhbGciOiJI.e30.sig",
                "c": "cookie-v4lue-123",
                "s": "ams_0123456789abcdefghijKL",
                "t": "amt_0123456789abcdefghijKL",
                "u": "http://127.0.0.1:9380",
                "m": "qwen-plus-latest",
            }
        )
    )
    hits = kit.redaction_hits(p, secret_values=["cookie-v4lue-123"])
    assert {h["kind"] for h in hits} == {
        "am_key",
        "bearer",
        "jwt",
        "am_session",
        "am_link_token",
        "secret_value",
    }
    assert "cookie-v4lue-123" not in json.dumps(hits)


def test_secret_values_only_from_secret_named_vars():
    env = {
        "RAGFLOW_BASE_URL": "http://127.0.0.1:9380",
        "DASHSCOPE_API_KEY": "abcdefgh123",
        "AM_ACCEPT_LLM_MODEL": "qwen-plus",
        "AGENTS_MEMORY_MIGRATE_DSN": "postgresql://o:p@127.0.0.1/qa",
    }
    assert kit.secret_values_from(env) == {"abcdefgh123", "postgresql://o:p@127.0.0.1/qa"}


def test_child_env_is_allowlisted():
    base = {
        "AGENTS_MEMORY_DSN": "d",
        "OPENAI_API_KEY": "k",
        "RAGFLOW_API_KEY": "r",
        "A2A_WEB_KEY": "w",
        "AGENTS_MEMORY_MIGRATE_DSN": "o",
        "PATH": "/bin",
    }
    stdio = stack.child_env("stdio", {}, base=base)
    assert "OPENAI_API_KEY" not in stdio and "AGENTS_MEMORY_MIGRATE_DSN" not in stdio
    maint = stack.child_env("maintenance", {}, base={**base, "AM_RAGFLOW_TOKEN_KEYS": "k"})
    assert {"AGENTS_MEMORY_MIGRATE_DSN", "AM_RAGFLOW_TOKEN_KEYS"} <= set(
        maint
    ) and "A2A_WEB_KEY" not in maint
    assert "OPENAI_API_KEY" in stack.child_env("platform", {}, base=base, llm=True)
    assert set(stack.child_env("fleet", {}, base=base)) <= {
        "A2A_ALPHA_KEY",
        "A2A_BETA_KEY",
        "A2A_GAMMA_KEY",
        "A2A_WEB_KEY",
        "A2A_FLEET_PG_PASSWORD",
        "PATH",
        "HOME",
        "LANG",
    }


def test_dry_run_lists_every_scenario_without_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(socket.socket, "connect", boom)
    out = main.plan(["--dry-run"], env={})
    assert [s["name"] for s in out["scenarios"]] == list(main.SCENARIOS) and out["writes"] is False
    assert out["worst_case"]["model_calls"] <= 20 and out["worst_case"]["tokens"] <= 80_000
    assert out["worst_case"]["documents"] <= 6 and out["worst_case"]["emails"] <= 1


def test_exit_codes():
    ok = {"personas": {"status": "pass"}}
    assert (
        main.exit_code(
            ok, require_all=False, residue={"memories": 0}, redaction=[], budget_exhausted=False
        )
        == 0
    )
    assert (
        main.exit_code(
            ok, require_all=False, residue={"memories": 1}, redaction=[], budget_exhausted=False
        )
        == 1
    )
    assert (
        main.exit_code(
            {"login": {"status": "not_configured"}},
            require_all=True,
            residue={},
            redaction=[],
            budget_exhausted=False,
        )
        == 2
    )
    assert (
        main.exit_code(ok, require_all=False, residue={}, redaction=[], budget_exhausted=True) == 1
    )


def test_preflight_problems_name_each_gap():
    probs = stack.preflight_problems(
        applied={"0001_initial.sql"},
        files={"0001_initial.sql", "0015_gateway_sessions.sql"},
        projections={"moved": 2, "deleted_stale": 0, "failures": 0},
        ragflow={"ping": "pong", "datasets_code": 0, "embedding": ""},
        env={"A2A_AGENT_LLM": "1", "AGENTS_MEMORY_DSN": "postgresql://a:b@127.0.0.1/am_qa"},
    )
    assert len(probs) == 5 and all(
        "=" not in p for p in probs
    )  # migrations, projections, migrate DSN, embedding, A2A_AGENT_LLM


def test_evidence_modes_and_latest_symlink(tmp_path):
    ctx = kit.Ctx.new(evidence_dir=tmp_path, budget=kit.Budget(1, 1))
    path = kit.write_evidence(ctx, residue={"memories": 0}, scenarios={})
    assert (
        stat.S_IMODE(path.stat().st_mode) == 0o600
        and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    )
    assert os.readlink(tmp_path / "latest") == path.parent.name


def test_registry_is_write_ahead_and_refuses_foreign(tmp_path):
    reg = kit.Registry.open(tmp_path, nonce="0123456789ab")
    reg.add_user("acc.0123456789ab.owner")
    for bad in ("alice", "acc.0123456789ab.admin", "acc.ffffffffffff.owner"):
        with pytest.raises(kit.ForeignTenant):
            reg.add_user(bad)
    assert kit.Registry.open(tmp_path, nonce="0123456789ab").tenants() == ["acc.0123456789ab.owner"]
    assert stat.S_IMODE((tmp_path / "registry.json").stat().st_mode) == 0o600


@pytest.mark.parametrize(
    "dsn,ok",
    [
        ("postgresql://u:p@127.0.0.1:5432/am_qa", True),
        ("postgresql://u:p@db.internal:5432/am_qa", False),
        ("postgresql://u:p@localhost:5432/agents_memory", False),
    ],
)
def test_qa_guard(dsn, ok):
    if ok:
        kit.assert_loopback_qa(dsn, "X")
    else:
        with pytest.raises(RuntimeError):
            kit.assert_loopback_qa(dsn, "X")


def test_assistant_reserve_refuses_when_budget_low(tmp_path):
    from scripts.acceptance.scenarios import assistant

    ctx = kit.Ctx.new(
        evidence_dir=tmp_path, budget=kit.Budget(max_model_calls=2, max_tokens=80_000)
    )
    assert assistant.reserve_or_fail(ctx, "assistant.llm.cite", 4) is False
    assert ctx.checks[-1] == {"id": "assistant.llm.cite", "ok": False, "reason": "budget_exhausted"}
    assert ctx.budget.used["model_calls"] == 0


def test_assistant_worst_case_fits_default_budget():
    assert sum(main.WORST_CASE[s]["model_calls"] for s in main.SCENARIOS) <= 20


def test_suite_platform_lifts_the_per_ip_limit(monkeypatch):
    """Every suite request comes from one loopback address; the default 50/min would throttle the suite itself."""
    seen = {}
    monkeypatch.setattr(
        stack, "_boot", lambda ctx, kind, argv, child, port, path: seen.update(child) or (None, "")
    )
    stack.boot_platform(None, {"AGENTS_MEMORY_DSN": "d"})
    assert (
        int(seen["RATE_LIMIT_IP_PER_MINUTE"]) >= 1000 and int(seen["RATE_LIMIT_PER_MINUTE"]) >= 1000
    )


def test_derive_pairs_the_key_with_its_base_url_and_fills_defaults():
    env = {
        "RAGFLOW_LLM_API_KEY": "sk-or-1",
        "RAGFLOW_LLM_BASE_URL": "https://openrouter.ai/api/v1",
        "OPENAI_API_KEY": "your-openai-api-key-here",
        "OPENAI_BASE_URL": "https://api.openai.com/v1",
        "OPENROUTER_CHAT_MODEL": "m/x",
    }
    out = stack.derive(env)
    assert (out["OPENAI_API_KEY"], out["OPENAI_BASE_URL"]) == (
        "sk-or-1",
        "https://openrouter.ai/api/v1",
    )
    assert (
        out["AM_ACCEPT_LLM_MODEL"] == "m/x" and out["RAGFLOW_BASE_URL"] == "http://127.0.0.1:9380"
    )
    real = stack.derive(
        {
            **env,
            "OPENAI_API_KEY": "sk-real",
            "AM_ACCEPT_LLM_MODEL": "cheap",
            "RAGFLOW_BASE_URL": "u",
        }
    )
    assert (real["OPENAI_BASE_URL"], real["AM_ACCEPT_LLM_MODEL"], real["RAGFLOW_BASE_URL"]) == (
        "https://api.openai.com/v1",
        "cheap",
        "u",
    )


@pytest.mark.parametrize(
    "bodies,ok,retries,calls",
    [
        ([{"what_matters_now": "x"}], True, 0, 1),
        (
            [
                {"what_matters_now": "x", "warnings": [{"code": "NARRATIVE_FALLBACK"}]},
                {"what_matters_now": "y"},
            ],
            True,
            1,
            2,
        ),
        (
            [{"what_matters_now": "x", "warnings": [{"code": "NARRATIVE_FALLBACK"}]}] * 2,
            False,
            1,
            2,
        ),
        ([{"warnings": []}], False, 0, 1),
    ],
)
def test_narrative_gets_one_retry(monkeypatch, tmp_path, bodies, ok, retries, calls):
    from scripts.acceptance.scenarios import investigations

    answers = iter(bodies)

    async def fake_stdio(child, tool, args, errlog):
        return next(answers)

    monkeypatch.setattr(investigations.surfaces, "_stdio_call", fake_stdio)
    ctx = kit.Ctx.new(evidence_dir=tmp_path, budget=kit.Budget(5, 80_000))
    investigations._narrative(ctx, {"AM_ACCEPT_LLM_MODEL": "m", "OPENAI_API_KEY": "k"}, "key", {})
    assert ctx.checks == [
        {
            "id": "investigations.narrative",
            "ok": ok,
            "warnings": int("warnings" in bodies[-1] and bool(bodies[-1]["warnings"])),
            "retries": retries,
        }
    ]
    assert ctx.budget.used["model_calls"] == calls


@requires_db
def test_rls_role_preflight():
    assert (
        stack.check_rls_roles(
            os.environ["AGENTS_MEMORY_TEST_QA_DSN"], os.environ["AGENTS_MEMORY_MIGRATE_DSN"]
        )
        == []
    )
    assert (
        stack.check_rls_roles(
            os.environ["AGENTS_MEMORY_MIGRATE_DSN"], os.environ["AGENTS_MEMORY_MIGRATE_DSN"]
        )
        != []
    )


def test_preflight_maintenance_clis_get_the_owner_dsn(monkeypatch):
    seen = []

    def run(cmd, **kw):
        seen.append((cmd[2], kw["env"].get("AGENTS_MEMORY_MIGRATE_DSN")))
        return SimpleNamespace(stdout='{"migrating": 0}\n')

    monkeypatch.setattr(stack.subprocess, "run", run)
    monkeypatch.setattr(
        stack.httpx, "get", lambda *a, **k: (_ for _ in ()).throw(ValueError("no network"))
    )
    env = {
        "AGENTS_MEMORY_MIGRATE_DSN": "o",
        "AGENTS_MEMORY_DSN": "d",
        "RAGFLOW_PROVISIONER_EMAIL": "p@x",
    }
    stack._projections(env)
    stack._tenancy(env)
    assert seen == [
        ("agents_memory.memory.move_projections", "o"),
        ("agents_memory.memory.ragflow_tenants_cli", "o"),
    ]


def test_preparing_matches_the_upload_error_and_the_listing_warning():
    from scripts.acceptance import surfaces

    assert surfaces.preparing({"code": "WORKSPACE_PREPARING", "body": {}})
    assert surfaces.preparing(
        {"code": None, "body": {"warnings": [{"code": "WORKSPACE_PREPARING"}]}}
    )
    assert not surfaces.preparing(
        {"code": None, "body": {"warnings": [{"code": "RAGFLOW_UNCONFIGURED"}]}}
    )
    assert not surfaces.preparing({"code": "NOT_FOUND", "body": {}})
