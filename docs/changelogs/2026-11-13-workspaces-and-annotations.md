# Workspace selection and persistent annotations

Added an authenticated directory of personal and joined-team workspaces, with a Workbench
selector and matching MCP/Skill selection. Team membership is checked server-side on each
workspace-scoped request. The directory reports only the current server-bound dataset for each
scope and does not create datasets during listing.

Added persistent document annotations with team/private visibility, author-only deletion, and
shared quote/locator validation. Team annotations default to team-visible; personal annotations
are private. Workbench, MCP, and Skill expose matching operations and options. Locator text
offsets are zero-based half-open character offsets into extracted document text.

After the product clarification, the intended browser flow is one destination list (Personal,
Team A, Team B, etc.) followed by the native RAGFlow dataset UI. A same-origin gateway bridge is
now in progress: it keeps an opaque HttpOnly workspace session server-side, verifies agents-memory
membership, and forwards only selected-dataset routes using a server-side RAGFlow key. It also
checks document/image-only preview IDs against the selected dataset. Unscoped RAGFlow APIs are
denied or replaced with workspace-safe responses. The bridge has not yet passed live native-UI
acceptance; unsupported UI routes, dataset preview, and annotation integration remain open.

On this host, the email/password login path returns 502 because the configured local Supabase Auth
gateway and its PostgreSQL dependency are stopped. This only describes the local test stack; it
does not establish whether it is the same Supabase instance the user used before 2026-10-20 or why
that earlier service stopped. Connecting with an existing `sk_am_` key does not use this login path.

Evidence: Python compile checks, `node --check extensions/memory/web/app.js`, and `git diff --check` passed. No tests were run. The built RAGFlow assets are reused; the Vite build was not completed.

Tests added (rescue P1-3): `test_annotations.py`, `test_server_annotations.py`, `test_migration_0010.py`, `test_server_workspaces.py`, `test_server_membership_gate.py`. They exposed one shipped defect, fixed in the same change: `extensions/memory/__init__.py` imported `from __future__ import annotations`, which bound the package attribute `annotations` to the `__future__` feature, so `server.py`'s `from . import annotations` picked it up and every `create_annotation`/`list_annotations`/`delete_annotation` MCP call that reached the store returned `INTERNAL_ERROR`.

Plan: [`../plans/2026-11-13-team-dataset-workbench-annotations.md`](../plans/2026-11-13-team-dataset-workbench-annotations.md).
