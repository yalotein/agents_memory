# Feature Implementation

**Reviewer perspective:** experienced full-stack developer auditing whether repo-authored
feature areas actually do what the docs/plans claim, are wired end-to-end, or are
stub/dead. Grounded against `docs/architecture/component-status.md` and verified by
running the test suite in a throwaway venv (`uv venv /tmp/amreview-venv`,
`pip install -e .[dev]`).

## Verdict

**Score: 6/10.** The two flagship repo-authored features — the memory/provenance MCP
wedge (`extensions/memory/`, `extensions/auth/`) and the orchestrator auth seam
(`extensions/custom_services/langchain_agent/`) — are genuinely real, well-structured,
and honestly scoped: they do exactly what the docs claim, no more, and say so in
code. The A2A demo fleet is also real and is actually *more* hardened than the
architecture docs give it credit for. But the repo surrounding that core has real
problems: an unbounded `mcp>=1.2` dependency means a **fresh `pip install -e .[dev]`
today breaks the entire memory MCP server** (mcp 2.x removed `FastMCP`; verified 11
test failures/errors until pinned to `mcp<2`); the wired error-handler middleware
crashes on absent orchestrator imports exactly when it is needed; the run script's
health probe can never match the app's actual `/health` payload; several
"known doc↔code drift" entries in `component-status.md` are themselves stale; and a
cluster of demo-recording scripts is dead on this machine, hardcoding another
developer's paths and demo credentials. The core is an 8; the surface is a 4; the
average lands at 6.

## Strengths

- **The memory wedge is real end-to-end, not a facade.** `MemoryRepo`
  (`extensions/memory/repo.py`) is a genuinely event-sourced store: every mutation
  appends to `investigation_events` and projects in the same transaction
  (repo.py:340-398, 427-480), idempotency is structural (`ON CONFLICT DO NOTHING` +
  replay lookup, repo.py:354-398), tenant isolation is enforced by construction via
  the frozen `Scope` dataclass (repo.py:85-164) — a missed scope dimension is a
  type error, not a leak. Raw quote text lives only in the redactable `claim_content`
  table and never in the event payload (repo.py:563-570, 599-612). This matches the
  docs claim-for-claim.
- **Auth is done right in both paths.** API keys are sha256-hashed at rest, compared
  with `hmac.compare_digest`, gated by prefix, status, and a defense-in-depth
  re-compare (`extensions/auth/apikey.py:152-200`); the Supabase JWT seam verifies
  remotely against GoTrue and fails closed at every gate with clean status mapping
  (`auth/jwt_verify.py:80-130`, `auth/gotrue.py:50-79`). No secrets are embedded in
  any repo-authored file.
- **Honest placeholders instead of fake intelligence.** `POST /agent` authenticates,
  resolves the tenant, and returns a structured `{"status": "accepted", "note":
  "agent core not wired in this checkout", "echo": ...}` (app.py:126-148) — a
  reviewer can tell in one request what is and isn't real. Same for `search_corpus`,
  which returns results explicitly tagged `"source": "mock"` (server.py:686-704) and
  is registered last, after the memory verbs (server.py:218-233).
- **The demo A2A fleet exceeds its documentation.** Per-caller constant-time key
  verification with a fail-closed strict mode (demo_agent/main.py:246-272), ACL
  enforcement via `can_be_called_by`, and an action-level allowlist
  (main.py:274-295) — all covered by real tests (`extensions/testing/test_demo_agent_auth.py`)
  including a skills drift guard against the canonical list in `extensions/a2a/skills.py`.
- **The test suite actually runs green.** Default suite: **140 passed, 13 skipped**
(13 = 1 absent-A2A-server skip, 3 live-RAGFlow skips, 9 absent-orchestrator-core
skips — all honest skips, not hidden failures). Memory+auth suites: **47 passed, 68
skipped** under `mcp<2` (skips are live-Postgres/live-RAGFlow gates, per
`scripts/ci/run_memory_gates.sh` which provisions throwaway Postgres in CI).

## Findings

### High — Unbounded `mcp>=1.2` breaks the flagship feature on any fresh install

`pyproject.toml:32` declares `mcp>=1.2` with no upper bound. mcp 2.x removed
`mcp.server.fastmcp` (renamed `MCPServer`), so `build_server()` — the entire memory
MCP front door — raises `ModuleNotFoundError` at `extensions/memory/server.py:247`
on a fresh `pip install -e .[dev]`. Verified: with the mcp 2.x that pip resolves
today, `pytest extensions/memory extensions/auth` gives **2 failed + 9 errors**;
after `uv pip install 'mcp<2'` the same command gives **47 passed, 0 failures**.
Every other claim in this repo's docs ("pilot-ready", "REAL & tested") is conditioned
on an environment that no longer installs correctly. One-line fix: `mcp>=1.2,<2`.

