"""One client per product surface; each answers ``{"status", "exit", "code", "body"}`` and nothing secret.

``status`` is the HTTP status (HTTP surfaces), ``exit`` the child's exit code (process
surfaces), ``code`` the catalog error code or ``None`` on success, ``body`` the parsed
JSON result (callers record only codes, counts and ids from it). Children get an
allowlisted environment from :func:`stack.child_env`, never an LLM name.
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from scripts.acceptance import kit, release, stack

SKILL_DRIVER = (
    kit.ROOT / "agents_memory" / "claude-code-skills" / "agents-memory" / "memory_client.py"
)
CHILD_TIMEOUT_S = 120
REQUEST_ID_LINE = re.compile(
    r"^(?:request id: |请求 ID：)(\S+)$", re.MULTILINE
)  # am --verbose (cli/messages.py)
MCP_HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


def _answer(status: int | None, exit_: int | None, body: Any) -> dict:
    err = body.get("error") if isinstance(body, dict) else None
    code = err.get("code") if isinstance(err, dict) else None
    return {
        "status": status,
        "exit": exit_,
        "code": code,
        "body": body if isinstance(body, dict) else {},
    }


def _seen(ctx: kit.Ctx, answer: dict) -> dict:
    """A child's answer, after noting the request id of the platform error it reports (kit.saw)."""
    err = answer["body"].get("error")
    kit.saw(ctx, err.get("request_id") if isinstance(err, dict) else None)
    return answer


def _child_log(ctx: kit.Ctx, kind: str, text: str) -> None:
    """Keep a child's stderr in ``<kind>.log`` (redaction-scanned; release.faults reads it) and note
    the request ids in it: platform answers (``am --verbose``) and the child's own in-process calls,
    whose fault lines can only come from the request this scenario just made."""
    if not text:
        return
    with (ctx.run_dir / f"{kind}.log").open("a") as log:
        log.write(text)
    for request_id in REQUEST_ID_LINE.findall(text):
        kit.saw(ctx, request_id)
    for m in release.FAULT_LINE.finditer(text):
        kit.saw(ctx, m[3])


def preparing(answer: dict) -> bool:
    """The workspace tenant is not ready (an upload's error, or a listing's warning): retry once."""
    warnings = answer["body"].get("warnings") or []
    return "WORKSPACE_PREPARING" in {
        answer["code"],
        *(w.get("code") for w in warnings if isinstance(w, dict)),
    }


def _json(text: str) -> Any:
    """The JSON object that ends ``text`` (a child may print notices before it)."""
    text = text.strip()
    starts = [0, *(i + 1 for i, ch in enumerate(text) if ch == "\n" and text[i + 1 : i + 2] == "{")]
    for start in reversed(starts):
        try:
            return json.loads(text[start:])
        except ValueError:
            continue
    return {}


def from_response(resp) -> dict:
    try:
        body = resp.json()
    except ValueError:
        body = {}
    return _answer(resp.status_code, None, body)


def rpc(ctx: kit.Ctx, platform_url: str, key: str, tool: str, args: Mapping) -> dict:
    """``POST /am/v1/tools/{tool}`` with the bearer key."""
    return from_response(
        kit.http(ctx, "POST", f"{platform_url}/am/v1/tools/{tool}", bearer=key, json=dict(args))
    )


def _tool_obj(result: Mapping) -> Any:
    if isinstance(result.get("structuredContent"), dict):
        return result["structuredContent"]
    for item in result.get("content") or []:
        if item.get("type") == "text":
            return _json(item.get("text", ""))
    return {}


def mcp_remote(ctx: kit.Ctx, platform_url: str, key: str, tool: str, args: Mapping) -> dict:
    """``tools/call`` over the stateless streamable-HTTP MCP at ``/am/v1/mcp/``."""
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": dict(args)},
    }
    resp = kit.http(
        ctx, "POST", f"{platform_url}/am/v1/mcp/", bearer=key, json=call, headers=MCP_HEADERS
    )
    out = from_response(resp)
    if out["code"] is None and isinstance(out["body"].get("result"), dict):
        return _answer(resp.status_code, None, _tool_obj(out["body"]["result"]))
    return out


