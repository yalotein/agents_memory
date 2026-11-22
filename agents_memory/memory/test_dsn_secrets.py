"""secrets.env reader: quoted values (needed for shell-unsafe characters) are unquoted."""

from agents_memory.memory import _dsn


def test_read_secrets_env_strips_quotes(tmp_path, monkeypatch):
    (tmp_path / "secrets.env").write_text(
        "# comment\nA=\"https://<ws>.example/v1\"\nB=plain\nC='single'\n"
    )
    monkeypatch.setattr(_dsn, "_repo_root", lambda: tmp_path)
    assert _dsn.read_secrets_env("A") == "https://<ws>.example/v1"
    assert _dsn.read_secrets_env("B") == "plain"
    assert _dsn.read_secrets_env("C") == "single"
    assert _dsn.read_secrets_env("MISSING") is None


def test_maint_dsn_warns_only_when_it_falls_back(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(_dsn, "_repo_root", lambda: tmp_path)
    monkeypatch.setenv(_dsn.MIGRATE_DSN_ENV, "postgresql://u@127.0.0.1/qa")
    monkeypatch.delenv(_dsn.MAINT_DSN_ENV, raising=False)
    with caplog.at_level("WARNING", logger=_dsn.__name__):
        assert _dsn.maint_dsn() == "postgresql+psycopg://u@127.0.0.1/qa"
    assert [r.getMessage() for r in caplog.records] == [
        "AGENTS_MEMORY_MAINT_DSN is not set: maintenance runs as the migration role (AGENTS_MEMORY_MIGRATE_DSN)"
    ]
    caplog.clear()
    monkeypatch.setenv(_dsn.MAINT_DSN_ENV, "postgresql://m@127.0.0.1/qa")
    with caplog.at_level("WARNING", logger=_dsn.__name__):
        assert _dsn.maint_dsn() == "postgresql+psycopg://m@127.0.0.1/qa"
    assert caplog.records == []
