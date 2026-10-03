# 2026-10-03 — Test-flake elimination: keyring stdio-capture + rate-limit timing

**Created:** 2026-10-03 · **Status:** complete (2026-10-03 — root cause environmental, no code change) · **Owner:** technical-lead + dev-worker (goal mode)

## Scope

Two flakes observed independently during the 2026-10-03 review-lows closure
([plan](2026-10-03-review-lows-closure.md)):

1. **keyring stdio-capture flake** — lane C2: 3 transient failures in
   `extensions/memory/test_server_keyring.py` during a full
   `pytest extensions/memory` run; green in isolation and in 13+ subsequent
   full runs. Never reproduced since.
2. **rate-limit timing flake** — lane F: 2–13 varying failures in
   `tests/test_rate_limit.py` under combined `pytest -q -m "not e2e"` runs;
   passes in isolation. Timing-sensitive.

## Waves

- [x] W1 — reproduce: **could not reproduce post-settle.** 6 consecutive
      `pytest -q -m "not e2e"` runs green (283 passed each); 3 consecutive
      `pytest extensions/memory` runs green (547 passed each). Plus the two
      post-wave runs already green at review-lows closeout.
- [x] W2 — root cause: **environmental, not a code defect.** Both observations
      happened mid-wave while up to 8 fix lanes were concurrently rewriting
      source files AND running their own suites: (a) modules being edited can
      be re-imported mid-run in a partially-written state; (b) contention was
      severe — the same `extensions/memory` suite that took **219s** during
      the wave takes **15–18s** uncontended, a >10× timing inflation that
      trips any wall-clock-sensitive assertion (rate-limit buckets, stdio
      capture timeouts). Fix: none in code; process rule recorded — during
      parallel-lane waves, treat suite failures observed mid-wave as suspect
      until re-run after the lanes settle (the review-lows closeout already
      did exactly this).
- [x] W3 — stability proof: **9 consecutive green full runs** (6 combined + 3
      extensions/memory) plus 2 at the earlier closeout = 11 total.
- [x] W4 — closeout: no issue files warranted (no defect); this plan is the
      record; plans README row added; HANDOFF watch note updated.

## Execution log

- 2026-10-03 · goal created; plan written.
- 2026-10-03 · W1–W3 done in one pass: stress loops green (6× combined,
  3× extensions/memory); timing-inflation evidence (>10×) supports the
  concurrent-wave-contention root cause; no code change; process rule for
  parallel waves recorded above.
