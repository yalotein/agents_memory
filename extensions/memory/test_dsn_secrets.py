"""secrets.env reader: quoted values (needed for shell-unsafe characters) are unquoted."""

from extensions.memory import _dsn


def test_read_secrets_env_strips_quotes(tmp_path, monkeypatch):
    (tmp_path / "secrets.env").write_text(
        '# comment\nA="https://<ws>.example/v1"\nB=plain\nC=\'single\'\n'
    )
    monkeypatch.setattr(_dsn, "_repo_root", lambda: tmp_path)
    assert _dsn.read_secrets_env("A") == "https://<ws>.example/v1"
    assert _dsn.read_secrets_env("B") == "plain"
    assert _dsn.read_secrets_env("C") == "single"
    assert _dsn.read_secrets_env("MISSING") is None
