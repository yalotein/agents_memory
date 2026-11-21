# 2026-11-20 Human surfaces (rescue Phase 5, 0.2.0-rc2)

Plan: [phase 5](../plans/2026-11-19-release-rescue/phase-5-human-ui.md) of the
[release rescue](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md).

## What changed

- **Gateway sessions in Postgres (P5-1).** Browser sessions live in
  `agents_memory.gateway_sessions` (migration 0015, hand-run rollback). The row key is the
  cookie's sha256 and the credential is AES-GCM sealed under a key derived from the cookie, so
  sessions survive a gateway restart. 8 h TTL, 5 per account.
- **No key minting (P5-2).** `PUT /workbench/session` opens a session from a personal key
  (`sk_am_`) or a native session token (`ams_`) and never mints a key. Pinned keys are 403.
  A platform 401 ends the session. GoTrue, the JWT code and every `SUPABASE_*` setting are gone.
- **Workbench task screens (P5-3, P5-4, P5-5).** Sign in, Workspaces, Team, Annotations,
  Memory and Access keys, in EN and ZH, with light and dark themes. The tool console and its
  e2e harness are deleted.
- **One guide (P5-6).** A CSP-safe bilingual `guide.html` that matches the task screens.
- **Language sync (P5-7).** `PUT /workbench/language` and RAGFlow's language menu both set the
  `am_ui_language` cookie, so the Workbench and RAGFlow follow each other.
- **RAGFlow member mode (P5-8).**
  - The Workspace and Workspace guide pills are replaced by a workspace chip after Home
    ("Team · <name>" or "Personal workspace"). Its menu lists the caller's workspaces, switches
    with `PUT /workbench/session` and opens the new dataset page. It also links to the
    Workbench Annotations, Memory and Workspaces screens.
  - The `?` button opens the guide.
  - The avatar nickname reads `<account> · <workspace>`. A personal workspace is named
    "Personal workspace" or "个人空间" by the `am_ui_language` cookie.
  - The Begin-node mode labels follow the UI language and no longer show raw `flow.` keys.
  - Every vendored edit is ledgered in [`ragflow/UPSTREAM.md`](../../ragflow/UPSTREAM.md).

## Evidence (P5-8)

- `pytest tests/test_web_gateway_workbench.py` plus the gateway session, scope, identity and
  policy suites on the QA database: 127 passed.
- `npx jest src/layouts/components/__tests__ src/locales/__tests__`: 9 passed; `npm run build`
  exits 0.
- Phase exit: the P5-8 live check and the `AM_UI_E2E=1 pytest -m e2e tests/ui` screenshot run
  (16 passed) are done; see [Rescue Phase 5 closed](2026-11-20-rescue-p5.md) and the
  [screenshot index](../review/2026-11-20-ui-rescue/README.md).

## Operator notes (0.2.0-rc2)

- Apply migration 0015 (`python -m extensions.memory.migrate`). The gateway needs
  `AGENTS_MEMORY_DSN`; without it every `/workbench/session` route answers 503
  `STORE_UNAVAILABLE`.
- Remove `SUPABASE_*` and GoTrue settings; sign-in is native.
- Every Workbench request reaches the platform from the gateway's address. For more than one
  or two users, raise `RATE_LIMIT_IP_PER_MINUTE` and `RATE_LIMIT_PER_MINUTE` (defaults 50 and
  100); `RATE_LIMIT_PER_SECOND` and `RATE_LIMIT_BURST_SIZE` also apply. Details:
  [upgrading to 0.2.0-rc2](../usage/operations.md#upgrading-to-020-rc2).
- `/workbench/` (trailing slash) serves the Workbench.
