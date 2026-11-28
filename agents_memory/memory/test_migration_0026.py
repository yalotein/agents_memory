"""Migration 0026: a citation keeps its own label: the column, the narrow backfill (a citation
that is its source's only one takes the shared row's label), and the rollback."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa

from agents_memory.memory._dsn import MIGRATE_DSN_ENV, resolve_dsn

try:
    _MIGRATE_URL = resolve_dsn(MIGRATE_DSN_ENV)
except RuntimeError:
    _MIGRATE_URL = None

pytestmark = pytest.mark.skipif(
    _MIGRATE_URL is None,
    reason="requires explicit isolated QA database (AGENTS_MEMORY_TEST_QA_DSN)",
)
_DIR = Path(__file__).resolve().parent / "migrations"
_UP = (_DIR / "0026_claim_provenance_source_label.sql").read_text()
_DOWN = (_DIR / "rollback" / "0026_claim_provenance_source_label.down.sql").read_text()
_SCOPE = "u_0026"  # the tenant and user of every row here
_INVESTIGATION = "5b1d0e6e-2a90-4a52-9f3f-6a4f1d2f0026"


@pytest.fixture
def migrate_conn():
    assert _MIGRATE_URL
    engine = sa.create_engine(_MIGRATE_URL, connect_args={"connect_timeout": 5})
    connection = engine.connect()
    transaction = connection.begin()
    try:
        yield connection
    finally:
        transaction.rollback()
        connection.close()
        engine.dispose()


def _columns(conn) -> set[str]:
    return set(
        conn.execute(
            sa.text("""SELECT column_name FROM information_schema.columns
        WHERE table_schema = 'agents_memory' AND table_name = 'claim_provenance'""")
        )
        .scalars()
        .all()
    )


def _event(conn) -> str:
    event_id = str(uuid.uuid4())
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.investigation_events"
            " (id, investigation_id, tenant, user_id, verb)"
            " VALUES (:id, CAST(:i AS uuid), :s, :s, 'claim_provenance')"
        ),
        {"id": event_id, "i": _INVESTIGATION, "s": _SCOPE},
    )
    return event_id


def _source(conn, metadata: dict) -> str:
    """A ``sources`` row as the build before 0026 left it: its metadata is the newest
    citation's."""
    source_id = str(uuid.uuid4())
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.sources"
            " (id, investigation_id, tenant, user_id, event_id, source_ref, metadata)"
            " VALUES (:id, CAST(:i AS uuid), :s, :s, CAST(:e AS uuid), :ref,"
            " CAST(:metadata AS jsonb))"
        ),
        {
            "id": source_id,
            "i": _INVESTIGATION,
            "s": _SCOPE,
            "e": _event(conn),
            "ref": f"https://example.org/{source_id}",
            "metadata": json.dumps(metadata),
        },
    )
    return source_id


def _citation(conn, source_id: str | None, claim: str) -> None:
    """A citation as the build before 0026 wrote it: no label of its own."""
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.claim_provenance"
            " (investigation_id, tenant, user_id, event_id, claim, claim_id, source_id)"
            " VALUES (CAST(:i AS uuid), :s, :s, CAST(:e AS uuid), :claim, 'c0026', CAST(:src AS uuid))"
        ),
        {"i": _INVESTIGATION, "s": _SCOPE, "e": _event(conn), "claim": claim, "src": source_id},
    )


def _label(conn, claim: str):
    return conn.execute(
        sa.text("SELECT source_label FROM agents_memory.claim_provenance WHERE claim = :c"),
        {"c": claim},
    ).scalar_one()


def test_the_backfill_labels_a_sources_sole_citation_and_no_other(migrate_conn):
    """Rows as the build before 0026 left them, then the migration's own text. A source cited for
    two claims keeps NULL on both: which of the two the shared label belonged to is not knowable,
    and a guess would repeat the very mix-up (the older claim taking the newer claim's label)."""
    migrate_conn.exec_driver_sql(_DOWN)  # the table as it was before 0026
    alone = _source(migrate_conn, {"schema": "debate/1", "label": "A1"})
    shared = _source(migrate_conn, {"schema": "debate/1", "label": "B2"})  # the newer claim won
    odd = _source(migrate_conn, {"label": 7})  # not a string
    bare = _source(migrate_conn, {"schema": "debate/1"})  # no label key
    for source_id, claim in [
        (alone, "the flange is anticipated"),
        (shared, "the bracket is obvious"),
        (shared, "the washer seals"),
        (odd, "the bolt torques to 12 Nm"),
        (bare, "the pin shears"),
        (None, "a citation without a source"),
    ]:
        _citation(migrate_conn, source_id, claim)
    assert "source_label" not in _columns(migrate_conn)

    migrate_conn.exec_driver_sql(_UP)

    assert "source_label" in _columns(migrate_conn)
    assert _label(migrate_conn, "the flange is anticipated") == "A1"
    for claim in (
        "the bracket is obvious",
        "the washer seals",
        "the bolt torques to 12 Nm",
        "the pin shears",
        "a citation without a source",
    ):
        assert _label(migrate_conn, claim) is None


def test_running_it_again_changes_nothing(migrate_conn):
    """``ADD COLUMN IF NOT EXISTS`` and a backfill that skips a labelled row: a second run is a
    no-op, as it must be for a migration applied under ``IF NOT EXISTS`` only."""
    migrate_conn.exec_driver_sql(_DOWN)
    alone = _source(migrate_conn, {"label": "A1"})
    _citation(migrate_conn, alone, "the flange is anticipated")
    migrate_conn.exec_driver_sql(_UP)
    migrate_conn.exec_driver_sql(_UP)

    assert _label(migrate_conn, "the flange is anticipated") == "A1"


def test_rollback_drops_the_column_and_its_record(migrate_conn):
    migrate_conn.exec_driver_sql(
        "INSERT INTO agents_memory.schema_migrations (filename)"
        " VALUES ('0026_claim_provenance_source_label.sql')"
        " ON CONFLICT DO NOTHING"
    )
    migrate_conn.exec_driver_sql(_DOWN)
    assert "source_label" not in _columns(migrate_conn)
    assert (
        migrate_conn.execute(
            sa.text(
                "SELECT count(*) FROM agents_memory.schema_migrations"
                " WHERE filename = '0026_claim_provenance_source_label.sql'"
            )
        ).scalar_one()
        == 0
    )
