"""``am`` CLI — thin owner/integrator wrapper over the memory core (T5) + login (T4).

The repo-backed verbs resolve the same ``sk_am_`` API-key identity as the MCP
server and delegate to the same :class:`~extensions.memory.repo.MemoryRepo`
methods, so the CLI carries the MCP contract verbatim: the
``--since``/``--until`` window flags are the repo's half-open ``[since, until)``
UTC contract (the CLI never parses time itself — it delegates to
:func:`extensions.memory.repo._parse_time_window`), and ``recall --cross-scope``
mirrors the MCP ``recall(cross_scope=true)`` opt-in. Every memory verb the CLI
exposes (``start`` / ``ruled-out`` / ``recall`` / ``investigations`` /
``redact-quote`` / ``remember`` / ``forget``) is a thin delegation to the repo —
no transport of its own.

The auth verbs have two planes:

* ``login`` / ``logout`` / ``keys list|revoke`` (without ``--local``) talk to the
  orchestrator over HTTP (Phase 4 one-tap login), and
* ``keys mint --local`` / ``keys list --local`` / ``keys revoke --local`` are the
  Postgres-native bootstrap (2026-09-27): they manage ``sk_am_`` keys **directly
  over** ``AGENTS_MEMORY_DSN`` through :mod:`extensions.memory.keymint` — no
  orchestrator, no Supabase. The ``--identity`` string becomes ``sub`` (with
  ``tenant = user = sub``, the same identity semantics provisioned keys carry).

Team administration supports authenticated HTTP and direct local-DSN paths.
``teams retention set|enforce`` (M6) use authenticated HTTP by default and
``--local`` for direct ``AGENTS_MEMORY_DSN`` access through
:mod:`extensions.memory.retention`: the owner-gated 0008 ``team_policies``
upsert and bounded-batch purge of expired team memories and derived RAGFlow
data with a surviving audit trail. The team admin API is owner-authenticated
per design §5 T12, so removing a team's last owner is rejected. ``keys mint --team <id>`` mints a team key
(``tenant=team, user=identity, tenant_origin='team'``) for an identity with
a live membership; a missing membership collapses to the same closed
``NOT_FOUND`` envelope the ``KeyResolver`` membership exchange raises, never
a team-existence signal (T2).

The repo verbs also accept ``--team <id>`` (M3): client-side key selection,
not a wire change (design §3/§6). The CLI reads the local team-key keyring
(``~/.config/agents_memory/team_keys.json``, override
``$AGENTS_MEMORY_TEAM_KEYRING`` — a JSON map of team id to ``sk_am_`` key)
and presents the key stored for the given team id; the server sees an
ordinary key presentation and the resolver exchange applies as usual.
Without ``--team`` the default resolution (``--api-key``, then
``$AGENTS_MEMORY_API_KEY``, then ``$AGENTS_MEMORY_DEMO_KEY``) is unchanged.
A team id with no keyring entry collapses to a closed ``NOT_FOUND`` envelope.
"""

from __future__ import annotations

from extensions.auth.apikey import AuthError

from ..envelope import auth_envelope as _auth_envelope
from ..errors import MemoryError, MemoryErrorCode, MemoryErrorDetail, MemoryStoreUnavailable
from ..repo import MemoryRepo, _parse_time_window
from ..server import API_KEY_ENV, KeyResolver
from .auth import DEMO_KEY_ENV, TEAM_KEYRING_PATH_ENV
from .printers import _EXIT_BAD_REQUEST, _emit_error
from .remote import CREDENTIALS_PATH_ENV, ORCHESTRATOR_URL_ENV
from .repo_verbs import _repo_from_env
from .tree import _parser

__all__ = [
    "API_KEY_ENV",
    "CREDENTIALS_PATH_ENV",
    "DEMO_KEY_ENV",
    "ORCHESTRATOR_URL_ENV",
    "TEAM_KEYRING_PATH_ENV",
    "KeyResolver",
    "_auth_envelope",
    "_parse_time_window",
    "_parser",
    "_repo_from_env",
    "main",
]


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else _EXIT_BAD_REQUEST

    if not getattr(args, "command", None):
        parser.print_help()
        return 0

    # login/logout/keys/teams do NOT build a repo: login/logout talk to the
    # orchestrator over HTTP, and keys --local / teams * open their own
    # committing connection over AGENTS_MEMORY_DSN. Branch early so a missing
    # AGENTS_MEMORY_DSN doesn't block login.
    if args.command in {"login", "logout", "keys", "teams", "prompts", "admin", "accounts"}:
        try:
            return int(args.func(args))
        except MemoryError as exc:
            return _emit_error(exc.to_envelope())
        except AuthError as exc:
            return _emit_error(_auth_envelope(exc))
        except Exception as exc:
            detail = MemoryErrorDetail(
                code=MemoryErrorCode.INTERNAL_ERROR,
                message=f"unexpected memory error: {type(exc).__name__}: {exc}",
            )
            return _emit_error({"error": detail.to_dict()})

    repo: MemoryRepo | None = None
    try:
        repo = _repo_from_env()
        resolver = KeyResolver(repo)
        return int(args.func(args, repo, resolver))
    except RuntimeError as exc:
        return _emit_error(MemoryStoreUnavailable(str(exc)).to_envelope())
    except AuthError as exc:
        return _emit_error(_auth_envelope(exc))
    except MemoryError as exc:
        return _emit_error(exc.to_envelope())
    except Exception as exc:
        detail = MemoryErrorDetail(
            code=MemoryErrorCode.INTERNAL_ERROR,
            message=f"unexpected memory error: {type(exc).__name__}: {exc}",
        )
        return _emit_error({"error": detail.to_dict()})
    finally:
        if repo is not None:
            repo.dispose()
