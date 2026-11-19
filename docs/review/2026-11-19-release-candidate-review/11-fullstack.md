# 11 · Full-stack

**Lens:** gateway authorization / cross-team isolation, workbench end-to-end button behavior, frontend error handling, i18n zh/en completeness, env var agreement compose/secrets.env.example/code/docs, Docker image contents and build prerequisites, test truthfulness for web surfaces, file size / modularity, ragflow local web mods
**Score:** **3.4 / 10**
**Bottom line:** This release is not safe for a team pilot. Any account that can enter even a personal workspace gets the shared RAGFlow service identity on every native endpoint the gateway does not explicitly scope. That includes GET /api/v1/system/tokens, which returns the service API keys. The release also stopped loading the Workbench tool catalog: its whole tool UI (memory, investigations, annotations, keys, invites, retention, assistant) is dead code, but README, the usage docs and the guide still describe it. The test that would catch this fails and is hidden by the broken default pytest collection. The gateway's core dataset, chat and search scoping is thoughtful. The problem is the default-allow fallback around it.

Reviewed `codex/agents-memory-release-2026-11-17` at `0e8de3a`. Every High and Critical finding below was re-checked by an adversarial skeptic; verdicts are in the [findings register](01-findings-register.md).


---

## Full-stack review: Workbench, gateway, image and compose

**Scope.** Worktree `/Users/frankji/Projects/Yalotein/am-release` at `0e8de3a` (branch `codex/agents-memory-release-2026-11-17`). Files read:

- Workbench: `extensions/memory/web/*`, `extensions/memory/web_api.py`
- Gateway and platform routes: `extensions/custom_services/langchain_agent/{web_gateway.py, web_gateway_app.py, web_admin.py, a2a_web.py}` and the route table in `app.py`
- Deployment: `Dockerfile.platform`, `.dockerignore`, `docker-compose.platform*.yml`, `scripts/platform_deploy.py`, `secrets.env.example` (names only)
- RAGFlow local web mods: navbar, locales, begin-form
- Matching RAGFlow routes under `ragflow/api/apps/`

Commands run (read-only): `pytest tests/test_memory_web_api.py tests/test_web_gateway.py` and a TestClient probe of the platform's workbench router. No servers or containers were started.

### What is good
- `web_api.py:125-127` accepts credentials only from the Authorization header and rejects `api_key` in the body. `:67` never loads an operator keyring for HTTP callers.
- `app.js` renders results only through `textContent`, and `tests/test_memory_web_api.py:120` guards against HTML sinks.
- Where the gateway does scope, it is careful:
  - `_workspace_retrieval_body` pins `dataset_ids`.
  - `scoped_document_ingest` requires every `doc_id` to be in the selected dataset.
  - Chats and searches are filtered per account with owner markers.
  - `current_workspace_session` re-checks membership on every proxied call (3 s cache).
- `Dockerfile.platform` installs from a hashed lock and runs as uid 10001. Compose binds to loopback, and Postgres gets no host port.
- `platform_deploy.py` creates secrets without printing them and refuses a symlinked `secrets.env`.

### Findings (worst first)

**FULL-01 (Critical): the gateway hands the RAGFlow service identity to any member.**
- `web_gateway.py:864` says `# are valid, pass native RAGFlow operations through by default.` Only `/datasets`, `/chunks/`, `/documents/`, chats and searches are scoped (`:868`). Everything else gets `headers["authorization"] = f"Bearer {ragflow_api_key}"` (`:878`).
- In vendored RAGFlow, `system_api.py:276-278` (`GET /system/tokens`, `@login_required`, and API keys pass that check) returns the service tenant's API tokens.
- `dify_retrieval_api.py:111` retrieves from any `knowledge_id`.
- `backward_compat.py:108` `/chats_openai/<chat_id>/chat/completions` slips past the gateway's `/openai/...` chat check.
- Result: a user with only a personal workspace can steal the service key or read another team's documents.
- Fix: deny by default with an explicit allowlist, plus one test per denied family.

**FULL-02 (High): the Workbench tool UI is dead code.**
- `app.js:4` `let catalog = [];` is never filled, and `:171` / `:465` keep `#workspace-tools` hidden. The release diff removed `catalog = (await api('/memory/tools')).tools`.
- In the browser you can connect, create a personal key, create a team, add or remove members, and enter a workspace. That is all. You cannot list or revoke keys, mint team keys, accept invites, set retention, annotate, or use investigations, prompts or the assistant.
- The docs still promise these: `README.md:124` ("Select one in the Workbench Assistant") and `workspaces-and-annotations.md:106` ("The Workbench, MCP server, and Skill expose annotation create/list/delete operations").

