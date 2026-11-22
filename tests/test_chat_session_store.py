"""Session-id persistence for ``scripts/chat_with_agent.py``.

The chat client must resume the previous session instead of minting a fresh
uuid per run: the last session id is persisted at
``~/.config/agents_memory/session.json`` (mode 0600, beside
``credentials.json`` per ``agents_memory/memory/cli/remote.py``), ``--session-id``
adopts a given id, and ``--new-session`` rotates it. Importing the module must
be side-effect free (no prompts, no exit).
"""

from __future__ import annotations

import importlib
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate the session store under a throwaway HOME."""
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def _mod():
    return importlib.import_module("scripts.chat_with_agent")


def test_import_is_side_effect_free():
    """Importing the module must not prompt, print, or exit."""
    result = subprocess.run(
        [sys.executable, "-c", "import scripts.chat_with_agent"],
        cwd=REPO_ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert result.stderr == ""


def test_load_returns_none_when_no_store(home: Path):
    assert _mod().load_session_id() is None


def test_save_then_load_roundtrip(home: Path):
    mod = _mod()
    mod.save_session_id("sess-123")
    assert mod.load_session_id() == "sess-123"


def test_store_written_mode_0600(home: Path):
    path = _mod().save_session_id("sess-123")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_save_creates_parent_dirs(home: Path):
    path = _mod().save_session_id("sess-123")
    assert path.parent.is_dir()
    assert path.name == "session.json"
    assert path.parent == home / ".config" / "agents_memory"


def test_default_run_resumes_saved_session(home: Path):
    mod = _mod()
    first = mod.resolve_session_id(mod.build_parser().parse_args([]))
    assert first
    # A second run with no flags resumes the same session, not a fresh uuid.
    again = mod.resolve_session_id(mod.build_parser().parse_args([]))
    assert again == first


def test_session_id_flag_overrides_and_persists(home: Path):
    mod = _mod()
    args = mod.build_parser().parse_args(["--session-id", "sess-fixed"])
    assert mod.resolve_session_id(args) == "sess-fixed"
    assert mod.load_session_id() == "sess-fixed"


def test_new_session_rotates(home: Path):
    mod = _mod()
    first = mod.resolve_session_id(mod.build_parser().parse_args([]))
    rotated = mod.resolve_session_id(mod.build_parser().parse_args(["--new-session"]))
    assert rotated != first
    assert mod.load_session_id() == rotated


def test_main_prints_active_session_and_exits(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
):
    """main() banner names the active session; 'quit' leaves the REPL cleanly."""
    mod = _mod()
    monkeypatch.setenv("AGENTS_MEMORY_API_KEY", "test-token")
    monkeypatch.setattr("builtins.input", lambda prompt="": "quit")
    rc = mod.main([])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Session ID:" in out
    assert mod.load_session_id()[:12] in out
