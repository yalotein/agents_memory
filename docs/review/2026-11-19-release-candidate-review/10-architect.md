# 10 · Architect

**Lens:** architect
**Score:** **3.8 / 10**
**Bottom line:** The memory core is well designed: one guard (server.py _guard) serves both MCP and HTTP, team ids are unguessable, and the server alone decides which dataset belongs to which tenant. The collaboration boundary falls apart at RAGFlow, though. Every user shares one RAGFlow service tenant. The gateway forwards everything except datasets, chats and searches with the service key by default. Chat and Search ownership is stored as marker strings inside RAGFlow description fields. The workspace-to-dataset link is a renameable dataset name. A small team pilot is not safe until the gateway blocks by default or each team gets its own RAGFlow tenant.

Reviewed `codex/agents-memory-release-2026-11-17` at `0e8de3a`. Every High and Critical finding below was re-checked by an adversarial skeptic; verdicts are in the [findings register](01-findings-register.md).
- [Correction] ARCH-02 downgraded High → Medium: The cited code is there as described. Ownership is a sha256 marker prefix in the chat description, dataset scoping is a regex, and the chat list pages through up to 100x100 chats from every account. The concrete exploit (holding the service key) is ARCH-01's, and the upstream-route-drift point is the same default pass-through. What this finding adds on its own is design fragility plus O(all chats) latency, which is Medium.

---

## Architect review: collaboration model and system structure

**Scope.** Worktree `/Users/frankji/Projects/Yalotein/am-release` (branch `codex/agents-memory-release-2026-11-17` @ 0e8de3a), whole product tree. I read `extensions/memory/{server,repo,teams,ragflow_index,web_api,annotations,cli}.py`, `extensions/custom_services/langchain_agent/{app,web_gateway,web_admin}.py`, the Skill driver, compose files, `Dockerfile.platform`, `docs/architecture/*`, and the vendored RAGFlow route modules the gateway proxies to. Read-only: I started no servers. I made one in-process TestClient probe to confirm route shadowing.

**Stacks counted:** (1) platform FastAPI (`app.py` with web_api, web_admin and a2a_web routers); (2) a separate web gateway (`web_gateway.py`) with its own sessions and its own authorization rules; (3) the stdio MCP server (`server.py`); (4) the CLI, which talks to the DB directly (`--local`/memory verbs) or to the platform over HTTP (team admin); (5) the Skill driver (MCP over stdio); (6) the vanilla-JS Workbench; (7) RAGFlow's own MCP and REST. Memory authorization is centralized. RAGFlow-side authorization is rebuilt separately in the gateway.

### What is good
- `extensions/memory/server.py:283-312` `_guard` is the single choke point. `extensions/memory/web_api.py:61-66` routes HTTP through the same FastMCP server with no operator keyring, so MCP and HTTP cannot drift on auth.
- `extensions/memory/teams.py:148` team ids are `team_` + uuid4, and membership refusals do not leak whether a team exists.
- `extensions/memory/repo.py:1553` `corpus_dataset_id` refuses caller-supplied dataset ids; the server alone decides the binding.
- `docs/architecture/tool-surface-parity.md` is an honest gap ledger.
- `Dockerfile.platform` uses a hash-pinned install and a non-root user; compose separates DDL from DML.

### Findings (worst first)

**ARCH-01 Critical: the gateway forwards most of RAGFlow with the service key.** `web_gateway.py:864` `pass native RAGFlow operations through by default`, followed by `headers["authorization"] = f"Bearer {ragflow_api_key}"` (:878). Only datasets/chunks/documents, chats and searches are scoped. Vendored RAGFlow serves `GET /system/tokens` (`system_api.py:278`), which lists the caller tenant's API tokens, i.e. the service key. It also serves `/files` (all teams' uploads are mirrored into `.knowledgebase` via `add_file_from_kb`) and `/dify/retrieval` with an arbitrary `knowledge_id`. `component-status.md:44` states "The gateway must not expose its RAGFlow key to the browser", while `ragflow-workspace-route-audit.md:50` documents `/user-setting/api` as passed through. Fix: deny by default.

**ARCH-02 High: isolation is rebuilt on a shared RAGFlow tenant.** Chat ownership is `"[agents-memory-owner:{digest}]"` prefixed into the RAGFlow `description` (`web_gateway.py:457`) and checked with `startswith(marker)`. Listing pages through every account's chats. agents-memory claims to own identity but does not own these records.

