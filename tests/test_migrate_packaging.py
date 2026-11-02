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

from extensions.memory import migrate

# The real migrations/ chain, in lexicographic apply order.
EXPECTED_MIGRATIONS = [
    "0001_initial.sql",
    "0002_general_memory.sql",
    "0003_apikey_identity.sql",
    "0004_sources_ref_version_uidx.sql",
    "0005_team_shared_memory.sql",
    "0006_membership_events.sql",
    "0007_team_invites.sql",
    "0008_team_policies.sql",
    "0009_prompt_templates.sql",
]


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


def test_discover_finds_all_nine_migrations_in_order() -> None:
    found = migrate._discover()
    names = [r.name for r in found]
    assert names == EXPECTED_MIGRATIONS
    # Ordering is the apply order: lexicographic by filename, 0001 first.
    assert names == sorted(names)
    assert names[0].startswith("0001_")
    assert names[-1].startswith("0009_")
    # Every discovered resource is real, readable SQL.
    for resource in found:
        assert resource.read_text().strip()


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
