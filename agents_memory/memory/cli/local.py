"""Local mode for ``am`` (``--profile local``): everything in process over ``AGENTS_MEMORY_DSN``.

The data plane runs the real MCP tools under ``acting_as(--as)``, so workspace
selection checks live membership exactly as remote calls do. The control plane
calls :mod:`teams`, :mod:`keymint` and :mod:`retention` directly. Domain
exceptions propagate; ``main`` maps them to the same catalog codes as HTTP.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as SATimeoutError

from agents_memory.auth.apikey import Identity

from .. import accounts, db, keymint, retention, rls, teams
from .. import workspace_datasets as wd
from .._dsn import APP_DSN_ENV, MAINT_DSN_ENV, MIGRATE_DSN_ENV, resolve_dsn
from ..errors import MemoryError, MemoryErrorCode, MemoryStoreUnavailable
from ..ragflow_index import RagflowIndex
from ..repo import MemoryRepo
from .printers import CliError, Ctx

# Local identity contract (--as): enough for emails, UUID subs and agent names,
# while staying safe in SQL params, JSON envelopes and logs.
_IDENTITY_MAX_LEN = 128
_IDENTITY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]*$")
RUN_KEYS = ("dry_run", "cutoff", "memories", "documents", "annotations_purged", "failures")


def _validate_local_identity(identity: str | None, *, field: str = "as") -> str:
    """Validate a local identity (``--as``): 1-128 chars of ``[A-Za-z0-9._@-]``, alphanumeric first."""
    flag = "--" + field.replace("_", "-")
    if identity is None or not identity.strip():
        raise MemoryError(
            message=f"{field} is required in local mode ({flag} <name>)",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": field},
        )
    value = identity.strip()
    if len(value) > _IDENTITY_MAX_LEN or not _IDENTITY_RE.match(value):
        raise MemoryError(
            message=f"{field} must be 1-{_IDENTITY_MAX_LEN} chars of [A-Za-z0-9._@-] starting with an alphanumeric",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": field},
        )
    return value


def _validate_team_id(team: str) -> str:
    """Validate a team id against the 0005 CHECK shape."""
    if not team or not teams.TEAM_ID_RE.match(team):
        raise MemoryError(
            message="team must look like 'team_' + 32 lowercase hex chars",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "team_id"},
        )
    return team


@contextmanager
def _local_engine(env: str = APP_DSN_ENV) -> Iterator[sa.Engine]:
    """A dispose-wrapped engine over ``env`` (unset DSN -> ``STORE_UNAVAILABLE`` naming it)."""
    try:
        url = resolve_dsn(env)
    except RuntimeError as exc:
        raise MemoryStoreUnavailable(str(exc)) from exc
    engine = db.create_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()


@contextmanager
def _committing(env: str, *, tenant: str | None, user: str | None) -> Iterator[sa.Connection]:
    with _local_engine(env) as engine:
        try:
            with rls.connect(engine, tenant=tenant, user=user) as conn:
                yield conn
                conn.commit()
        except (OperationalError, SATimeoutError) as exc:
            raise MemoryStoreUnavailable(
                "memory store is unreachable", details={"cause": type(exc).__name__}
            ) from exc


def _local_store(*, tenant: str | None, user: str | None):
    """One committing ``AGENTS_MEMORY_DSN`` connection in the checked ``(tenant, user)`` context;
    an unreachable store is ``STORE_UNAVAILABLE``, never silent."""
    return _committing(APP_DSN_ENV, tenant=tenant, user=user)


def _owner_store():
    """One committing connection over ``AGENTS_MEMORY_MIGRATE_DSN`` (the owner bypasses RLS), for
    operator views that span every workspace."""
    return _committing(MIGRATE_DSN_ENV, tenant=None, user=None)


def call_tool(mcp: str, arguments: dict, ctx: Ctx) -> dict:
    """Run one MCP tool in process as ``--as``; an error envelope raises :class:`CliError`."""
    from ..server import build_server, dispose_server_resources
    from ..server_auth import acting_as
    from ..verbs import tool_result

    user = _validate_local_identity(ctx.as_user)
    index = RagflowIndex.from_env()
    repo = MemoryRepo.from_env(index=index)
    try:
        server = build_server(repo=repo, index=index)
        with acting_as(Identity(tenant=user, user=user)):
            result = tool_result(asyncio.run(server.call_tool(mcp, arguments)))
    finally:
        dispose_server_resources(repo, index)
    if isinstance(result.get("error"), dict):
        raise CliError(result)
    return result


def index_stats(args: Any, ctx: Ctx) -> dict:
    """``am admin index-stats``: the projection index counters (operator)."""
    repo = MemoryRepo.from_env()
    try:
        return repo.index_projection_stats()
    finally:
        repo.dispose()


def _keys_list(a: Any, ctx: Ctx) -> dict:
    user = _validate_local_identity(ctx.as_user)
    with _local_store(tenant=user, user=user) as conn:
        rows = keymint.list_keys(conn, user, include_revoked=a.include_revoked, limit=a.limit or 50)
    return {"keys": rows, "next_cursor": None}


def _keys_create(a: Any, ctx: Ctx) -> dict:
    user = _validate_local_identity(ctx.as_user)
    team = None if ctx.workspace in (None, "personal") else _validate_team_id(ctx.workspace)
    expires_at = datetime.now(UTC) + timedelta(days=a.expires_days) if a.expires_days else None
    with _local_store(tenant=user, user=user) as conn:
        if team is not None:
            teams.assert_membership(conn, team=team, user_id=user)
        plaintext, key_id = keymint.mint_key(
            conn,
            sub=user,
            tenant=team or user,
            user=user,
            label=a.label,
            host=a.host,
            tenant_origin="team" if team else "provisioned",
            expires_at=expires_at,
        )
    return {
        "key_id": key_id,
        "api_key": plaintext,
        "label": a.label,
        "pinned_workspace_id": team,
        "expires_at": expires_at.isoformat() if expires_at else None,
    }


def _keys_revoke(a: Any, ctx: Ctx) -> dict:
    user = _validate_local_identity(ctx.as_user)
    with _local_store(tenant=user, user=user) as conn:
        ids = a.key_id or [k["key_id"] for k in keymint.list_keys(conn, user)]
        for key_id in ids:
            if not keymint.revoke_key(conn, key_id, user):
                raise MemoryError(
                    code=MemoryErrorCode.NOT_FOUND, details={"object": "key", "key_id": key_id}
                )
    return {"revoked": ids}


def _keys_rotate(a: Any, ctx: Ctx) -> dict:
    user = _validate_local_identity(ctx.as_user)
    with _local_store(tenant=user, user=user) as conn:
        row, plaintext = keymint.rotate_key(conn, key_id=a.key_id, sub=user)
    return {**row, "api_key": plaintext}


def _teams_create(a: Any, ctx: Ctx) -> dict:
    user = _validate_local_identity(ctx.as_user)
    if not a.name.strip():
        raise MemoryError(code=MemoryErrorCode.VALIDATION_ERROR, details={"field": "name"})
    with _local_store(tenant=user, user=user) as conn:
        made = teams.create_team(conn, display_name=a.name.strip(), created_by=user)
    return {
        "team_id": made["tenant"],
        "name": made["display_name"],
        "role": "owner",
        "created_by": user,
    }


def _teams_list(a: Any, ctx: Ctx) -> dict:
    """The ``--as`` user's live teams with their role: the same rows and fields as ``GET /am/v1/teams`` (MIFC-08)."""
    user = _validate_local_identity(ctx.as_user)
    with _local_store(tenant=user, user=user) as conn:
        rows = teams.list_teams_for_user(conn, user)
    return {
        "teams": [
            {"team_id": r["team_id"], "name": r["display_name"], "role": r["role"]} for r in rows
        ],
        "next_cursor": None,
    }


