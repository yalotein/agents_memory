# code-quality — score 7.4

Review target: branch `main` @ `a859ed4` + uncommitted working tree (the working tree IS the product).

## Code-quality review — extensions/ + scripts/ + tests/ (main @ a859ed4 + working tree)

Scope: repo-authored Python only (`extensions/`, `scripts/`, `tests/`, pyproject/ruff
config, prior review history under `docs/`). Vendored `ragflow/` excluded per policy.
Method: full-tree read with targeted greps for duplication, dead code, print/logger
posture, type-ignore density, and test placement, cross-checked against the 2026-09-04
CodeSpace review and the 2026-10-03 review-lows closure so nothing stale is re-litigated.

### Bottom line

The tree is in good mechanical shape. The ruff 0.16.9 gate is green and pinned as an
explicit 413-rule select list so upgrades cannot silently move it. There are zero
TODO/FIXME comments in `extensions/` and `scripts/`; open work lives in `docs/issues/`
as the convention demands. `noqa` survives at one site in `extensions/`
(`test_demo_agent_auth.py:181`, justified). The MCP server's only prints go to stderr
(`server.py:1384`), so the stdio JSON-RPC corruption class is structurally closed.
Type-ignores total 27 repo-wide excluding the demo-agent `.venv`, and nearly all are
message-coded (`ragflow_index.py:25` `[import-untyped]`, `repo.py:415` `[union-attr]`,
`test_provision_key.py:110` `[attr-defined]`). Suite counts (222/547/283) and the
coverage ratchet corroborate a maintained codebase.

What remains is consolidation debt at the seams — real but small, and almost all of it
lands as two mechanical commits plus one docs issue.

### Findings (worst first)

**CQ-01 (Medium) — the auth envelope is duplicated across the MCP and CLI surfaces.**
`_auth_envelope` at `cli.py:1655` is byte-identical to `server.py:212` apart from the
server's contract docstring, yet the shape it builds is already centralized one level
down in `errors.py` (`MemoryErrorDetail`/`MemoryErrorCode`). The envelope is a
client-visible contract: the docstring promises clients can branch on stable
machine-readable reasons. A hardening change that extends the envelope on the server
side only would give `am` users a different UNAUTHORIZED shape than MCP clients for
the same failure. Fix: move the mapping into `errors.py`, import in both, pin with the
existing envelope assertions. ~12 lines moved.

**CQ-02 (Medium) — three hand-rolled engine builders, two hardcoding the schema.**
`repo.py:from_url` builds the engine with
`"options": f"-csearch_path={SCHEMA}"` from the `SCHEMA` constant (`repo.py:63`), but
`app.py:87` hardcodes `"-csearch_path=agents_memory"` and `cli.py:1183,1213` repeat the
literal in both `_local_store` and `_local_engine` (which also lack the `pool_pre_ping`
the app sets). A re-schema or timeout-policy change must touch three files and two of
them fail silently. Fix: one `make_engine(url, *, pooled)` beside `resolve_dsn` in
`_dsn.py`; migrate the four call sites. ~50 lines, behavior-neutral, guarded by the
547-test memory suite.

**CQ-03 (Medium) — five files over 870 lines, no modularity record.** `repo.py` (1869),
`cli.py` (1747), `server.py` (1398), `memory_client.py` (1039), `app.py` (1007), and
`recall.py` (880, which mixes citation selection with an LLM narration client:
`LLMConfig:515`, `narrate:595`, `_build_httpx_client:815`). The repo's own convention
(`docs/issues/README.md`): "For a **chunky / mixed-responsibility file** that is out of
scope for current work, record a modularity issue here instead of silently leaving it —
include the target module structure and a bounded fix prompt." No such record exists
for any of them, and the files keep growing (team verbs landed in `cli.py`/`server.py`
on 2026-09-28/29). Fix: one docs/issues entry with per-file target structures —
`cli.py`'s own banner comments already sketch the split lines.

**CQ-04 (Low) — `_json_object` copied into the skill client.** `cli.py:653` vs
`memory_client.py:279`: identical argparse-type bodies, only the example JSON string
differs. Same failure mode as CQ-01; land both in cleanup commit 1.

**CQ-05 (Low) — a 490-line permanently dead test module.**
`extensions/testing/test_a2a_integration.py` importorskips at module level on
`extensions.a2a.server` — a package the repo documents as a placeholder — so it always
skips. The 2026-10-03 demotion lane deleted the registry for having zero consumers but
this file, which imports the deleted modules in its fixtures, survived the sweep and no
issue tracks the re-enable condition. Delete it or record it as the starter for a future
vendored server.

**CQ-06 (Low) — the default pytest run omits the memory suite, and a RESOLVED issue
admits it.** `pyproject.toml:177` testpaths covers `tests`, `extensions/testing`, and
the langchain_agent package — the 547 co-located memory-wedge tests run only via
`scripts/ci/run_memory_gates.sh`. The hygiene issue is headed "RESOLVED" yet its final
bullet still says "the memory-wedge co-located tests remain both outside the
default-run story." Either add the path with a comment stating the DB-gated design, or
record the residual so status and body agree.

**CQ-07 (Low) — Chinese surface served over the demo fleet's HTTP API.**
`demo_agent/main.py:35` serves `"description": "处理聊天消息"` on `GET /a2a/skills`;
the drift guard compares only skill *names* against the English contract module, so the
manifest contradicts the repo's English posture while passing every gate. The 2026-09-29
language lane scoped itself to user-facing scripts; translate the served descriptions
and record the scoping decision for test prose.

**CQ-08 (Low) — the two newest scripts duplicate their secrets helpers.**
`test_dashscope.py:21,30,36` and `test_mineru.py:23,32,38` carry a line-for-line
`_load_secrets`/`_filled`/`_redact` triplet (same `_MARKERS` tuple at `:19` in both) —
a third secrets.env idiom alongside `_dsn.py:read_secrets_env`. Extract one util so a
redaction-gap fix cannot land in only one script.

### What checked out clean

- Orphan-SQL deletion: no live references to `init-db.sql` /
  `create_provisioning_table.sql` remain outside historical records.
- Dead code after the SkillRegistry demotion: `a2a/__init__.py` honestly documents the
  placeholder and names the test-only contract; no dangling imports.
- Print vs logger: every service-module print sits inside an `if __name__ == "__main__"`
  self-test block (`tracing.py:673`, `rate_limit.py:781`, `error_handlers.py:423`,
  `unified_cache.py:762`); `cli.py`'s prints are user-facing output, and the D2 lane's
  logger conversion holds.
- Duplicate-helper sweep beyond the findings: `_presented_key`, engine access, and
  team-error helpers each exist once per surface with distinct shapes; sampled private
  helpers all have live references.

### The two mechanical cleanups, one commit each

1. **Cross-surface helper dedup (CQ-01 + CQ-04):** `_auth_envelope` → `errors.py`,
   `_json_object` → a small shared module; three files lose a private copy each; the
   existing envelope tests prove the move byte-identical.
2. **Single engine builder (CQ-02):** `make_engine` in `_dsn.py` owning scheme rewrite,
   `search_path`, and timeout; four call sites collapse to one policy.

Score: 7.4/10 — clean mechanics, honest docs, and a working ratchet; held back from
higher by unconsolidated seams the repo's own conventions already name.


## What this role would do first

Cleanup commit 1 (CQ-01 + CQ-04): moving `_auth_envelope` to errors.py and `_json_object` to a shared helper is the smallest-blast-radius change in the review, it touches the client-visible contract, and the existing envelope tests prove the move is behavior-neutral.

