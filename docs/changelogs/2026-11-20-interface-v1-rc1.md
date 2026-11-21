# 2026-11-20 Interface v1 with aliases (0.2.0-rc1)

Release changelog for Phase 4 of the
[release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)
([phase file](../plans/2026-11-19-release-rescue/phase-4-interface-v1.md), binding
[interface contract](../plans/2026-11-19-release-rescue/interface-contract.md) sections 3, 4,
5, 7 and 8). Exit evidence: [Phase 4 closed](2026-11-20-rescue-p4.md).

## Upgrade callouts

- **MCP client configs** must change `python -m extensions.memory` to
  `python -m extensions.memory mcp serve` (or `am mcp serve`).
- **`POST /teams/{t}/retention/enforce` now defaults to a dry run.** Apply with
  `POST /am/v1/teams/{t}/retention/runs` and `{"dry_run": false, "confirm_team_id": "<team-id>"}`,
  or `am teams retention run <team> --yes`.

Full upgrade list: [upgrading to 0.2.0-rc1](../usage/operations.md#upgrading-to-020-rc1).

## What changed

- **One verb registry** (`extensions/memory/verbs.py`, P4-1): every operation has one id, one
  MCP name, one CLI path and its arguments read from the MCP schema. MCP, the HTTP RPC catalog,
  the CLI tree and the Skill are generated from it; `tests/test_surface_parity.py` pins them.
- **One error catalog** (`extensions/memory/error_catalog.py`, P4-2): each code has an HTTP
  status, a CLI exit code and EN/ZH text. HTTP, the gateway, MCP and the CLI render the same
  envelope `{"error": {"code", "message", "message_zh", "request_id", "details"}}`;
  `Accept-Language: zh` picks the Chinese message. Old codes travel as `details.legacy_code`
  for 0.2.x. No route raises `HTTPException` any more. Only connection and timeout database
  errors answer 503 `STORE_UNAVAILABLE`; other database errors are 500 (review fix `3c7173b`).
- **Clean MCP schemas** (P4-3): no tool takes `api_key`, `key_alias` or `dataset_id`; the key
  comes from `AGENTS_MEMORY_API_KEY` or `AGENTS_MEMORY_KEY_ALIAS`. Enums are real, the server
  sends `instructions`, results echo `workspace_id`, and degraded corpus calls carry warnings.
- **26 canonical MCP tools** (P4-4). 12 retired names stay callable, hidden from `tools/list`,
  with a `DEPRECATED_NAME` warning: `recall`, `recall_latest`, `list_my_memory`,
  `what_have_we_ruled_out`, `provenance_for`, `corpus_upload`, `corpus_parse`,
  `corpus_documents`, `search_corpus`, `list_my_teams`, `list_accessible_workspaces`,
  `index_projection_stats`. New: `forget` by `memory_id`, `get_provenance` by `claim_id`.
- **HTTP `/am/v1`** (P4-5 to P4-7): identity, keys, sessions, magic links, workspaces, tools
  RPC, teams (owner gating, invites, transfer, archive, dry-run retention), agent messages that
  follow the selected workspace, and A2A calls with real statuses (502 `PEER_UNAVAILABLE`,
  403 `PEER_ACL_DENIED`). Every old root route (29) is an alias with `Deprecation: true` and
  `Link: </am/v1/...>; rel="successor-version"`. The gateway forwards `/am/*` and has
  `/healthz` (503 with `failed: ["ragflow"]` when RAGFlow is down).
- **CLI** (P4-8 to P4-10): `am <noun> <verb>` generated from the registry, global flags before
  or after the verb, catalog exit codes, profiles in `~/.config/agents_memory/config.toml` with
  no secrets, one credential chain, `auth login` that reuses keys and never prints them, a TTY
  rule for plaintext keys, confirmation (or `--yes`) on destructive commands, and EN/ZH human
  output with CJK-aware tables. `am --version` prints `am 0.2.0rc1 (<sha>)`.
- **Skill** (P4-11): moved to `extensions/claude-code-skills/agents-memory/`; `memory_client.py`
  is generated from the registry (1133 to 302 lines); `SKILL.md` is 721 words; the live
  selftest moved to `scripts/ci/memory_skill_selftest.py`.
- **RAGFlow MCP** (P4-12, vendored, ledgered in `ragflow/UPSTREAM.md`): no dataset or chat
  names in tool descriptions, retrieval takes 5 arguments, errors are plain text; operator use
  only.
- **Review fixes** (`a1d21fb`, `3c7173b`): one 14-day invite TTL, setting a password voids open
  magic links, malformed key ids answer `NOT_FOUND`.
- Version `0.2.0rc1` in `pyproject.toml` (`e1d92b1`).

## Not in this release

The Workbench task screens and session UI are Phase 5 (0.2.0-rc2). Aliases are removed in 0.3.0.
