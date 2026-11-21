"""Local-DSN plane for ``am``: identity validation, store/engine, teams verbs."""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager

import sqlalchemy as sa
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as SATimeoutError

from .. import db, retention, teams
from .._dsn import APP_DSN_ENV, resolve_dsn
from ..errors import MemoryError, MemoryErrorCode, MemoryStoreUnavailable
from ..ragflow_index import RagflowIndex
from ..repo import MemoryRepo
from . import remote
from .printers import _print_json, _print_members_table, _print_my_teams_table, _print_teams_table

# Local-key identity contract (keys * --local): enough for emails, GoTrue-style
# UUID subs, and agent names, while staying safe in SQL params, JSON envelopes,
# and logs.
_IDENTITY_MAX_LEN = 128
_IDENTITY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]*$")


def _validate_local_identity(identity: str | None, *, field: str = "identity") -> str:
    """Validate a local identity/sub flag value (tenant=user=sub shape).

    ``field`` names the flag for the error envelope (``identity`` for
    ``--identity``, ``user`` for ``--user``, ``created_by`` for
    ``--created-by``). Non-empty after stripping, at most
    :data:`_IDENTITY_MAX_LEN` chars, charset ``[A-Za-z0-9._@-]`` with a leading
    alphanumeric — enough for emails, GoTrue UUID subs, and agent names, while
    keeping the value safe in SQL params, JSON envelopes, and logs.
    """
    flag = "--" + field.replace("_", "-")
    if identity is None or not identity.strip():
        raise MemoryError(
            message=f"{field} is required ({flag} <name>)",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": field},
        )
    value = identity.strip()
    if len(value) > _IDENTITY_MAX_LEN or not _IDENTITY_RE.match(value):
        raise MemoryError(
            message=(
                f"{field} must be 1-"
                f"{_IDENTITY_MAX_LEN} chars of [A-Za-z0-9._@-] "
                "starting with an alphanumeric"
            ),
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": field},
        )
    return value


@contextmanager
def _local_store() -> Iterator[sa.Connection]:
    """Open a committing connection over ``AGENTS_MEMORY_DSN`` for local key work.

    The Postgres-native bootstrap path: same DSN the repo uses, no orchestrator
    and no Supabase. A missing DSN or an unreachable store surfaces as the
    structured ``MEMORY_STORE_UNAVAILABLE`` envelope (never a silent failure).
    """
    with _local_engine() as engine:
        try:
            with engine.connect() as conn:
                yield conn
                conn.commit()
        except (OperationalError, SATimeoutError) as exc:
            raise MemoryStoreUnavailable(
                "memory store is unreachable",
                details={"cause": type(exc).__name__},
            ) from exc


@contextmanager
def _local_engine() -> Iterator[sa.Engine]:
    """A dispose-wrapped Engine over ``AGENTS_MEMORY_DSN`` for multi-transaction verbs.

    ``_local_store`` yields ONE committing connection; enforcement needs the
    opposite — MANY bounded committing transactions, one per batch — so it
    takes an engine and owns each transaction itself.
    """
    try:
        url = resolve_dsn(APP_DSN_ENV)
    except RuntimeError as exc:
        raise MemoryStoreUnavailable(str(exc)) from exc
    engine = db.create_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()


# --------------------------------------------------------------------------- #
# Team admin commands (teams * — local DSN, design §4.2/§5 T12)               #
# --------------------------------------------------------------------------- #


def _require_local_flag(args: argparse.Namespace, verb: str) -> None:
    """The teams verbs are local-DSN admin only, like ``keys mint --local``."""
    if not args.local:
        raise MemoryError(
            message=(
                f"`am {verb}` supports only --local (directly over "
                f"{APP_DSN_ENV}, no orchestrator/Supabase)"
            ),
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "local"},
        )


def _validate_team_id(team: str) -> str:
    """Validate a positional team id against the 0005 CHECK shape."""
    if not team or not teams.TEAM_ID_RE.match(team):
        raise MemoryError(
            message="team must look like 'team_' + 32 lowercase hex chars",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "team"},
        )
    return team