**FULL-03 (High): the docs claim the opposite of what the gateway does.**
- `guide.html:108`: "The gateway blocks those global APIs to protect other workspaces."
- `platform-deployment.md:29-30`: "forwarding only the caller's credentials. It does not inject operator keys."
- `:163` calls `RAGFLOW_API_KEY` optional, but `web_gateway.py:282` returns 503 on workspace entry without it.

**FULL-04 (High): the tests lie by omission.**
- `test_memory_web_api.py:135` fails on this release. The failure is hidden by the broken default collection (L2).
- `run_workbench_browser_e2e.py:401` waits for a `GET /memory/tools` that `app.js` never sends.
- `tests/test_web_gateway.py` has no test of workspace entry, cross-workspace denial or pass-through.

**FULL-05 (Medium): env var names drift.**
- Compose reads `AM_PLATFORM_SUPABASE_URL` (`docker-compose.platform.yml:43`), `RAGFLOW_API_KEY` (`:53`, `:80`) and other `AM_*` names that `secrets.env.example` does not have.
- The example's `SUPABASE_URL` (`:188`) is ignored, so the Workbench's sign-in-to-create-key flow is silently disabled.

**FULL-06 (Medium): the documented install path breaks.**
- The docs require Node 18.20.4 (`platform-deployment.md:10`), but the locked vite 7.3.7 needs `^20.19 || >=22.12`.
- `Dockerfile.platform:6` copies `ragflow/web/dist`, which does not exist in the tree, and nothing checks for it first. Even the memory-only API cannot start without it.

**FULL-07 (Medium): gateway sessions.**
- Sessions live in an in-process dict (`:145`) that stores the raw member key (`:334`).
- That key is injected into every same-origin `/memory/`, `/teams` and `/invites/` call (`:797`), and the only CSRF defence is SameSite=lax.

**FULL-08 (Medium): the English guide never shows.**
- `guide.html:112` uses an inline `<script>`, but `web_api.py:27` serves it with CSP `script-src 'self'`. Verified with TestClient.

**FULL-09 (Low):** on the platform port, Enter returns 405 but `app.js:424` only checks 404, so the user sees "Method Not Allowed". `api()` also assumes every response is JSON.

**FULL-10 (Low):** strings are mixed-language (`app.js:240` `status('操作完成。')` is zh-only; `:194` `'Use default prompt'` is en-only), and there is no dark mode.

**FULL-11 (Low):** `web_admin.py:17` registers a second `GET /teams/{tenant}/members` that shadows `app.py:1043`, and retention has both POST and PUT.

**FULL-12 (Low):** `web_gateway.py` is 1049 lines with a ~290-line `route()` closure. The begin-form `ModeOptions` labels are translated once at module scope.

### Lead verification

| Lead | Result |
|---|---|
| L4 pass-through | **Confirmed and extended.** Named exploitable families: `/system/tokens`, `/dify/retrieval`, `/chats_openai`, `/files`, `/agents`. The route audit doc accepts this as intended design. |
| L5 in-process sessions | **Confirmed.** Also, the stored key is injected into same-origin platform calls (`:797`). |
| L9 workbench | **Confirmed and extended.** The catalog is never loaded, so the whole tool UI is unreachable, not just the assistant scope. |
| L10 dist missing | **Confirmed.** Also the documented Node 18 cannot build it (vite 7 needs 20.19+). |
| L7 sizes | **Confirmed** for `web_gateway.py` (1049). `app.js` is 475, under the limit. |
| L2 collection abort | **Confirmed impact.** It hides the `test_memory_web_api.py:135` failure. |
| L1, L3, L6, L8, L11, L12 | Not re-run. Taken as reported. |

### Recommendations
1. Deny by default in the gateway, with tests per route family.
2. Restore or delete the Workbench tool UI, and make the docs match whichever you choose.
3. Fix the three doc statements about credentials.
4. Complete `secrets.env.example`, and add a `platform_deploy.py check` preflight for dist and `RAGFLOW_API_KEY`.
5. Cheapest user-visible fix: move the guide's inline script into `guide.js` and whitelist it in `web_api.py:89`. About 6 lines, and English users get the English guide.

### What this role would do first
Make the gateway's RAGFlow branch deny-by-default. Hard-deny `/system/tokens`, `/dify/`, `/chats_openai/`, `/agents_openai/`, `/*bots/`, `/files`, `/connectors`, `/tenants`, `/admin` and `/v1/*`, and pin each with a MockTransport test. Until that lands, onboarding a second team onto the shared RAGFlow tenant exposes the first team's documents and the service credential.

*Not checked:* live exploitability (left to the coordinator's reproduction), the RAGFlow markdown sanitizer, and a2a_web.py beyond its route signatures.
