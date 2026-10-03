# `chat_with_agent.py` mints a fresh session id per run — no persistence, no resume

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

Fixed in `scripts/chat_with_agent.py`: the REPL and JWT prompt are wrapped in
`def main()`, so importing the module is side-effect free (verified by a
subprocess import test). Added `--session-id` / `--new-session` (argparse) and
persistence of the last session id at `~/.config/agents_memory/session.json`,
mode 0600, following the `extensions/memory/cli.py` credentials convention; the
startup banner prints the active session, and the header documents the
`session_id == thread_id` alias contract. New `tests/test_chat_session_store.py`
(9 tests) covers load/save/rotate/flag resolution, file mode, and the import
guarantee — 9/9 pass; ruff clean on all touched files.

**Recorded:** 2026-09-29 · **Source:** LOW finding in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[user-logic L1](../review/2026-09-04-codespace-review/user-logic.md). (The related
`session_id → thread_id` contract question is rated Medium in
[ai-agent-design F8](../review/2026-09-04-codespace-review/ai-agent-design.md).)

## What is wrong

`scripts/chat_with_agent.py:47` generates `str(uuid.uuid4())` per invocation with no
`--session-id` flag, no persistence, and no recovery of a prior id. Even with the M6
orchestrator slice live (memory scoped per thread), every CLI run starts a brand-new
thread — the terminal journey amnesiacly contradicts the platform's reason to exist.

## Risk

Low today, but this is the user-visible seam of the M6 memory slice; without session
continuity the demo "agent remembers across runs" cannot be shown from the terminal.

## Bounded fix prompt

Persist the last session id under `~/.config/agents_memory/` (0600, beside
`credentials.json`), add `--session-id` and `--new-session` flags, and print which session
is active at startup. Document the `session_id == thread_id` alias contract (per M4) in
the script header.

## Acceptance checks

- Two consecutive runs in the same shell share one session; `--new-session` rotates it.
- `recall`/`remember` from the first run are visible to the second via the same thread.