**ARCH-03 High: the dataset link can be renamed away.** `_dataset_name` returns `f"{prefix}::{tenant}"` (`ragflow_index.py:207`), and lookups are by name. The gateway sets `dataset["name"] = workspace_session["workspace_name"]` (:994) and blocks only DELETE on the bound dataset (:444). RAGFlow's Settings Save posts `name` back (`saving-button.tsx:29-35`). The result is a rename, then a missed lookup, then `ensure_dataset` creates a fresh empty dataset, leaving the team's files orphaned. The per-process `_datasets` cache hides this until a cold process or a restart.

**ARCH-04 High: the agent surfaces are local-only.** `server.py:1733` "run it over stdio"; `SKILL.md:20` exports `AGENTS_MEMORY_DSN`. In a team, every member's laptop holds the app DSN and the RAGFlow service key, so the key-to-scope guard is advisory.

**ARCH-05 Medium: Memory ≠ Artifact is broken.** `ragflow_index.py:419` "Corpus files and memory projections share the tenant-bound dataset". Members can see and delete memory projections in native RAGFlow.

**ARCH-06 Medium: duplicated authorization and routes.** The membership SQL appears in `server.py:185`, `teams.py:530` and `app.py:457`. `web_admin.py:17` GET `/teams/{tenant}/members` shadows `app.py:1043`. I confirmed this: with no DSN the request produced an unhandled 500 from the web_admin copy. Retention is POST in one place and PUT in another.

**ARCH-07 Medium: process-local state.** `web_gateway.py:145` `app.state.workspace_sessions = {}` holds plaintext member keys. The gateway is single-worker only, and every restart logs everyone out.

**ARCH-08 Medium: two workspace selectors.** MCP uses `workspace_id`, while `/agent` (`app.py:757`) only honours the key's scope, so the Workbench assistant ignores the selected workspace.

**ARCH-09 Medium: one dataset per scope** is pinned throughout the gateway (`web_gateway.py:86-112`), which blocks multiple knowledge bases per team.

**ARCH-10 Medium: contract drift.** `server.py:302` calls `resolver.resolve_workspace`, which the `_AcceptAllResolver` double (`test_server_index_stats.py:32`) lacks. Gateway tests cover helpers only.

**ARCH-11 Low:** the ~280-line catch-all `route()` (`web_gateway.py:765`) mixes policy and proxying. **ARCH-12 Low:** the gateway healthcheck `/ready` is proxied to the platform.

### Lead verification

| Lead | Architect verdict |
|---|---|
| L4 passthrough | **Confirmed and escalated.** It exposes `/system/tokens`, `/files`, `/dify/retrieval`, `/providers` and `/tenants` with the service key (ARCH-01). Live check still pending with the coordinator. |
| L5 in-process sessions | Confirmed; the plaintext key is stored in the session (ARCH-07). |
| L6 CLI parity | Confirmed; the bigger structural problem is that MCP/Skill are stdio-only (ARCH-04). |
| L3 test failures | Root cause traced to the untyped resolver contract (ARCH-10). |
| L7 file sizes | Confirmed; the gateway `route()` is the most dangerous instance (ARCH-11). |
| L9 assistant ignores workspace | Confirmed at the API: `AgentRequest` has no workspace field (ARCH-08). |
| L10 dist not built | Confirmed: `Dockerfile.platform` `COPY ragflow/web/dist`, a documented manual prerequisite. |
| New | Route shadowing of `/teams/{tenant}/members` (verified in-process); dataset-rename orphaning (code-traced, needs a live check). |

### Recommendations
1. Make the structural decision below and record it in `overview.md`.
2. Ship a deny-by-default gateway policy table as a stopgap, and rotate the RAGFlow service key on any deployed instance.
3. Persist the workspace-to-dataset binding by id in Postgres; separate the memory dataset from the corpus dataset.
4. Give MCP/Skill a remote HTTP transport so clients hold only their own `sk_am_` key.
5. Collapse membership checks into `teams.py`, type the resolver, and get default `pytest` green.

**The structural decision for the owner:** decide who enforces isolation inside RAGFlow. Option A: give each personal or team scope its own RAGFlow tenant and API token, minted at team creation, so RAGFlow isolates datasets, agents, files and chats natively. Option B: keep one service tenant and turn the gateway into a deny-by-default policy engine that must be extended for every RAGFlow feature. The current hybrid (shared tenant, pass-through by default) contradicts the product's purpose. I recommend A.

### What this role would do first
Before anything else, I would add a denylist to `web_gateway.py`, or better an allowlist, so that `/system/tokens`, `/files*`, `/dify/*`, `/providers`, `/tenants`, `PATCH /users/me`, `/agents*` and the bot routes return 403. I would ask the coordinator to confirm live that the service token can no longer be read through a member session, and then rotate the key. After that I would write the one-page decision record choosing per-scope RAGFlow tenants.