def _raise_team_error(exc: Exception) -> None:
    """Map :mod:`extensions.memory.teams` domain exceptions onto closed
    CLI envelopes (NOT_FOUND for missing rows, CONFLICT for state guards)."""
    if isinstance(exc, (teams.LastOwnerError, teams.MembershipExistsError)):
        raise MemoryError(
            message=str(exc),
            code=MemoryErrorCode.CONFLICT,
            details={"team": exc.team, "user_id": exc.user_id},
        ) from exc
    if isinstance(exc, teams.MembershipNotFoundError):
        raise MemoryError(
            message=str(exc),
            code=MemoryErrorCode.NOT_FOUND,
            details={"team": exc.team, "user_id": exc.user_id},
        ) from exc
    if isinstance(exc, teams.TeamNotFoundError):
        raise MemoryError(
            message=str(exc),
            code=MemoryErrorCode.NOT_FOUND,
            details={"team": exc.team},
        ) from exc
    raise exc


_TEAM_DOMAIN_ERRORS = (
    teams.TeamNotFoundError,
    teams.MembershipNotFoundError,
    teams.MembershipExistsError,
    teams.LastOwnerError,
)


def _cmd_teams_create(args: argparse.Namespace) -> int:
    if not args.name or not args.name.strip():
        raise MemoryError(
            message="team name is required (--name <display>)",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "name"},
        )
    if args.local:
        created_by = _validate_local_identity(args.created_by, field="created_by")
        with _local_store() as conn:
            result = teams.create_team(conn, display_name=args.name.strip(), created_by=created_by)
        team_id = result["tenant"]
        creator = result["created_by"]
    else:
        base, access_token = remote._remote_team_admin_context(
            args, "teams create", actor_fields=("created_by",)
        )
        result = remote._http_post(
            f"{base}/teams", {"display_name": args.name.strip()}, bearer=access_token
        )
        team_id = result["team"]
        creator = result["created_by"]
    if args.json:
        _print_json(
            {
                "team": team_id,
                "display_name": result["display_name"],
                "created_by": creator,
            }
        )
    else:
        name = f" ({result['display_name']})" if result["display_name"] else ""
        print(f"Created team {team_id}{name}.")
        print(f"First owner: {creator} (membership created in the same transaction).")
    return 0


def _cmd_teams_list(args: argparse.Namespace) -> int:
    if args.local:
        with _local_store() as conn:
            rows = teams.list_teams(conn)
        if args.json:
            _print_json(rows)
        else:
            _print_teams_table(rows)
        return 0
    base, access_token = remote._remote_team_admin_context(args, "teams list", actor_fields=())
    rows = remote._http_get(f"{base}/teams", bearer=access_token).get("teams", [])
    if args.json:
        _print_json(rows)
    else:
        _print_my_teams_table(rows)
    return 0


def _cmd_teams_members(args: argparse.Namespace) -> int:
    team = _validate_team_id(args.team)
    if args.local:
        with _local_store() as conn:
            try:
                rows = teams.list_members(conn, team)
            except _TEAM_DOMAIN_ERRORS as exc:
                _raise_team_error(exc)
    else:
        base, access_token = remote._remote_team_admin_context(
            args, "teams members", actor_fields=()
        )
        rows = remote._http_get(f"{base}/teams/{team}/members", bearer=access_token).get(
            "members", []
        )
    if args.json:
        _print_json(rows)
    else:
        _print_members_table(rows)
    return 0


