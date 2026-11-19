# 2026-11-19 Gateway deny-by-default hotfix (0.1.1)

Phase 0 of the [release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)
([phase file](../plans/2026-11-19-release-rescue/phase-0-isolation.md)). It closes the isolation
leaks that the [release-candidate review](../review/2026-11-19-release-candidate-review/README.md)
reproduced on `0e8de3a`, and resolves the issue
[Gateway RAGFlow passthrough](../issues/2026-11-19-gateway-ragflow-passthrough.md).
`pyproject.toml` moves to `version = "0.1.1"`.

## Operator action required

- **Rotate the RAGFlow service key** on every host that ran the 2026-11-17 pass-through gateway
  (`0e8de3a`), before deploying 0.1.1. Follow
  [Rotate the RAGFlow service key](../usage/platform-deployment.md#rotate-the-ragflow-service-key).
- **Apply migration 0011** (`python -m extensions.memory.migrate`). It revokes the active team keys
  of members who were already removed.

## Behavior changes users will notice

- **Members lose RAGFlow pages.** Behind the gateway, a member no longer sees or reaches the
  RAGFlow Agents, Memories and Files pages, API token pages, data-source connectors, or model
  provider settings (owner decision 1). The settings sidebar shows Profile only. Native RAGFlow at
  `:9380` is unchanged for its own accounts.
- **A re-added member mints new keys.** Removing a member now revokes their team keys in the same
  transaction, so a member who is added back must mint a new team key.
- **`PUT /teams/{t}/retention` is gone.** `POST /teams/{t}/retention` is the only write;
  `GET /teams/{t}/retention` still reads.

## What changed, by task

| Task | Commit | Change |
| --- | --- | --- |
| P0-1 | `6036b68` | Local gates unblocked: ruff clean, the removed-member gate covers all 29 tools, the untracked QA-archive tests are dropped. |
| P0-9 | `dc38f3e` | Removing a member revokes their team keys; migration `0011_revoke_removed_member_keys.sql` backfills orphans. Invite verbs move to `team_invites.py`. |
| P0-7 | `8a39318` | `app.py` split into `app_routes_{auth,keys,agent,teams,invites}.py` (pure move); `test_route_table.py` pins the route surface. |
| P0-2 | `8a6c210` | `web_gateway.py` split into the `gateway/` package (pure move); `gateway/policy.py` adds the route allowlist table. |
| P0-8 | `9166461` | Every platform HTTP route resolves its bearer through the live-membership KeyResolver, so a removed member's team key gets 404 on `/agent`, `/prompt-templates*` and `/a2a/*`. Management routes refuse team keys with 403. The duplicate team routes in `web_admin.py` are deleted. |
| P0-3 | `43c08ff` | The gateway denies every RAGFlow route outside the workspace allowlist with `403 ROUTE_NOT_ALLOWED`, without an upstream call. Workspace membership is a live lookup with no TTL. `PATCH /users/me` is answered locally and accepts only `language`. Docs are guarded by `tests/test_docs_truth.py`. |
| P0-6 | `c5943dc` | RAGFlow web member mode hides the denied families (Agents, Memories, Files, tenant settings). |
| P0-4 | `cd8c930` | Residual leaks inside allowed families closed: thumbnails need owned documents, retrieval pins its fields and owner-checks `search_id`/`chat_id`, nested dataset ids must stay in the workspace, dataset rename and web crawl are blocked. |
| P0-5 | `22a6992` | Cookie session hardening: caller credentials win over the cookie, cross-origin cookie mutations are refused, cookies are strict. |
| P0-10 | this change | Service key rotation runbook, issue and review status, version 0.1.1. |

## Evidence

Measured on `22a6992` (the last code commit of Phase 0) from the worktree, QA Postgres in Apple
Container on `127.0.0.1:55432`:

| Check | Result |
| --- | --- |
| `ruff check .` | `All checks passed!` |
| `pytest --collect-only -q` | 1176 tests collected, no errors |
| No-DB unit run, `-m 'not e2e and not ragflow' --cov=extensions --cov-fail-under=46` | 609 passed, 544 skipped, 24 deselected, 0 failed; coverage 63.61% (floor 46%) |
| `bash scripts/ci/run_memory_gates.sh` | 603 passed, 0 failed |
| `-k removed_member_not_found_envelope_on_every_tool extensions/memory` | 29 passed |
| Phase 0 suites (`test_gateway_policy`, `test_gateway_scopes`, `test_gateway_hardening`, `test_docs_truth`, `test_route_table`, `test_live_principal`, `test_team_lifecycle`) | 118 passed, 0 skipped |
| `migrate --status` | ends in `[applied] 0011_revoke_removed_member_keys.sql` |
| File sizes | `web_gateway.py` 5 lines; `app.py` 263; `teams.py` 415; largest `gateway/*.py` 375 |

### Live check (2026-11-20)

Run by the Phase 0 exit check on `36158e9` (see [2026-11-20 Rescue Phase 0 closed](2026-11-20-rescue-p0.md)):
RAGFlow v0.27.2 on `:9380`, platform `:8009`, gateway `:18081`, main QA database. alice was
removed from the team by the owner over `DELETE /teams/{t}/members/{alice}` (200), then entered
her personal workspace. Codes only, never token values.

| Check | Expected | Live |
| --- | --- | --- |
| Reproduction 1, `GET /api/v1/system/tokens` as removed member | 403 | 403 |
| Reproduction 2, `POST /api/v1/system/tokens` | 403 | 403 |
| Reproduction 3, `GET /api/v1/files`, `/files/<team-doc>`, `/document/get/<team-doc>`, `/documents/<team-doc>` | 403 | 403 each |
| Reproduction 4, alice's old team key on `POST /prompt-templates`, `POST /agent` at `:8009` | 401 or 404 | 401, 401; the key row is `revoked` |
| alice entering the team workspace after removal | 403 | 403 |
| Non-language `PATCH /api/v1/users/me` | 403 | 403 |
| Language `PATCH /api/v1/users/me` as a member | 200, sets `am_ui_language=zh` | 200 `{"code":0,"data":true}`, cookie set |
| `PUT /teams/{t}/retention` | 405 | 405 |
| Deleted (old) service-tenant token on `:9380/api/v1/datasets` | RAGFlow auth error | code 401 |
| Current service key on `:9380/api/v1/datasets` | `"code":0` | code 0 |
| Navbar jest test and `npm run build` in `ragflow/web` | pass | 2/2 passed; build exit 0 |

### Key rotation by host

| Host | Ran `0e8de3a` | Rotated on |
| --- | --- | --- |
| Local rescue stack | no (fresh RAGFlow, 2026-11-20) | rotation emulated 2026-11-20: a second token was minted, deleted, then refused |
| Owner's deployment hosts | yes | owner action before the 0.1.1 deploy (owner decision 2) |

The `v0.1.1` tag points at the Phase 0 records commit, after the exit check above passed.
