"""agents_memory — the memory + provenance wedge (Approach C).

This package is the durable, provenance-tracked working-memory core that the
MCP server (T4) and CLI (T5) sit on top of. Every write appends a row to the
append-only ``investigation_events`` log, an audit trail of who did what and
when, and writes the domain tables (``findings``, ``ruled_out``, ``sources``,
``claim_provenance``) in the same transaction. The events carry structure only,
so the tables cannot be rebuilt from them: back the tables up together with the
log. Raw PII (quote text) lives only
in the redactable ``claim_content`` table so that *forget* is a content-row
redaction plus a tombstone event, never a rewrite of the immutable log.

Everything is namespaced by ``(tenant, user_id, investigation_id)`` and lives in
the Postgres ``agents_memory`` schema — never ``public``, never SQLite.
"""

# No ``from __future__ import annotations`` here: it would bind the package
# attribute ``annotations`` and shadow the ``annotations`` submodule on
# ``from . import annotations``.
__all__ = ["errors", "repo", "server"]
