# 2026-10-03 — ARCH-02 — repository layout targets dead branch (High, ARCH-02)

## Status: RESOLVED 2026-10-03 (Wave 2, lane I)

Fixed same-day: `docs/architecture/repository-layout.md` rewritten against the verified tree —
branch landscape (main canonical at `a859ed4`, review-and-fix fast-forwarded), vendored MCP =
upstream 3-tool server (platform's own MCP = 20 tools, stdio), tooling paragraph synced
verbatim with `pyproject.toml` (>=3.13, ruff 0.16.9 pin, asyncio auto, coverage floor),
runtime topology rows corrected (:8009 auth-seam app is REAL), partial-snapshot gaps aligned
with root AGENTS.md. Every written path verified to exist. Residual contradictions in
`component-status.md` + root AGENTS.md recorded in the umbrella issue
([`2026-10-03-multirole-review-followups.md`](2026-10-03-multirole-review-followups.md)).
Changelog:
[`../changelogs/2026-10-03-review-wave2-fixes.md`](../changelogs/2026-10-03-review-wave2-fixes.md).

Filed by the [2026-10-03 multirole review](../review/2026-10-03-multirole-review/README.md); register ID **High**, severity **docs/architecture/repository-layout.md:46 still says main is an empty initial commit / docs describe new-update, vendored MCP has 49 tools (actually upstream 3-tool), requires-python>=3.11 + 2 deps (actually >=3.13 + 8). Fix: rewrite branch landscape, MCP row, tooling paragraph.** (skeptic-verdict CONFIRMED; see `01-findings-register.md` and `40-remediation-plan.md`).


