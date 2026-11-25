"""A key's shape and its last use (I-055, migration 0025): the parts of a key that may be
stored, and the stamp written where a key is verified.

``key_shape`` and the throttle tests need no database. The stamp tests run on ``rls_conn``
(RLS on, am_app, rolled back): the lookup opens no workspace context, so the stamp is the one
write on ``api_keys`` that follows a verified key's own context.
"""

from __future__ import annotations

import logging
import threading
import uuid

import pytest
import sqlalchemy as sa
from _repo_test_support import as_owner, requires_db

from agents_memory.auth.apikey import AuthError, Identity, KeyRecord, generate_key, hash_key
from agents_memory.memory import keymint
from agents_memory.memory.errors import MemoryError, MemoryErrorCode, MemoryStoreUnavailable
from agents_memory.memory.keymint import KEY_USE_INTERVAL_S, KeyUseThrottle, key_shape
from agents_memory.memory.repo import MemoryRepo
from agents_memory.memory.server import KeyResolver

# ---------------------------------------------------------------------------
# key_shape (pure)
# ---------------------------------------------------------------------------


def test_key_shape_keeps_the_first_characters_and_the_last_four_only():
    plaintext, _ = generate_key()  # sk_am_ + 43 random characters
    prefix, last4 = key_shape(plaintext)
    assert prefix == plaintext[:10] == "sk_am_" + plaintext[6:10]
    assert last4 == plaintext[-4:]
    assert plaintext[10:-4] not in prefix + last4  # the middle of the secret is stored nowhere
    assert len(prefix) + len(last4) <= len(plaintext) // 2


@pytest.mark.parametrize("length", [0, 1, 4, 8, 9, 13, 14, 15, 16, 19, 20, 21, 27, 28])
def test_key_shape_never_holds_half_of_a_short_key(length):
    """A shorter key reveals less: the two parts never cover half of it, so they cannot rebuild it."""
    plaintext = "k" * length
    prefix, last4 = key_shape(plaintext)
    assert prefix == plaintext[: len(prefix)]
    assert last4 == plaintext[length - len(last4) :] if last4 else last4 == ""
    assert len(prefix) + len(last4) <= length // 2
    assert plaintext == "" or prefix + last4 != plaintext


def test_key_shape_of_a_short_key_is_a_head_and_a_tail():
    assert key_shape("sk_am_abcdefghij") == ("sk_a", "ghij")
    assert key_shape("sk_am_abcdefg") == ("sk", "defg")
    assert key_shape("abcde") == ("", "de")
    assert key_shape("") == ("", "")


# ---------------------------------------------------------------------------
# KeyResolver.resolve stamps a verified key: once per interval per process, never at the
# cost of the request
# ---------------------------------------------------------------------------


