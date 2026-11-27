"""A call replayed under the key of a record that the purge of an archived team deleted.

``record_finding``, ``record_ruled_out`` and ``record_claim_provenance`` write their row with
``INSERT ... ON CONFLICT (event_id) DO NOTHING``, the statement shape ``record_memory`` had when a
replay under the key of a purged memory wrote the memory again (AMDOOR-4). For the three records
a replay cannot reach the statement: the purge keeps the event (the ledger survives), the replay
finds it and is not a create, and each INSERT runs only when the event was created. The
provenance's raw quote is written by an INSERT of its own, into ``claim_content``, which has no
conflict clause: it is under ``created`` as well, and a replay that reached it would put the quote
back under the purged team, where no later purge looks for it. The provenance test pins it both
ways, by the statement the replay runs and by the row the team keeps. Before that, as deployed,
the replay does not get that far: the archive revoked the team's keys, and the context gate
refuses an archived team. These tests pin the last of the three, the one in the code: the replay
is run past the context gate, in the state the kill switch leaves (row-level security off, the
rollback of 0019), where the application role itself reaches the event append.

Real QA Postgres on the rolled-back ``conn`` fixture; the index is the no-op stand-in, so RAGFlow
is never started.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pytest
import sqlalchemy as sa
from _repo_test_support import _seed_team, _team_scope, as_owner, requires_db, set_rls_tables
from sqlalchemy import event

from agents_memory.memory import retention, rls, team_lifecycle
from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.repo import MemoryRepo, Scope
from agents_memory.memory.test_retention import NoopRetentionIndex

OWNER = "u_new689_owner"
KEY = "k-new689"
# The purge's own list, minus the tables no investigation record writes, and ``claim_content``:
# the provenance's raw quote, whose rows the purge deletes by the ids its provenance rows named.
TABLES = ("claim_content", "claim_provenance", "sources", "findings", "ruled_out")
Write = Callable[[Scope], dict[str, str]]


def _rows(conn: sa.Connection, team: str, tables: tuple[str, ...] = TABLES) -> int:
    """The team's rows in ``tables``, read as the owner: row-level security hides an archived
    team from the application role."""
    with as_owner(conn):
        return sum(
            conn.execute(
                sa.text(f"SELECT count(*) FROM agents_memory.{t} WHERE tenant = :t"), {"t": team}
            ).scalar_one()
            for t in tables
        )


def _events(conn: sa.Connection, scope: Scope) -> list[str]:
    """The ledger's event ids under ``KEY`` in ``scope``, read as the owner."""
    with as_owner(conn):
        ids = (
            conn.execute(
                sa.text(
                    "SELECT id FROM agents_memory.investigation_events"
                    " WHERE tenant = :t AND user_id = :u AND investigation_id = :i"
                    " AND idempotency_key = :k"
                ),
                {"t": scope.tenant, "u": scope.user_id, "i": scope.event_group_id(), "k": KEY},
            )
            .scalars()
            .all()
        )
    return [str(event_id) for event_id in ids]


