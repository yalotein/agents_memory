# Integrated tool-surface parity

**Status:** Generated from `agents_memory/memory/verbs.py`; pinned by
`tests/test_surface_parity.py`. That test pins every tool's input schema (names, types,
required marks, enums and defaults) against `tests/tool_schemas.golden.json`, the Workbench's
`callTool` names and keys against those schemas, the CLI control routes against the platform's
OpenAPI, and the `VALIDATION_ERROR` envelope (`details.fields`) as identical over HTTP and MCP.
After a deliberate schema change, review the diff and run
`AM_WRITE_SCHEMA_GOLDEN=1 pytest -q tests/test_surface_parity.py -k golden`. Scope checks are
covered by the membership and workspace tests, not by this file.

The product requirement for this implementation is that **new capabilities** introduced in the
agents-memory workspace have equivalent operations and options through MCP, the Skill, the CLI
and HTTP. Interface layout may differ; names, arguments, defaults, scope checks, and
result/error semantics must not.

This document tracks the integrated product surface, not every internal RAGFlow REST endpoint or
operator-only deployment action. RAGFlow remains the tool/capability layer, while agents-memory is
the identity and team-authorization source for the integrated user workflow.

## Parity

One row per MCP verb, in `tools/list` registration order. Every MCP tool has a Skill verb (the
tool name with dashes), an `am` command and an HTTP RPC route with the same arguments. Do not edit
the table by hand: change `VERBS`, then run
`AM_WRITE_PARITY_DOC=1 pytest -q tests/test_surface_parity.py -k doc`.

<!-- parity:begin -->
| Canonical id | MCP tool | Skill verb | CLI | HTTP | Destructive |
|---|---|---|---|---|---|
| investigations.start | `start_investigation` | `start-investigation` | `am investigations start` | `POST /am/v1/tools/start_investigation` |  |
| findings.record | `record_finding` | `record-finding` | `am findings add` | `POST /am/v1/tools/record_finding` |  |
| ruled_out.record | `record_ruled_out` | `record-ruled-out` | `am ruled-out add` | `POST /am/v1/tools/record_ruled_out` |  |
| provenance.record | `record_claim_provenance` | `record-claim-provenance` | `am provenance add` | `POST /am/v1/tools/record_claim_provenance` |  |
| investigations.recall | `recall_investigation` | `recall-investigation` | `am investigations recall` | `POST /am/v1/tools/recall_investigation` |  |
| ruled_out.list | `list_ruled_out` | `list-ruled-out` | `am ruled-out list` | `POST /am/v1/tools/list_ruled_out` |  |
| provenance.get | `get_provenance` | `get-provenance` | `am provenance list` | `POST /am/v1/tools/get_provenance` |  |
| provenance.redact | `redact_quote` | `redact-quote` | `am provenance redact` | `POST /am/v1/tools/redact_quote` | yes |
| investigations.list | `list_investigations` | `list-investigations` | `am investigations list` | `POST /am/v1/tools/list_investigations` |  |
| memory.remember | `remember` | `remember` | `am memory remember` | `POST /am/v1/tools/remember` |  |
| memory.recall | `recall_memory` | `recall-memory` | `am memory recall` | `POST /am/v1/tools/recall_memory` |  |
| memory.forget | `forget` | `forget` | `am memory forget` | `POST /am/v1/tools/forget` | yes |
| memory.threads | `list_memory_threads` | `list-memory-threads` | `am memory threads` | `POST /am/v1/tools/list_memory_threads` |  |
| memory.search | `search_memory` | `search-memory` | `am memory search` | `POST /am/v1/tools/search_memory` |  |
| documents.upload | `upload_document` | `upload-document` | `am documents upload` | `POST /am/v1/tools/upload_document` |  |
| documents.parse | `parse_document` | `parse-document` | `am documents parse` | `POST /am/v1/tools/parse_document` |  |
| documents.list | `list_documents` | `list-documents` | `am documents list` | `POST /am/v1/tools/list_documents` |  |
| documents.search | `search_documents` | `search-documents` | `am documents search` | `POST /am/v1/tools/search_documents` |  |
| annotations.create | `create_annotation` | `create-annotation` | `am annotations add` | `POST /am/v1/tools/create_annotation` |  |
| annotations.list | `list_annotations` | `list-annotations` | `am annotations list` | `POST /am/v1/tools/list_annotations` |  |
| annotations.delete | `delete_annotation` | `delete-annotation` | `am annotations delete` | `POST /am/v1/tools/delete_annotation` | yes |
| workspaces.list | `list_workspaces` | `list-workspaces` | `am workspaces list` | `POST /am/v1/tools/list_workspaces` |  |
| prompts.list | `list_prompt_templates` | `list-prompt-templates` | `am prompts list` | `POST /am/v1/tools/list_prompt_templates` |  |
| prompts.create | `create_prompt_template` | `create-prompt-template` | `am prompts create` | `POST /am/v1/tools/create_prompt_template` |  |
| prompts.update | `update_prompt_template` | `update-prompt-template` | `am prompts update` | `POST /am/v1/tools/update_prompt_template` |  |
| prompts.delete | `delete_prompt_template` | `delete-prompt-template` | `am prompts delete` | `POST /am/v1/tools/delete_prompt_template` | yes |
<!-- parity:end -->

## Control plane (not MCP)

