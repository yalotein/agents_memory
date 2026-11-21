# 21 · Interface parity: MCP, CLI, HTTP, Skill, Workbench

**Lens:** interface-parity
**Score:** **4.4 / 10**
**Bottom line:** MCP (29 tools) and the Skill driver match each other closely. But in this release the Workbench's tool forms can no longer be reached: the line that loaded the catalog was deleted and #workspace-tools is never shown. That leaves the new team capability, annotations, with no screen a person can use, even though three docs say there are Workbench annotation forms. Team administration uses four names for the same team id and two different ways to grant membership. The CLI has no workspace model. Each HTTP family returns errors in a different shape. Parity is claimed in docs but not enforced by any test.

Reviewed `codex/agents-memory-release-2026-11-17` at `0e8de3a`. Every High and Critical finding below was re-checked by an adversarial skeptic; verdicts are in the [findings register](01-findings-register.md).
- [Correction] INTE-02 downgraded High → Medium: The rows exist as quoted: Investigations and General memory are listed as 'Dynamic MCP tool form', and membership/invites as 'Manually wired Workbench HTTP routes'. INTE-01 shows those forms are unreachable. No test compares TOOL_ORDER with memory_client._VERBS: test_memory_skill.py checks only two _VERBS entries (:410, :440). One correction: the stale order test is not the only catalog test, since test_server.py:90 and test_server_keyring.py:148 also pin TOOL_ORDER. This is documentation drift plus a missing parity test. The functional defect is already counted in INTE-01, so Medium.

---

## Interface parity review: MCP / CLI / HTTP / Skill / Workbench / RAGFlow MCP

**Scope.** Worktree `/Users/frankji/Projects/Yalotein/am-release` @ `0e8de3a` (codex/agents-memory-release-2026-11-17). I read `extensions/memory/server.py` (TOOL_ORDER and a live schema dump through `build_server(repo=MagicMock(), index=MagicMock())`), `web_api.py`, `web/app.js`, `web/index.html`, `cli.py`, `extensions/claude-code-skills/memory/memory_client.py` + `SKILL.md`, `langchain_agent/app.py`, `web_admin.py`, `a2a_web.py`, `web_gateway.py`, `ragflow/mcp/server/server.py`, and the parity docs. Tests run: `tests/test_memory_web_api.py` + `test_memory_skill.py` (1 failed, 37 passed) and `test_server.py::test_registered_tool_list_leads_with_memory_verbs` (failed).

### What is good
- **One business implementation.** `web_api.py:93-128` exposes the same FastMCP server over HTTP. It strips `api_key`/`key_alias` from the schema, rejects credentials in the body, and maps the closed `MemoryErrorCode` set to statuses.
- **One catalog and one selector.** `server.py:512-542` TOOL_ORDER lists 29 tools. All 26 scope-bound tools take the same optional `workspace_id`. `list_accessible_workspaces` is one shared directory.
- **The Skill covers every tool by name** (`memory_client.py:235-301`), with an explicit fix for the `recall` collision and `--workspace-id` only where it applies.
- **CLI and MCP share the error envelope** (`cli.py:1783`, `envelope.py`).
- `tool-surface-parity.md` sets the right contract for new capabilities: same schema, authorization, defaults and errors on Workbench, MCP and Skill.

### Capability x surface matrix (code as of 0e8de3a)
Legend: P present · A absent · D divergent · X dead code (defined but unreachable)

| Capability | agents-memory MCP | Skill | CLI `am` | HTTP API | Workbench (live) | RAGFlow MCP |
|---|---|---|---|---|---|---|
| Investigations (9) | P | D: no idempotency_key, budget_chars, namespace, source_version/title/metadata | D: 5 of 9 (no record-finding/ruled-out/provenance, provenance_for) | P via `/memory/tools/*` | X | A |
| Memory verbs (6) | P | P (`--thread-id`) | D: remember/forget/recall only; `--thread`; no search/latest/list | P via `/memory/tools/*` | X | A |
| Corpus (4) | P | P | A | P via `/memory/tools/*` | X (native RAGFlow UI instead, gateway-scoped) | D: retrieval with RAGFlow key, no membership check |
| Annotations (3, new) | P | P | A | P via `/memory/tools/*` | **X** (docs say P) | A |
| Workspaces | P `list_accessible_workspaces` | P `workspaces` | **A** (`--team` key selection only) | P | P picker | A |
| Teams admin: create / list / members | A / P `list_my_teams` / A | A / P / A | P / P / P | P / P / **D** (two routes) | P create, members panel | A |
| Invite / accept / decline / role | A | A | **A** | P (only client: none) | X | A |
| Direct add / remove member | A | A | P `add-member --user` | P `POST /teams/{tenant}/members` `user_id` | P | A |
| Retention get / set / enforce | A | A | A / P (POST) / P | D: GET+PUT (web_admin) and POST (app.py) | X | A |
| Prompt templates | P (workspace_id) | P | D: via HTTP, no workspace | D: `/prompt-templates`, key scope only | X | A |
| Keys / account | A (by design) | A | P | P | P create-key at connect; list/revoke X | A |
| Assistant chat | A | A | A (`scripts/chat_with_agent.py`) | D: `/agent` ignores workspace | X; native RAGFlow chat via gateway | D: list chats only |
| A2A | A | A | A | P `/a2a/*` | X | A |

