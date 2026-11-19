"""Tests for the corpus half of per-team retention enforcement (2026-09-29 T2).

``enforce_team_retention`` now extends to the team's RAGFlow corpus: documents
in the per-team dataset ``agent-memory::<team_id>`` whose RAGFlow
``create_time`` is older than the policy window are REST-deleted, one
``corpus_retention_purged`` audit event per purged document, and the
``memory_retention_enforced`` summary gains ``corpus_purged`` /
``corpus_failures``. These tests pin the locked design:

  * **age basis is RAGFlow document ``create_time``** — the wedge holds no
    corpus-document table, so RAGFlow's ingest timestamp is the only truthful
    age basis (it is ingest time, not source-document time);
  * **index purge FIRST, per document** — the REST delete happens BEFORE the
    audit event; a delete that raises or reports False SKIPS that document,
    is counted in ``corpus_failures``, never blocks the batch, and the
    document is retried on the NEXT run (it survives in the enumeration);
  * **audit** — one ``corpus_retention_purged`` event per purged document
    (tenant = team, payload ``{dataset_id, document_id, name, create_time}``,
    idempotency key ``retention:<dataset_id>:<document_id>``); the summary
    event gains ``corpus_purged`` / ``corpus_failures`` with every existing
    key unchanged; ledger rows are never deleted;
  * **no-policy team is a pure no-op** — no corpus enumeration call at all;
  * **reference_time seam** — ``enforce_team_retention`` accepts an optional
    deterministic clock (live-gate only; the CLI never passes it) so a gate
    can prove purge semantics against real RAGFlow state without faking
    timestamps in RAGFlow's own tables.

Isolation contract (same recipe as ``test_retention.py``): every DB test runs
inside ONE outer transaction that is rolled back in teardown.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from extensions.memory import retention
from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

try:
    _APP_URL = resolve_dsn(APP_DSN_ENV)
except RuntimeError:
    _APP_URL = None

requires_db = pytest.mark.skipif(
    _APP_URL is None, reason="requires explicit loopback QA database (AGENTS_MEMORY_TEST_QA_DSN)"
)

OWNER = "u_retc_owner"
ACTOR = "u_retc_operator"
DAYS = 30
DATASET = "ds_retc_stub"


def _epoch(dt: datetime) -> float:
    return dt.timestamp()


def _expired_epoch() -> float:
    return _epoch(datetime.now(UTC) - timedelta(days=90))


def _fresh_epoch() -> float:
    return _epoch(datetime.now(UTC))


# --------------------------------------------------------------------------
# Duck-typed index stubs with an in-memory corpus document store.
# --------------------------------------------------------------------------


class CorpusStubIndex:
    """Recording stand-in whose corpus store actually loses deleted documents.

    ``probe_conn`` optionally pins the purge ordering: while a delete is in
    flight it checks the ledger for the would-be audit row, recording whether
    the audit was written BEFORE the REST delete (it must not be).
    """

    is_noop = False

    def __init__(
        self,
        documents: list[dict] | None = None,
        *,
        dataset_id: str = DATASET,
        fail_documents: set[str] | None = None,
        raise_documents: set[str] | None = None,
        probe_conn: sa.Connection | None = None,
        probe_tenant: str | None = None,
        complete: bool = True,
    ) -> None:
        self.complete = complete
        self.dataset_id = dataset_id
        self.documents = list(documents or [])
        self.fail_documents = set(fail_documents or set())
        self.raise_documents = set(raise_documents or set())
        self.probe_conn = probe_conn
        self.probe_tenant = probe_tenant
        self.list_calls = 0
        self.delete_calls: list[tuple[str, str]] = []
        self.saw_audit_before_delete = False
        self.deleted_datasets: list[str] = []
        self.fail_datasets: set[str] = set()

    def delete_memory(self, tenant: str, event_id: str) -> bool:
        return True

    def list_corpus_documents(self, tenant: str, **_kw) -> dict | None:
        self.list_calls += 1
        return {
            "dataset_id": self.dataset_id,
            "documents": list(self.documents),
            "complete": self.complete,
        }

    def delete_dataset(self, dataset_id: str) -> bool:
        if dataset_id in self.fail_datasets:
            return False
        self.deleted_datasets.append(dataset_id)
        return True

    def delete_corpus_document(self, dataset_id: str, document_id: str) -> bool:
        if self.probe_conn is not None:
            row = self.probe_conn.execute(
                sa.text(
                    "SELECT 1 FROM agents_memory.investigation_events "
                    "WHERE tenant = :t AND verb = :v AND idempotency_key = :k"
                ),
                {
                    "t": self.probe_tenant,
                    "v": retention.VERB_CORPUS_PURGED,
                    "k": f"retention:{dataset_id}:{document_id}",
                },
            ).first()
            self.saw_audit_before_delete = self.saw_audit_before_delete or row is not None
        self.delete_calls.append((dataset_id, document_id))
        if document_id in self.raise_documents:
            raise RuntimeError("RAGFlow is down")
        if document_id in self.fail_documents:
            return False
        self.documents = [d for d in self.documents if d["document_id"] != document_id]
        return True


class NoopCorpusIndex:
    """Stand-in for the unconfigured index — honest skip of every corpus call."""

    is_noop = True

    def __init__(self) -> None:
        self.list_calls = 0

    def delete_memory(self, tenant: str, event_id: str) -> bool:
        return False

    def list_corpus_documents(self, tenant: str) -> dict | None:
        self.list_calls += 1
        return None

    def delete_corpus_document(self, dataset_id: str, document_id: str) -> bool:
        return False


def _doc(document_id: str, *, name: str, create_time: float | None) -> dict:
    return {
        "document_id": document_id,
        "name": name,
        "run": "DONE",
        "chunk_count": 1,
        "create_time": create_time,
    }


# --------------------------------------------------------------------------
# Fixtures (same rolled-back recipe as test_retention.py).
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def engine() -> sa.Engine:
    assert _APP_URL is not None
    eng = sa.create_engine(
        _APP_URL,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )
    yield eng
    eng.dispose()


@pytest.fixture
def conn(engine: sa.Engine):
    connection = engine.connect()
    trans = connection.begin()
    try:
        yield connection
    finally:
        trans.rollback()
        connection.close()


# --------------------------------------------------------------------------
# Seed helpers.
# --------------------------------------------------------------------------


def _team_id() -> str:
    return f"team_{uuid.uuid4().hex}"


def _seed_team(conn: sa.Connection, *, team: str, owner: str = OWNER) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.teams (tenant, display_name, created_by) "
            "VALUES (:tenant, 'corpus retention test team', :owner)"
        ),
        {"tenant": team, "owner": owner},
    )
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by) "
            "VALUES (:tenant, :owner, 'owner', :owner)"
        ),
        {"tenant": team, "owner": owner},
    )


def _seed_policy(
    conn: sa.Connection, *, team: str, days: int = DAYS, document_days: int | None = DAYS
) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.team_policies "
            "(tenant, retention_days, document_retention_days, set_by) "
            "VALUES (:tenant, :days, :document_days, :owner)"
        ),
        {"tenant": team, "days": days, "document_days": document_days, "owner": OWNER},
    )


def _audit_rows(conn: sa.Connection, *, tenant: str, verb: str) -> list[sa.Row]:
    return conn.execute(
        sa.text(
            "SELECT investigation_id::text AS investigation_id, user_id, verb, "
            "       payload, idempotency_key "
            "FROM agents_memory.investigation_events "
            "WHERE tenant = :tenant AND verb = :verb ORDER BY created_at, id"
        ),
        {"tenant": tenant, "verb": verb},
    ).all()


# --------------------------------------------------------------------------
# Corpus purge — happy path, ordering, audit shape.
# --------------------------------------------------------------------------


@requires_db
def test_enforce_purges_expired_corpus_document_and_audits(
    conn: sa.Connection,
) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team)
    expired = _doc("doc_expired", name="expired-memo.txt", create_time=_expired_epoch())
    fresh = _doc("doc_fresh", name="fresh-memo.txt", create_time=_fresh_epoch())
    index = CorpusStubIndex(
        [expired, fresh], probe_conn=conn, probe_tenant=team
    )

    summary = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)

    # Summary: corpus counts alongside the unchanged memory keys.
    assert summary["corpus_purged"] == 1
    assert summary["corpus_failures"] == 0
    assert summary["purged"] == 0  # no memory rows seeded
    assert summary["index_failures"] == 0
    assert summary["batches"] == 0

    # Index: REST delete called exactly once, for the expired document only.
    assert index.delete_calls == [(DATASET, "doc_expired")]
    assert [d["document_id"] for d in index.documents] == ["doc_fresh"]

    # Ordering: the audit row did NOT exist while the delete was in flight.
    assert index.saw_audit_before_delete is False

    # Audit: one corpus_retention_purged event under the team tenant.
    events = _audit_rows(conn, tenant=team, verb="corpus_retention_purged")
    assert len(events) == 1
    event = events[0]
    assert event.user_id == ACTOR
    assert event.payload == {
        "dataset_id": DATASET,
        "document_id": "doc_expired",
        "name": "expired-memo.txt",
        "create_time": expired["create_time"],
    }
    assert event.idempotency_key == f"retention:{DATASET}:doc_expired"

    # The summary event carries the corpus counts; existing keys unchanged.
    summaries = _audit_rows(conn, tenant=team, verb="memory_retention_enforced")
    assert len(summaries) == 1
    assert summaries[0].payload == {
        "purged": 0,
        "index_failures": 0,
        "batches": 0,
        "actor": ACTOR,
        "corpus_purged": 1,
        "corpus_failures": 0,
        "memories": 0,
        "documents": 1,
        "annotations_purged": 0,
    }
    # The corpus purge rides the same fresh per-run investigation id.
    assert summaries[0].investigation_id == event.investigation_id


@requires_db
def test_enforce_reference_time_drives_corpus_age(conn: sa.Connection) -> None:
    """The deterministic-clock seam: with a real clock a just-uploaded document
    is fresh; against an advanced reference it is legitimately older than the
    window. The document's own create_time is untouched either way."""
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team)
    uploaded = _doc("doc_a", name="a.txt", create_time=_fresh_epoch())
    index = CorpusStubIndex([uploaded])

    real = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)
    assert real["corpus_purged"] == 0
    assert [d["document_id"] for d in index.documents] == ["doc_a"]

    future = datetime.now(UTC) + timedelta(days=DAYS + 10)
    advanced = retention.enforce_team_retention(
        conn, index, team=team, actor=ACTOR, reference_time=future, dry_run=False
    )
    assert advanced["corpus_purged"] == 1
    assert index.delete_calls == [(DATASET, "doc_a")]
    assert index.documents == []