def admin_teams_list(a: Any, ctx: Ctx) -> dict:
    """``am admin teams list``: every live team (operator view over the owner DSN, so a cron loop covers all)."""
    with _owner_store() as conn:
        rows = teams.list_teams(conn)
    return {
        "teams": [
            {
                "team_id": r["tenant"],
                "name": r["display_name"],
                "members": r["member_count"],
                "created_by": r["created_by"],
                "created_at": r["created_at"],
            }
            for r in rows
        ],
        "next_cursor": None,
    }


def _members_list(a: Any, ctx: Ctx) -> dict:
    user, team = _validate_local_identity(ctx.as_user), _validate_team_id(a.team_id)
    with _local_store(tenant=team, user=user) as conn:
        rows = teams.list_members(conn, team)
        known = accounts.lookup(conn, [r["user_id"] for r in rows])
    # The api route's fields (MIFC-08).
    return {
        "members": [
            {
                "user_id": r["user_id"],
                "email": known.get(r["user_id"], {}).get("email"),
                "status": known.get(r["user_id"], {}).get("status"),
                "role": r["role"],
                "added_at": r["created_at"],
            }
            for r in rows
        ],
        "next_cursor": None,
    }


def _members_add(a: Any, ctx: Ctx) -> dict:
    by, user = _validate_local_identity(ctx.as_user), _validate_local_identity(a.user, field="user")
    team = _validate_team_id(a.team_id)
    with _local_store(tenant=team, user=by) as conn:
        made = teams.add_member(conn, team=team, user_id=user, role=a.role, created_by=by)
    return {"user_id": made["user_id"], "role": made["role"]}


