"""agents_memory — the memory + provenance wedge (Approach C).

This package is the durable, provenance-tracked working-memory core that the
MCP server (T4) and CLI (T5) sit on top of. It is event-sourced: the
append-only ``investigation_events`` log is the source of truth; the domain
projection tables (``findings``, ``ruled_out``, ``sources``,
``claim_provenance``) are rebuilt from events. Raw PII (quote text) lives only
in the redactable ``claim_content`` table so that *forget* is a content-row
redaction plus a tombstone event, never a rewrite of the immutable log.

Everything is namespaced by ``(tenant, user_id, investigation_id)`` and lives in
the Supabase Postgres ``agents_memory`` schema — never ``public``, never SQLite.
"""

# No ``from __future__ import annotations`` here: it would bind the package
# attribute ``annotations`` and shadow the ``annotations`` submodule on
# ``from . import annotations``.
__all__ = ["errors", "repo", "server"]
