#!/usr/bin/env python3
"""Static gate auditor for destructive RAGFlow MCP tools (P3 hardening).

The RAGFlow MCP server (``ragflow/mcp/server/server.py``) exposes a number of
*destructive* tools (delete/rm of datasets, documents, chunks, dialogs,
annotations, ...). Every one of these MUST be guarded so it refuses to run
unless BOTH conditions hold:

  * the ``ALLOW_DESTRUCTIVE_TOOLS`` env flag
    (``RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS``) is enabled, AND
  * the caller supplies the correct per-tool ``confirm`` token.

Both checks are centralised in the ``_require_destructive(name, arguments)``
helper in ``server.py``. This scanner verifies, purely by static AST analysis
(it does not import or run the server), that:

  1. The ``DESTRUCTIVE_TOOLS`` registry exists and is non-empty.
  2. Every name that *looks* destructive (advertised in ``list_tools`` and whose
     name contains a destructive verb like ``delete``/``rm``) is present in the
     ``DESTRUCTIVE_TOOLS`` registry — so a newly added destructive tool that is
     not registered fails the scan.
  3. Every registered destructive tool's dispatch branch in ``call_tool``
     (``if name == "<tool>":``) calls ``_require_destructive(...)``.

Exit codes
----------
    0  all destructive tools are gated (flag + confirm)
    1  at least one destructive tool is missing its gate (or registry issues)
    2  usage / runtime error (e.g. server.py not found / unparseable)

Usage
-----
    python scripts/security/scan_destructive_mcp_tools.py
    python scripts/security/scan_destructive_mcp_tools.py --server path/to/server.py
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

# Verbs that mark a tool name as destructive. Used to catch destructive tools
# that were added to list_tools but never registered in DESTRUCTIVE_TOOLS.
DESTRUCTIVE_VERBS = ("delete", "_rm_", "_rm", "rm_")

REQUIRE_HELPER = "_require_destructive"
REGISTRY_NAME = "DESTRUCTIVE_TOOLS"


def _default_server_path() -> Path:
    # repo_root/scripts/security/<this file> -> repo_root/ragflow/mcp/server/server.py
    repo_root = Path(__file__).resolve().parents[2]
    return repo_root / "ragflow" / "mcp" / "server" / "server.py"


def _load_module(server_path: Path) -> ast.Module:
    try:
        src = server_path.read_text(encoding="utf-8")
    except OSError as exc:  # pragma: no cover - filesystem error
        print(f"ERROR: cannot read {server_path}: {exc}", file=sys.stderr)
        raise SystemExit(2)
    try:
        return ast.parse(src, filename=str(server_path))
    except SyntaxError as exc:
        print(f"ERROR: cannot parse {server_path}: {exc}", file=sys.stderr)
        raise SystemExit(2)


def _find_registry(tree: ast.Module) -> dict[str, str]:
    """Return the {tool_name: confirm_token} mapping from DESTRUCTIVE_TOOLS."""
    for node in tree.body:
        targets = []
        value = None
        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
            value = node.value
        for tgt in targets:
            if (
                isinstance(tgt, ast.Name)
                and tgt.id == REGISTRY_NAME
                and isinstance(value, ast.Dict)
            ):
                mapping: dict[str, str] = {}
                for k, v in zip(value.keys, value.values):
                    if isinstance(k, ast.Constant) and isinstance(k.value, str):
                        token = (
                            v.value
                            if isinstance(v, ast.Constant) and isinstance(v.value, str)
                            else ""
                        )
                        mapping[k.value] = token
                return mapping
    return {}


def _tool_names_from_list_tools(tree: ast.Module) -> set[str]:
    """Collect every Tool(name="...") string advertised anywhere in the file.

    We scan the whole module for ``types.Tool(name="...")`` calls rather than
    only the ``list_tools`` function, which is robust to refactors.
    """
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_tool = (isinstance(func, ast.Attribute) and func.attr == "Tool") or (
            isinstance(func, ast.Name) and func.id == "Tool"
        )
        if not is_tool:
            continue
        for kw in node.keywords:
            if (
                kw.arg == "name"
                and isinstance(kw.value, ast.Constant)
                and isinstance(kw.value.value, str)
            ):
                names.add(kw.value.value)
    return names


def _find_call_tool(tree: ast.Module) -> ast.AsyncFunctionDef | ast.FunctionDef | None:
    for node in ast.walk(tree):
        if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) and node.name == "call_tool":
            return node
    return None


def _branch_test_tool_name(test: ast.expr) -> str | None:
    """If ``test`` is ``name == "X"``, return X, else None."""
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq):
        left, right = test.left, test.comparators[0]
        if (
            isinstance(left, ast.Name)
            and left.id == "name"
            and isinstance(right, ast.Constant)
            and isinstance(right.value, str)
        ):
            return right.value
    return None


def _body_calls_require_helper(body: list[ast.stmt]) -> bool:
    for stmt in body:
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Call):
                f = sub.func
                if isinstance(f, ast.Name) and f.id == REQUIRE_HELPER:
                    return True
    return False


def _guarded_tools(call_tool: ast.AST) -> set[str]:
    """Names whose ``if name == "X":`` dispatch branch calls the gate helper."""
    guarded: set[str] = set()
    for node in ast.walk(call_tool):
        if isinstance(node, ast.If):
            tool = _branch_test_tool_name(node.test)
            if tool and _body_calls_require_helper(node.body):
                guarded.add(tool)
    return guarded


def scan(server_path: Path) -> int:
    tree = _load_module(server_path)

    registry = _find_registry(tree)
    if not registry:
        print(
            f"FAIL: {REGISTRY_NAME} registry not found or empty in {server_path}", file=sys.stderr
        )
        return 1

    call_tool = _find_call_tool(tree)
    if call_tool is None:
        print(f"FAIL: call_tool() not found in {server_path}", file=sys.stderr)
        return 1

    advertised = _tool_names_from_list_tools(tree)
    guarded = _guarded_tools(call_tool)

    failures: list[str] = []

    # (1) Any advertised tool that looks destructive must be registered.
    for name in sorted(advertised):
        looks_destructive = any(v in name for v in DESTRUCTIVE_VERBS)
        if looks_destructive and name not in registry:
            failures.append(f"destructive-looking tool not registered in {REGISTRY_NAME}: {name}")

    # (2) Every registered destructive tool must have a gated dispatch branch.
    for name, token in sorted(registry.items()):
        if not token:
            failures.append(f"{name}: registered with empty confirm token")
        if name not in guarded:
            failures.append(f"{name}: dispatch branch does not call {REQUIRE_HELPER}()")

    if failures:
        print("Destructive MCP tool gate audit FAILED:", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        return 1

    print(f"OK: {len(registry)} destructive MCP tools are gated (flag + confirm).")
    for name, token in sorted(registry.items()):
        print(f"  - {name}  (confirm='{token}')")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit destructive MCP tool gating in server.py")
    parser.add_argument(
        "--server",
        type=Path,
        default=_default_server_path(),
        help="Path to ragflow/mcp/server/server.py (default: repo-relative).",
    )
    args = parser.parse_args(argv)
    return scan(args.server)


if __name__ == "__main__":
    sys.exit(main())
