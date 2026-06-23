"""Tests for the shared constant-time API-key auth helper.

Covers the memory-server posture (``sk_am_`` prefix, hashed-at-rest keys →
``(tenant, user)`` Identity): valid key, invalid/unknown key, malformed prefix,
revoked key, rotation, and a constant-time-compare assertion. Also pins the
contract that ``demo_agent``'s plaintext ``sk_a2a_`` path keeps working through
the same :func:`compare_secret` primitive.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

import pytest

from extensions.auth.apikey import (
    AuthError,
    Identity,
    KeyRecord,
    KeyStatus,
    compare_secret,
    generate_key,
    hash_key,
    verify_key,
)


def _store(*records: KeyRecord):
    """Build a dict-backed lookup keyed by key_hash (the pluggable lookup)."""
    by_hash = {r.key_hash: r for r in records}
    return by_hash, (lambda h: by_hash.get(h))


# ----------------------------- generation --------------------------------


def test_generate_key_uses_prefix_and_stores_only_hash():
    plaintext, key_hash = generate_key()  # default sk_am_
    assert plaintext.startswith("sk_am_")
    # The stored hash is the sha256 of the FULL plaintext (prefix included)...
    assert key_hash == hash_key(plaintext)
    # ...and is NOT the plaintext itself (never store the secret at rest).
    assert key_hash != plaintext
    assert len(key_hash) == 64  # sha256 hex


def test_generate_key_is_unique_per_call():
    p1, h1 = generate_key()
    p2, h2 = generate_key()
    assert p1 != p2
    assert h1 != h2


def test_generate_key_custom_prefix():
    plaintext, _ = generate_key(prefix="sk_a2a_")
    assert plaintext.startswith("sk_a2a_")


# ----------------------------- valid key ---------------------------------


def test_verify_valid_key_returns_identity():
    plaintext, key_hash = generate_key()
    ident = Identity(tenant="acme", user="alice")
    _, lookup = _store(KeyRecord(key_hash=key_hash, identity=ident))

    result = verify_key(plaintext, lookup)
    assert result == ident
    assert result.tenant == "acme"
    assert result.user == "alice"


# ----------------------------- invalid key -------------------------------


def test_verify_missing_key_raises():
    _, lookup = _store()
    with pytest.raises(AuthError) as exc:
        verify_key("", lookup)
    assert exc.value.reason == "missing"


def test_verify_bad_prefix_raises():
    plaintext, key_hash = generate_key(prefix="sk_other_")
    _, lookup = _store(KeyRecord(key_hash=key_hash, identity=Identity("t", "u")))
    with pytest.raises(AuthError) as exc:
        verify_key(plaintext, lookup)  # default prefix sk_am_ won't match
    assert exc.value.reason == "bad_prefix"


def test_verify_unknown_key_raises():
    # A well-formed sk_am_ key that was never stored.
    plaintext, _ = generate_key()
    _, lookup = _store()  # empty store
    with pytest.raises(AuthError) as exc:
        verify_key(plaintext, lookup)
    assert exc.value.reason == "unknown"


# ----------------------------- revoked key -------------------------------


def test_verify_revoked_key_raises():
    plaintext, key_hash = generate_key()
    _, lookup = _store(
        KeyRecord(
            key_hash=key_hash,
            identity=Identity("acme", "alice"),
            status=KeyStatus.REVOKED,
        )
    )
    with pytest.raises(AuthError) as exc:
        verify_key(plaintext, lookup)
    assert exc.value.reason == "revoked"


# ------------------------------- rotation --------------------------------


def test_rotation_old_key_revoked_new_key_active():
    """Rotation = mint a new key (new hash/record), revoke the old one.

    After rotation the old key fails (revoked) and the new key authenticates to
    the SAME identity; rotated_at on the old record records when it happened.
    """
    ident = Identity(tenant="acme", user="alice")
    old_plain, old_hash = generate_key()
    new_plain, new_hash = generate_key()
    rotated_at = datetime.now(timezone.utc)

    by_hash, lookup = _store(
        KeyRecord(key_hash=old_hash, identity=ident),
        KeyRecord(key_hash=new_hash, identity=ident),
    )
    # Both work before rotation.
    assert verify_key(old_plain, lookup) == ident
    assert verify_key(new_plain, lookup) == ident

    # Rotate: revoke the old record (with an audit timestamp).
    by_hash[old_hash] = KeyRecord(
        key_hash=old_hash,
        identity=ident,
        status=KeyStatus.REVOKED,
        rotated_at=rotated_at,
    )

    with pytest.raises(AuthError) as exc:
        verify_key(old_plain, lookup)
    assert exc.value.reason == "revoked"
    assert by_hash[old_hash].rotated_at == rotated_at
    # The new key still authenticates to the same identity.
    assert verify_key(new_plain, lookup) == ident


# ------------------------- constant-time compare -------------------------


def test_compare_secret_is_constant_time_correctness():
    """compare_secret matches hmac semantics: equal → True, any diff → False."""
    assert compare_secret("abc123", "abc123") is True
    assert compare_secret("abc123", "abc124") is False
    assert compare_secret("abc123", "abc1234") is False  # length mismatch
    assert compare_secret("", "abc") is False  # empty presented → False, no raise


def test_compare_secret_timing_independent_of_match_position():
    """A weak (variable-time) compare returns early on the first differing byte,
    so an 'early mismatch' would be measurably faster than a 'late mismatch'.

    We assert the ratio of (early-diff time / late-diff time) stays near 1.0 —
    i.e. the comparison does NOT short-circuit on the first differing byte. This
    is a statistical guard, not a hard cryptographic proof; it would fail loudly
    if someone replaced compare_secret with ``a == b``.
    """
    n = 4000
    base = "x" * 64
    early_diff = "y" + "x" * 63  # differs at byte 0
    late_diff = "x" * 63 + "y"  # differs at byte 63

    def _time_many(other: str) -> float:
        start = time.perf_counter()
        for _ in range(n):
            compare_secret(base, other)
        return time.perf_counter() - start

    # Warm up to stabilize caches/JIT-ish effects, then take a best-of-several
    # minimum to reduce scheduler noise.
    _time_many(early_diff)
    _time_many(late_diff)
    early = min(_time_many(early_diff) for _ in range(5))
    late = min(_time_many(late_diff) for _ in range(5))

    ratio = early / late if late else 0.0
    # Constant-time: early and late mismatches take ~the same time. A naive
    # short-circuit compare would make `early` dramatically smaller (ratio << 1).
    # Allow a wide band for noisy CI; a short-circuit would blow past it.
    assert 0.5 < ratio < 2.0, f"compare_secret timing looks data-dependent (ratio={ratio:.2f})"


def test_verify_key_compares_in_constant_time(monkeypatch):
    """verify_key routes its final secret comparison through compare_secret."""
    import extensions.auth.apikey as apikey

    calls = []
    real = apikey.compare_secret

    def _spy(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(apikey, "compare_secret", _spy)

    plaintext, key_hash = generate_key()
    _, lookup = _store(KeyRecord(key_hash=key_hash, identity=Identity("t", "u")))
    verify_key(plaintext, lookup)

    assert calls, "verify_key did not use compare_secret for its comparison"
    # It compares hashes, never the raw plaintext key.
    presented_hash = hash_key(plaintext)
    assert any(presented_hash in (a, b) for a, b in calls)
    assert all(plaintext not in (a, b) for a, b in calls)