def _cmd_teams_add_member(args: argparse.Namespace) -> int:
    team = _validate_team_id(args.team)
    user = _validate_local_identity(args.user, field="user")
    if args.local:
        created_by = _validate_local_identity(args.created_by, field="created_by")
        with _local_store() as conn:
            try:
                result = teams.add_member(
                    conn,
                    team=team,
                    user_id=user,
                    role=args.role,
                    created_by=created_by,
                )
            except teams.UserNotFoundError:
                print("error: account not found", file=sys.stderr)
                return 1
            except _TEAM_DOMAIN_ERRORS as exc:
                _raise_team_error(exc)
        role = result["role"]
    else:
        base, access_token = remote._remote_team_admin_context(
            args, "teams add-member", actor_fields=("created_by",)
        )
        result = remote._http_post(
            f"{base}/teams/{team}/members",
            {"user_id": user, "role": args.role},
            bearer=access_token,
        )
        role = result["role"]
    if args.json:
        _print_json(
            {
                "team": result.get("team", result.get("tenant")),
                "user_id": result["user_id"],
                "role": result["role"],
            }
        )
    else:
        print(f"Added {user} to {team} as {role}.")
    return 0


def _cmd_teams_remove_member(args: argparse.Namespace) -> int:
    team = _validate_team_id(args.team)
    user = _validate_local_identity(args.user, field="user")
    if args.local:
        removed_by = _validate_local_identity(args.removed_by, field="removed_by")
        with _local_store() as conn:
            try:
                teams.remove_member(conn, team=team, user_id=user, actor=removed_by)
            except _TEAM_DOMAIN_ERRORS as exc:
                _raise_team_error(exc)
    else:
        base, access_token = remote._remote_team_admin_context(
            args, "teams remove-member", actor_fields=("removed_by",)
        )
        remote._http_delete(f"{base}/teams/{team}/members/{user}", bearer=access_token)
    if args.json:
        _print_json({"tenant": team, "removed": user})
    else:
        print(f"Removed {user} from {team}.")
    return 0


def _cmd_teams_retention_set(args: argparse.Namespace) -> int:
    team = _validate_team_id(args.team)
    if args.local:
        by = _validate_local_identity(args.by, field="by")
        with _local_store() as conn:
            # Owner and input failures propagate as structured envelopes; the
            # context manager commits only after a successful policy upsert.
            policy = retention.set_team_retention(
                conn, team=team, days=args.days, actor=by, document_days=args.document_days
            )
    else:
        base, access_token = remote._remote_team_admin_context(args, "teams retention set")
        body = {"days": args.days}
        if args.document_days is not None:
            body["document_days"] = args.document_days
        policy = remote._http_post(f"{base}/teams/{team}/retention", body, bearer=access_token)
    if args.json:
        _print_json(policy)
    else:
        print(
            f"Set retention for team {policy['team']}: "
            f"{policy['retention_days']} days (set_by {policy['set_by']})."
        )
        print(
            f"Memories older than {policy['retention_days']} days purge on "
            "`am teams retention enforce`."
        )
    return 0


def _cmd_teams_retention_enforce(args: argparse.Namespace) -> int:
    team = _validate_team_id(args.team)
    if args.local:
        by = _validate_local_identity(args.by, field="by")
        with _local_engine() as engine:
            index = RagflowIndex.from_env(bindings=MemoryRepo(engine))
            summary = retention.enforce_team_retention(
                engine, index, team=team, actor=by, dry_run=False
            )
    else:
        base, access_token = remote._remote_team_admin_context(args, "teams retention enforce")
        summary = remote._http_post(
            f"{base}/teams/{team}/retention/enforce", {}, bearer=access_token
        )
    if args.json:
        _print_json(summary)
    else:
        print(
            f"Enforced retention for team {team} "
            f"({summary['retention_days']} days): purged {summary['purged']}, "
            f"index_failures {summary['index_failures']} "
            f"in {summary['batches']} batch(es); "
            f"corpus purged {summary['corpus_purged']}, "
            f"corpus_failures {summary['corpus_failures']}; "
            f"documents {summary.get('documents', 0)}, "
            f"annotations purged {summary.get('annotations_purged', 0)}."
        )
        if summary["index_noop"]:
            # Honest degradation, mirroring the forget verb's index purge:
            # never a silent all-good when the derived index was not purged.
            print(
                "warning: ragflow_not_configured: set RAGFLOW_API_KEY so "
                "the derived RAGFlow semantic index copy is purged too "
                "(expired store rows are kept and retried on the next run) "
                "and expired team corpus documents are purged with it"
            )
    return 0
