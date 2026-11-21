# Release-candidate multirole review (2026-11-19)

A review of branch `codex/agents-memory-release-2026-11-17` at `0e8de3a`, which is three commits
on top of `main` `1fc9fa9`. The question was whether it delivers the repo's purpose: a **team
collaboration layer on top of RAGFlow**. Ten reviewers read the real tree (four roles, six
dimensions). Adversarial skeptics checked every High and Critical finding (40 checked: 34
confirmed, 6 downgraded, 0 refuted), and a completeness critic read all of it. Then the full
stack was **built and driven locally**: Postgres in Apple Container, RAGFlow native with its
dependencies in Docker, and the platform API and gateway. The four worst defects were reproduced
by hand.

> **Bottom line.** The memory core is solid. One authorization choke point serves MCP and the
> HTTP tool path, and team isolation holds there (proven with a real Postgres: the removed-member
> gate passes for all 29 MCP tools). The *collaboration layer on RAGFlow* is not safe to pilot.
> The gateway forwards every RAGFlow route it does not specifically scope, using the shared
> service key. A member who has only a personal workspace, or who was **removed from a team**,
> can read and mint RAGFlow service tokens and download another team's confidential documents.
> All of that was reproduced live. The release also removed the Workbench tool panel, so
> annotations (the headline new feature) have no web UI. HTTP routes `/prompt-templates` and
> `/agent` still honor a removed member's team key. CI is red. The fix is bounded: one
> deny-by-default allowlist in the gateway, one line restored in `app.js`, one shared membership
> check on three HTTP routers, and test repairs. That is roughly 3–5 engineer-days before a
> small pilot. Per-team RAGFlow tenants are the right long-term fix but are not needed for the
> pilot gate.

## Findings at a glance

126 unique rows from 11 agents: **7 Critical · 29 High · 62 Medium · 28 Low**. They collapse
into a few root causes. All 7 Criticals are a single defect: the gateway passthrough, filed
independently by 7 reviewers.

| File | Aspect | Score | Highlights |
| --- | --- | --- | --- |
| [00-executive-summary.md](00-executive-summary.md) | Verdict, top ten, effort | 3.9 mean | Not pilot-ready; 4 root causes block |
| [01-findings-register.md](01-findings-register.md) | Every finding + verdict | n/a | 40/40 High+ verified |
| [10-architect.md](10-architect.md) | Architecture | 3.8 | Isolation rebuilt from regexes and marker strings on one shared RAGFlow tenant |
| [11-fullstack.md](11-fullstack.md) | Full-stack / deploy | 3.4 | Workbench tool UI dead; image needs an unbuilt `ragflow/web/dist` |
| [12-project-manager.md](12-project-manager.md) | Release management | 3.8 | CI red on RC and main; no clone-to-team path |
| [13-user.md](13-user.md) | Owner and member journey | 3.6 | Invite needs a raw account id nobody can see |
| [20-feature-implementation.md](20-feature-implementation.md) | Feature truth | 4.0 | Annotations implemented but unreachable and untested |
| [21-interface-parity.md](21-interface-parity.md) | MCP / CLI / HTTP / Skill / Workbench | 4.4 | Parity doc's Workbench column refuted |
| [22-ui-ux.md](22-ui-ux.md) | Look and feel | 4.4 | Integrated RAGFlow UI looks native; Workbench dark-only, i18n gaps |
| [23-code-quality.md](23-code-quality.md) | Code quality, modularity | 4.8 | 7 product files > 950 lines; gateway is one 925-line closure |
| [24-security.md](24-security.md) | Team isolation | 3.2 | Service-key passthrough; mutable dataset-name binding |
| [25-testing-reliability.md](25-testing-reliability.md) | Tests, ops | 3.4 | No test drives a workspace cookie through the gateway |
| [30-completeness-critic.md](30-completeness-critic.md) | Gaps, reproduction findings | 3.6 | Team keys pass HTTP routes; vendored RAGFlow can't boot as shipped |
| [40-remediation-plan.md](40-remediation-plan.md) | Ordered fix waves | n/a | Start at Wave 0 row 1 |

## The Criticals

