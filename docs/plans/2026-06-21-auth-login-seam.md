# Auth/login backend seam — real Supabase-JWT auth for the orchestrator front door

| | |
|---|---|
| **Date started** | 2026-06-21 |
| **Owner** | Claude dynamic workflows (user chose "Full backend /login seam") |
| **Status** | `Done` (2026-06-21) — committed locally; not pushed |
| **Related** | [single-secret-file](2026-06-21-single-secret-file.md) · [orchestrator](../architecture/orchestrator.md) · [memory-and-persistence](../architecture/memory-and-persistence.md) · auth-architecture review (this session) |

## Goal

Replace the dev stopgap (`supabase_login.py` minting a raw JWT by hand) with a **real backend auth
seam**: the service owns login and verifies identity, so a client just talks to the backend.

## Why (from the auth review)

Today there are three disjoint auth systems and the user-auth verifier is **absent**: the only
runnable agent (`demo_agent /chat`) has no auth, and `supabase_login.py` talks straight to Supabase
GoTrue and dumps a token to `~/.supabase_jwt`. Supabase `sub` is the intended identity (the
`user_provisioning` table is PK'd on `sub` with RLS on `auth.jwt()->>'sub'`), but nothing verifies it.

## Scope

**In scope (build, real + tested):**
- `extensions/custom_services/langchain_agent/auth/jwt_verify.py` — verify a Supabase user JWT
  (HS256 via `JWT_SECRET`; check `aud=authenticated`, `exp`, signature); FastAPI dependency
  `require_user` returning claims (`sub`, `email`, `role`). Clear error → 401.
- `.../auth/gotrue.py` — server-side GoTrue client: `password_login(email, pw)` →
  `POST {SUPABASE_URL}/auth/v1/token?grant_type=password`; `refresh(token)` → `grant_type=refresh_token`.
- `.../auth/provisioning.py` — `sub`→`tenant_id` mapping + optional `user_provisioning` upsert via
  Supabase REST (service_role) when configured; graceful no-op/local fallback otherwise.
- `.../app.py` — `create_app()` factory mounting routes and **wiring the existing hardening
  middleware** (`tracing.add_tracing`, `error_handlers.add_error_handlers`, `rate_limit`). Routes:
  `POST /login`, `POST /refresh`, `GET /tenant`, `POST /agent` (Bearer-verified), `GET /health`.
- `.../__main__.py` — `python -m extensions.custom_services.langchain_agent` serves on `:8009` (uvicorn).
- Tests: JWT accept/reject (valid / bad-sig / expired / wrong-aud / missing), `/login` (GoTrue mocked),
  `/tenant` + `/agent` auth-gating via `TestClient`.
- `pyproject.toml`: add `pyjwt` + `httpx` to core deps.
- Minimal client rewire: `supabase_login.py` / `chat_with_agent.py` / `setup_provisioning.py` call the
  backend (`/login`, `/agent`, `/tenant`) instead of GoTrue/agent directly.
- Docs: update `orchestrator.md`, `component-status.md` (auth seam now REAL; agent body still absent),
  `SECRETS.md`.

**Out of scope (absent core — do NOT build/stub):** the LangGraph agent body / RAG execution behind
`/agent`. `/agent` authenticates + resolves tenant, then returns a structured response with a clear
extension point; it does not fabricate agent behavior.

## Config (from `secrets.env`)

`SUPABASE_URL`, `SUPABASE_ANON_KEY`, `JWT_SECRET` (verification), `SUPABASE_SERVICE_ROLE_KEY`
(optional, for provisioning upsert), `AGENT_PORT` (default 8009). HS256 via `JWT_SECRET` matches the
self-hosted stack; note JWKS/asymmetric for newer hosted projects as a follow-up.

## Acceptance ("done when")

- `pip install -e .[dev]` ok; `python -c "from extensions.custom_services.langchain_agent.app import create_app; create_app()"` ok.
- `pytest -m "not e2e"` green incl. new auth tests; a valid signed JWT passes `require_user`, a
  bad-sig/expired/wrong-aud token → 401; `/tenant` and `/agent` reject missing/invalid Bearer (401).
- `/login` brokers GoTrue (mocked in tests) and returns access+refresh.
- `ruff check .` clean; secret-scan rc=0 (no real secrets; config from env).
- Hardening middleware actually wired in `create_app` (tracing/error/rate-limit).
- Docs + component-status updated; nothing pushed.

## Execution log

- **2026-06-21** — Plan written (user chose Option B). Built via dynamic workflow
  (lib → app + wiring → verify → adversarial security review).
- **2026-06-21 — DONE.** Verifier `overall_pass: true`; adversarial security review verdict **pass**
  (security_intent_met). Delivered: `auth/{jwt_verify,gotrue,provisioning}.py` (HS256 verify pinned,
  `aud`+`exp`+`sub` enforced, fails closed without `JWT_SECRET`; GoTrue password/refresh broker;
  best-effort `sub`→tenant provisioning upsert that degrades gracefully), `app.py` `create_app()`
  wiring **tracing + rate_limit + error_handlers** middleware with routes `GET /health`, `POST /login`,
  `POST /refresh`, `GET /tenant`, `POST /agent` (Bearer-gated), `__main__.py` (uvicorn :8009).
  `/agent` authenticates + resolves tenant and returns an honest "agent core not wired" structured
  response via a `_run_agent` hook (the absent RAG body is NOT stubbed as real). `pyjwt`+`httpx` added
  to core deps; `supabase_login.py`/`setup_provisioning.py`/`chat_with_agent.py` rewired to the backend
  (`/login`,`/tenant`,`/agent`) with `~/.supabase_jwt` fallback; docs (`orchestrator.md`,
  `component-status.md`, `SECRETS.md`) updated. Evidence: `pytest -m "not e2e"` → **117 passed /
  10 skipped / 0 failed**; new auth tests 38 passed; JWT accept/reject TestClient asserts all hold;
  `ruff` clean; secret-scan rc=0.
- **Follow-ups (noted, not blocking):** `error_handlers` catch-all eagerly imports the absent
  `supabase_memory`/`ragflow_mcp` (only on a genuinely unhandled non-HTTP error; auth 401s use FastAPI's
  own handler) — tighten when the core lands; Pydantic v2 class-`Config` deprecation in
  `error_handlers.py`; JWKS/asymmetric verification for newer hosted Supabase projects (today HS256
  via `JWT_SECRET`). A unified single CLI (Option C) remains available on top of this seam.
