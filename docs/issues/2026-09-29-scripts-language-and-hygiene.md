# User-facing scripts are Chinese-only and below package quality bar

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

Fixed across `scripts/chat_with_agent.py`, `scripts/interactive_test.py`, and
`scripts/start_all.sh`: all user-facing prompts, echoes, and docstrings are now
English (grep for CJK characters across the three files returns nothing), and
`start_all.sh` passes `bash -n`. The REPL body of `chat_with_agent.py` is
wrapped in `def main()`, so `python -c "import scripts.chat_with_agent"` exits 0
without prompting (verified live and by `tests/test_chat_session_store.py`).
`scripts/README.md` is rewritten as a five-group taxonomy — platform / clients /
demo / ci / security — with every row described and the two SQL files (owned by
another lane) dropped from the table. Ruff clean on all touched Python files.

**Recorded:** 2026-09-29 · **Source:** LOW findings in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[user-logic L3](../review/2026-09-04-codespace-review/user-logic.md),
[code-quality #11](../review/2026-09-04-codespace-review/code-quality.md).
(The companion items — lint gate red and the media-recording one-offs with hardcoded
paths/creds — were both fixed later: the gate went green in the M1 round and the recorders
were retired by lane A on 2026-09-29, see
[`2026-09-27-stale-demo-scripts.md`](2026-09-27-stale-demo-scripts.md). What remains is the
residual below.)

## What is wrong

- `chat_with_agent.py`, `interactive_test.py`, and `start_all.sh` prompt and echo in
  Chinese only (verified 2026-09-29), while the README, runbook, and memory tooling are
  English-only per repo rule — a new contributor hits a language switch at the primary
  entry points.
- `chat_with_agent.py` runs interactive `input()` at module import time — impossible to
  import or test.
- `scripts/README.md` is a bare file table ("File" for most rows), not a taxonomy that
  separates user-facing CLIs from test harnesses and ops tooling.

## Risk

Low; daily-friction and discoverability debt at the front door.

## Bounded fix prompt

Bilingual-or-English prompts for the three user-facing entry points (match the runbook's
voice); wrap the REPL body in `def main()` so import is side-effect free; give
`scripts/README.md` a real taxonomy (platform / clients / demo / ci / security).

## Acceptance checks

- `python -c "import scripts.chat_with_agent"` does not block or prompt.
- A fresh reader can tell from `scripts/README.md` which files are user-facing vs. demo
  vs. CI, in English.