All seven rows (PROJ-01, FULL-01, ARCH-01, FEAT-01, FEAT-02, SECU-01, SECU-02) are **one
defect**. `extensions/custom_services/langchain_agent/web_gateway.py:862-878` passes every RAGFlow
route outside `/datasets`, `/chunks`, `/documents`, `/chats`, `/searches` through with
`Authorization: Bearer <service ragflow_api_key>`. This exposes the token API (`/system/tokens`),
the global file manager (`/files`, where every team's uploads are mirrored), backward-compat
aliases (`/chats_openai/*`, `/document/get/*`), Dify retrieval, providers, tenants, MCP servers,
and connectors. **Reproduced live**, see below.

## Bugs reproduced by running the code

Environment: Apple Container 1.4.1 (`postgres:16`, CI-identical provisioning). RAGFlow v0.27.2
backend run natively from the vendored tree, with MySQL, Elasticsearch, MinIO and Valkey on
Docker. Platform API on `:8009` and gateway on `:18081` from the branch's venv. RAGFlow web UI
built from `ragflow/web`. Personas: `owner`, and `alice`, who was invited, accepted, and then
removed.

| # | Bug | Command (abridged) | Result |
| --- | --- | --- | --- |
| 1 | Gateway leaks the service RAGFlow token | alice enters her **personal** workspace, then `GET :18081/api/v1/system/tokens` | `code 0`. The list contains the gateway's own service token (`True` by comparison; value not recorded) |
| 2 | Member can mint a persistent service token | `POST :18081/api/v1/system/tokens?name=…` | New token issued. Used directly on `:9380`, it lists the team's documents: **agents-memory is bypassed entirely** |
| 3 | Removed member downloads a team's confidential doc | `GET :18081/api/v1/files` → `.knowledgebase/agent-memory::team_…` → `GET /api/v1/files/<id>` | Body: `TEAM CONFIDENTIAL: acquisition target is …` |
| 3b | Control: the scoped route works | `GET :18081/api/v1/datasets/<team-ds>/documents` | `403 outside the selected workspace`. The leak is via aliases, not the dataset route |
| 4 | Removed member's team key still works on HTTP | owner `DELETE /teams/{t}/members/alice`, then alice's team key `POST /prompt-templates`, `POST /agent` | `200`, `scope: team`; `/agent` runs as `tenant_id: team_…`. The same key on `/memory/tools/list_prompt_templates` gives `NOT_FOUND` |
| 5 | Workbench tool panel unreachable | browser: connect at `/workbench` | `#workspace-tools.hidden === true`, `#operations` empty; release diff deleted `catalog = (await api('/memory/tools')).tools` |
| 6 | CI memory gate red on the RC | `scripts/ci/run_memory_gates.sh` against Apple-Container Postgres with CI env | **9 failed / 589 passed** (stale tool-order test; `_AcceptAllResolver` lacks `resolve_workspace`; removed-member gate `KeyError` on 4 new tools) |
| 6b | …but the new tools *are* isolated | same gate, scratch copy with the 4 missing arguments added | **29/29 passed**: the test is stale, not the code |
| 7 | Default `pytest` and `ruff` fail | `pytest -m "not e2e"`; `ruff check .` | 6 collection errors (`in-depth test/` not tracked; **pre-existing on main**); 6 ruff errors |
| 8 | Vendored RAGFlow cannot boot as shipped | `docker compose -f ragflow/docker/docker-compose.yml`; native register | No `docker/.env`; no `conf/private.pem`; registration needs an email OTP (REPRO-02..04) |
| 9 | Platform image | `container build -f Dockerfile.platform .` (Apple Container) | Builds only after a manual `ragflow/web` build; image runs as uid 10001, imports OK. Fails on a fresh clone; CI never builds it |

### Status after 0.1.1

Fixed on branch `rescue/2026-11-19`; see
[the hotfix changelog](../../changelogs/2026-11-19-gateway-deny-by-default.md). "Expected" is
the code the 0.1.1 code returns and the named tests assert. "Live" is filled in from the
[Phase 0](../../plans/2026-11-19-release-rescue/phase-0-isolation.md) live check.

| # | Expected in 0.1.1 | Pinned by | Live |
| --- | --- | --- | --- |
| 1 | `403 ROUTE_NOT_ALLOWED` on `GET /api/v1/system/tokens`, no upstream call | `tests/test_gateway_policy.py::test_classify` | 403 (2026-11-20) |
| 2 | `403 ROUTE_NOT_ALLOWED` on `POST /api/v1/system/tokens`; the service key is rotated | `tests/test_gateway_policy.py::test_classify` | 403 (2026-11-20) |
| 3 | `403 ROUTE_NOT_ALLOWED` on `GET /api/v1/files`, `/files/<id>` and `/document/get/<id>` | `tests/test_gateway_policy.py::test_classify` | 403 each (2026-11-20) |
| 4 | `404` for the removed member's team key on `/prompt-templates`, `/agent` and `/a2a/*`; the key is also revoked | `extensions/custom_services/langchain_agent/test_live_principal.py`, `extensions/memory/test_team_lifecycle.py` | 401 on both (2026-11-20); key revoked |

Screenshots: [team dataset inside RAGFlow](assets/team-dataset-in-ragflow.png) (integration
looks native) and [the global file manager reachable from the navbar](assets/global-file-manager.png).

## Interface parity in one table

P = present, D = divergent, A = absent, X = present in code but unreachable. Full matrix and
evidence: [21-interface-parity.md](21-interface-parity.md).

| Capability | MCP | Skill | CLI `am` | HTTP | Workbench | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| Investigations, memory, corpus | P | D (drops 7 args incl. `idempotency_key`) | D (no record-finding, corpus) | P | X | MCP≈Skill only |
| Annotations (new) | P | P | A | P | **X** | Docs claim Workbench parity; false |
| Workspaces (new) | P | P | **A** | P | P | CLI has no workspace model |
| Team admin, invites, retention | A | A | partial | D (duplicate routes) | partial | No canonical surface |
| Prompt templates | P (workspace) | P | D | **D (key scope, ignores removal)** | X | Two authorization answers |
| Assistant / A2A | A | A | A | D (`/agent` ignores workspace) | X | HTTP-only |

They do not reach parity. The repo's own rule ("new capabilities must be equivalent on Workbench,
MCP, and Skill", `docs/architecture/tool-surface-parity.md`) fails on the Workbench column for
both new capabilities.

## Methodology

1. **Scout.** Enumerated branches, mapped routers, sizes and surfaces. Ran 12 cheap leads
   before fan-out (lint, collection, memory suite, parity counts, file sizes).
2. **Fan out.** Ten reviewers (architect, full-stack, project manager, user; features,
   parity, UI/UX, code quality, security, testing) with one finding schema and the lead results.
3. **Verify.** 40 High/Critical rows sent to skeptics told to refute by default:
   34 CONFIRMED, 6 DOWNGRADED, 0 REFUTED.
4. **Critic.** 8 extra findings (team lifecycle, MCP `api_key` arg, UPSTREAM ledger, CLI gaps).
5. **Reproduce.** Live stack as above; nine reproductions.
6. 15 agents, about 2.0 M subagent tokens, about 26 min fan-out wall clock; reproduction about 1 h.
7. **Redaction.** No token, password, or DSN with credentials appears in this folder. Throwaway
   local credentials used during reproduction were confined to loopback test instances that
   were torn down afterwards. The key-shape and identifier scans are clean (see
   [00](00-executive-summary.md#redaction-scan)).

Rejected leads: none were refuted. Lead L12 ("Apple Container not installed") was wrong. It is
installed at a non-PATH location and was used.

## Reading order for a fixer

1. [40-remediation-plan.md](40-remediation-plan.md): start at Wave 0.
2. [24-security.md](24-security.md): the passthrough and the dataset-name binding.
3. [01-findings-register.md](01-findings-register.md): rows by ID.
4. [21-interface-parity.md](21-interface-parity.md): the parity work after the pilot gate.

## Related

- Prior review: [2026-10-03-multirole-review](../2026-10-03-multirole-review/README.md)
- Plans that produced this branch: `docs/plans/2026-11-17-github-refresh.md`,
  `2026-11-13-workspaces-and-annotations.md` (on the release branch)
- Gateway route audit that accepted the passthrough: `docs/architecture/ragflow-workspace-route-audit.md` (release branch)
