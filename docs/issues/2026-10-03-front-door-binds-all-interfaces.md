# 2026-10-03 — SEC-01 — front door binds all interfaces (High, SEC-01)

## Status: RESOLVED 2026-10-03 (Wave 1, lane C)

Fixed same-day: `DEFAULT_HOST = "127.0.0.1"` in `__main__.py`; `AGENT_HOST` is the explicit
opt-in and any non-loopback bind logs a WARNING at startup (plaintext HTTP, no socket-layer
TLS/auth). `start_all.sh` needed no change (it health-checks via 127.0.0.1 and never set
`AGENT_HOST`). 7 new colocated tests in `test___main__.py` (TDD red→green). Changelog:
[`../changelogs/2026-10-03-review-wave1-fixes.md`](../changelogs/2026-10-03-review-wave1-fixes.md).

Filed by the [2026-10-03 multirole review](../review/2026-10-03-multirole-review/README.md); register ID **High**, severity **langchain_agent/__main__.py:21 DEFAULT_HOST=0.0.0.0 plaintext HTTP brokers /login passwords and /provision-key plaintext keys (app.py:767); no TLS in the product path; same item High in the 2026-09-04 review, never dispositioned. Fix: default 127.0.0.1, explicit AGENT_HOST opt-in + off-loopback warning.** (skeptic-verdict CONFIRMED; see `01-findings-register.md` and `40-remediation-plan.md`).


