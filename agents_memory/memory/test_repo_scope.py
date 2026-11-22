"""
Scope construction and validation (pure, no DB).

The Scope value object, its uuid rules, the shared-scope event-group formula
and the ``scope_for`` builder. Split out of test_repo.py; the topic files
share fixtures via conftest.py.
"""

from __future__ import annotations

import inspect
import uuid
from pathlib import Path

import pytest

from agents_memory.auth.apikey import Identity
from agents_memory.memory import repo as repo_module
from agents_memory.memory.errors import ValidationError
from agents_memory.memory.repo import MemoryRepo, Scope
from agents_memory.memory.scopes import scope_for

# --------------------------------------------------------------------------
# Scope validation (no DB needed)
# --------------------------------------------------------------------------


def test_scope_rejects_empty_dimensions():
    for kwargs in (
        {
            "tenant": "",
            "user_id": "u",
            "namespace": "investigation",
            "thread_id": str(uuid.uuid4()),
        },
        {
            "tenant": "t",
            "user_id": "  ",
            "namespace": "investigation",
            "thread_id": str(uuid.uuid4()),
        },
        {"tenant": "t", "user_id": "u", "namespace": "investigation", "thread_id": ""},
    ):
        with pytest.raises(ValidationError):
            Scope(**kwargs)


# --------------------------------------------------------------------------
# UUID handling — bad investigation_id is VALIDATION_ERROR, never INTERNAL.
# --------------------------------------------------------------------------


def test_scope_rejects_non_uuid_investigation_id():
    with pytest.raises(ValidationError):
        Scope(tenant="t", user_id="u", namespace="investigation", thread_id="not-a-uuid")


def test_scope_accepts_valid_uuid():
    inv = str(uuid.uuid4())
    s = Scope(tenant="t", user_id="u", namespace="investigation", thread_id=inv)
    assert s.investigation_id == inv


# --------------------------------------------------------------------------
# General memory verbs (remember / recall / forget)
# --------------------------------------------------------------------------


def test_scope_generalization_non_investigation_rejects_investigation_id():
    s = Scope(tenant="t", user_id="u", namespace="default", thread_id="my-thread")
    assert s.namespace == "default"
    assert s.thread_id == "my-thread"
    with pytest.raises(ValidationError):
        _ = s.investigation_id


def test_scope_event_group_id_is_stable_and_valid_uuid_for_non_investigation():
    s1 = Scope(tenant="t", user_id="u", namespace="default", thread_id="thread-1")
    s2 = Scope(tenant="t", user_id="u", namespace="default", thread_id="thread-1")
    assert s1.event_group_id() == s2.event_group_id()
    # The event-log grouping id is a UUID even though thread_id is arbitrary.
    uuid.UUID(s1.event_group_id())
    assert s1.event_group_id() != s1.thread_id


# --------------------------------------------------------------------------
# Shared team scopes (M1, design §4.5) — the uuid5 event-group formula.
# --------------------------------------------------------------------------


def test_scope_shared_defaults_to_false():
    s = Scope(tenant="t", user_id="u", namespace="default", thread_id="thread-1")
    assert s.shared is False


def test_scope_event_group_id_personal_formula_is_byte_identical():
    # shared=False keeps the legacy uuid5 input verbatim — every existing
    # personal event group survives the M1 change untouched.
    s = Scope(tenant="t", user_id="u", namespace="default", thread_id="thread-1")
    assert s.event_group_id() == str(uuid.uuid5(uuid.NAMESPACE_DNS, "t:u:default:thread-1"))


def test_scope_event_group_id_shared_drops_user_id():
    s = Scope(
        tenant="team_x",
        user_id="member_a",
        namespace="default",
        thread_id="thread-1",
        shared=True,
    )
    assert s.event_group_id() == str(uuid.uuid5(uuid.NAMESPACE_DNS, "team_x:default:thread-1"))


def test_scope_event_group_id_shared_unites_team_members_in_one_group():
    # Two members of one team writing one logical team thread must land in a
    # SINGLE event-log group (design §4.5: without this, list_investigations
    # would show two permanent groups for one thread).
    member_a = Scope(
        tenant="team_x",
        user_id="member_a",
        namespace="default",
        thread_id="thread-1",
        shared=True,
    )
    member_b = Scope(
        tenant="team_x",
        user_id="member_b",
        namespace="default",
        thread_id="thread-1",
        shared=True,
    )
    assert member_a.event_group_id() == member_b.event_group_id()
    # The personal formula would have split them per author.
    personal = Scope(tenant="team_x", user_id="member_a", namespace="default", thread_id="thread-1")
    assert personal.event_group_id() != member_a.event_group_id()


def test_scope_event_group_id_investigation_namespace_ignores_shared_flag():
    # Investigations group by the literal UUID either way — shared only
    # changes the uuid5 formula for non-investigation namespaces.
    inv = str(uuid.uuid4())
    personal = Scope(tenant="team_x", user_id="member_a", thread_id=inv)
    shared = Scope(tenant="team_x", user_id="member_b", thread_id=inv, shared=True)
    assert personal.event_group_id() == shared.event_group_id() == inv


# --------------------------------------------------------------------------
# scope_for — the one shared builder (design §4.4). Pure: no DB.
# --------------------------------------------------------------------------


def test_scope_for_personal_identity_is_not_shared():
    identity = Identity(tenant="user_a", user="user_a")
    s = scope_for(identity, "default", "thread-1")
    assert (s.tenant, s.user_id, s.namespace, s.thread_id) == (
        "user_a",
        "user_a",
        "default",
        "thread-1",
    )
    assert s.shared is False


def test_scope_for_team_identity_sets_shared():
    identity = Identity(tenant="team_x", user="user_a")
    s = scope_for(identity, "default", "thread-1")
    assert (s.tenant, s.user_id) == ("team_x", "user_a")
    assert s.shared is True
    # Two members of the same team thread -> one shared event group.
    other = scope_for(Identity(tenant="team_x", user="user_b"), "default", "thread-1")
    assert s.event_group_id() == other.event_group_id()


# --------------------------------------------------------------------------
# Module structure: mixin split behind the MemoryRepo facade
# --------------------------------------------------------------------------


def test_repo_modules_stay_under_500_lines_and_keep_the_facade():
    for path in Path(repo_module.__file__).parent.glob("repo*.py"):
        assert len(path.read_text().splitlines()) <= 500, path.name
    assert {
        "start_investigation",
        "recall",
        "redact_claim_content",
        "search_corpus",
        "corpus_dataset_id",
        "record_memory",
        "forget_memory",
        "index_projection_stats",
    } <= set(dir(MemoryRepo))
    assert MemoryRepo.VERB_MEMORY == "memory_recorded"


def test_repo_engine_comes_from_db_create_engine():
    src = inspect.getsource(MemoryRepo.from_url)
    assert "db.create_engine(" in src and "sa.create_engine(" not in src
