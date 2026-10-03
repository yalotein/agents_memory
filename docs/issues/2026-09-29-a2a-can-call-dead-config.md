# A2A `acl.can_call` keys are dead configuration

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

Chose fix (b): the three dead `can_call` keys are deleted from
`config/test_agents.yaml`, and the `acl:` block now carries an INBOUND-ONLY
comment — `can_be_called_by` / `allowed_actions` are enforced, the outbound
direction is intentionally absent because nothing ever read it.
`docs/architecture/multi-agent-a2a.md` updated (auth step 2, the capabilities
table, and the acl paragraph) to stop advertising `can_call` as a boundary.
No enforcement code changed (the key was never read); the existing auth/ACL
suite proves the yaml still loads and enforces: `pytest extensions/testing
tests/security -q` — 52 passed, 10 skipped (9 vector-benchmark skips for the
absent orchestrator core + 1 absent-server importorskip).

**Recorded:** 2026-09-29 · **Source:** LOW finding in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[feature-implementation](../review/2026-09-04-codespace-review/feature-implementation.md) (Low);
also recommended by [usage-patterns #7](../review/2026-09-04-codespace-review/usage-patterns.md) (Medium).

## What is wrong

`config/test_agents.yaml:53-61` advertises a symmetric `acl.<agent>.can_call` constraint,
but the demo agent (`extensions/testing/demo_agent/main.py:220-227`) reads only
`can_be_called_by` and `allowed_actions` — nothing ever reads `can_call`. Configuration
that silently does nothing in a security-relevant file trains operators to trust the wrong
knobs.

## Risk

Low (test fleet only), but the ACL block reads as an enforced security boundary and is not
one in the `can_call` direction.

## Bounded fix prompt

Pick one: (a) implement the symmetric check — the caller's dispatch path verifies the
target is in its own `can_call` list before firing `/a2a/call`, with a test; or (b) delete
the `can_call` keys from `config/test_agents.yaml` and note in the file header that the ACL
is inbound-only (`can_be_called_by`).

## Acceptance checks

- Either a test proves a `can_call` violation is rejected (option a), or the yaml no longer
  carries the keys and the header documents the inbound-only semantics (option b).
