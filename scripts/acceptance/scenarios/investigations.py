"""Investigations scenario: idempotent record verbs on four surfaces, key reuse is CONFLICT (O5-F2).

Setup mints fresh keys for ``owner`` and ``member`` and creates a team (its own
``Idempotency-Key``) with ``member`` in it. The owner starts an investigation over HTTP
RPC, records a finding over remote MCP, a ruled-out direction over the CLI and a claim
provenance through the Skill, each with its own idempotency key, and replays each.
Reusing the finding's key with a different summary is CONFLICT on the Skill (exit 7)
and HTTP RPC (409). ``member`` then reads the owner's finding. The narrative leg asks a
real model through a stdio child, charged to the budget; a NARRATIVE_FALLBACK gets one
retry (``retries`` in the evidence). Check ids are
``investigations.<row>``; facts are statuses, exit codes, codes and counts.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable, Mapping

from scripts.acceptance import kit, personas, stack, surfaces
from scripts.acceptance.kit import Ctx, check, envelope_problems

REQUIRES = ("AGENTS_MEMORY_DSN",)
LLM_KEYS = ("OPENAI_API_KEY", "RAGFLOW_LLM_API_KEY")
TOKENS_PER_CALL = 5_000  # worst case charged when the call reports no usage (main._TOKENS_PER_CALL)
CLI_EXIT_CONFLICT = 7


def _setup(ctx: Ctx, env: Mapping[str, str], platform: str) -> tuple[dict[str, str], str]:
    users = {label: f"acc.{ctx.nonce}.{label}" for label in ("owner", "member")}
    for user in users.values():
        ctx.registry.add_user(user)
    keys = {}
    for label, user in users.items():
        body = personas._ok(
            f"keys create {label}",
            surfaces.cli(
                ctx,
                env,
                None,
                None,
                "--profile",
                "local",
                "--as",
                user,
                "keys",
                "create",
                "--label",
                "acc-inv",
            ),
        )
        keys[label] = personas._secret(ctx, body["api_key"])
    idem, owner = f"acc-{ctx.nonce}-investigations", users["owner"]
    team = f"team_{uuid.uuid5(uuid.NAMESPACE_URL, f'{owner}:{idem}').hex}"
    ctx.registry.add_team(team)
    resp = kit.http(
        ctx,
        "POST",
        f"{platform}/am/v1/teams",
        bearer=keys["owner"],
        json={"name": f"acc inv {ctx.nonce}"},
        headers={"Idempotency-Key": idem},
    )
    if personas._ok("create team", surfaces.from_response(resp), 201).get("team_id") != team:
        raise personas.SetupFailed("create team: unexpected team id")
    personas.add_member(ctx, platform, team, keys["owner"], users["member"], keys["member"])
    return keys, team


def _facts(answer: Mapping) -> dict:
    return {k: answer[k] for k in ("status", "exit", "code") if answer[k] is not None}


def _replayed(ctx: Ctx, row: str, call: Callable[[], dict], id_field: str) -> None:
    first, again = call(), call()
    ids = [a["body"].get(id_field) for a in (first, again)]
    ok = all(
        a["code"] is None and a["status"] in (None, 200) and a["exit"] in (None, 0)
        for a in (first, again)
    )
    check(
        ctx,
        f"investigations.{row}.replay",
        ok and bool(ids[0]) and ids[0] == ids[1],
        **_facts(again),
    )


def _narrate_once(
    ctx: Ctx, env: Mapping[str, str], key: str, args: Mapping, model: str
) -> dict | None:
    """One stdio ``recall_investigation`` with a real model; ``None`` when the budget refuses the call."""
    if not ctx.budget.reserve(1):
        return None
    child = stack.child_env(
        "stdio",
        {
            "AGENTS_MEMORY_RECALL_MODEL": model,
            "AGENTS_MEMORY_API_KEY": key,
            "PYTHONPATH": str(kit.ROOT),
        },
        base=env,
        llm=True,
    )
    try:
        with (ctx.run_dir / "stdio.log").open("a") as errlog:  # scanned by the redaction pass
            return asyncio.run(surfaces._stdio_call(child, "recall_investigation", args, errlog))
    finally:
        ctx.budget.charge({"model_calls": 1}, held=1, missing_tokens=TOKENS_PER_CALL)


def _narrative(ctx: Ctx, env: Mapping[str, str], key: str, args: Mapping) -> None:
    """The structured summary must be present; the model narrative must cite valid sources.

    Model output is non-deterministic, so a NARRATIVE_FALLBACK (invalid citations or an
    unparseable answer) gets exactly one retry; ``retries`` records it in the evidence.
    """
    model = env.get("AM_ACCEPT_LLM_MODEL")
    if not model or not any(env.get(k) for k in LLM_KEYS):
        check(ctx, "investigations.narrative", True, not_configured=True)
        return
    for attempt in (0, 1):
        body = _narrate_once(ctx, env, key, args, model)
        if body is None:
            check(ctx, "investigations.narrative.budget_exhausted", False, retries=attempt)
            return
        codes = [w.get("code") for w in (body.get("warnings") or []) if isinstance(w, dict)]
        summary = bool(body.get("what_matters_now"))
        if not summary or "NARRATIVE_FALLBACK" not in codes:
            break
    check(
        ctx,
        "investigations.narrative",
        summary and "NARRATIVE_FALLBACK" not in codes,
        warnings=len(codes),
        retries=attempt,
    )


def run(ctx: Ctx, env: Mapping[str, str], urls: Mapping[str, str]) -> dict:
    platform = urls["platform"]
    keys, team = _setup(ctx, env, platform)
    owner, member = keys["owner"], keys["member"]
    k = f"acc-{ctx.nonce}"
    summary = f"Acceptance finding {ctx.nonce}: readers were blinded."
    start_args = {
        "title": f"acc inv {ctx.nonce}",
        "workspace_id": team,
        "idempotency_key": f"{k}-start",
    }

    started = surfaces.rpc(ctx, platform, owner, "start_investigation", start_args)
    inv = personas._ok("start investigation", started, 200)["investigation_id"]
    again = surfaces.rpc(
        ctx, platform, owner, "start_investigation", {**start_args, "investigation_id": inv}
    )
    check(
        ctx,
        "investigations.rpc.start.replay",
        again["status"] == 200 and again["body"].get("event_id") == started["body"].get("event_id"),
        **_facts(again),
    )

    finding = {
        "investigation_id": inv,
        "summary": summary,
        "workspace_id": team,
        "idempotency_key": f"{k}-finding",
    }
    _replayed(
        ctx,
        "mcp_remote.record_finding",
        lambda: surfaces.mcp_remote(ctx, platform, owner, "record_finding", finding),
        "event_id",
    )
    _replayed(
        ctx,
        "cli.record_ruled_out",
        lambda: surfaces.cli(
            ctx,
            env,
            platform,
            owner,
            "--profile",
            "default",
            "--workspace",
            team,
            "ruled-out",
            "add",
            inv,
            "--direction",
            "plate reader drift",
            "--reason",
            "calibrated daily",
            "--idempotency-key",
            f"{k}-ruled",
        ),
        "event_id",
    )
    _replayed(
        ctx,
        "skill.record_claim_provenance",
        lambda: surfaces.skill(
            ctx,
            env,
            owner,
            "record-claim-provenance",
            "--investigation-id",
            inv,
            "--workspace-id",
            team,
            "--claim",
            "readers were blinded",
            "--source-ref",
            f"acc-{ctx.nonce}-protocol.pdf",
            "--quote",
            "scored blind by two readers",
            "--stance",
            "support",
            "--idempotency-key",
            f"{k}-prov",
        ),
        "provenance_id",
    )

    reused = surfaces.skill(
        ctx,
        env,
        owner,
        "record-finding",
        "--investigation-id",
        inv,
        "--workspace-id",
        team,
        "--summary",
        summary + " (changed)",
        "--idempotency-key",
        f"{k}-finding",
    )
    check(
        ctx,
        "investigations.skill.key_reuse",
        reused["exit"] == CLI_EXIT_CONFLICT and reused["code"] == "CONFLICT",
        **_facts(reused),
    )
    clash = surfaces.rpc(
        ctx, platform, owner, "record_finding", {**finding, "summary": summary + " (changed)"}
    )
    obj = ((clash["body"].get("error") or {}).get("details") or {}).get("object")
    check(
        ctx,
        "investigations.rpc.key_reuse",
        not envelope_problems(clash["status"], clash["body"], code="CONFLICT", status_expected=409)
        and obj == "idempotency_key",
        **_facts(clash),
    )

    recall_args = {"investigation_id": inv, "workspace_id": team}
    read = surfaces.rpc(ctx, platform, member, "recall_investigation", recall_args)
    check(
        ctx,
        "investigations.member.recall",
        read["status"] == 200 and summary in json.dumps(read["body"]),
        **_facts(read),
    )

    _narrative(ctx, env, owner, recall_args)
    return {"team_id": team, "investigation_id": inv}