### High — The wired error-handler middleware crashes whenever it is actually needed

`app.py` wires `error_handlers.add_error_handlers(app)` (app.py:194-201), but the
catch-all handler's first act is `from langchain_agent.supabase_memory import ...`
(error_handlers.py:202-206) and later `from langchain_agent.ragflow_mcp import ...`
(error_handlers.py:233-237) — both modules are **absent** from this snapshot. The
app.py comment claims this is safe because "the auth paths never hit the absent
imports"; true but irrelevant: the moment *any* unexpected exception reaches the
catch-all (a `ValueError` from `provisioning.tenant_for` at provisioning.py:28, a DB
hiccup on `/provision-key`, any bug), the handler itself raises `ModuleNotFoundError`
and Starlette falls back to a bare 500 — precisely the raw-traceback/leak-adjacent
behavior the envelope exists to prevent. The in-code NOTE at error_handlers.py:310-317
("not invoked by any app in this partial snapshot") is also **false** — app.py
invokes it. Either gate the known-exception imports in `try/except ImportError`, or
don't wire the middleware until the siblings land.

### Medium — `start_all.sh` health probe can never detect a running agent

`scripts/start_all.sh:129` greps the `/health` response for `'"ok": true'`, but the
app returns `{"status": "ok", "service": "langchain-agent"}` (app.py:229-232). The
probe never matches, so every invocation `nohup`-launches a second uvicorn on the
same port (the first bind wins; the rest die or race). Small bug, but it is the
repo's primary run script and it undermines the "portable P1 run scripts" claim.
Also note start_all launches `python -m langchain_agent` (start_all.sh:134) relying
on PYTHONPATH containing `extensions/custom_services`, while app.py imports
`extensions.memory` absolutely (app.py:37) — it only works if the repo-root editable
install was done; the script's fallback `pip install -e .` runs in `AGENT_DIR`
(start_all.sh:125), where no `pyproject.toml` exists, and would fail if ever reached.

### Medium — `component-status.md`'s own "known drift" list is drifted

Two of the nine drift items are stale, which matters because this file is the repo's
declared ground truth:

- **Item 4** claims `extensions/testing/demo_agent/sql/init.sql` uses MySQL-style
  inline `INDEX` clauses and will crash the pgvector container. The current file is
  valid Postgres (separate `CREATE INDEX IF NOT EXISTS` statements, `SERIAL`, JSONB —
  init.sql:4-14). Someone fixed the file without updating the doc.
- **Item 5** claims "A2A auth is a prefix check only; the `acl` block in
  config/test_agents.yaml is **not enforced**." The demo agent now enforces
  constant-time per-caller keys with fail-closed strict mode and enforces both the
  `can_be_called_by` ACL and an `allowed_actions` allowlist (main.py:246-295), with
  tests. The `🟡` on the drift list and the "not enforced" sentence should be removed.

Related stale comments: `pyproject.toml:13-15` says `jwt_verify.py` imports PyJWT at
module top for HS256 verification — it doesn't anymore (remote verification, no
PyJWT import anywhere in the file); `keymint.mint_key`'s docstring says it returns
`(plaintext, key_hash)` but returns `(plaintext, key_id)` (keymint.py:46-49 vs 71-93).

### Medium — Demo-recording scripts are dead on this machine and carry hardcoded credentials

`scripts/burn_cursor.py:16`, `record_hybrid.py:15-17`, `record_demo_video.py`,
`capture_screenshots.py`, and `record_one_take.sh` hardcode another developer's
absolute paths (`/home/xiaozhou/Projects/agents_memory/...`), a display number, and
the demo login `demo@agents-memory.dev` / `Demo123456` (also a hardcoded RAGFlow
dataset id). They cannot run here and are unreferenced by CI or docs beyond asset
generation. Not a live-secret incident (demo creds for a local RAGFlow), but it
contradicts the repo's own "no hardcoded paths/creds" P1 hygiene and adds five
unmaintainable files to `scripts/`. Quarantine under `scripts/demo-assets/` or delete
and regenerate when needed.

### Low — `config/test_agents.yaml` ACL `can_call` keys are dead config

The demo agent reads `acl.<agent>.can_be_called_by` and `allowed_actions`
(main.py:220-227) but never `can_call`. The yaml advertises a constraint
(`config/test_agents.yaml:53-61`) that nothing enforces, which will mislead the next
person who edits the fleet config. Either implement it (symmetric check on the
caller side before dispatch) or drop the keys.

### Low — `init-db.sql` and `create_provisioning_table.sql` are orphan artifacts

`scripts/init-db.sql` says itself it is "NOT auto-mounted by any Docker Compose
service" (its own header) and nothing references it; the app-DB schema it defines
(`agent_requests`, `session_history`) is not read or written by any code in this
checkout. `scripts/create_provisioning_table.sql` builds a `user_provisioning` table
for a server-side provisioning flow that `auth/provisioning.py:6-11` explicitly says
is disabled. Both are design-stage residue presented as ✅ ops in
`repository-layout.md:28`.

