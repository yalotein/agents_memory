"""Fallback CLI driver for the agents-memory MCP server (the ``agents-memory`` Skill).

Use MCP directly when the host has it; this driver is for hosts without MCP. It
launches the real server (``python -m extensions.memory mcp serve``) as a
subprocess and speaks MCP over stdio with the official ``mcp`` client, so what
the Skill drives is exactly what production serves.

The subcommands and flags are generated from the verb registry
(``extensions.memory.verbs.VERBS`` and ``arg_specs``): one subcommand per MCP
verb (the tool name with dashes), one ``--flag`` per tool argument. Every
command prints the tool result as JSON on stdout. Errors print the closed
``{"error": {...}}`` envelope on stderr and exit with the catalog exit code.

Credentials come only from ``AGENTS_MEMORY_API_KEY`` and reach the server through
its environment, never as a tool argument; they are never printed.

    python extensions/claude-code-skills/agents-memory/memory_client.py list-workspaces
    python extensions/claude-code-skills/agents-memory/memory_client.py start-investigation --title "FTO scan"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from types import TracebackType
from typing import Any, Self

# The app root (which holds the importable ``extensions`` package) is three
# directories up; ``python path/to/script.py`` does not put it on sys.path.
APP_ROOT = Path(__file__).resolve().parents[3]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from extensions.memory.error_catalog import error_body, exit_code
from extensions.memory.verbs import VERBS, ArgSpec, arg_specs

API_KEY_ENV = "AGENTS_MEMORY_API_KEY"
WORKSPACE_ENV = "AGENTS_MEMORY_WORKSPACE_ID"

# Old Skill verb -> registry Skill verb; accepted for 0.2.x with a stderr notice.
SKILL_ALIASES: dict[str, str] = {
    "start": "start-investigation",
    "record-provenance": "record-claim-provenance",
    "recall": "recall-investigation",
    "recall-memories": "recall-memory",
    "ruled-out": "list-ruled-out",
    "provenance": "get-provenance",
    "list": "list-investigations",
    "workspaces": "list-workspaces",
    "corpus-upload": "upload-document",
    "corpus-parse": "parse-document",
    "corpus-documents": "list-documents",
    "search-corpus": "search-documents",
    "annotation-create": "create-annotation",
    "annotation-list": "list-annotations",
    "annotation-delete": "delete-annotation",
    "prompts-list": "list-prompt-templates",
    "prompts-create": "create-prompt-template",
    "prompts-update": "update-prompt-template",
    "prompts-delete": "delete-prompt-template",
}

_SKILL_VERBS = {v.skill: v for v in VERBS if v.mcp}


class ToolError(Exception):
    """The server returned its closed ``{"error": {...}}`` envelope.

    ``payload`` is the envelope body; ``code`` is the stable catalog code so
    callers branch without matching the message. It never holds key material.
    """

    def __init__(self, tool: str, payload: dict[str, Any]) -> None:
        self.tool = tool
        self.payload = payload
        self.code = str(payload.get("code", "INTERNAL_ERROR"))
        super().__init__(f"{tool}: {self.code}: {payload.get('message', '')}")


def _content_to_obj(result: Any) -> dict[str, Any] | None:
    """Extract the structured dict a FastMCP tool returned.

    ``structuredContent`` first; else the first text block parsed as JSON, else
    the raw text wrapped so the caller still sees it.
    """
    sc = getattr(result, "structuredContent", None)
    if sc is not None:
        return sc
    for block in result.content:
        text = getattr(block, "text", None)
        if text is not None:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"_raw_text": text}
    return None


def _check_result(tool: str, obj: dict[str, Any] | None) -> dict[str, Any]:
    """Raise :class:`ToolError` on the closed error envelope; pass success through."""
    if isinstance(obj, dict) and "error" in obj:
        payload = obj["error"] if isinstance(obj["error"], dict) else {"message": obj["error"]}
        raise ToolError(tool, payload)
    if obj is None:
        raise ToolError(tool, {"code": "INTERNAL_ERROR", "message": "empty tool result"})
    return obj


class MemorySession:
    """One stdio session against a fresh ``python -m extensions.memory mcp serve``.

    Each session is a new server subprocess, so a sequence of sessions proves
    persistence through Postgres. The server reads its credentials from ``env``
    (default: this process's environment); ``PYTHONPATH`` is pinned to the app
    root so the server imports ``extensions.*`` from any CWD.
    """

    def __init__(self, *, env: dict[str, str] | None = None, timeout: float = 60.0) -> None:
        self._env = env
        self._timeout = timeout
        self._transport: Any = None
        self._session: Any = None
        self._errlog: Any = None

    def _server_env(self) -> dict[str, str]:
        env = dict(os.environ) if self._env is None else dict(self._env)
        pythonpath = str(APP_ROOT)
        if env.get("PYTHONPATH"):
            pythonpath = pythonpath + os.pathsep + env["PYTHONPATH"]
        env["PYTHONPATH"] = pythonpath
        return env

    async def __aenter__(self) -> Self:
        from mcp import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client

        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "extensions.memory", "mcp", "serve"],
            env=self._server_env(),
        )
        # mcp pipes the server's stderr into ``errlog``. Under pytest's capture
        # sys.stderr has no fileno and Popen needs one, so fall back to devnull.
        try:
            sys.stderr.fileno()
        except (OSError, ValueError):
            # The handle outlives this method (closed in __aexit__); open it off the loop.
            self._errlog = await asyncio.to_thread(open, os.devnull, "w")
        self._transport = stdio_client(params, errlog=self._errlog or sys.stderr)
        read, write = await self._transport.__aenter__()
        self._session = ClientSession(read, write)
        await self._session.__aenter__()
        await self._session.initialize()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        if self._session is not None:
            await self._session.__aexit__(exc_type, exc, tb)
        if self._transport is not None:
            await self._transport.__aexit__(exc_type, exc, tb)
        if self._errlog is not None:
            self._errlog.close()
        return False

    async def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        result = await asyncio.wait_for(self._session.call_tool(tool, args), timeout=self._timeout)
        return _check_result(tool, _content_to_obj(result))


def call_tool(
    tool: str, args: dict[str, Any], *, api_key: str | None, timeout: float = 60.0
) -> dict[str, Any]:
    """One fresh server session, one tool call. The key goes only into the subprocess env."""
    env = dict(os.environ)
    if api_key:
        env[API_KEY_ENV] = api_key

    async def _run() -> dict[str, Any]:
        # Re-raise a ToolError only after the session exits cleanly: raising it
        # through mcp's stdio cancel scope logs anyio teardown noise.
        error: ToolError | None = None
        async with MemorySession(env=env, timeout=timeout) as session:
            try:
                return await session.call(tool, args)
            except ToolError as exc:
                error = exc
        raise error

    return asyncio.run(_run())


def _json_value(kind: str):
    def parse(raw: str) -> Any:
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise argparse.ArgumentTypeError(f"invalid JSON {kind}: {exc}") from exc
        if not isinstance(value, dict if kind == "object" else list):
            raise argparse.ArgumentTypeError(f"expected a JSON {kind}")
        return value

    return parse


_TYPES = {"integer": int, "number": float, "object": _json_value("object"), "array": _json_value("array")}


def _flag(name: str) -> str:
    return "--" + name.replace("_", "-")


def _add_arg(sub: argparse.ArgumentParser, spec: ArgSpec) -> None:
    help_ = spec.description.split(". ")[0] or None
    if spec.kind == "boolean":
        sub.add_argument(_flag(spec.name), action="store_true", default=None, help=help_)
        return
    if spec.name == "workspace_id":
        help_ = f"personal or team workspace id (default: ${WORKSPACE_ENV}, else personal)"
    sub.add_argument(
        _flag(spec.name),
        type=_TYPES.get(spec.kind, str),
        required=spec.required,
        choices=spec.enum or None,
        help=help_,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="memory_client.py",
        description="Fallback CLI for the agents-memory MCP tools (see SKILL.md).",
    )
    sub = parser.add_subparsers(dest="verb", required=True, metavar="<verb>")
    for skill, verb in _SKILL_VERBS.items():
        p = sub.add_parser(skill, help=f"MCP tool {verb.mcp}" + (" (destructive)" if verb.destructive else ""))
        for spec in arg_specs(verb.mcp):
            _add_arg(p, spec)
        if verb.destructive:
            p.add_argument("--yes", action="store_true", help="confirm this destructive action")
        # Hidden for 0.2.x compatibility: the key moves into the server env; a dataset is dropped
        # outside the six dataset tools, which carry --dataset-id from their schema.
        p.add_argument("--api-key", help=argparse.SUPPRESS)
        if not any(s.name == "dataset_id" for s in arg_specs(verb.mcp)):
            p.add_argument("--dataset-id", help=argparse.SUPPRESS)
    return parser


def render_verb_table() -> str:
    """The generated verbs block of SKILL.md: one row per MCP tool."""
    rows = ["| Tool | Arguments (`*` required) |", "| --- | --- |"]
    for verb in _SKILL_VERBS.values():
        args = []
        for spec in arg_specs(verb.mcp):
            if spec.name == "workspace_id":
                continue
            choice = "=" + "\\|".join(spec.enum) if spec.enum else ""
            args.append(f"{spec.name}{'*' if spec.required else ''}{choice}")
        mark = " (destructive)" if verb.destructive else ""
        rows.append(f"| `{verb.mcp}`{mark} | {', '.join(args) or '-'} |")
    return "\n".join(rows)


def _fail(payload: dict[str, Any]) -> int:
    print(json.dumps({"error": payload}, ensure_ascii=False), file=sys.stderr)
    return exit_code(str(payload.get("code", "INTERNAL_ERROR")))


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in SKILL_ALIASES:
        old, argv[0] = argv[0], SKILL_ALIASES[argv[0]]
        print(f"memory_client: '{old}' is deprecated; use '{argv[0]}'", file=sys.stderr)
    ns = build_parser().parse_args(argv)
    verb = _SKILL_VERBS[ns.verb]
    if verb.destructive and not ns.yes:
        return _fail(error_body("CONFIRMATION_REQUIRED", details={"verb": ns.verb})["error"])
    specs = arg_specs(verb.mcp)
    if ns.dataset_id is not None and not any(s.name == "dataset_id" for s in specs):
        print(f"memory_client: --dataset-id is ignored by {ns.verb}", file=sys.stderr)
    args = {s.name: getattr(ns, s.name) for s in specs if getattr(ns, s.name) is not None}
    if any(s.name == "workspace_id" for s in specs) and "workspace_id" not in args:
        if os.environ.get(WORKSPACE_ENV):
            args["workspace_id"] = os.environ[WORKSPACE_ENV]
        else:
            print("workspace: personal (default)", file=sys.stderr)
    try:
        result = call_tool(verb.mcp, args, api_key=ns.api_key)
    except ToolError as exc:
        return _fail(exc.payload)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