**INTENTIONAL.** These operations manage identity, membership and agents; they are served only
over the `/am/v1` HTTP API and the `am` CLI, never as MCP tools or Skill verbs. Routes as
documented in [`platform-deployment.md`](../usage/platform-deployment.md#http-api-base-amv1).

| Family | HTTP (`/am/v1`) | CLI |
|---|---|---|
| Identity and keys | `POST\|DELETE /auth/session`, `GET\|PATCH /me`, `/auth/password`, magic-link and password-reset links; `GET\|POST /keys`, `DELETE /keys/{key_id}`, `POST /keys/{key_id}/rotate` | `am auth login\|logout\|whoami`, `am me language set`, `am keys list\|create\|revoke\|rotate`, `am admin users …` |
| Teams | `GET\|POST /teams`, `GET\|DELETE /teams/{team_id}`, `POST /teams/{team_id}/transfer` | `am teams list\|create\|show\|delete\|transfer` |
| Members | `GET\|POST /teams/{team_id}/members`, `PATCH\|DELETE /teams/{team_id}/members/{user_id}`, `DELETE /teams/{team_id}/members/me` | `am teams members list\|add\|role\|remove`, `am teams leave` |
| Invites | `GET\|POST /teams/{team_id}/invites`, `DELETE /teams/{team_id}/invites/{invite_id}`, `GET /invites`, `POST /invites/{invite_id}/accept\|decline` | `am teams invites create\|list\|revoke\|accept\|decline` |
| Retention | `GET` and `PUT` on `/teams/{team_id}/retention`, `POST /teams/{team_id}/retention/runs` | `am teams retention show\|set\|run` |
| Agent messages | `POST /agent/messages` | — |
| A2A | `GET /a2a/peers`, `GET /a2a/peers/{peer_id}/skills`, `POST /a2a/peers/{peer_id}/calls` | — |
| Index stats (operator) | — | `am admin index-stats` (HTTP and CLI only; not an MCP tool) |

## Contract for newly added capabilities

For each new capability in this implementation, the parity matrix must capture:

1. One canonical operation and input/output schema.
2. The same personal/team workspace selection and membership authorization.
3. The same default values and optional behavior (including whether annotations are team-visible).
4. The same success, degraded, and error semantics.
5. A representation on Workbench, MCP, and Skill; CLI/API mappings where those surfaces are used.

## Decisions

- agents-memory team membership is authoritative. RAGFlow native team permissions do not grant
  agents-memory access by themselves.
- In the integrated member workflow, agents-memory is the entry point and RAGFlow is called by
  the backend with its configured service credential after agents-memory authorizes the selected
  workspace. Members use the native RAGFlow UI without a second login; native admin operations
  available in that UI also run under the configured RAGFlow service identity and its permissions.
- Member agents never receive the deployment's RAGFlow service key and must not connect to RAGFlow
  MCP (`:9382`). It authenticates with that key and performs no agents-memory membership check, so
  `ragflow_retrieval` without `dataset_ids` searches every dataset the service tenant owns. Members
  retrieve documents through agents-memory `search_documents` (Skill `search-documents`, CLI
  `am documents search`), which resolves the selected workspace and checks live membership on every
  call. RAGFlow MCP is an operator-only connection and is never registered for member agents.
- **Workspace identity:** a workspace is the agents-memory scope id: a user's stable id for a
  personal workspace or `team_…` for a team. The authenticated user id remains the actor inside
  that scope. A supplied workspace id selects scope but never grants it: personal scope must match
  the authenticated user, and team scope requires a live `memberships(team, user)` row on every
  request. Existing team keys remain confined to the team they authenticate.
- **Dataset ownership in the first slice:** the current backend binds at most one RAGFlow dataset
  to each agents-memory scope, named from the configured prefix and scope id. Corpus operations
  resolve that binding server-side and reject a mismatched `dataset_id`. The workspace directory
  should list only these bound datasets and do so with a read-only lookup; opening the directory
  must not create RAGFlow datasets. Upload/first corpus use may continue the current lazy-create
  behavior. Arbitrary RAGFlow datasets are not safely attributable to an agents-memory team yet,
  and must not be shown just because the service credential can list them.
- Dataset records remain flat. The Workbench may group accessible datasets visually under personal
  or team headings; no persisted repo→dataset hierarchy is introduced.
- Team-visible annotations are a new persisted document capability. Private annotations are visible
  to their author only; team annotations are visible to authorized members of the owning team.
- Supporting multiple datasets for one workspace requires an explicit flat ownership mapping from
  each RAGFlow dataset id to an agents-memory workspace. It is not part of the initial selector
  slice; until that mapping exists, the UI must not imply that multiple datasets per team are
  available.

## Progress

- **2026-11-13:** Initial inventory recorded. The Skill driver first gained the missing existing corpus/index verbs; the initial implementation catalog had 26
  tools after adding accessible-workspace discovery. User
  clarified that this is not a mandate to retrofit every legacy tool across every surface; parity
  applies to newly added capabilities such as workspace selection and persistent annotations.
- **2026-11-13:** Workspace-selection slice in progress: a personal key lists its own and joined
  team scopes; selected `workspace_id` is checked against live membership for each memory, corpus,
  and prompt operation. The Skill and Workbench picker carry that same selector. The directory uses
  read-only lookup and shows only the existing one-dataset-per-scope binding.
- **2026-11-13:** Persistent annotations are exposed through the same MCP contract on Workbench and
  Skill: create/list/delete, dataset/document ids, exact quote, JSON locator, visibility, limits,
  and workspace selection. Locator text offsets are zero-based half-open character offsets into
  extracted document text. Team default is team-visible; personal default is private. Native PDF
  selection/highlight rendering remains a separate integration step.
