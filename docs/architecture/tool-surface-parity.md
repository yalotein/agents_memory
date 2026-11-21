# Integrated tool-surface parity

**Status: inventory in progress (2026-11-13).** The product requirement for this implementation is that **new capabilities** introduced in the
agents-memory workspace have equivalent operations and options through the Workbench, MCP, and
Skill. This inventory also records legacy differences, but they are not automatically defects and
will not be retrofitted solely to make every surface one-to-one. CLI/API are mapped where useful. Interface layout may differ; names, arguments, defaults, scope checks, and
result/error semantics must not.

This document tracks the integrated product surface, not every internal RAGFlow REST endpoint or
operator-only deployment action. RAGFlow remains the tool/capability layer, while agents-memory is
the identity and team-authorization source for the integrated user workflow.

## Current surface inventory

“Current gap” below means a difference between entry points, not automatically a bug.
The user-facing differences are context for design; this plan only closes parity gaps
for capabilities added in this implementation.

| Capability family | Workbench / UI | agents-memory MCP | Skill | CLI / HTTP | Current gap |
|---|---|---|---|---|---|
| Investigations (start, finding, ruled-out, provenance, recall, redact) | Memory → Investigations: read-only list and detail (`list_investigations`, `recall_investigation`, `list_ruled_out`); writes are agent-only (—) | Full set | Full set | CLI has a deliberate subset | CLI does not expose every MCP verb |
| General memory (remember, recall, forget, list, search) | Memory → Notes: `recall_memory` (list and substring search), `remember` (Add note), `forget` (Delete…); `search_memory` and `list_memory_threads` are agent-only (—) | Full set | Full set | CLI has a deliberate subset | CLI parity is incomplete |
| Corpus upload, parse, list, search | Annotations lists documents by file name (`list_documents`); upload, parse and search happen in RAGFlow Dataset → Files (—) | Full set | **Added in the 2026-11-13 parity work** | CLI has no equivalent corpus commands | CLI parity remains incomplete |
| Dataset directory and selection | Workspace picker groups personal/team scope and shows its bound dataset | `list_accessible_workspaces`; 26 scope-bound tools accept `workspace_id` | `workspaces` plus `--workspace-id` on scope-bound commands | RAGFlow MCP remains a separate native tool connection | One bound dataset per scope today; arbitrary/multiple datasets need an ownership map |
| Team discovery | Workspace chooser | `list_my_teams` and new `list_accessible_workspaces` | `list-my-teams` and `workspaces` | HTTP `/teams`; `am teams list` | Team administration remains intentionally split across HTTP/CLI |
| Team membership/invites/roles/retention | Team member list (add by account ID, remove) and team creation | Not all operations are memory MCP tools | No full management operation set | HTTP API and CLI support subsets | Workbench, MCP, Skill, and CLI are different surfaces |
| Prompt templates | — (agent-only) | Full MCP set | Full set | CLI set | Same operation is duplicated across MCP and HTTP paths |
| Assistant / chat | Native RAGFlow UI | RAGFlow MCP (operator-only) only lists chats; agents-memory MCP has no chat CRUD tool | No RAGFlow chat operations | RAGFlow REST/UI | Conversation capability is not a shared tool contract |
| Retrieval | RAGFlow UI | agents-memory `search_documents`/`search_memory` for members; operator-only RAGFlow MCP `ragflow_retrieval` | agents-memory search verbs | CLI does not expose corpus search; RAGFlow has REST | Two retrieval contracts, identity and options differ |
| Agent workflows / A2A | — (agent-only; HTTP API) | No equivalent full tool set | No equivalent full tool set | RAGFlow REST / A2A HTTP | No shared operation catalog |
| Document annotation/highlight | Annotations screen: `list_annotations`, `create_annotation` (New annotation), `delete_annotation` (Delete…); native PDF selection overlay not yet connected | `create_annotation`, `list_annotations`, `delete_annotation` | `annotation-create`, `annotation-list`, `annotation-delete` | Same workspace scope and defaults through the shared MCP contract | Persistent visibility is aligned; selecting text directly in the RAGFlow PDF preview remains to be connected |
| Access keys/account | Access keys screen: `GET/POST /keys`, `POST /keys/{id}/rotate`, `DELETE /keys/{id}`; sign-in creates no key | Keys presented out of band | Key supplied out of band | `/keys`, `/provision-key`, `am keys` | Account bootstrap is not a shared content-tool operation |

## Current MCP catalogs

- `extensions.memory.server.TOOL_ORDER` registers **29 agents-memory tools**: 9 investigation
  tools; 6 general memory/search tools; 4 corpus tools; 3 annotation tools; team and workspace
  discovery; index projection status; and 4 prompt-template tools.
- `ragflow/mcp/server/server.py` registers **3 RAGFlow tools**: retrieval, dataset listing, and
  chat listing. Dataset/document CRUD, chat/session operations, and the RAGFlow canvas remain on
  its larger REST/UI surface.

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
