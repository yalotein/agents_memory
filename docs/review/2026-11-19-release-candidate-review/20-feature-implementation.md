# 20 · Feature implementation

**Lens:** teams/membership/roles, invites, retention, workspace selection + workspace_id authorization, team-shared memory, team corpus, annotations (migration 0010, annotations.py, MCP tools), personal chats / saved searches via gateway, prompt templates, assistant /agent, A2A, keys, Workbench/MCP/Skill/CLI feature parity, docs-vs-code truth
**Score:** **4 / 10**
**Bottom line:** The collaboration core is real on the MCP and Skill surfaces: teams, memberships, workspace selection with a live membership recheck, team corpus, prompt templates, and private/team annotations are all implemented and consistent. The two surfaces a team actually uses are not ready. (1) After the release, the Workbench tool panel can no longer be reached, so the annotations, prompts, assistant, A2A, keys, invites, roles and retention UI exist only in the docs. (2) The RAGFlow gateway passes RAGFlow traffic through by default under one service credential. Read from the code, that hands every workspace member the service RAGFlow API key and opens backward-compat routes that bypass the personal-chat and team-dataset checks. The new annotation and workspace code has zero tests.

Reviewed `codex/agents-memory-release-2026-11-17` at `0e8de3a`. Every High and Critical finding below was re-checked by an adversarial skeptic; verdicts are in the [findings register](01-findings-register.md).


---

## Feature implementation review: team collaboration layer (branch codex/agents-memory-release-2026-11-17 @ 0e8de3a)

### Scope
I traced every collaboration feature advertised in `README.md`, `docs/architecture/component-status.md`, `docs/architecture/tool-surface-parity.md` and `docs/usage/workspaces-and-annotations.md` to the function that implements it. Each feature is classified as IMPLEMENTED, PARTIAL, DEAD or DOCS-ONLY. This was a read-only review: I started no services and ran only `tests/test_web_gateway.py` (13 passed). The two Critical findings come from reading the code and need the coordinator's live reproduction.

### What is good
- **Workspace authorization core.** `extensions/memory/server.py:204-218` (`resolve_workspace`) treats `workspace_id` as a selector, not a grant. All 26 scope-bound tools pass through `_guard` (`server.py:283-302`), and a team key cannot leave its team.
- **Annotation domain model.** `extensions/memory/annotations.py:41-182` and `migrations/0010_document_annotations.sql` give strict locator validation, DB CHECKs that force personal annotations to be private, and author-only delete.
- **Server-side dataset binding.** `server.py:424-449` refuses caller-supplied dataset ids that do not match, returning the same NOT_FOUND as a cross-tenant read.
- **Skill parity.** `extensions/claude-code-skills/memory/memory_client.py:276-304` covers all 29 MCP tools and forwards `--workspace-id` only to scope-bound tools.
- **Personal chat virtualization.** `web_gateway.py:480-540` filters by an owner marker plus an allow-list of dataset ids.

### Feature classification

| Feature | Implementing function | Status | Gap |
|---|---|---|---|
| Teams create/list/members | `teams.py`, app.py `/teams*`, CLI `am teams` | IMPLEMENTED | Duplicate GET route (FEAT-11) |
| Direct add/remove member | `teams.add_member`/`remove_member`, Workbench chooser panel | PARTIAL | No account-existence check; the ID-discovery UI is dead (FEAT-10, FEAT-03) |
| Invites | `create_invite`/`respond_invite` via HTTP | PARTIAL | No list or revoke surface; Workbench forms dead |
| Roles | `change_role` HTTP | PARTIAL | Role does not gate RAGFlow content ops (FEAT-10) |
| Retention | `retention.py`, CLI, HTTP | IMPLEMENTED (manual or cron) | Annotations not purged (FEAT-08) |
| Workspace selection | `resolve_workspace`, `list_accessible_workspaces`, gateway `enter_workspace` | IMPLEMENTED (MCP/Skill/gateway) | Binding by mutable name (FEAT-05) |
| Team-shared memory | `repo.py` + `cross_scope` | IMPLEMENTED | Projection documents pollute the team library (FEAT-09) |
| Team corpus | `corpus_*` tools, gateway dataset scope | PARTIAL | Bypassable via aliases and the file manager (FEAT-02) |
| Annotations private/team | `annotations.py` + 3 MCP tools + Skill | IMPLEMENTED (MCP/Skill); DOCS-ONLY (Workbench); not shown in the RAGFlow viewer | Zero tests (FEAT-04); FEAT-07 |
| Personal chats | `prepare_personal_chat_request` | PARTIAL | `/chats_openai/*` bypass (FEAT-02) |
| Personal saved searches | `prepare_personal_search_request` | IMPLEMENTED (untested) | No tests |
| Prompt templates | `prompt_templates.py`, MCP, Skill, CLI, HTTP | IMPLEMENTED; Workbench DOCS-ONLY | Unusable in the default `/agent` mode (FEAT-06) |
| Assistant `/agent` | `app.py:756` `_run_agent` | PARTIAL | Ignores the selected workspace |
| A2A | `a2a_web.py` server-mediated peers; demo agent | PARTIAL | `extensions/a2a/` is a placeholder; Workbench UI dead |
| Keys | `/provision-key`, `/keys`, `am keys` | IMPLEMENTED (HTTP/CLI); Workbench management DOCS-ONLY | First-key issuance on the connect page still works |
| Credential isolation ("browser never receives RAGFlow key") | gateway pass-through | **BROKEN** | FEAT-01 |

