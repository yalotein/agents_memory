"""Personas scenario: first-request revocation on every surface, and no team oracle for outsiders.

Controls first (``owner`` and ``member`` reach the team on each surface; the Skill
selftest passes), then the owner removes ``removed`` and each row below is asserted on
its first request, no polling. ``outsider`` must answer code for code like ``removed``.
Check ids are ``personas.<persona>.<row>``; facts are statuses, exit codes and codes.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from scripts.acceptance import kit, personas, surfaces
from scripts.acceptance.kit import Ctx, check, envelope_problems

REQUIRES = ("AGENTS_MEMORY_DSN", "AGENTS_MEMORY_MIGRATE_DSN")
WNA = "WORKSPACE_NOT_AVAILABLE"
CLI_EXIT_WNA = 6
SHARED_ROWS = ("rpc", "mcp_remote", "mcp_stdio", "cli", "skill", "agent", "gateway_session")
ENVELOPE_ROWS = frozenset({"rpc", "agent", "gateway_session"})  # HTTP 404 with the catalog envelope


def _surface_calls(
    ctx: Ctx, env: Mapping[str, str], urls: Mapping[str, str], team: str
) -> dict[str, Callable[[str], dict]]:
    """Row -> call with a personal key; every call names the team workspace."""
    platform, args = urls["platform"], {"workspace_id": team}
    return {
        "rpc": lambda key: surfaces.rpc(ctx, platform, key, "recall_memory", args),
        "mcp_remote": lambda key: surfaces.mcp_remote(ctx, platform, key, "recall_memory", args),
        "mcp_stdio": lambda key: surfaces.mcp_stdio(ctx, env, key, "recall_memory", args),
        "cli": lambda key: surfaces.cli(
            ctx, env, platform, key, "--profile", "default", "--workspace", team, "memory", "recall"
        ),
        "skill": lambda key: surfaces.skill(ctx, env, key, "recall-memory", "--workspace-id", team),
        "agent": lambda key: surfaces.from_response(
            kit.http(
                ctx,
                "POST",
                f"{platform}/am/v1/agent/messages",
                bearer=key,
                json={
                    "thread_id": f"acc-{ctx.nonce}",
                    "message": "acceptance ping",
                    "workspace_id": team,
                },
            )
        ),
    }


def _facts(answer: Mapping) -> dict:
    return {k: answer[k] for k in ("status", "exit", "code") if answer[k] is not None}


def _expect_wna(row: str, answer: Mapping) -> bool:
    if row == "cli":
        return answer["exit"] == CLI_EXIT_WNA and answer["code"] in (None, WNA)
    if row in ENVELOPE_ROWS:
        return not envelope_problems(
            answer["status"], answer["body"], code=WNA, status_expected=404
        )
    return answer["code"] == WNA  # MCP: a tool error inside a successful JSON-RPC exchange


def _controls(
    ctx: Ctx,
    env: Mapping[str, str],
    urls: Mapping[str, str],
    cast: personas.Cast,
    calls: Mapping[str, Callable[[str], dict]],
) -> None:
    for persona in (cast.owner, cast.member):
        for row, call in calls.items():
            answer = call(persona.key)
            ok = (
                answer["code"] is None
                and answer["status"] in (None, 200)
                and answer["exit"] in (None, 0)
            )
            check(ctx, f"personas.{persona.label}.{row}", ok, **_facts(answer))
    me = surfaces.from_response(
        kit.http(ctx, "GET", f"{urls['platform']}/am/v1/me", bearer=cast.member.pinned_key)
    )
    check(ctx, "personas.member.pinned_me", me["status"] == 200, **_facts(me))
    session = surfaces.gateway(
        ctx, urls["gateway"], "GET", "/workbench/session", cookie=cast.cookie_removed
    )
    check(
        ctx, "personas.removed.gateway_session_before", session["status"] == 200, **_facts(session)
    )
    selftest = surfaces.selftest(ctx, env)
    check(ctx, "personas.owner.skill_selftest", selftest["exit"] == 0, **_facts(selftest))


def run(ctx: Ctx, env: Mapping[str, str], urls: Mapping[str, str]) -> dict:
    cast = personas.setup(ctx, env, urls["platform"], urls["gateway"])
    calls = _surface_calls(ctx, env, urls, cast.team_id)
    _controls(ctx, env, urls, cast, calls)

    personas.remove_member(ctx, urls["platform"], cast)
    gw = urls["gateway"]
    answers: dict[str, dict[str, dict]] = {"removed": {}, "outsider": {}}
    # The session row comes before the cookie row: the cookie row's 403 deletes the session.
    answers["removed"]["gateway_session"] = surfaces.gateway(
        ctx, gw, "GET", "/workbench/session", cookie=cast.cookie_removed
    )
    answers["outsider"]["gateway_session"] = surfaces.gateway(
        ctx,
        gw,
        "PUT",
        "/workbench/session",
        bearer=cast.outsider.key,
        json={"workspace_id": cast.team_id},
    )
    for persona in (cast.removed, cast.outsider):
        for row, call in calls.items():
            answers[persona.label][row] = call(persona.key)
        for row, answer in answers[persona.label].items():
            check(
                ctx, f"personas.{persona.label}.{row}", _expect_wna(row, answer), **_facts(answer)
            )

    me = surfaces.from_response(
        kit.http(ctx, "GET", f"{urls['platform']}/am/v1/me", bearer=cast.removed.pinned_key)
    )
    check(
        ctx,
        "personas.removed.pinned_me",
        not envelope_problems(me["status"], me["body"], code="UNAUTHORIZED", status_expected=401),
        **_facts(me),
    )
    first = surfaces.gateway(ctx, gw, "GET", "/api/v1/datasets", cookie=cast.cookie_removed)
    again = surfaces.gateway(ctx, gw, "GET", "/api/v1/datasets", cookie=cast.cookie_removed)
    check(
        ctx,
        "personas.removed.gateway_cookie",
        (first["status"], first["code"], again["status"], again["code"])
        == (403, "OUTSIDE_WORKSPACE", 401, "NO_SESSION"),
        first_status=first["status"],
        first_code=first["code"] or "",
        again_status=again["status"],
        again_code=again["code"] or "",
    )

    same = [
        row
        for row in SHARED_ROWS
        if _facts(answers["removed"][row]) == _facts(answers["outsider"][row])
    ]
    check(
        ctx,
        "personas.outsider.same_as_removed",
        len(same) == len(SHARED_ROWS),
        rows_equal=len(same),
    )
    return {"team_id": cast.team_id, "personas": len(personas.LABELS)}
