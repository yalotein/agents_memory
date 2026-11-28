"""A2A scenario: workspace-aware peer ACL, nested ``ask_peer`` check, fleet env isolation (O5-F7..F9, F15, F16).

Setup mints fresh keys for ``owner``, ``member``, ``removed`` and ``outsider``, creates a
team (its own ``Idempotency-Key``) with ``member`` and ``removed`` in it, and then removes
``removed``. The scenario boots its own platform whose only peer ``alpha`` (the fleet's
``agent_alpha`` on ``127.0.0.1:8010``) is allowed for that team. The peer outage row
stops and restarts ``test_agent_alpha`` and runs only under ``--fleet up``. Check ids
are ``a2a.<row>``; facts are statuses, codes, counts and variable names, never values.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
import uuid
from collections.abc import Mapping

import httpx

from scripts.acceptance import kit, personas, stack, surfaces
from scripts.acceptance.kit import Ctx, check, envelope_problems

REQUIRES = ("A2A_ALPHA_KEY", "A2A_BETA_KEY", "A2A_GAMMA_KEY", "A2A_WEB_KEY")
LABELS = ("owner", "member", "removed", "outsider")
ALPHA_URL = "http://127.0.0.1:8010"
ALPHA_CONTAINER = "test_agent_alpha"
FORBIDDEN_ENV = re.compile(r"RAGFLOW|OPENAI|DASHSCOPE")
HEALTH_DEADLINE_S = 90


def _team_id(owner: str, idem: str) -> str:
    return f"team_{uuid.uuid5(uuid.NAMESPACE_URL, f'{owner}:{idem}').hex}"


def _setup(
    ctx: Ctx, env: Mapping[str, str], platform: str, users: Mapping[str, str], team: str, idem: str
) -> dict[str, str]:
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
                "acc-a2a",
            ),
        )
        keys[label] = personas._secret(ctx, body["api_key"])
    resp = kit.http(
        ctx,
        "POST",
        f"{platform}/am/v1/teams",
        bearer=keys["owner"],
        json={"name": f"acc a2a {ctx.nonce}"},
        headers={"Idempotency-Key": idem},
    )
    if personas._ok("create team", surfaces.from_response(resp), 201).get("team_id") != team:
        raise personas.SetupFailed("create team: unexpected team id")
    for label in ("member", "removed"):
        personas.add_member(
            ctx, platform, team, keys["owner"], users[label], keys[label], f"add {label}"
        )
    resp = kit.http(
        ctx,
        "DELETE",
        f"{platform}/am/v1/teams/{team}/members/{users['removed']}",
        bearer=keys["owner"],
    )
    if resp.status_code != 204:
        raise personas.SetupFailed(f"remove member: status={resp.status_code}")
    return keys


def _call(ctx: Ctx, platform: str, key: str, action: str, params: dict, team: str | None) -> dict:
    body = {"action": action, "params": params, **({"workspace_id": team} if team else {})}
    return surfaces.from_response(
        kit.http(ctx, "POST", f"{platform}/am/v1/a2a/peers/alpha/calls", bearer=key, json=body)
    )


def _peer_ids(ctx: Ctx, platform: str, key: str, team: str | None) -> tuple[int, list]:
    url = f"{platform}/am/v1/a2a/peers" + (f"?workspace_id={team}" if team else "")
    answer = surfaces.from_response(kit.http(ctx, "GET", url, bearer=key))
    return answer["status"], [p.get("id") for p in answer["body"].get("peers") or []]


def _docker(env: Mapping[str, str], *argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", *argv],
        env=stack.child_env("fleet", {}, base=env),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _fleet_env(ctx: Ctx, env: Mapping[str, str]) -> None:
    proc = _docker(env, "exec", ALPHA_CONTAINER, "env")
    names = {line.split("=", 1)[0] for line in proc.stdout.splitlines() if "=" in line}
    llm = next(
        (
            line.split("=", 1)[1]
            for line in proc.stdout.splitlines()
            if line.startswith("A2A_AGENT_LLM=")
        ),
        "0",
    )
    forbidden = sorted(n for n in names if FORBIDDEN_ENV.search(n))
    check(
        ctx,
        "a2a.fleet.env_allowlist",
        proc.returncode == 0 and not forbidden and llm == "0",
        exit=proc.returncode,
        forbidden=",".join(forbidden),
        names=len(names),
    )


def _outage(ctx: Ctx, env: Mapping[str, str], platform: str, key: str, team: str) -> None:
    stopped = _docker(env, "stop", ALPHA_CONTAINER)
    try:
        down = _call(ctx, platform, key, "health_check", {}, team)
        check(
            ctx,
            "a2a.outage.peer_unavailable",
            stopped.returncode == 0
            and not envelope_problems(
                down["status"], down["body"], code="PEER_UNAVAILABLE", status_expected=502
            ),
            status=down["status"],
            code=down["code"] or "",
        )
    finally:
        started = _docker(env, "start", ALPHA_CONTAINER)
        healthy, deadline = False, time.monotonic() + HEALTH_DEADLINE_S
        while started.returncode == 0 and not healthy and time.monotonic() < deadline:
            try:
                healthy = httpx.get(f"{ALPHA_URL}/health", timeout=2).status_code == 200
            except httpx.HTTPError:
                time.sleep(1)
        check(ctx, "a2a.outage.restarted", healthy, exit=started.returncode)


def run(ctx: Ctx, env: Mapping[str, str], urls: Mapping[str, str]) -> dict:
    users = {label: f"acc.{ctx.nonce}.{label}" for label in LABELS}
    for user in users.values():
        ctx.registry.add_user(user)
    idem = f"acc-{ctx.nonce}-a2a"
    team = _team_id(users["owner"], idem)
    ctx.registry.add_team(team)
    peer = {
        "id": "alpha",
        "name": "Alpha",
        "base_url": ALPHA_URL,
        "agent_id": "agent_alpha",
        "api_key": env["A2A_WEB_KEY"],
        "allowed_actions": ["health_check", "ask_peer"],
        "allowed_targets": ["agent_beta"],
        "allowed_tenants": [team],
    }
    proc, platform = stack.boot_platform(ctx, {**env, "A2A_WEB_PEERS_JSON": json.dumps([peer])})
    try:
        keys = _setup(ctx, env, platform, users, team, idem)
        member, outsider = keys["member"], keys["outsider"]

        status, ids = _peer_ids(ctx, platform, member, team)
        check(
            ctx,
            "a2a.member.peers_in_team",
            status == 200 and ids == ["alpha"],
            status=status,
            peers=len(ids),
        )
        status, ids = _peer_ids(ctx, platform, member, None)
        check(
            ctx,
            "a2a.member.peers_personal",
            status == 200 and ids == [],
            status=status,
            peers=len(ids),
        )
        status, ids = _peer_ids(ctx, platform, outsider, None)
        check(ctx, "a2a.outsider.peers", status == 200 and ids == [], status=status, peers=len(ids))
        answer = _call(ctx, platform, outsider, "health_check", {}, None)
        check(
            ctx,
            "a2a.outsider.call",
            answer["status"] == 404,
            status=answer["status"],
            code=answer["code"] or "",
        )
        answer = surfaces.from_response(
            kit.http(
                ctx,
                "GET",
                f"{platform}/am/v1/a2a/peers?workspace_id={team}",
                bearer=keys["removed"],
            )
        )
        check(
            ctx,
            "a2a.removed.peers",
            not envelope_problems(
                answer["status"],
                answer["body"],
                code="WORKSPACE_NOT_AVAILABLE",
                status_expected=404,
            ),
            status=answer["status"],
            code=answer["code"] or "",
        )

        ok = _call(ctx, platform, member, "health_check", {}, team)
        body = ok["body"]
        check(
            ctx,
            "a2a.health_check",
            ok["status"] == 200
            and body.get("status") == "success"
            and bool(body.get("trace_id"))
            and body.get("trace_id") == body.get("peer_trace_id"),
            status=ok["status"],
        )
        for row, action, params, status in (
            ("chat_denied", "chat", {"message": "hi"}, 403),
            ("ask_peer_beta", "ask_peer", {"target": "agent_beta", "action": "health_check"}, 200),
            ("ask_peer_chat_denied", "ask_peer", {"target": "agent_beta", "action": "chat"}, 403),
            (
                "ask_peer_gamma_denied",
                "ask_peer",
                {"target": "agent_gamma", "action": "health_check"},
                403,
            ),
        ):
            answer = _call(ctx, platform, member, action, params, team)
            if status == 200:
                nested = (answer["body"].get("result") or {}).get("status")
                good = answer["status"] == 200 and nested == "success"
            else:
                good = not envelope_problems(
                    answer["status"], answer["body"], code="PEER_ACL_DENIED", status_expected=403
                )
            check(ctx, f"a2a.{row}", good, status=answer["status"], code=answer["code"] or "")

        _fleet_env(ctx, env)
        if env.get("AM_ACCEPT_FLEET") == "up":
            _outage(ctx, env, platform, member, team)
    finally:
        stack.stop(proc)
    return {"team_id": team, "personas": len(LABELS)}