@contextmanager
def _statements(conn: sa.Connection) -> Iterator[list[str]]:
    """Every statement the block runs on ``conn``, whitespace-collapsed."""
    run: list[str] = []

    def _note(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        run.append(re.sub(r"\s+", " ", statement).strip())

    event.listen(conn, "before_cursor_execute", _note)
    try:
        yield run
    finally:
        event.remove(conn, "before_cursor_execute", _note)


def _nothing_written(conn: sa.Connection, scope: Scope, event_id: str) -> bool:
    """The team has no row in ``TABLES``, and its key still names the one event."""
    return _rows(conn, scope.tenant) == 0 and _events(conn, scope) == [event_id]


def _pin(conn: sa.Connection, repo: MemoryRepo, *, table: str, write: Write, other: Write) -> None:
    """The road of one record, from its first write to the replay after the purge.

    ``write`` is the recorded call; ``other`` is another request under the same key.
    """
    scope = _team_scope(
        _seed_team(conn, {OWNER: "owner"}), OWNER, "investigation", str(uuid.uuid4())
    )
    event_id = write(scope)["event_id"]
    assert _rows(conn, scope.tenant, (table,)) == 1  # the record is there

    with rls.context(conn, tenant=scope.tenant, user=OWNER):  # as the route archives a team
        team_lifecycle.archive_team(conn, team_id=scope.tenant, confirm_name=scope.tenant, by=OWNER)
    with as_owner(conn):  # the retention job runs over the owner DSN (decision 16)
        summary = retention.enforce_team_retention(
            conn, NoopRetentionIndex(), team=scope.tenant, actor="ops", dry_run=False
        )
    assert summary["archived"] and summary["failures"] == 0
    assert _nothing_written(conn, scope, event_id), (  # row gone, event kept
        "the purge keeps the event: the event is what makes the replay one"
    )

    # As deployed the replay stops at the context gate: an archived team has no member left.
    with pytest.raises(MemoryError) as refused:
        write(scope)
    assert refused.value.code is MemoryErrorCode.NOT_FOUND
    assert _nothing_written(conn, scope, event_id), "the refused replay wrote under the purged team"

    # The kill switch, undone with this transaction: the gate stops checking membership.
    with as_owner(conn):
        set_rls_tables(conn, enabled=False)
    for replay in (write, other):  # the same request, then another one under the key
        with _statements(conn) as run:
            back = replay(scope)["event_id"]
        assert back == event_id, "a replay names the key's event: it is not a create"
        inserts = [statement for statement in run if statement.startswith("INSERT")]
        assert any(
            s.startswith("INSERT INTO agents_memory.investigation_events") for s in inserts
        ), "the replay reached the event append (else this pin proves nothing)"
        assert not any(s.startswith(f"INSERT INTO agents_memory.{table} ") for s in inserts), (
            "the replay reached the projection INSERT"
        )
        # The provenance's quote has an INSERT of its own, with no conflict clause: not under
        # ``created``, it would put the quote back under the purged team.
        assert not any(s.startswith("INSERT INTO agents_memory.claim_content ") for s in inserts), (
            "the replay reached the quote's INSERT"
        )
        assert _nothing_written(conn, scope, event_id), "the replay wrote under the purged team"


@requires_db
def test_a_finding_replayed_under_the_key_of_a_purged_row_is_not_written_again(
    repo: MemoryRepo, conn: sa.Connection
) -> None:
    """The finding's INSERT is under ``created`` (``record_finding``)."""
    _pin(
        conn,
        repo,
        table="findings",
        write=lambda scope: repo.record_finding(
            scope, summary="The bearing overheats above 90 C", idempotency_key=KEY
        ),
        other=lambda scope: repo.record_finding(
            scope, summary="another request under the key", status="decided", idempotency_key=KEY
        ),
    )


@requires_db
def test_a_ruled_out_line_replayed_under_the_key_of_a_purged_row_is_not_written_again(
    repo: MemoryRepo, conn: sa.Connection
) -> None:
    """The ruled-out line's INSERT is under ``created`` (``record_ruled_out``)."""
    _pin(
        conn,
        repo,
        table="ruled_out",
        write=lambda scope: repo.record_ruled_out(
            scope, direction="ceramic bearings", reason="cost", idempotency_key=KEY
        ),
        other=lambda scope: repo.record_ruled_out(
            scope, direction="another request under the key", idempotency_key=KEY
        ),
    )


@requires_db
def test_a_provenance_row_replayed_under_the_key_of_a_purged_row_is_not_written_again(
    repo: MemoryRepo, conn: sa.Connection
) -> None:
    """The provenance's INSERT, its quote and its source are in the branch of a created event
    (``record_claim_provenance``). The quote's own INSERT, into ``claim_content``, has no
    conflict clause: past the gate a replay would write the quote again under the purged team,
    so this fails on the statement the replay runs and on the row the team keeps."""
    _pin(
        conn,
        repo,
        table="claim_provenance",
        write=lambda scope: repo.record_claim_provenance(
            scope,
            claim="Claim 1 reads on ref A",
            source_ref="doc-1",
            quote="a passage",
            idempotency_key=KEY,
        ),
        other=lambda scope: repo.record_claim_provenance(
            scope, claim="another request under the key", source_ref="doc-2", idempotency_key=KEY
        ),
    )