### Findings, worst first

**FEAT-01 (Critical): the service RAGFlow key is readable by any workspace user.** `web_gateway.py:864` says `# are valid, pass native RAGFlow operations through by default.`, and `:878` sets `Bearer {ragflow_api_key}` on every pass-through. `ragflow/api/apps/restful_apis/system_api.py:278` (`GET /system/tokens`) returns the tenant's raw API tokens to an API-key caller. This contradicts `workspaces-and-annotations.md:38`: "The browser never receives that RAGFlow key." Fix: deny by default.

**FEAT-02 (Critical): cross-team and cross-account bypasses.** Chat scoping at `web_gateway.py:802-805` misses `/api/v1/chats_openai/<id>/chat/completions` (backward_compat.py:108). `/document/get/{id}`, `/files`, `/files/<id>` and `/files/link-to-datasets` (arbitrary `kb_ids`) are forwarded unchecked.

**FEAT-03 (High): Workbench tool panel is dead.** `app.js:171` and `:465` set `byId('workspace-tools').hidden = true;` and nothing unhides it. `let catalog = [];` is never filled, and `const management = [` is unused. The release deleted the `/memory/tools` catalog load. Annotation, prompt, assistant, A2A, keys, invite and role forms are therefore unreachable, even though `workspaces-and-annotations.md:106` and `README.md:124` advertise them.

**FEAT-04 (High): new features ship untested.** No test references `create_annotation`, `resolve_workspace` or `workspace_id`. `tests/test_web_gateway.py` covers helpers only, not enter/session/chat/search/scope authorization.

**FEAT-05 (High): mutable-name binding.** `ragflow_index.py:208` returns `f"{self._dataset_prefix}::{tenant}"` and looks it up by name (`:282`). `web_gateway.py:444` blocks only DELETE of the bound dataset, so any member can rename it and orphan the team corpus after a restart, or squat another team's name.

**FEAT-06 (Medium): `/agent` ignores the selected workspace.** `app.py:570` builds `Identity(tenant=principal.tenant_id, …)`, and the default `memory` mode rejects prompt templates (`app.py:576`).

**FEAT-07 (Medium): annotations are API-only.** They are not rendered in RAGFlow, `document_id` is not validated, list requires `document_id`, and `ensure_dataset` provisions a dataset as a side effect of a read.

**FEAT-08 (Medium): retention leaves annotation quotes behind.** `retention.py:313` deletes documents only, while annotation quotes of up to 8,000 chars survive.

**FEAT-09 (Medium): memory projections are mixed into the team library.** `ragflow_index.py:419` says "Corpus files and memory projections share the tenant-bound dataset", so `{event_id}.txt` files appear in it.

**FEAT-10 (Medium): invites and roles are half-wired.** `teams.py:493` `revoke_invite` has no surface, there is no invite listing, add_member takes phantom ids, and roles do not gate content.

**FEAT-11 (Low): duplicate member and retention routes** (`web_admin.py:17` vs `app.py:1043`; PUT vs POST retention).

**FEAT-12 (Low): docs contradict each other.** `guide.html:48` disagrees with `README.md:129-131`, and `component-status.md:34-35` still claims annotation forms.

### Lead verification

| Lead | Result from this role |
|---|---|
| L3 stale tool order / fake resolver | Consistent: fakes lack `resolve_workspace`, and there are no real workspace tests (FEAT-04) |
| L4 default pass-through | **Confirmed and extended**: `/system/tokens` key disclosure, `chats_openai` alias, file manager, `link-to-datasets` (FEAT-01/02). Exploitability still needs a live run |
| L5 in-process sessions | Confirmed (`web_gateway.py:145`); also note the binding cache in `ragflow_index._datasets` is in-process (FEAT-05) |
| L6 CLI lacks corpus/annotation/workspace | Confirmed; the Skill has full parity; team admin is still split between HTTP and CLI |
| L9 workbench help says the assistant ignores the workspace | Confirmed (FEAT-06), and worse: the whole tool panel is unreachable (FEAT-03) |
| L8 HANDOFF stale | Not re-checked; consistent with the doc drift in FEAT-12 |

### Stop advertising until fixed
1. "The browser never receives that RAGFlow key" and "Dataset operations are scoped to the selected workspace" (README.md:129-131, usage doc :38).
2. Workbench annotation, prompt-template, assistant, A2A, keys and invite features (README.md:124, usage doc :106, tool-surface-parity.md:26/31/32).
3. "Chat history is account-private" (README.md:122), until the alias bypass is closed.
4. "Multi-agent foundation … with tenancy and permission isolation built in" for A2A (README.md:46): only the demo agent and server-mediated peer calls exist.
5. Selecting a template in the Workbench Assistant, and team templates through `/agent`.

### What this role would do first
Close the gateway before anything else. Replace the default pass-through in `web_gateway.py` with an explicit allowlist of the routes the RAGFlow dataset, chat and search pages need, add a route-matrix test that pins `/system/tokens`, `/files*`, `/chats_openai/*`, `/document/get/*` and `/files/link-to-datasets` to 403, and rotate the RAGFlow service key. Every other collaboration promise (team corpus, personal chats, roles) depends on that boundary holding.
