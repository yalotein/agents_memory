"""Packaging contract for the migration runner (review finding ARCH-01).

A non-editable install of this package must ship the ``*.sql`` migration
files as package data, and ``migrate.py`` must load them through
``importlib.resources`` — never through a hard-coded source-checkout path
next to ``__file__``. Empty discovery must be a HARD error: an install that
ships no migrations is broken and must fail loudly, never print
"no pending migrations".
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agents_memory.memory import migrate

# The real migrations/ chain, in lexicographic apply order.
EXPECTED_MIGRATIONS = sorted(
    p.name for p in (Path(migrate.__file__).parent / "migrations").glob("*.sql")
)


@pytest.fixture
def installed_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Simulate an installed package layout in a temp dir.

    Discovery must flow through the ``importlib.resources`` anchor (patched
    here to the temp tree), NOT through a filesystem path relative to the
    repo checkout — a wheel install has no ``migrations/`` next to the code.
    Returns the fake package root (create ``migrations/`` under it as the
    test dictates).
    """
    pkg = tmp_path / "pkg"
    monkeypatch.setattr(migrate, "files", lambda _anchor: pkg)
    return pkg


def _write_migration(pkg: Path, name: str, body: str = "-- test\nSELECT 1;\n") -> None:
    mig_dir = pkg / "migrations"
    mig_dir.mkdir(parents=True, exist_ok=True)
    (mig_dir / name).write_text(body)


# ---------------------------------------------------------------------------
# Real repo checkout: resources loading finds the whole chain, ordered
# ---------------------------------------------------------------------------


def test_discover_finds_every_packaged_migration_in_order() -> None:
    found = migrate._discover()
    names = [r.name for r in found]
    assert names == EXPECTED_MIGRATIONS
    # Ordering is the apply order: lexicographic by filename, 0001 first, and
    # numbering is contiguous (no gaps, no duplicates).
    assert names == sorted(names)
    assert [int(n[:4]) for n in names] == list(range(1, len(names) + 1))
    # Every discovered resource is real, readable SQL.
    for resource in found:
        assert resource.read_text().strip()


def test_rollbacks_are_packaged_but_never_discovered() -> None:
    import tomllib
    from fnmatch import fnmatch

    root = Path(migrate.__file__).parent
    rollbacks = sorted(
        p.relative_to(root).as_posix() for p in (root / "migrations" / "rollback").glob("*.sql")
    )
    assert "migrations/rollback/0011_revoke_removed_member_keys.down.sql" in rollbacks
    assert "migrations/rollback/0012_scope_datasets.down.sql" in rollbacks
    assert "migrations/rollback/0013_membership_lifecycle.down.sql" in rollbacks
    assert "migrations/rollback/0014_native_accounts.down.sql" in rollbacks
    assert "migrations/rollback/0015_gateway_sessions.down.sql" in rollbacks
    assert "migrations/rollback/0016_ragflow_tenants.down.sql" in rollbacks
    assert "migrations/rollback/0017_workspace_datasets.down.sql" in rollbacks
    # Every migration from 0011 on ships a rollback, and 0011-0014 are contiguous.
    numbered = sorted(int(Path(r).name[:4]) for r in rollbacks)
    assert numbered[:4] == [11, 12, 13, 14] and numbered == list(range(11, 11 + len(numbered)))
    pyproject = tomllib.loads((root.parents[1] / "pyproject.toml").read_text())
    patterns = pyproject["tool"]["setuptools"]["package-data"]["agents_memory.memory"]

    # setuptools globs per path segment: "migrations/*.sql" does not reach rollback/.
    def shipped(rel: str) -> bool:
        return any(
            len(pat.split("/")) == len(rel.split("/"))
            and all(fnmatch(a, b) for a, b in zip(rel.split("/"), pat.split("/"), strict=True))
            for pat in patterns
        )

    assert all(shipped(r) for r in rollbacks)
    assert not any(r.name.endswith(".down.sql") for r in migrate._discover())


def test_0016_contiguous_with_shipped_rollback() -> None:
    names = [r.name for r in migrate._discover()]
    assert "0016_ragflow_tenants.sql" in names
    assert [int(n[:4]) for n in names] == list(range(1, len(names) + 1))
    migrations = Path(migrate.__file__).parent / "migrations"
    assert (migrations / "rollback" / "0016_ragflow_tenants.down.sql").is_file()


# ---------------------------------------------------------------------------
# Installed layout: discovery flows through the resources anchor
# ---------------------------------------------------------------------------


def test_discover_reads_via_resources_anchor_not_source_tree(
    installed_layout: Path,
) -> None:
    # Deliberately scrambled write order; discovery must still sort.
    for name in reversed(EXPECTED_MIGRATIONS):
        _write_migration(installed_layout, name, body=f"-- from tmp {name}\n")
    found = migrate._discover()
    assert [r.name for r in found] == EXPECTED_MIGRATIONS
    assert all("from tmp" in r.read_text() for r in found)


# ---------------------------------------------------------------------------
# Empty / missing package data is a HARD error
# ---------------------------------------------------------------------------


def test_discover_raises_when_migrations_dir_missing(installed_layout: Path) -> None:
    with pytest.raises(RuntimeError, match="migrations"):
        migrate._discover()


def test_discover_raises_when_no_sql_migrations(installed_layout: Path) -> None:
    (installed_layout / "migrations").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="no .*\\.sql migrations"):
        migrate._discover()


def test_apply_migrations_raises_before_touching_db(installed_layout: Path) -> None:
    """No DSN and no DB are needed for the hard failure — discovery comes first."""
    (installed_layout / "migrations").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="no .*\\.sql migrations"):
        migrate.apply_migrations(echo=False)


def test_status_raises_when_no_migrations(installed_layout: Path) -> None:
    (installed_layout / "migrations").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="no .*\\.sql migrations"):
        migrate.status()


# ---------------------------------------------------------------------------
# CLI path: non-zero exit instead of silent success
# ---------------------------------------------------------------------------


def test_main_returns_nonzero_when_no_migrations(
    installed_layout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (installed_layout / "migrations").mkdir(parents=True)
    assert migrate.main([]) == 1
    assert "migrations" in capsys.readouterr().err


def test_main_status_returns_nonzero_when_no_migrations(
    installed_layout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (installed_layout / "migrations").mkdir(parents=True)
    assert migrate.main(["--status"]) == 1
    assert "migrations" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# migrate --to and rollback coverage (P12-1)
# ---------------------------------------------------------------------------


def test_select_pending_stops_at_target() -> None:
    names = ["0017_workspace_datasets.sql", "0018_rls_prepare.sql", "0019_rls_enable.sql"]
    assert migrate.select_pending(
        names, {"0017_workspace_datasets.sql"}, "0018_rls_prepare.sql"
    ) == ["0018_rls_prepare.sql"]
    assert migrate.select_pending(names, set(), None) == names
    with pytest.raises(ValueError, match="unknown migration: 9999.sql"):
        migrate.select_pending(names, set(), "9999.sql")


def test_main_unknown_target_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert migrate.main(["--to", "9999.sql"]) == 2
    assert "migrate: error: unknown migration: 9999.sql" in capsys.readouterr().err


def test_every_migration_from_0011_ships_a_rollback() -> None:
    rollback = Path(migrate.__file__).parent / "migrations" / "rollback"
    missing = [
        n
        for n in (r.name for r in migrate._discover())
        if int(n[:4]) >= 11 and not (rollback / f"{n[:-4]}.down.sql").is_file()
    ]
    assert missing == []