# --------------------------------------------------------------------------
# Per-document failure: skip, count, retry next run.
# --------------------------------------------------------------------------


@requires_db
@pytest.mark.parametrize("mode", ["false", "raise"])
def test_enforce_corpus_failure_skips_and_next_run_retries(
    conn: sa.Connection, mode: str
) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team)
    ok = _doc("doc_ok", name="ok.txt", create_time=_expired_epoch())
    failing = _doc("doc_failing", name="failing.txt", create_time=_expired_epoch())
    index = CorpusStubIndex(
        [ok, failing],
        fail_documents={"doc_failing"} if mode == "false" else set(),
        raise_documents={"doc_failing"} if mode == "raise" else set(),
    )

    first = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)
    assert first["corpus_purged"] == 1
    assert first["corpus_failures"] == 1
    # The failed document survives in the store and gets no audit row.
    assert [d["document_id"] for d in index.documents] == ["doc_failing"]
    events = _audit_rows(conn, tenant=team, verb="corpus_retention_purged")
    assert [e.payload["document_id"] for e in events] == ["doc_ok"]

    # Next run with a healthy client retries the survivor exactly once.
    healthy = CorpusStubIndex(list(index.documents))
    second = retention.enforce_team_retention(conn, healthy, team=team, actor=ACTOR, dry_run=False)
    assert second["corpus_purged"] == 1
    assert second["corpus_failures"] == 0
    assert healthy.delete_calls == [(DATASET, "doc_failing")]
    events = _audit_rows(conn, tenant=team, verb="corpus_retention_purged")
    assert sorted(e.payload["document_id"] for e in events) == ["doc_failing", "doc_ok"]
    assert sorted(e.idempotency_key for e in events) == [
        f"retention:{DATASET}:doc_failing",
        f"retention:{DATASET}:doc_ok",
    ]


