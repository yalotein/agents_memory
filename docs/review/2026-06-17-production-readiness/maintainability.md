# Maintainability Findings

Part of the [2026-06-17 production-readiness review](README.md). 6 findings (1 High, 2 Medium, 3 Low).
Theme: the hardening/skills code is **not wired into anything** and isn't even importable as written —
it's effectively dead until the (absent) orchestrator lands.

## High

### `langchain_agent` extensions are not an importable package
`extensions/custom-services/langchain_agent/` (directory)
- No `__init__.py` anywhere under `extensions/custom-services`, and the parent dir name `custom-services` contains a hyphen (invalid Python identifier). Meanwhile the code imports `from langchain_agent.supabase_memory import …` and the docstrings show bare `from tracing import …` — two mutually inconsistent styles, neither of which resolves without bespoke `sys.path` hacks.
- **Impact:** the modules can't be imported as written; the orchestrator meant to wire them is absent, so there's no working import path today. Misleading example docstrings → import errors in production.
- **Fix:** pick one layout — rename to `custom_services`, add `__init__.py`, make all imports consistent, fix the example docstrings.

## Medium

- **`skills.py` `SkillRegistry` is never imported or wired in** (`extensions/a2a/skills.py:326`) — nothing references `SkillRegistry`/`add_skills_endpoint`/`register_skill` outside the file; the demo agent hardcodes its own `/a2a/skills` list that **diverges** from the registry (registry: `query_knowledge`/`rag_chat`/`write_plan`; endpoint: `chat`/`ask_opinion`/`health_check`). Dead infra + a hand-maintained list that drifts. → wire it in (dispatch `/a2a/call` through the registry) or remove; keep one source of truth.
- **`add_tracing` / `add_error_handlers` are never called** (`tracing.py:454-498`, `error_handlers.py:360-393`) — no app installs the middleware, so none of the tracing/error hardening is active; operators may assume protections that aren't live. → wire into the app factory when the orchestrator lands + an integration test asserting they're mounted; until then mark as not-integrated.

## Low

- **Dead/broken raw-ASGI `ErrorHandlerMiddleware`** (`error_handlers.py:312-357`) — unused (the installer uses `@app.exception_handler`); if used, its `send_wrapper` is a no-op pass-through and re-invoking the response would raise "Response already started". → remove or fix; document the canonical error path.
- **Hardcoded stale `Co-Authored-By: Claude Opus 4.5` trailer** (`auto_commit.py:86`) — misattributes every automated commit; stale model string. → make configurable or drop.
- **`auto_commit.py` documents `COMMIT_INTERVAL`/`AUTO_PUSH` config that isn't implemented** (`auto_commit.py:11-13`) — neither is read; the "periodically commit and push" promise is unfulfilled (push is only the `-p` flag). → implement or remove the claims.
