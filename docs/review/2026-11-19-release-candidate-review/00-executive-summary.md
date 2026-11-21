# 00 · Executive summary

| | |
| --- | --- |
| Repository | `agents_memory` |
| Branch / SHA | `codex/agents-memory-release-2026-11-17` / `0e8de3a` (main `1fc9fa9` + 3) |
| Date | 2026-11-19 |
| Cross-role mean | **3.9 / 10** (critic consolidated: 3.6) |
| Verdict | **Not ready for a multi-team pilot.** Ready for single-team, trusted-member use only, once the Wave 0 items in the remediation plan are done |

## Verdict

The product's thesis is sound and partly built. agents-memory owns identity, teams, membership,
workspaces and annotations. RAGFlow does documents, retrieval and chat. Users get the native
RAGFlow UI through a same-origin gateway. The memory core enforces that thesis well: one
`_guard` (`extensions/memory/server.py:283-312`) resolves the key and the workspace against
live membership for every MCP and HTTP-tool call, team ids are unguessable, and dataset binding
is server-side only. The **RAGFlow side of the boundary is not enforced**. The gateway allows
by default and holds one service credential shared by all teams, and the review reproduced
cross-team document theft and service-token minting by a removed member. The release also
regressed the Workbench, which no longer shows any tool forms, and shipped with red CI and no
tests for its two headline features.

## Scores

| Role / dimension | Score | One-line reason |
| --- | --- | --- |
| Architect | 3.8 | Good memory core; RAGFlow isolation rebuilt from regexes and marker strings on one shared tenant |
| Full-stack | 3.4 | Workbench tool panel dead; image depends on an unbuilt artifact; env names drift |
| Project manager | 3.8 | CI red on RC and main; HANDOFF stale; release gate in own plan skipped |
| User | 3.6 | No clone-to-team path; invite needs a raw account id; sessions die on restart |
| Feature implementation | 4.0 | Annotations, workspaces implemented server-side but unreachable from web and untested |
| Interface parity | 4.4 | MCP ≈ Skill; CLI and Workbench far behind; parity doc wrong |
| UI / UX | 4.4 | RAGFlow integration looks native; Workbench dark-only, raw ids, partial i18n |
| Code quality | 4.8 | Readable, but 7 product files > 950 lines; 925-line gateway closure; duplicate routes |
| Security | 3.2 | Passthrough with service key; mutable dataset-name binding; shared agents/memories |
| Testing / reliability | 3.4 | Gateway isolation untested; in-process sessions hold raw keys; CI red |

## Top ten by user impact

| # | Finding | Where | Severity | Fix size |
| --- | --- | --- | --- | --- |
| 1 | Gateway forwards unscoped RAGFlow routes with the service key, which leaks tokens, other teams' files, and admin settings (**reproduced**) | `web_gateway.py:862-878` | Critical | ~150 lines allowlist + ~100 lines tests |
| 2 | Removed member's team key still works on `/prompt-templates`, `/agent`, `/a2a/*` (**reproduced**) | `langchain_agent/app.py:224`, `:565` | High | ~30 lines: reuse the live-membership check |
| 3 | Workbench tool panel unreachable; annotations have no web UI (**reproduced**) | `memory/web/app.js:171` | High | 1 line restored + a "Tools" entry per workspace card |
| 4 | CI red: 6 ruff errors, stale tool-order and resolver test doubles, removed-member gate `KeyError` (**reproduced**) | `test_server.py:115,1296`, `test_server_index_stats.py:32` | High | ~20 lines |
| 5 | Workspace selection and annotations have zero tests; gateway isolation has no cookie-path test | `annotations.py`, `tests/test_web_gateway.py` | High | ~300 lines tests |
| 6 | Workspace↔dataset binding is the mutable dataset name, and members may rename it | `ragflow_index.py:207`, `web_gateway.py:444` | High | Store dataset id in Postgres (migration + ~60 lines) |
| 7 | RAGFlow agents, agent sessions, and memories are shared across all teams | route audit `:47` | High | Deny in allowlist until per-team tenants |
| 8 | Docs and guide say the gateway blocks global APIs and never injects operator keys | `guide.html:108`, `platform-deployment.md:29` | High | Docs edit, after #1 |
| 9 | No documented path from clone to a first team workspace; no first-key mint in the platform deploy | `README.md:136`, `platform_deploy.py:60` | High | `mint-key` action + README tier |
| 10 | Invite requires the invitee's raw account id; no screen shows it; invitee cannot list pending invites | `app.js:372`, `teams.py:493` | Medium | Add a "copy my account id" panel and `GET /invites` |

## What each role would say at the door

- **Architect:** "Decide now: either per-team RAGFlow tenants, or a deny-by-default gateway. Not
  both later."
- **Full-stack:** "Restore the catalog load; it is one line and brings back nine feature areas."
- **Project manager:** "No release while CI is red and the RC's own gate (rotation, approval)
  is unchecked."
- **User:** "Let me invite a teammate by email or by an id I can actually see."
- **Security:** "Close the passthrough, then rotate the RAGFlow service key, because anyone with
  a session could have read it."
- **Testing:** "Write the one test that sends a workspace cookie to `/api/v1/files` and expects
  403."

## Effort

| Bucket | Items | Estimate |
| --- | --- | --- |
| Wave 0: isolation blockers (#1, #2, rotate key) | 3 | 1.5–2 days |
| Wave 1: green CI + one-line regressions (#3, #4) | 6 | 0.5 day |
| Wave 2: tests for new features and gateway (#5) | 4 | 1–1.5 days |
| Wave 3: binding, docs truth, onboarding (#6–#10) | 6 | 2–3 days |
| Wave 4: modularity splits, parity backfill | 8 | 4–6 days |
| **Total to pilot gate (Waves 0–2)** | | **≈3–4 days** |

## What not to do yet

- Do not add RAGFlow surfaces to the gateway (agents, memories, connectors) until the allowlist
  exists and each surface has an ownership rule.
- Do not backfill CLI parity or split large files before Waves 0–2. Both are real, but neither
  blocks a safe pilot.
- Do not build multi-dataset-per-team support on the name-based binding.
- Do not publish the demo media (8.9 MB in plain git) until the policy decision in PROJ-08.

## Build

`container build -f Dockerfile.platform .` succeeds (Apple Container 1.4.1) **after**
`ragflow/web` is built (`npm ci && npm run build`, Node 25 used here). The image runs as uid
10001 and imports the gateway and MCP server. Without the prebuilt `dist`, the build fails at
`COPY ragflow/web/dist` (TEST-10, FULL-06). CI never builds this image.

## Redaction scan

Key-shape scan (`sk_am_`, `ragflow-`, `sk-`, `AKIA`, `ghp_`, Postgres DSNs with inline passwords) and
identifier scan (deployment hostnames, Supabase refs) over this folder: clean. The local test
credentials created during reproduction were loopback-only and were destroyed with their
containers.
