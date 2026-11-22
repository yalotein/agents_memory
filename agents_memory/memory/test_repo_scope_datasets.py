"""Workspace-to-dataset bindings in ``agents_memory.scope_datasets`` (0012)."""

from __future__ import annotations

import pytest
from _repo_test_support import requires_db

from agents_memory.memory.errors import ValidationError

pytestmark = requires_db

T = "u_scope_datasets"  # a personal workspace: its own user passes the RLS context check


def test_first_writer_wins(repo):
    repo.bind_dataset(T, "ds-1")
    repo.bind_dataset(T, "ds-2")
    assert repo.bound_dataset_id(T) == "ds-1"


def test_dataset_owned_by_other_scope_is_refused(repo):
    repo.bind_dataset("u_victim", "ds-1")
    repo.bind_dataset("u_attacker", "ds-1")
    assert repo.bound_dataset_id("u_attacker") is None


def test_purposes_are_independent(repo):
    repo.bind_dataset(T, "ds-doc")
    repo.bind_dataset(T, "ds-mem", purpose="memory")
    assert (repo.bound_dataset_id(T), repo.bound_dataset_id(T, "memory")) == ("ds-doc", "ds-mem")


def test_unbound_scope_reads_none(repo):
    assert repo.bound_dataset_id("u_unbound") is None


def test_validates(repo):
    for args in [
        ("", "ds"),
        ("u_a", ""),
        ("x" * 301, "ds"),
        ("u_a", "x" * 257),
        ("u_a", "ds", "corpus"),
    ]:
        with pytest.raises(ValidationError):
            repo.bind_dataset(*args)