class _Clock:
    """A monotonic clock a test moves by hand."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.step = 0.0  # how much time passes each time the process asks

    def __call__(self) -> float:
        self.now += self.step
        return self.now


@pytest.fixture(autouse=True)
def fresh_process_memory(monkeypatch) -> _Clock:
    """Every test starts with no key tried (the memory is the process's), on a hand-set clock."""
    clock = _Clock()
    monkeypatch.setattr(keymint, "_use", KeyUseThrottle(clock=clock))
    return clock


class _StampRefused:
    """A repo whose write scope records every attempt and refuses it."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    def _begin(self, *, tenant: str, user: str):
        self.asked.append((tenant, user))
        raise MemoryStoreUnavailable("memory store is unreachable", details={"cause": "Test"})


def _resolver_over(repo: _StampRefused) -> KeyResolver:
    resolver = KeyResolver(repo)  # type: ignore[arg-type]
    resolver._lookup = lambda key_hash: KeyRecord(  # type: ignore[method-assign]
        key_hash=key_hash, identity=Identity(tenant="u_km", user="u_km")
    )
    return resolver


def test_a_key_is_stamped_in_its_own_context_and_a_refused_stamp_is_only_logged(caplog):
    repo = _StampRefused()
    presented = "sk_am_" + "x" * 43
    with caplog.at_level(logging.WARNING, logger="agents_memory.memory.server_auth"):
        identity = _resolver_over(repo).resolve(presented)
    assert identity == Identity(tenant="u_km", user="u_km")
    assert repo.asked == [("u_km", "u_km")]  # one try, in the key's own context
    # The log names the column and the error's cause; never the key, never the error's text.
    assert "last_used_at" in caplog.text and "Test" in caplog.text
    assert presented not in caplog.text and "unreachable" not in caplog.text


def test_the_request_path_sends_no_write_for_a_key_just_tried(fresh_process_memory):
    """Inside the interval no write is sent at all; after it, the key is tried again."""
    repo = _StampRefused()
    resolver = _resolver_over(repo)
    for _ in range(5):
        resolver.resolve("sk_am_" + "x" * 43)
    assert len(repo.asked) == 1
    # Another key is tried on its own first use.
    resolver.resolve("sk_am_" + "y" * 43)
    assert len(repo.asked) == 2
    fresh_process_memory.step = KEY_USE_INTERVAL_S  # from now on every try is an interval apart
    resolver.resolve("sk_am_" + "x" * 43)
    assert len(repo.asked) == 3


def test_the_memory_forgets_what_is_older_than_one_interval(fresh_process_memory):
    throttle = keymint._use
    assert throttle.due("a") and throttle.due("b")
    fresh_process_memory.now += KEY_USE_INTERVAL_S + 1  # one interval passes
    assert throttle.due("c") and not throttle.due("c")
    assert set(throttle._tried) == {"c"}  # a and b are older than the interval: forgotten


# ---------------------------------------------------------------------------
# Against the store
# ---------------------------------------------------------------------------


def _key_row(
    conn: sa.Connection, *, tenant: str, user: str, status: str = "active", expired: bool = False
) -> str:
    """Insert one key row as the owner (no shape: a key from before 0025); return its plaintext."""
    plaintext, key_hash = generate_key()
    with as_owner(conn):
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, sub, status, expires_at)"
                " VALUES (:h, :t, :u, :u, :s, now() - interval '1 hour')"
                if expired
                else "INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, sub, status)"
                " VALUES (:h, :t, :u, :u, :s)"
            ),
            {"h": key_hash, "t": tenant, "u": user, "s": status},
        )
    return plaintext


def _row(conn: sa.Connection, key_hash: str):
    """``(ctid, last_used_at, key_prefix, key_last4)`` as the owner: the tuple's place says whether
    the row was written."""
    with as_owner(conn):
        return conn.execute(
            sa.text(
                "SELECT ctid::text, last_used_at, key_prefix, key_last4 FROM agents_memory.api_keys"
                " WHERE key_hash = :h"
            ),
            {"h": key_hash},
        ).one()


def _rewind(conn: sa.Connection, key_hash: str) -> None:
    """Make the stamp older than one interval, as time passing would."""
    with as_owner(conn):
        conn.execute(
            sa.text(
                "UPDATE agents_memory.api_keys SET last_used_at = last_used_at"
                " - make_interval(secs => :s) WHERE key_hash = :h"
            ),
            {"s": KEY_USE_INTERVAL_S + 60, "h": key_hash},
        )


@requires_db
def test_the_store_writes_a_stamp_once_per_interval_however_often_a_key_is_tried(
    rls_conn: sa.Connection, fresh_process_memory
) -> None:
    """The guard in the statement itself: one row's writes are bounded across every process."""
    user = f"u_{uuid.uuid4().hex[:8]}"
    plaintext = _key_row(rls_conn, tenant=user, user=user)
    resolver = KeyResolver(MemoryRepo.bound(rls_conn))
    fresh_process_memory.step = KEY_USE_INTERVAL_S  # this process tries every time

    assert resolver.resolve(plaintext) == Identity(tenant=user, user=user)
    first = _row(rls_conn, hash_key(plaintext))
    assert first.last_used_at is not None
    assert (first.key_prefix, first.key_last4) == (None, None)  # a use writes the last use only

    # Tried again inside the interval: the row is not touched (same tuple, same stamp).
    for _ in range(3):
        resolver.resolve(plaintext)
    assert _row(rls_conn, hash_key(plaintext)) == first

    _rewind(rls_conn, hash_key(plaintext))
    rewound = _row(rls_conn, hash_key(plaintext))
    resolver.resolve(plaintext)
    later = _row(rls_conn, hash_key(plaintext))
    assert later.ctid != rewound.ctid  # written again: a new tuple
    assert later.last_used_at > rewound.last_used_at


@requires_db
def test_a_team_key_is_stamped_and_a_removed_members_key_is_not(rls_conn: sa.Connection) -> None:
    member, team = f"u_{uuid.uuid4().hex[:8]}", f"team_{uuid.uuid4().hex}"
    with as_owner(rls_conn):
        rls_conn.execute(
            sa.text(
                "INSERT INTO agents_memory.teams (tenant, display_name, created_by) VALUES (:t, 'x', :u)"
            ),
            {"t": team, "u": member},
        )
        rls_conn.execute(
            sa.text(
                "INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)"
                " VALUES (:t, :u, 'member', :u)"
            ),
            {"t": team, "u": member},
        )
    plaintext = _key_row(rls_conn, tenant=team, user=member)
    resolver = KeyResolver(MemoryRepo.bound(rls_conn))
    assert resolver.resolve(plaintext) == Identity(tenant=team, user=member)
    assert _row(rls_conn, hash_key(plaintext)).last_used_at is not None

    with as_owner(rls_conn):  # the member leaves: the next use is refused before any stamp
        rls_conn.execute(
            sa.text("UPDATE agents_memory.api_keys SET last_used_at = NULL WHERE key_hash = :h"),
            {"h": hash_key(plaintext)},
        )
        rls_conn.execute(
            sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t"), {"t": team}
        )
    with pytest.raises(MemoryError) as refused:
        resolver.resolve(plaintext)
    assert refused.value.code == MemoryErrorCode.WORKSPACE_NOT_AVAILABLE
    assert _row(rls_conn, hash_key(plaintext)).last_used_at is None


@requires_db
def test_a_revoked_expired_or_unknown_key_is_never_stamped(rls_conn: sa.Connection) -> None:
    user = f"u_{uuid.uuid4().hex[:8]}"
    revoked = _key_row(rls_conn, tenant=user, user=user, status="revoked")
    expired = _key_row(rls_conn, tenant=user, user=user, expired=True)
    resolver = KeyResolver(MemoryRepo.bound(rls_conn))
    for presented in (revoked, expired, "sk_am_" + "z" * 43, ""):
        with pytest.raises(AuthError):
            resolver.resolve(presented)
    for key in (revoked, expired):
        assert _row(rls_conn, hash_key(key)).last_used_at is None


@requires_db
def test_a_stamp_does_not_wait_for_a_row_another_transaction_holds(
    owner_engine, caplog, monkeypatch
) -> None:
    """On its own connection (as the platform resolves), a held row costs the stamp, not the request."""
    monkeypatch.setattr(keymint, "KEY_USE_LOCK_TIMEOUT_MS", 200)
    user = f"u_{uuid.uuid4().hex[:8]}"
    plaintext, key_hash = generate_key()
    with owner_engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, sub, status)"
                " VALUES (:h, :u, :u, :u, 'active')"
            ),
            {"h": key_hash, "u": user},
        )
    try:
        with owner_engine.connect() as holder:  # another transaction holds the row, and keeps it
            held = holder.begin()
            holder.execute(
                sa.text("UPDATE agents_memory.api_keys SET label = label WHERE key_hash = :h"),
                {"h": key_hash},
            )
            resolved: dict = {}

            def use() -> None:  # a thread, so a stamp that waits would fail the test, not hang it
                resolved["identity"] = KeyResolver(MemoryRepo(engine=owner_engine)).resolve(
                    plaintext
                )

            with caplog.at_level(logging.WARNING, logger="agents_memory.memory.server_auth"):
                worker = threading.Thread(target=use, daemon=True)
                worker.start()
                worker.join(timeout=30)
            assert not worker.is_alive(), "the stamp waited for the held row"
            assert resolved["identity"] == Identity(tenant=user, user=user)
            # _begin names the store error's class; the key and the SQL text are not logged.
            assert "last_used_at was not written (OperationalError)" in caplog.text
            assert plaintext not in caplog.text
            held.rollback()
    finally:
        with owner_engine.begin() as conn:
            conn.execute(
                sa.text("DELETE FROM agents_memory.api_keys WHERE key_hash = :h"), {"h": key_hash}
            )