def _members_remove(a: Any, ctx: Ctx) -> dict:
    by, team = _validate_local_identity(ctx.as_user), _validate_team_id(a.team_id)
    with _local_store(tenant=team, user=by) as conn:
        teams.remove_member(conn, team=team, user_id=a.user_id, actor=by)
    return {"ok": True}


def _retention_set(a: Any, ctx: Ctx) -> dict:
    by, team = _validate_local_identity(ctx.as_user), _validate_team_id(a.team_id)
    with _local_store(tenant=team, user=by) as conn:
        policy = retention.set_team_retention(
            conn, team=team, days=a.days, actor=by, document_days=a.document_days
        )
    return {
        "team_id": policy["team"],
        "retention_days": policy["retention_days"],
        "document_retention_days": policy["document_retention_days"],
    }


def _retention_run(a: Any, ctx: Ctx) -> dict:
    by, team = _validate_local_identity(ctx.as_user), _validate_team_id(a.team_id)
    # Operator run over retention_job's DSN (am_maint, else the owner): an archived team has no members.
    maint = MAINT_DSN_ENV if resolve_dsn(MAINT_DSN_ENV, required=False) else MIGRATE_DSN_ENV
    with _local_engine(maint) as engine:
        index = RagflowIndex.from_env(bindings=MemoryRepo(engine))
        summary = retention.enforce_team_retention(
            engine, index, team=team, actor=by, dry_run=a.dry_run
        )
    return {key: summary[key] for key in RUN_KEYS}


def _workspace(ctx: Ctx) -> Identity:
    """``--as`` acting in the ``--workspace`` (personal when absent)."""
    user = _validate_local_identity(ctx.as_user)
    team = None if ctx.workspace in (None, "personal") else _validate_team_id(ctx.workspace)
    return Identity(tenant=team or user, user=user)


def _datasets_list(a: Any, ctx: Ctx) -> dict:
    ident = _workspace(ctx)
    with _local_engine() as engine:
        return {"workspace_id": ident.tenant, "datasets": wd.list_datasets(engine, ident)}


def _datasets_create(a: Any, ctx: Ctx) -> dict:
    ident = _workspace(ctx)
    with _local_engine() as engine:
        return wd.create_dataset(
            engine, RagflowIndex.from_env(bindings=MemoryRepo(engine)), ident, name=a.name
        )


def _datasets_update(a: Any, ctx: Ctx) -> dict:
    ident = _workspace(ctx)
    with _local_engine() as engine:
        return wd.rename_dataset(engine, ident, a.dataset_id, name=a.name)


def _datasets_delete(a: Any, ctx: Ctx) -> dict:
    ident = _workspace(ctx)
    with _local_engine() as engine:
        index = RagflowIndex.from_env(bindings=MemoryRepo(engine))
        return wd.delete_dataset(engine, index, ident, a.dataset_id, confirm_name=a.confirm_name)


CONTROL: dict[str, Any] = {
    "datasets.list": _datasets_list,
    "datasets.create": _datasets_create,
    "datasets.update": _datasets_update,
    "datasets.delete": _datasets_delete,
    "keys.list": _keys_list,
    "keys.create": _keys_create,
    "keys.revoke": _keys_revoke,
    "keys.rotate": _keys_rotate,
    "teams.create": _teams_create,
    "teams.list": _teams_list,
    "members.list": _members_list,
    "members.add": _members_add,
    "members.remove": _members_remove,
    "retention.set": _retention_set,
    "retention.run": _retention_run,
}