@requires_db
def test_enforce_corpus_document_without_create_time_is_kept(
    conn: sa.Connection,
) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team)
    undated = _doc("doc_undated", name="undated.txt", create_time=None)
    index = CorpusStubIndex([undated])

    future = datetime.now(UTC) + timedelta(days=DAYS + 10)
    summary = retention.enforce_team_retention(
        conn, index, team=team, actor=ACTOR, reference_time=future, dry_run=False
    )

    # An undated document can never be shown older than the window: keep it.
    assert summary["corpus_purged"] == 0
    assert summary["corpus_failures"] == 0
    assert index.delete_calls == []
    assert index.documents == [undated]


# --------------------------------------------------------------------------
# No-policy no-op, rerun idempotency, noop index.
# --------------------------------------------------------------------------


@requires_db
def test_enforce_without_policy_makes_no_corpus_enumeration(
    conn: sa.Connection,
) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    index = CorpusStubIndex([_doc("doc_x", name="x.txt", create_time=_expired_epoch())])

    summary = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)

    assert summary["retention_days"] is None
    assert summary["corpus_purged"] == 0
    assert summary["corpus_failures"] == 0
    assert index.list_calls == 0  # NO corpus enumeration without a policy
    assert index.delete_calls == []
    assert _audit_rows(conn, tenant=team, verb="corpus_retention_purged") == []
    assert _audit_rows(conn, tenant=team, verb="memory_retention_enforced") == []


