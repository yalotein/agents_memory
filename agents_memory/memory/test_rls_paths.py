"""P12-3: every memory-package connection path works under row-level security.

Every test runs on ``rls_conn`` (RLS enabled on every non-exempt table, am_app role, rolled
back). Seeds go through ``as_owner``; the code under test runs as am_app.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from _repo_test_support import as_owner, requires_db
from _retention_test_support import (
    _seed_memory,
    _seed_policy,
    _seed_team,
    _team_id,
)

from agents_memory.auth.apikey import Identity
from agents_memory.memory import (
    annotations,
    keymint,
    prompt_templates,
    retention,
    rls,
    team_invites,
    team_lifecycle,
    teams,
)
from agents_memory.memory import workspace_datasets as wd
from agents_memory.memory.errors import MemoryError, MemoryErrorCode
from agents_memory.memory.ragflow_tenants import RagflowTenants, tenant_email
from agents_memory.memory.repo import MemoryRepo, Scope

pytestmark = requires_db


def _uid() -> str:
    return f"u_{uuid.uuid4().hex[:8]}"


def _count(conn: sa.Connection, sql: str, **params) -> int:
    return conn.execute(sa.text(sql), params).scalar_one()


def _seed_team_with_invite(conn: sa.Connection, *, owner: str, invitee: str) -> tuple[str, str]:
    team, inv = _team_id(), str(uuid.uuid4())
    with as_owner(conn):
        _seed_team(conn, team=team, owner=owner)
        conn.execute(
            sa.text(
                "UPDATE agents_memory.teams SET display_name = 'Invite Team' WHERE tenant = :t"
            ),
            {"t": team},
        )
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.team_invites (id, tenant, invitee_sub, role, invited_by)"
                " VALUES (:i, :t, :u, 'member', :o)"
            ),
            {"i": inv, "t": team, "u": invitee, "o": owner},
        )
    return team, inv


def _seed_team_key(conn: sa.Connection, team: str, user: str) -> None:
    with as_owner(conn):
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.api_keys (key_hash, tenant, user_id, sub, status, tenant_origin)"
                " VALUES (:h, :t, :u, :u, 'active', 'team')"
            ),
            {"h": uuid.uuid4().hex, "t": team, "u": user},
        )


class _PurgingIndex:
    """Index copies always purge; no corpus (the documents half is skipped)."""

    is_noop = True

    def delete_memory(self, team, event_id):
        return True


class _DatasetIndex:
    """Recording RAGFlow fake for the dataset lifecycle; ``for_scope`` returns itself."""

    def __init__(self):
        self.created = []

    def for_scope(self, scope_id, *, write):
        return self

    def ensure_dataset(self, ws):
        return "ds-default"

    def create_documents_dataset(self, ws, key):
        self.created.append((ws, key))
        return f"ds-new-{uuid.uuid4().hex[:8]}"


def test_create_team_and_owner_membership_under_rls(rls_conn):
    owner = _uid()
    team = teams.create_team(rls_conn, display_name="RLS Team", created_by=owner)["tenant"]
    with rls.context(rls_conn, tenant=team, user=owner):
        assert (
            _count(
                rls_conn,
                "SELECT count(*) FROM agents_memory.memberships"
                " WHERE tenant = :t AND user_id = :u AND role = 'owner'",
                t=team,
                u=owner,
            )
            == 1
        )


def test_accept_invite_under_user_only_context(rls_conn):
    owner, invitee = _uid(), _uid()
    team, inv = _seed_team_with_invite(rls_conn, owner=owner, invitee=invitee)
    with rls.context(rls_conn, tenant=invitee, user=invitee):
        rows = team_invites.list_invites_for_user(rls_conn, user_id=invitee)
        assert [(r["team_id"], r["team_name"]) for r in rows] == [(team, "Invite Team")]
        team_invites.respond_invite(rls_conn, invite_id=inv, responder_sub=invitee, accept=True)
    with as_owner(rls_conn):
        assert (
            _count(
                rls_conn,
                "SELECT count(*) FROM agents_memory.membership_events"
                " WHERE tenant = :t AND subject_sub = :u",
                t=team,
                u=invitee,
            )
            == 1
        )


def test_invitee_cannot_rewrite_invite_tenant(rls_conn):
    invitee = _uid()
    _, inv = _seed_team_with_invite(rls_conn, owner=_uid(), invitee=invitee)
    other = teams.create_team(rls_conn, display_name="Other", created_by=_uid())["tenant"]
    with (
        rls.context(rls_conn, tenant=invitee, user=invitee),
        pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
        rls_conn.begin_nested(),
    ):
        rls_conn.execute(
            sa.text("UPDATE agents_memory.team_invites SET tenant = :o WHERE id = :i"),
            {"o": other, "i": inv},
        )


def _two_expired_teams(conn: sa.Connection, owner: str) -> tuple[str, str]:
    team, other = _team_id(), _team_id()
    with as_owner(conn):
        for t in (team, other):
            _seed_team(conn, team=t, owner=owner)
            _seed_policy(conn, team=t, days=30)
            seeded = _seed_memory(conn, tenant=t, user_id=owner, age_days=90, content=f"old {t}")
            conn.execute(
                sa.text("UPDATE agents_memory.claim_content SET tenant = :t WHERE id = :c"),
                {"t": t, "c": seeded["content_id"]},
            )
    return team, other


def test_retention_run_under_rls_touches_only_its_team(rls_conn):
    owner = _uid()
    team, other = _two_expired_teams(rls_conn, owner)
    summary = retention.enforce_team_retention(
        rls_conn, _PurgingIndex(), team=team, actor=owner, dry_run=False
    )
    assert summary["memories"] == 1 and summary["failures"] == 0
    with as_owner(rls_conn):
        left = dict(
            rls_conn.execute(
                sa.text(
                    "SELECT tenant, count(*) FROM agents_memory.memories WHERE tenant IN (:a, :b) GROUP BY tenant"
                ),
                {"a": team, "b": other},
            ).all()
        )
        assert left == {other: 1}
        assert (
            _count(
                rls_conn,
                "SELECT count(*) FROM agents_memory.claim_content WHERE content = :c",
                c=f"old {team}",
            )
            == 0
        )


def test_retention_dry_run_counts_under_rls(rls_conn):
    owner = _uid()
    team, _ = _two_expired_teams(rls_conn, owner)
    assert retention.enforce_team_retention(rls_conn, None, team=team, actor=owner)["memories"] == 1


def test_retention_non_member_actor_not_found(rls_conn):
    team, _ = _two_expired_teams(rls_conn, _uid())
    with pytest.raises(MemoryError) as e:
        retention.enforce_team_retention(rls_conn, None, team=team, actor="u_x", dry_run=False)
    assert e.value.code == MemoryErrorCode.NOT_FOUND


def test_leave_transfer_archive_under_team_context(rls_conn):
    owner, leaver, heir = _uid(), _uid(), _uid()
    team = _team_id()
    with as_owner(rls_conn):
        _seed_team(rls_conn, team=team, owner=owner, members=(leaver, heir))
    _seed_team_key(rls_conn, team, leaver)
    _seed_team_key(rls_conn, team, heir)
    with rls.context(rls_conn, tenant=team, user=leaver):
        assert team_lifecycle.leave_team(rls_conn, team=team, user_id=leaver)["keys_revoked"] == 1
    with rls.context(rls_conn, tenant=team, user=owner):
        assert (
            team_lifecycle.transfer_ownership(rls_conn, team=team, from_user=owner, to_user=heir)[
                "owner"
            ]
            == heir
        )
    with rls.context(rls_conn, tenant=team, user=heir):
        out = team_lifecycle.archive_team(rls_conn, team_id=team, confirm_name=team, by=heir)
    assert out["revoked_keys"] == 1 and out["removed_members"] == 2


def test_annotations_and_prompts_under_rls(rls_conn):
    me, other = _uid(), _uid()
    ident = Identity(me, me)
    with rls.context(rls_conn, tenant=me, user=me):
        created = annotations.create_annotation(
            rls_conn, ident, dataset_id="ds-1", document_id="doc-1", body="n"
        )
        assert len(annotations.list_annotations(rls_conn, ident)["annotations"]) == 1
        prompt_templates.create_template(rls_conn, ident, "t", "p")
        assert len(prompt_templates.list_templates(rls_conn, ident)["templates"]) == 1
    with rls.context(rls_conn, tenant=other, user=other):  # RLS hides another tenant's rows
        assert annotations.list_annotations(rls_conn, ident)["annotations"] == []
        assert prompt_templates.list_templates(rls_conn, ident)["templates"] == []
    with rls.context(rls_conn, tenant=me, user=me):
        annotations.delete_annotation(rls_conn, ident, annotation_id=created["annotation_id"])
        assert annotations.list_annotations(rls_conn, ident)["annotations"] == []


def test_key_mint_and_revoke_under_rls(rls_conn):
    me, owner = _uid(), _uid()
    team = _team_id()
    with as_owner(rls_conn):
        _seed_team(rls_conn, team=team, owner=owner)
    with rls.context(rls_conn, tenant=me, user=me):
        _, key_id = keymint.mint_key(rls_conn, sub=me, tenant=me, user=me)
        assert keymint.revoke_key(rls_conn, key_id, me) is True
    with rls.context(rls_conn, tenant=team, user=owner):
        _, team_key = keymint.mint_key(
            rls_conn, sub=owner, tenant=team, user=owner, tenant_origin="team"
        )
    with as_owner(rls_conn):
        assert (
            rls_conn.execute(
                sa.text("SELECT revoked_reason FROM agents_memory.api_keys WHERE id = :i"),
                {"i": key_id},
            ).scalar()
            == "user"
        )
        assert (
            rls_conn.execute(
                sa.text("SELECT status FROM agents_memory.api_keys WHERE id = :i"), {"i": team_key}
            ).scalar()
            == "active"
        )


def test_dataset_lifecycle_under_rls(rls_conn):
    owner = _uid()
    team = _team_id()
    with as_owner(rls_conn):
        _seed_team(rls_conn, team=team, owner=owner)
    ident = Identity(team, owner)
    made = wd.create_dataset(rls_conn, _DatasetIndex(), ident, name="Docs")
    renamed = wd.rename_dataset(rls_conn, ident, made["dataset_id"], name="Docs 2")
    assert renamed["name"] == "Docs 2"
    assert [d["name"] for d in wd.list_datasets(rls_conn, ident)] == ["Docs 2"]
    sql = "SELECT count(*) FROM agents_memory.scope_datasets WHERE workspace_id = :t"
    with rls.context(rls_conn, tenant=team, user=owner):
        assert _count(rls_conn, sql, t=team) == 1
    with rls.context(rls_conn, tenant=owner, user=owner):
        assert _count(rls_conn, sql, t=team) == 0


def test_ragflow_tenant_status_scoped(rls_conn):
    owner, outsider = _uid(), _uid()
    team = _team_id()
    with as_owner(rls_conn):
        _seed_team(rls_conn, team=team, owner=owner)
        rls_conn.execute(
            sa.text(
                "INSERT INTO agents_memory.ragflow_tenants (scope_id, ragflow_email, status) VALUES (:s, :e, 'active')"
            ),
            {"s": team, "e": tenant_email(team, b"rls-salt")},
        )
    tenants = RagflowTenants(
        MemoryRepo.bound(rls_conn),
        admin=None,
        vault=None,
        salt=b"rls-salt",
        api_url="http://127.0.0.1:1",
        profile=None,
    )
    assert tenants.status_of(team, user=owner).status == "active"
    with rls.context(rls_conn, tenant=outsider, user=outsider):
        assert (
            _count(
                rls_conn,
                "SELECT count(*) FROM agents_memory.ragflow_tenants WHERE scope_id = :s",
                s=team,
            )
            == 0
        )
    with pytest.raises(MemoryError) as e:
        tenants.status_of(team, user=outsider)
    assert e.value.code == MemoryErrorCode.NOT_FOUND


def test_idempotent_replay_under_rls(rls_conn):
    repo = MemoryRepo.bound(rls_conn)
    me, other = _uid(), _uid()
    s = Scope(tenant=me, user_id=me, namespace="general", thread_id="th")
    first = repo.record_memory(s, "same body", idempotency_key="rls-k")
    assert (
        repo.record_memory(s, "same body", idempotency_key="rls-k")["memory_id"]
        == first["memory_id"]
    )
    o = Scope(tenant=other, user_id=other, namespace="general", thread_id="th")
    assert (
        repo.record_memory(o, "another body", idempotency_key="rls-k")["memory_id"]
        != first["memory_id"]
    )


def test_team_index_view_runs_as_the_member_under_rls(rls_conn):
    """The real index (no fake ``for_scope``): a team's tenant row, token and documents binding
    are read in the acting member's context; without a member the lookups fail closed."""
    from agents_memory.memory.ragflow_index import RagflowIndex, acting, scoped
    from agents_memory.memory.token_vault import TokenVault

    owner, outsider, team = _uid(), _uid(), _team_id()
    vault = TokenVault({"k1": b"k" * 32}, "k1")
    with as_owner(rls_conn):
        _seed_team(rls_conn, team=team, owner=owner)
        rls_conn.execute(
            sa.text(
                "INSERT INTO agents_memory.ragflow_tenants (scope_id, ragflow_email, status, token_sealed)"
                " VALUES (:s, :e, 'active', :t)"
            ),
            {"s": team, "e": tenant_email(team, b"s"), "t": vault.seal(team, "tok")},
        )
        rls_conn.execute(
            sa.text(
                "INSERT INTO agents_memory.scope_datasets (scope_id, purpose, dataset_id)"
                " VALUES (:s, 'documents', :d)"
            ),
            {"s": team, "d": f"ds-{team}"},
        )
    index = RagflowIndex("svc", "http://127.0.0.1:1")
    repo = MemoryRepo.bound(rls_conn, index=index)
    index.attach_tenants(
        RagflowTenants(
            repo, admin=None, vault=vault, salt=b"s", api_url="http://127.0.0.1:1", profile=None
        )
    )

    view = scoped(index, team, write=False, user=owner)
    assert view._mode == "tenant"
    assert view.find_dataset(team) == f"ds-{team}"
    for actor in (None, outsider):  # no member, or a non-member: refused by the context gate
        with pytest.raises(MemoryError) as e:
            acting(index, actor).for_scope(team, write=False)
        assert e.value.code == MemoryErrorCode.NOT_FOUND


