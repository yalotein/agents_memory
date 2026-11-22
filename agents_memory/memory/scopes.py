"""The one shared scope builder (design §4.4).

:func:`scope_for` is the single place an authenticated
:class:`~agents_memory.auth.apikey.Identity` becomes a
:class:`~agents_memory.memory.repo.Scope`. The MCP server's ``_scope`` /
``_ns_scope`` and every CLI verb route through it, so the ``shared`` flag can
never drift between call sites.

The builder is deliberately **pure** — it performs no database check.
Authorization already happened at ``KeyResolver.resolve`` on every surface:
the MCP ``_guard`` and the platform's ``require_live_principal`` (the
membership exchange, design §4.3), and ``shared`` is derived from the identity shape
alone: a shared-scope (team) identity has ``tenant != user``.
"""

from __future__ import annotations

from agents_memory.auth.apikey import Identity

from .repo import Scope


def scope_for(identity: Identity, namespace: str, thread_id: str) -> Scope:
    """Build the :class:`Scope` for an authenticated ``identity``.

    ``shared`` is ``True`` exactly when ``identity.tenant != identity.user``
    (a team key): the team tenant is the namespace, the member's sub stays the
    row author. Personal identities produce byte-identical scopes to before.
    """
    return Scope(
        tenant=identity.tenant,
        user_id=identity.user,
        namespace=namespace,
        thread_id=thread_id,
        shared=identity.tenant != identity.user,
    )
