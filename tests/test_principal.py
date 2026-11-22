"""Unit tests for the M4 canonical identity-resolution seam.

Covers ``agents_memory/auth/principal.py`` per the M4 acceptance criteria:
a session principal and an API-key principal for the same account land
in the SAME canonical namespace; the scoping aliases resolve onto the one
canonical ``thread_id``; and unauthenticated/unknown input fails closed.
"""

from __future__ import annotations

import pytest

from agents_memory.auth.apikey import (
    AuthError,
    Identity,
    KeyRecord,
    KeyStatus,
    hash_key,
    verify_key,
)
from agents_memory.auth.principal import (
    CANONICAL_SCOPE_TERM,
    SCOPE_ALIASES,
    Principal,
    principal_from_account,
    principal_from_identity,
    resolve_thread_id,
)

SUB = "8f3e2b1a-0000-4000-8000-aaaaaaaaaaaa"


# --------------------------------------------------------------------------- #
# Vocabulary                                                                  #
# --------------------------------------------------------------------------- #


def test_canonical_scope_term_is_thread_id():
    """One canonical scoping term; the others are documented aliases."""
    assert CANONICAL_SCOPE_TERM == "thread_id"
    assert set(SCOPE_ALIASES) == {"investigation_id", "session_id"}
    assert CANONICAL_SCOPE_TERM not in SCOPE_ALIASES


# --------------------------------------------------------------------------- #
# Session principal                                                           #
# --------------------------------------------------------------------------- #


def test_principal_from_account_session_path():
    assert principal_from_account(SUB) == Principal(
        principal_id=SUB, tenant_id=SUB, user_id=SUB, auth_method="session"
    )


@pytest.mark.parametrize("bad", ["", "   ", None])
def test_principal_from_account_fails_closed_on_missing_id(bad):
    with pytest.raises(AuthError) as excinfo:
        principal_from_account(bad)
    assert excinfo.value.reason == "missing_sub"


# --------------------------------------------------------------------------- #
# API-key principal — same canonical namespace as the session principal       #
# --------------------------------------------------------------------------- #


def test_key_principal_matches_session_principal_same_namespace():
    """The M4 core property: a personal sk_am_ key and a native session for the
    same account resolve to the SAME principal_id/tenant/user."""
    key_principal = principal_from_identity(Identity(tenant=SUB, user=SUB))  # personal: tenant=user
    session_principal = principal_from_account(SUB)

    assert key_principal.auth_method == "api_key"
    assert session_principal.auth_method == "session"
    assert key_principal.principal_id == session_principal.principal_id == SUB
    assert key_principal.tenant_id == session_principal.tenant_id
    assert key_principal.user_id == session_principal.user_id


def test_key_principal_carries_tenant_user_dimensions():
    """Personal key (tenant == user): all three slots are the same sub — the
    pre-team contract, byte-identical."""
    principal = principal_from_identity(Identity(tenant=SUB, user=SUB))
    assert principal.principal_id == SUB
    assert principal.tenant_id == SUB
    assert principal.user_id == SUB
    assert principal.auth_method == "api_key"


def test_shared_scope_identity_maps_accountable_human_as_principal():
    """Team-shared identity (tenant != user, M1): the member is the
    accountable principal; the team is only the namespace."""
    team = "team_" + "a" * 32
    principal = principal_from_identity(Identity(tenant=team, user=SUB))
    assert principal.principal_id == SUB
    assert principal.tenant_id == team
    assert principal.user_id == SUB
    assert principal.auth_method == "api_key"


def test_shared_scope_principal_differs_from_personal_principal():
    """A team key and a personal key for the same member are DIFFERENT
    principals in different namespaces; a personal key for the same sub still
    lands in the personal namespace."""
    team = "team_" + "b" * 32
    shared = principal_from_identity(Identity(tenant=team, user=SUB))
    personal = principal_from_identity(Identity(tenant=SUB, user=SUB))
    assert shared.tenant_id != personal.tenant_id
    assert shared.principal_id == personal.principal_id == SUB


def test_principal_from_identity_fails_closed():
    with pytest.raises(AuthError) as excinfo:
        principal_from_identity(None)
    assert excinfo.value.reason == "missing_identity"

    with pytest.raises(AuthError) as excinfo:
        principal_from_identity(Identity(tenant="  ", user=SUB))
    assert excinfo.value.reason == "missing_sub"


def test_verify_key_then_principal_is_the_composed_server_path():
    """The exact path KeyResolver.resolve_principal takes: verify_key over a
    hash-keyed lookup, then principal_from_identity."""
    plaintext = "sk_am_test-key-material"
    record = KeyRecord(
        key_hash=hash_key(plaintext),
        identity=Identity(tenant=SUB, user=SUB),
        status=KeyStatus.ACTIVE,
    )
    lookup = lambda h: record if h == record.key_hash else None

    identity = verify_key(plaintext, lookup)
    principal = principal_from_identity(identity)
    assert principal.principal_id == SUB
    assert principal.auth_method == "api_key"


# --------------------------------------------------------------------------- #
# Scoping alias resolution                                                    #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "alias",
    [{"thread_id": "t-1"}, {"investigation_id": "t-1"}, {"session_id": "t-1"}],
)
def test_resolve_thread_id_accepts_any_single_alias(alias):
    assert resolve_thread_id(**alias) == "t-1"


def test_resolve_thread_id_same_value_across_aliases_is_ok():
    assert resolve_thread_id(thread_id="t-1", session_id="t-1") == "t-1"


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"thread_id": ""},
        {"investigation_id": "   "},
        {"session_id": None},
    ],
)
def test_resolve_thread_id_fails_closed_when_no_scope(kwargs):
    with pytest.raises(AuthError) as excinfo:
        resolve_thread_id(**kwargs)
    assert excinfo.value.reason == "missing_scope"


def test_resolve_thread_id_rejects_conflicting_aliases():
    with pytest.raises(AuthError) as excinfo:
        resolve_thread_id(investigation_id="inv-1", session_id="sess-2")
    assert excinfo.value.reason == "conflicting_scope"


def test_resolved_scope_id_feeds_repo_scope():
    """The resolved value is what belongs in Scope(thread_id=...) — for an
    investigation namespace the alias value lands in the canonical slot."""
    from agents_memory.memory.repo import Scope

    investigation_id = "9d2c7f0e-1111-4222-8333-bbbbbbbbbbbb"
    scope = Scope(
        tenant=SUB,
        user_id=SUB,
        namespace="investigation",
        thread_id=resolve_thread_id(investigation_id=investigation_id),
    )
    assert scope.thread_id == investigation_id
    # And the repo's own backward-compat alias agrees with the M4 contract.
    assert scope.investigation_id == investigation_id
