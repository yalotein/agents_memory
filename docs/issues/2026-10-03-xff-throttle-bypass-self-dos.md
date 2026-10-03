# 2026-10-03 — AI-01 — xff throttle bypass self dos (High, AI-01)

## Status: RESOLVED 2026-10-03 (Wave 1, lane D)

Fixed same-day: `rate_limit.py` now honors `X-Forwarded-For`/`X-Real-IP` only when the
transport peer is in the new `AGENT_TRUSTED_PROXIES` allowlist (IPs/CIDRs, default empty =
trust nothing, transport peer used); `ip_limiters` is a bounded LRU — table-full evicts the
oldest entry and admits the new IP instead of 429-ing it. 9 new tests in
`tests/test_rate_limit.py` (TDD red→green, incl. a rotating-XFF end-to-end regression).
Note: the owner-gated "XFF trust" carve-out in
[`2026-09-29-rate-limit-circuit-breaker-scope.md`](2026-09-29-rate-limit-circuit-breaker-scope.md)
is superseded — the fix landed in-module; production proxy trust stays an ops config decision.
Changelog: [`../changelogs/2026-10-03-review-wave1-fixes.md`](../changelogs/2026-10-03-review-wave1-fixes.md).

Filed by the [2026-10-03 multirole review](../review/2026-10-03-multirole-review/README.md); register ID **High**, severity **rate_limit.py:596-598 trusts client X-Forwarded-For with no proxy in the canonical deploy (start_all.sh:134); rotating XFF bypasses the /login per-IP throttle and fills the 10k ip_limiters table, after which every NEW legitimate IP is 429'd until restart (reproduced by lead + skeptic). Fix: transport-peer IP unless trusted-proxy allowlist; evict-oldest on table-full.** (skeptic-verdict CONFIRMED; see `01-findings-register.md` and `40-remediation-plan.md`).