def test_team_memory_projection_resolves_as_the_writer_under_rls(rls_conn):
    """A team memory's index copy resolves the memory binding in the writing member's context
    (issue rls-index-projection-context); before, the bare index had no user and was refused."""
    import time

    from agents_memory.memory import repo_index
    from agents_memory.memory.ragflow_index import RagflowIndex

    uploads: list[str] = []

    class _Recording(RagflowIndex):
        def _upsert_memory_httpx(self, ds_id, event_id, text, meta):  # no RAGFlow call
            uploads.append(ds_id)
            return True

    owner, team = _uid(), _team_id()
    with as_owner(rls_conn):
        _seed_team(rls_conn, team=team, owner=owner)
        rls_conn.execute(
            sa.text(
                "INSERT INTO agents_memory.scope_datasets (scope_id, purpose, dataset_id)"
                " VALUES (:s, 'memory', :d)"
            ),
            {"s": team, "d": f"mem-{team}"},
        )
    repo = MemoryRepo.bound(rls_conn, index=_Recording("svc", "http://127.0.0.1:1"))
    repo.record_memory(
        Scope(tenant=team, user_id=owner, namespace="general", thread_id="th"), "team note"
    )
    end = time.monotonic() + 5
    while repo_index._index_projection_stats()["pending"] > 0 and time.monotonic() < end:
        time.sleep(0.01)
    assert uploads == [f"mem-{team}"]