async def _stdio_call(env: dict[str, str], tool: str, args: Mapping, errlog: Any) -> Any:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "agents_memory.memory", "mcp", "serve"],
        env=env,
        cwd=str(kit.ROOT),
    )
    async with (
        stdio_client(params, errlog=errlog) as (read, write),
        ClientSession(
            read, write, read_timeout_seconds=timedelta(seconds=CHILD_TIMEOUT_S)
        ) as session,
    ):
        await session.initialize()
        return _tool_obj((await session.call_tool(tool, dict(args))).model_dump())


def mcp_stdio(ctx: kit.Ctx, env: Mapping[str, str], key: str, tool: str, args: Mapping) -> dict:
    """The same tool over a fresh ``python -m agents_memory.memory mcp serve``; the key is in its env."""
    child = stack.child_env(
        "stdio", {"AGENTS_MEMORY_API_KEY": key, "PYTHONPATH": str(kit.ROOT)}, base=env
    )
    with tempfile.TemporaryFile(
        "w+"
    ) as errlog:  # this call's stderr, kept in stdio.log by _child_log
        try:
            return _seen(ctx, _answer(None, 0, asyncio.run(_stdio_call(child, tool, args, errlog))))
        finally:
            errlog.seek(0)
            _child_log(ctx, "stdio", errlog.read())


def _run(argv: list[str], child: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        argv,
        cwd=kit.ROOT,
        env=child,
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT_S,
        check=False,
    )


def cli(
    ctx: kit.Ctx, env: Mapping[str, str], platform_url: str | None, key: str | None, *argv: str
) -> dict:
    """``am <argv> --json``; with ``platform_url`` the key travels in ``AGENTS_MEMORY_API_KEY``.

    ``XDG_CONFIG_HOME`` is the run's own directory, so no operator profile is read.
    """
    over = {"XDG_CONFIG_HOME": str(ctx.run_dir / "cli")}
    if platform_url:
        over["AGENTS_MEMORY_ORCHESTRATOR_URL"] = platform_url
    if key:
        over["AGENTS_MEMORY_API_KEY"] = key
    proc = _run(
        [str(kit.ROOT / ".venv" / "bin" / "am"), *argv, "--json", "--verbose"],
        stack.child_env("cli", over, base=env),
    )
    _child_log(ctx, "cli", proc.stderr)
    return _seen(ctx, _answer(None, proc.returncode, _json(proc.stdout) or _json(proc.stderr)))


def skill(ctx: kit.Ctx, env: Mapping[str, str], key: str, *argv: str) -> dict:
    """The Skill driver (``memory_client.py``) with ``AGENTS_MEMORY_API_KEY`` in its env."""
    child = stack.child_env("skill", {"AGENTS_MEMORY_API_KEY": key}, base=env)
    proc = _run([sys.executable, str(SKILL_DRIVER), *argv], child)
    _child_log(ctx, "skill", proc.stderr)  # the driver's in-process server logs here
    return _seen(ctx, _answer(None, proc.returncode, _json(proc.stdout) or _json(proc.stderr)))


def gateway(
    ctx: kit.Ctx,
    gateway_url: str,
    method: str,
    path: str,
    *,
    cookie: str | None = None,
    json: Any = None,
    bearer: str | None = None,
) -> dict:
    """One gateway request with the workspace-session cookie and/or a bearer key."""
    from agents_memory.platform.gateway.sessions import WORKSPACE_COOKIE

    resp = kit.http(
        ctx,
        method,
        gateway_url + path,
        bearer=bearer,
        json=json,
        cookies={WORKSPACE_COOKIE: cookie} if cookie else None,
    )
    out = from_response(resp)
    out["cookie"] = resp.cookies.get(WORKSPACE_COOKIE)
    return out


def selftest(ctx: kit.Ctx, env: Mapping[str, str]) -> dict:
    """``scripts/ci/memory_skill_selftest.py`` (it mints and removes its own throwaway key)."""
    child = stack.child_env("skill", {}, base=env)
    proc = _run(
        [sys.executable, str(kit.ROOT / "scripts" / "ci" / "memory_skill_selftest.py")], child
    )
    return _answer(None, proc.returncode, {})