### Low — `extensions/a2a/skills.py` SkillRegistry is real but disconnected

`SkillRegistry` works (register/unregister/category+agent indexes, manifest
generation), but nothing imports it: the demo agent deliberately uses only
`get_demo_a2a_skills`/`get_demo_a2a_skill_names` (main.py:24-49), and the six
built-in skills (`skill_query_knowledge`, `skill_rag_chat`, …, skills.py:302-353)
return canned placeholder dicts with no callers. `add_skills_endpoint` is unused.
This is consistent with the documented 📐 status of the `extensions/a2a/` server
package — but as a "feature area" it is scaffolding, and `extensions/testing/test_a2a_integration.py`
correctly skips at collection (line 23-26).

### Info — The compose fleet's Postgres/Redis are set dressing

`docker-compose.test.yml` provisions pgvector+Redis and injects `DATABASE_URL` /
`REDIS_URL` into every agent (lines 43-44), but `demo_agent/main.py` never reads
them — session memory is an in-process dict lost on restart (documented at
main.py:143-148, to its credit). Fine for a test fleet; just don't read the compose
file as evidence of a persisted multi-agent memory tier.

## Recommendations

1. **Pin `mcp>=1.2,<2` in `pyproject.toml`** (or migrate server.py to the
   `MCPServer` API). Highest leverage one-line fix in the repo; right now the
   documented quickstart is broken for any new contributor.
2. **Make the error-handler imports defensive** (`try/except ImportError` around the
   `langchain_agent.supabase_memory` / `.ragflow_mcp` imports, mapping unknown
   exceptions to the generic `INTERNAL_ERROR` envelope) so the wired middleware
   actually delivers structured errors in this snapshot. Fix the contradictory NOTE
   at error_handlers.py:310-317.
3. **Fix `start_all.sh`**: grep the real `/health` shape (`"status": "ok"`), launch
   `python -m extensions.custom_services.langchain_agent` (the documented entry
   point) instead of relying on a PYTHONPATH alias, and drop or repair the
   `pip install -e .` fallback that targets a directory with no project file.
4. **Refresh `component-status.md` drift items 4 and 5** (init.sql fixed; ACL now
   enforced with tests), correct the `pyproject.toml` PyJWT comment, and fix the
   `keymint.mint_key` docstring. The repo's rule is "keep docs true"; the ground-truth
   file is the first one to go stale.
5. **Quarantine the demo-recording scripts** (`record_*.py/sh`, `burn_cursor.py`,
   `capture_screenshots.py`, `seed_demo_data.py`, `ragflow_page_api.py`) into a
   clearly-labeled directory with the machine-specific paths and demo creds
   parameterized or removed.
6. **Decide the fate of the orphan SQL** (`init-db.sql`, `create_provisioning_table.sql`):
   either wire them into a migration path or delete them and their ✅ claims in
   `repository-layout.md`.
7. **Either implement `acl.can_call` in the demo agent or delete the keys** from
   `config/test_agents.yaml`; silent dead config in a security-relevant file is worse
   than no config.
8. **Vendor the orchestrator core or narrow the docs.** Every "design-only" row in the
   status matrix is honestly labeled, but the repo's headline identity ("LangGraph
   orchestrator owns memory") is currently realized only by the memory MCP wedge —
   which is good, and should be promoted to the headline in README/docs until the
   graph lands.

## Summary

- The memory/provenance MCP wedge and the auth seam are **real, well-tested, and
  honestly scoped** — 140 + 47 tests green (modulo live-DB skips); tenant isolation,
  idempotency, hashed keys, and closed error envelopes are structural, not promised.
- **A fresh `pip install -e .[dev]` is broken today**: unbounded `mcp>=1.2` resolves
  to mcp 2.x, which removes the `FastMCP` import the memory server is built on
  (verified 11 failures → 0 after pinning `<2`). This is the first thing to fix.
- The wired error-handling middleware **crashes on absent orchestrator imports in
  exactly the failure case it exists for**; the run script's health probe never
  matches the app's actual `/health` payload; several `component-status.md` drift
  entries are themselves stale.
- The A2A story is better than documented (real constant-time per-caller auth + ACL +
  tests) but `extensions/a2a/skills.py`'s registry is scaffolding with no consumers,
  and the `server`/`registry`/`client` package remains absent by design.
- `scripts/` is a mixed bag: solid ops tooling (secrets.sh/gen_secrets.sh,
  verify_supabase.sh, ci gates) alongside dead-on-arrival demo-recording scripts
  carrying another machine's paths and demo credentials, plus orphan SQL artifacts.
