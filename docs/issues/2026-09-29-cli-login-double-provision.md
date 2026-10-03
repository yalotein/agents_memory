# `am login --host` provisions a key twice and revokes once

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

- `extensions/memory/cli.py::_cmd_login` now computes `host` above the first
  `POST /provision-key` and passes `{"host": host, "label": _agent_label()}`
  (or `{}` when no `--host`) on that first and only provision call.
- The entire re-provision + `_http_delete` revoke block is deleted: one INSERT,
  zero DELETEs, no orphan-key window against the 10-key cap.
- Server side needed no change — `ProvisionKeyRequest`
  (`extensions/custom_services/langchain_agent/app.py:318-330`) already accepts
  and persists `label`/`host` through `keymint.mint_key`.
- Tests: new `test_login_with_host_provisions_once_and_never_revokes` (asserts
  `post.call_count == 2`, `httpx.delete` never called, provision JSON carries
  host/label) and `test_login_without_host_provisions_with_empty_payload`;
  red-first verified failing pre-fix. `pytest extensions/memory -q`: 547
  passed; `ruff check` clean on touched files.

**Recorded:** 2026-09-29 · **Source:** LOW finding in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[user-logic L2](../review/2026-09-04-codespace-review/user-logic.md).

## What is wrong

`extensions/memory/cli.py` `_cmd_login` (verified still present at `cli.py:1066-1102`)
calls `POST /provision-key`, then — when `--host` is given — calls `/provision-key` a
second time just to attach the host label, and revokes the first key. That is two INSERTs,
a DELETE, and a warning-prone cleanup path (if the second call succeeds but revocation
fails, two active keys exist against the 10-key cap), when the first call could have
carried the label.

## Risk

Low — works today; wasteful and mildly racy against the per-user key cap.

## Bounded fix prompt

Pass `host`/`label` on the first `/provision-key` request (add the field to the endpoint
payload if the app does not already accept it — `keymint.mint_key` already persists a
`label`/`host` column), and delete the re-provision/revoke dance.

## Acceptance checks

- `am login --host <label>` performs exactly one provision and zero revocations (assert via
  a mocked HTTP seam or a live nonce-scoped login against the loopback stack).
- The audit row for the key carries the label.
