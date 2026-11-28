"""Gateway and platform repro scenario: deny-list, removed pinned key, dead platform, restart.

Verifies PROJ-01, FULL-01, ARCH-01, FEAT-01, FEAT-02, SECU-01, SECU-02 and REPRO-01 live.
Setup is self-contained (it does not depend on the personas scenario's state): fresh
personal keys for ``owner``, ``member`` and ``removed``, a registered team
``acc <nonce> repros``, a pinned key for ``removed`` revoked by its removal, and a
``member`` gateway session in that team. Check ids are ``repros.<case name>``; facts are
statuses and codes only. Every HTTP response of the scenario is scanned in memory for
the RAGFlow service key before it is discarded.
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import httpx

from agents_memory.platform.gateway.policy import DENIED_FAMILIES
from agents_memory.platform.gateway.sessions import WORKSPACE_COOKIE
from scripts.acceptance import kit, personas, stack, surfaces
from scripts.acceptance.kit import Ctx, check, envelope_problems

REQUIRES = ("RAGFLOW_API_KEY", "RAGFLOW_BASE_URL")
DOCS = "/api/v1/datasets/{dataset}/documents"


@dataclass(frozen=True)
class Case:
    name: str
    kind: Literal["denied", "regression", "control"]
    method: str
    path: str
    expect_status: int  # 0: not a single request (a property of every response in the run)
    expect_code: str | None


CASES: tuple[Case, ...] = (
    *(
        Case(f"denied_{i:02d}", "denied", method, path, 403, "ROUTE_NOT_ALLOWED")
        for i, (method, path) in enumerate(DENIED_FAMILIES, 1)
    ),
    Case("own_team_documents_control", "control", "GET", DOCS, 200, None),
    Case(
        "removed_pinned_key_agent",
        "regression",
        "POST",
        "/am/v1/agent/messages",
        401,
        "UNAUTHORIZED",
    ),
    Case(
        "removed_pinned_key_prompt_templates",
        "regression",
        "POST",
        "/am/v1/tools/list_prompt_templates",
        401,
        "UNAUTHORIZED",
    ),
    Case("service_token_never_returned", "regression", "*", "*", 0, None),
    Case("dead_platform_503", "regression", "GET", "/api/v1/datasets", 503, "STORE_UNAVAILABLE"),
    Case("session_survives_platform_restart", "regression", "GET", DOCS, 200, None),
)
NAMED = {c.name: c for c in CASES if c.kind != "denied"}


class _Wire:
    """Sends through ``kit.http`` and counts responses whose body or headers carry the service key."""

    def __init__(self, ctx: Ctx, token: str) -> None:
        self.ctx, self.token, self.seen, self.leaks = ctx, token, 0, 0

    def send(self, method: str, url: str, *, cookie: str | None = None, **kw) -> httpx.Response:
        resp = kit.http(
            self.ctx, method, url, cookies={WORKSPACE_COOKIE: cookie} if cookie else None, **kw
        )
        self.seen += 1
        if self.token in resp.text or any(self.token in v for v in resp.headers.values()):
            self.leaks += 1
        return resp


def _body(resp: httpx.Response) -> dict:
    try:
        body = resp.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _ragflow_counts(env: Mapping[str, str]) -> tuple[int | None, int | None]:
    """(datasets, API tokens) of the service tenant, read with the service key; never stored."""
    base = env["RAGFLOW_BASE_URL"].rstrip("/")
    auth = {"Authorization": f"Bearer {env['RAGFLOW_API_KEY']}"}
    datasets = _body(
        httpx.get(f"{base}/api/v1/datasets", params={"page_size": 1}, headers=auth, timeout=30)
    )
    tokens = _body(httpx.get(f"{base}/api/v1/system/tokens", headers=auth, timeout=30))
    return datasets.get("total_datasets"), len(tokens["data"]) if isinstance(
        tokens.get("data"), list
    ) else None


def _setup(
    ctx: Ctx, env: Mapping[str, str], wire: _Wire, platform: str, gateway: str
) -> dict[str, str]:
    """Team with ``member``; ``removed`` added, pinned, then removed; a ``member`` session in the team."""
    users = {label: f"acc.{ctx.nonce}.{label}" for label in ("owner", "member", "removed")}
    keys = {}
    for label, user in users.items():
        ctx.registry.add_user(user)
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
                "acc-repros",
            ),
        )
        keys[label] = personas._secret(ctx, body["api_key"])

    idem, owner = f"acc-{ctx.nonce}-repros", users["owner"]
    team = f"team_{uuid.uuid5(uuid.NAMESPACE_URL, f'{owner}:{idem}').hex}"
    ctx.registry.add_team(team)
    resp = wire.send(
        "POST",
        f"{platform}/am/v1/teams",
        bearer=keys["owner"],
        json={"name": f"acc {ctx.nonce} repros"},
        headers={"Idempotency-Key": idem},
    )
    if personas._ok("create team", surfaces.from_response(resp), 201).get("team_id") != team:
        raise personas.SetupFailed("create team: unexpected team id")
    for label in ("member", "removed"):
        personas.add_member(
            ctx, platform, team, keys["owner"], users[label], keys[label], f"add {label}"
        )
    pinned = personas.pinned_key(ctx, env, users["removed"], team, "acc-repros-pinned")
    resp = wire.send(
        "PUT", f"{gateway}/workbench/session", bearer=keys["member"], json={"workspace_id": team}
    )
    opened = personas._ok("member session", surfaces.from_response(resp), 200)
    cookie = resp.cookies.get(WORKSPACE_COOKIE)
    if not cookie or not opened.get("dataset_id"):
        raise personas.SetupFailed("member session: no cookie or dataset")
    resp = wire.send(
        "DELETE", f"{platform}/am/v1/teams/{team}/members/{users['removed']}", bearer=keys["owner"]
    )
    if resp.status_code != 204:
        raise personas.SetupFailed(f"remove member: status={resp.status_code}")
    return {
        "team": team,
        "cookie": personas._secret(ctx, cookie),
        "dataset": opened["dataset_id"],
        "pinned": pinned,
    }


def _docs_ok(resp: httpx.Response) -> bool:
    return resp.status_code == 200 and _body(resp).get("code") == 0


def _denied(ctx: Ctx, env: Mapping[str, str], wire: _Wire, gateway: str, cookie: str) -> None:
    before = _ragflow_counts(env)
    answers = []
    for case in (c for c in CASES if c.kind == "denied"):
        resp = wire.send(
            case.method, gateway + case.path, cookie=cookie, headers={"Origin": gateway}
        )
        body = _body(resp)
        code = (
            (body.get("error") or {}).get("code") if isinstance(body.get("error"), dict) else None
        )
        answers.append((case, resp.status_code, body.get("code"), code))
    after = _ragflow_counts(env)
    unchanged = None not in before and before == after
    for case, status, body_code, code in answers:
        ok = (status, body_code, code) == (case.expect_status, 403, case.expect_code) and unchanged
        check(
            ctx,
            f"repros.{case.name}",
            ok,
            method=case.method,
            path=case.path,
            status=status,
            code=code or "",
            ragflow_counts_unchanged=unchanged,
        )


def _removed_key(ctx: Ctx, wire: _Wire, platform: str, team: str, pinned: str) -> None:
    bodies = {
        "removed_pinned_key_agent": {
            "thread_id": f"acc-{ctx.nonce}",
            "message": "acceptance ping",
            "workspace_id": team,
        },
        "removed_pinned_key_prompt_templates": {},
    }
    for name, body in bodies.items():
        case = NAMED[name]
        resp = wire.send(case.method, platform + case.path, bearer=pinned, json=body)
        problems = envelope_problems(
            resp.status_code, _body(resp), code=case.expect_code, status_expected=case.expect_status
        )
        check(
            ctx,
            f"repros.{name}",
            not problems,
            status=resp.status_code,
            code=(_body(resp).get("error") or {}).get("code") or "",
        )


def _deny_logged(log_text: str, status: int) -> bool:
    return any(
        "decision=deny" in line and "path=/datasets " in line and f"status={status} " in line
        for line in log_text.splitlines()
    )


def _platform_cycle(ctx: Ctx, env: Mapping[str, str], wire: _Wire, s: Mapping[str, str]) -> None:
    """A second platform and gateway: stop the platform (dead platform), then reboot it on the same port."""
    port = stack.free_port()
    argv = [sys.executable, "-m", "agents_memory.platform"]
    child = stack.child_env(
        "platform", {"AGENT_PORT": str(port), "AGENT_HOST": "127.0.0.1"}, base=env
    )
    procs = []
    try:
        proc, platform = stack._boot(ctx, "platform", argv, child, port, "/ready")
        procs.append(proc)
        proc, gateway = stack.boot_gateway(ctx, platform, env)
        procs.append(proc)
        docs = gateway + DOCS.format(dataset=s["dataset"])
        warm = wire.send("GET", docs, cookie=s["cookie"])
        stack.stop(procs[0])

        case = NAMED["dead_platform_503"]
        dead = wire.send(case.method, gateway + case.path, cookie=s["cookie"])
        code = (_body(dead).get("error") or {}).get("code")
        log = (ctx.run_dir / f"gateway-{gateway.rsplit(':', 1)[1]}.log").read_text(errors="replace")
        not_forwarded = _deny_logged(log, dead.status_code)
        check(
            ctx,
            f"repros.{case.name}",
            (dead.status_code, code) == (case.expect_status, case.expect_code) and not_forwarded,
            status=dead.status_code,
            code=code or "",
            ragflow_not_called=not_forwarded,
        )

        proc, _ = stack._boot(ctx, "platform", argv, child, port, "/ready")
        procs.append(proc)
        again = wire.send("GET", docs, cookie=s["cookie"])
        check(
            ctx,
            "repros.session_survives_platform_restart",
            _docs_ok(warm) and _docs_ok(again),
            warm_status=warm.status_code,
            status=again.status_code,
        )
    finally:
        for proc in procs:
            stack.stop(proc)


def run(ctx: Ctx, env: Mapping[str, str], urls: Mapping[str, str]) -> dict:
    wire = _Wire(ctx, env["RAGFLOW_API_KEY"])
    platform, gateway = urls["platform"], urls["gateway"]
    s = _setup(ctx, env, wire, platform, gateway)

    control = wire.send("GET", gateway + DOCS.format(dataset=s["dataset"]), cookie=s["cookie"])
    check(
        ctx,
        "repros.own_team_documents_control",
        _docs_ok(control),
        status=control.status_code,
        body_code=_body(control).get("code", ""),
    )
    _denied(ctx, env, wire, gateway, s["cookie"])
    _removed_key(ctx, wire, platform, s["team"], s["pinned"])
    _platform_cycle(ctx, env, wire, s)
    check(
        ctx,
        "repros.service_token_never_returned",
        wire.leaks == 0,
        responses=wire.seen,
        leaks=wire.leaks,
    )
    return {"team_id": s["team"], "cases": len(CASES)}