@requires_db
def test_enforce_immediate_rerun_adds_no_corpus_audit(
    conn: sa.Connection,
) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team)
    index = CorpusStubIndex([_doc("doc_a", name="a.txt", create_time=_expired_epoch())])

    first = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)
    assert first["corpus_purged"] == 1
    assert len(index.delete_calls) == 1

    second = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)
    assert second["corpus_purged"] == 0
    assert second["corpus_failures"] == 0
    assert len(index.delete_calls) == 1  # the store is empty: not consulted again

    events = _audit_rows(conn, tenant=team, verb="corpus_retention_purged")
    assert len(events) == 1  # idempotency key is replay-safe
    assert len(_audit_rows(conn, tenant=team, verb="memory_retention_enforced")) == 2


@requires_db
def test_enforce_noop_index_skips_corpus_purge(conn: sa.Connection) -> None:
    """Honest degradation: with the unconfigured index the corpus half must not
    fake a purge — and must not even enumerate (the noop index cannot reach
    RAGFlow)."""
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team)
    index = NoopCorpusIndex()

    summary = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)

    assert summary["index_noop"] is True
    assert summary["corpus_purged"] == 0
    assert summary["corpus_failures"] == 0
    assert index.list_calls == 0
    assert _audit_rows(conn, tenant=team, verb="corpus_retention_purged") == []


# --------------------------------------------------------------------------
# P3-7: annotation purges (with the document, by age, as orphans).
# --------------------------------------------------------------------------


def _annotation(
    conn: sa.Connection, team: str, document_id: str, *, dataset_id: str = DATASET, age_days: int = 0
) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.document_annotations "
            "(annotation_id, tenant, author_user_id, dataset_id, document_id, body, "
            " visibility, created_at) "
            "VALUES (:id, :t, :a, :ds, :doc, 'note', 'team', now() - make_interval(days => :age))"
        ),
        {"id": str(uuid.uuid4()), "t": team, "a": OWNER, "ds": dataset_id,
         "doc": document_id, "age": age_days},
    )


def _annotation_docs(conn: sa.Connection, team: str) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            sa.text(
                "SELECT document_id FROM agents_memory.document_annotations "
                "WHERE tenant = :t ORDER BY document_id"
            ),
            {"t": team},
        )
    ]


@requires_db
def test_purges_annotations_of_expired_document(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team, document_days=DAYS)
    _annotation(conn, team, "doc-old")
    _annotation(conn, team, "doc-new")
    index = CorpusStubIndex([
        _doc("doc-old", name="old", create_time=_expired_epoch()),
        _doc("doc-new", name="new", create_time=_fresh_epoch()),
    ])

    dry = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR)
    assert dry["dry_run"] is True and dry["documents"] == 1
    assert dry["annotations_purged"] == 1 and dry["corpus_purged"] == 0
    assert index.delete_calls == [] and len(_annotation_docs(conn, team)) == 2

    s = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)
    assert s["annotations_purged"] == 1 and s["documents"] == 1 and s["corpus_purged"] == 1
    assert _annotation_docs(conn, team) == ["doc-new"]


@requires_db
def test_aged_annotations_purged_with_noop_index(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team)
    _annotation(conn, team, "doc-a", age_days=40)
    _annotation(conn, team, "doc-b", age_days=1)

    s = retention.enforce_team_retention(conn, NoopCorpusIndex(), team=team, actor=ACTOR, dry_run=False)

    assert s["annotations_purged"] == 1
    assert _annotation_docs(conn, team) == ["doc-b"]


@requires_db
@pytest.mark.parametrize("complete", [True, False])
def test_orphan_sweep_only_when_listing_complete(conn: sa.Connection, complete: bool) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team)
    _annotation(conn, team, "doc-gone")
    _annotation(conn, team, "doc-live")
    index = CorpusStubIndex([_doc("doc-live", name="l", create_time=_fresh_epoch())], complete=complete)

    s = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)

    if complete:
        assert s["annotations_purged"] == 1 and _annotation_docs(conn, team) == ["doc-live"]
    else:
        assert s["annotations_purged"] == 0 and _annotation_docs(conn, team) == ["doc-gone", "doc-live"]


@requires_db
def test_orphan_sweep_keeps_other_dataset_annotations(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _seed_policy(conn, team=team)
    _annotation(conn, team, "doc-x", dataset_id="ds-other")
    index = CorpusStubIndex([], dataset_id="ds-a")

    s = retention.enforce_team_retention(conn, index, team=team, actor=ACTOR, dry_run=False)

    assert s["annotations_purged"] == 0 and _annotation_docs(conn, team) == ["doc-x"]


@requires_db
def test_no_policy_keeps_annotations(conn: sa.Connection) -> None:
    team = _team_id()
    _seed_team(conn, team=team)
    _annotation(conn, team, "doc-a", age_days=400)

    s = retention.enforce_team_retention(
        conn, CorpusStubIndex([]), team=team, actor=ACTOR, dry_run=False
    )

    assert s["annotations_purged"] == 0 and _annotation_docs(conn, team) == ["doc-a"]