### Findings (worst first)
1. **INTE-01 (High): the Workbench tool forms cannot be reached.** `app.js:4` `let catalog = [];` is never filled. The release deleted `catalog = (await api('/memory/tools')).tools; for (... of management)`. `app.js:171`/`:465` set `byId('workspace-tools').hidden = true;` and nothing ever unhides it. Annotations, the new team capability, therefore have no human UI. Yet `docs/usage/workspaces-and-annotations.md:5` says \"The Workbench presents forms\" and `component-status.md:34-35` says \"workspace picker and annotation forms\". The release-added assertion at `tests/test_memory_web_api.py:133` fails, and the browser e2e script clicks hidden `[data-group]` buttons.
2. **INTE-02 (High): parity is claimed in prose and never tested.** `tool-surface-parity.md:22` lists \"Dynamic MCP tool form\" cells. No test compares TOOL_ORDER with `_VERBS` or the Workbench groups, and the one order test is stale (`assert names[len(memory_verbs) :] == [`).
3. **INTE-03 (Medium): the Skill drops MCP arguments.** `memory_client.py:236` `\"start\": (\"start_investigation\", (\"investigation_id\", \"title\"))` has no `idempotency_key` on any of the four writes, so a retried `record-finding` duplicates. `budget_chars`, list `namespace` and the `source_*` fields are also missing, despite \"full MCP-verb parity\" in component-status.
4. **INTE-04 (Medium): `/agent` ignores the selected workspace.** `app.py:565-570` resolves `prompt_template_id` under `Identity(tenant=principal.tenant_id, ...)`. A team template created through MCP with `workspace_id` returns 404 in the assistant.
5. **INTE-05 (Medium): two membership flows, and the consent-based one has no client.** HTTP invites (`app.py:1098`, `invitee_sub`) are reachable only with curl. CLI `add-member --user`, HTTP `user_id` and the Workbench all force-add.
6. **INTE-06 (Medium): duplicate routes.** `web_admin.py:17` GET members shadows `app.py:1043`. Retention is set by PUT (`web_admin.py:36`, which maps ValueError to 404 \"team not found\") and by POST (`app.py:1222`, which maps to 400).
7. **INTE-07 (Medium): the CLI has no workspace model.** `grep workspace cli.py` finds 0 hits. `cli.py:111` keeps `--team` key selection, and prompts go through HTTP without a workspace.
8. **INTE-08 (Medium): HTTP errors come in three shapes**: `{error:{code,message}}`, `{detail}`, and A2A `{status:'failed', error_code}`. `app.js:178` special-cases all three. FastMCP argument errors become the bare 400 `\"Invalid memory operation\"`.
9. **INTE-09 (Medium): direct RAGFlow MCP access bypasses membership.** `tool-surface-parity.md:63` tells agents to use RAGFlow MCP directly, but `server.py:90` there authenticates only with a RAGFlow key. A member given the service key gets a cross-team read.
10. **INTE-10 (Low): four names for one id.** `workspace_id` / `team_id` / `tenant` / `team` (`server.py:1609`, `teams.py:576`, `app.py` paths, CLI positional).
11. **INTE-11 (Low): verb and flag drift.** `recall` has three meanings. `--thread` vs `--thread-id`. `prompts-list` vs `prompts list`.
12. **INTE-12 (Low): mixed languages in the live Workbench.** It defaults to `'zh'` (`app.js:13`) and six strings skip `t()` (e.g. `:329 status('团队空间列表已更新。')`).

### Do the interfaces look good?
The Skill is the most polished: flag names are consistent, help text is useful, and JSON arguments are validated (`_json_object`). The CLI has careful help text but positional/flag choices that are inconsistent with the Skill. The HTTP API's admin routes are solid individually but duplicated and not uniform. The live Workbench is now a picker plus a members panel. That part is clean (textContent only, no HTML sinks), but the language is mixed and roughly 250 lines are dead.

### Lead verification
| Lead | Status from this role |
|---|---|
| L3 test_server tool-order stale | Confirmed (re-ran; fails at the slice after memory verbs) |
| L6 Skill maps all 29, CLI lacks corpus/annotation/workspace | Confirmed. Refined: the Skill maps all 29 *names* but drops 7 arguments (INTE-03) |
| L9 Workbench hand-lists management routes | Refined: the hand-listed `management` array is now **unused**, and all forms are unreachable (INTE-01) |
| L5 gateway identity session | Not re-checked (gateway role) |
| tool-surface-parity.md \"26 scope-bound tools\" | Confirmed by schema dump |
| tool-surface-parity.md Workbench column | **Refuted** for every row except the workspace picker |
| four-surface-parity.md | Correctly marked as a historical snapshot; not a defect |

### Recommendations
Restore the Workbench tool panel. Add a schema-diff parity test. Make `workspace_id` the single selector (on `/agent` and the CLI). Delete the duplicate web_admin routes and unify the HTTP error envelope. Decide between invite and direct-add and wire that one flow everywhere. Document that member agents use `search_corpus`, never RAGFlow MCP with the service key.

### What this role would do first
Restore the one deleted catalog-load line in `connectWithKey` and add a per-workspace \"Tools\" button that unhides `#workspace-tools`. Then add the TOOL_ORDER vs `_VERBS` vs Workbench-groups parity test and update the Workbench column of `tool-surface-parity.md` to match the code. Together that gives the new team capability, annotations, a human surface again, and stops the next tool from drifting silently.

*Not checked: live behavior of the gateway passthrough or a running stack (coordinator scope), the vendored RAGFlow UI beyond the navbar diff, and whether any deployment actually hands the service RAGFlow key to member agents (INTE-09 first_check).*
