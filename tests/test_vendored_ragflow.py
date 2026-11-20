"""Static checks on the vendored RAGFlow tree (its env is not importable here)."""

import ast
from pathlib import Path

RAGFLOW = Path(__file__).resolve().parents[1] / "ragflow"


def test_native_server_creates_private_key_before_db_init():
    tree = ast.parse((RAGFLOW / "api/ragflow_server.py").read_text())
    # __main__ -> main() -> run_server(), which holds the startup sequence.
    start = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_server")
    calls = [ast.unparse(c.func) for c in ast.walk(start) if isinstance(c, ast.Call)]
    assert "ensure_private_key" in calls
    assert calls.index("ensure_private_key") < calls.index("init_web_db")
