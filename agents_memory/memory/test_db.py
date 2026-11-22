"""CQ-02: one search_path-pinned engine factory, single-sourced in ``db.py``.

The store engine used to be hand-built in three places (``repo.from_url``,
the CLI's ``_local_store`` / ``_local_engine``, and the orchestrator app's
``_db_engine``), with the ``agents_memory`` schema literal hardcoded in two of
them. These tests pin the factory's connect arguments and — via a source
grep — that the app and the CLI no longer hand-build engines or hardcode the
schema literal.
"""

from __future__ import annotations

from pathlib import Path

from agents_memory.memory import db

_MEMORY_DIR = Path(db.__file__).resolve().parent
_APP_PY = _MEMORY_DIR.parent / "platform" / "app.py"
_CLI_DIR = _MEMORY_DIR / "cli"


def test_factory_pins_search_path_and_connect_timeout(monkeypatch):
    captured: dict = {}

    def _fake_create_engine(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)

    monkeypatch.setattr(db.sa, "create_engine", _fake_create_engine)

    result = db.create_engine("postgresql+psycopg://u@h/db")

    assert result is None  # the factory returns whatever sa.create_engine does
    assert captured["url"] == "postgresql+psycopg://u@h/db"
    assert captured["future"] is True
    assert captured["connect_args"] == {
        "options": "-csearch_path=agents_memory",
        "connect_timeout": 5,
    }
    # Defaults must match the historical hand-built engines: no pool tuning.
    assert "pool_pre_ping" not in captured
    assert "pool_recycle" not in captured


def test_factory_options_override_connect_timeout(monkeypatch):
    captured: dict = {}

    def _fake_create_engine(url, **kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(db.sa, "create_engine", _fake_create_engine)
    db.create_engine("postgresql+psycopg://u@h/db", connect_timeout=9)

    assert captured["connect_args"] == {
        "options": "-csearch_path=agents_memory",
        "connect_timeout": 9,
    }


def test_factory_pool_options_pass_through(monkeypatch):
    """The orchestrator app tunes the pool (pre-ping + recycle); the factory
    must carry those flags through, exactly like its old inline build."""
    captured: dict = {}

    def _fake_create_engine(url, **kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(db.sa, "create_engine", _fake_create_engine)
    db.create_engine("postgresql+psycopg://u@h/db", pool_pre_ping=True, pool_recycle=1800)

    assert captured["pool_pre_ping"] is True
    assert captured["pool_recycle"] == 1800
    assert captured["connect_args"]["options"] == "-csearch_path=agents_memory"


def test_schema_is_single_sourced():
    import agents_memory.memory.repo as repo_mod

    assert db.SCHEMA == "agents_memory"
    # repo.py already parameterizes its own SCHEMA; the shared factory agrees.
    assert repo_mod.SCHEMA == db.SCHEMA


# --- Grep proof: no hand-built engines / schema literal left in app.py + the cli package.


def test_app_py_no_longer_hand_builds_engine_or_hardcodes_schema_literal():
    src = _APP_PY.read_text()
    assert "sa.create_engine" not in src
    assert "-csearch_path=" not in src
    # SQL literals single-sourced too; the package shares the schema's name, so imports do not count.
    code = [
        ln
        for ln in src.splitlines()
        if not ln.lstrip().startswith(("from agents_memory.", "import agents_memory."))
    ]
    assert "agents_memory." not in "\n".join(code)


def test_cli_py_no_longer_hand_builds_engine_or_hardcodes_schema_literal():
    src = "\n".join(p.read_text() for p in sorted(_CLI_DIR.glob("*.py")))
    assert "sa.create_engine" not in src
    assert "-csearch_path=" not in src
