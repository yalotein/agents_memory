# architect — score 8.1

Review target: branch `main` @ `a859ed4` + uncommitted working tree (the working tree IS the product).

## Architect review — agents_memory @ a859ed4 + working tree

### Scope and method

I read the router files (README, CLAUDE.md, AGENTS.md), all of
`docs/architecture/`, the two entry packages (`extensions/memory`,
`extensions/custom_services/langchain_agent`), the identity/scope/config
model (`extensions/auth/*`, `_dsn.py`, `scopes.py`, `repo.py`,
`migrate.py`), `pyproject.toml` + `setup.py`, and the vendored boundary
(`ragflow/UPSTREAM.md`, `ragflow/AGENTS.md`). The question throughout: is the
framework used as designed, is there one stack or parallel stacks, and does
the default path match the documented path?

### What is structurally sound

The single most important architectural decision — one canonical identity —
is implemented, not just described. `extensions/auth/principal.py` resolves
both auth planes (GoTrue JWT and `sk_am_` API key) into one frozen
`Principal`, with explicit rules for the shared-scope (team) shape, and
`resolve_thread_id` collapses `investigation_id`/`session_id` aliases at the
protocol edge. `extensions/memory/scopes.py::scope_for` is the one scope
builder, and `shared` is *derived from the identity shape*, so the team-scope
flag cannot drift between the MCP server, the HTTP app, and the CLI. This is
the right way to do multi-tenancy: authorization data flows from the
authenticated credential, never from caller input.

The store seam (`repo.py`) is event-sourced with the invariants written down
and enforced: scope columns in every WHERE, idempotency-key replay as no-op,
DSN-down as a structured error rather than an empty result, and a two-role
split (`am_app` DML vs `am_migrate` DDL) with schema-qualified SQL and pinned
`search_path`. The MCP server's honest-degradation contract
(`_corpus_gate`, `_corpus_bound_dataset`, `_index_purge_result`) means a
caller can trust that a non-degraded result is real retrieval — a property
most RAG-adjacent tools do not bother to guarantee.

The vendored boundary is operated like infrastructure, not like a dumping
ground: `ragflow/UPSTREAM.md` pins the exact tag/commit, attests the tree is
byte-identical, and records the embedding-bind root cause that was fixed
*without* touching vendored code. `setup.py` is a documented build shim with
a proof trail for why the `build_py` override exists. These are the habits
that keep a 78 MB vendored tree maintainable.

### Findings (worst first)

**ARCH-01 (High) — the non-editable install path silently applies no
migrations.** `migrate.py` discovers SQL via `Path(__file__).parent /
"migrations"`, but nothing packages those files: no `package-data`, no
`MANIFEST.in`, and the generated `SOURCES.txt` contains zero `.sql` entries.
Installed non-editably, `_discover()` returns `[]`, the runner prints "no
pending migrations", and exits 0 against a nonexistent schema. The documented
path (`pip install -e .[dev]`) works because `__file__` points into the
source tree — but nothing prevents or warns on the broken path. Fix:
package-data + `importlib.resources`, and make empty discovery a hard error.

**ARCH-02 (High) — `docs/architecture/repository-layout.md` is stale where
it matters most.** It still documents a branch landscape in which "main is
an empty initial commit" and the docs describe `new-update` — directly
contradicted by CLAUDE.md ("main is the canonical branch") — claims the
vendored MCP server has 49 tools (it is upstream's 3-tool server since the
v0.27.2 sync), and states `requires-python>=3.11` with "core runtime deps
are just fastapi + pydantic" against a pyproject declaring `>=3.13` and
eight core deps. CLAUDE.md routes every agent to this file for the
authoritative port table. This is the repo's own golden rule ("keep docs
true") violated in the doc an agent reads second. Rewrite the branch section
and sync the tooling paragraph verbatim from pyproject.toml; fix the twin
`>=3.11` line in component-status.md in the same edit.

**ARCH-03 (Medium)** — `overview.md`'s glossary still says the MCP server
exposes "49 tools"; the repo's own drift ledger flags that count as stale.
**ARCH-04 (Medium)** — `_wire_hardening` fails open: an exception while
wiring in-repo `rate_limit`/`error_handlers`/`tracing` is a logged warning
and the app boots without the control. Distinguish "sibling absent" (skip)
from "present but broken" (fail startup). **ARCH-05 (Medium)** —
component-status drift item 3 claims `start_all.sh` "exit 1"s without
RAGFlow; the script warns and starts degraded — the ground-truth doc
misdescribes the default path.

The five Lows: the matrix says `test_a2a_integration.py` "cannot be
collected" (it is importorskipped); ~4,000 Han-character comments across the
four hardening modules sit oddly next to the repo's English-only sweep;
CLAUDE.md still says `extensions/a2a/` holds "only skills.py" (deleted
2026-10-03); `_dsn._repo_root()`'s `parents[2]` is source-tree-only; and
ruff `target-version = py311` lags `requires-python >=3.13`.

### The one structural decision the owner has to make

**Decide what the product is: a memory platform whose orchestrator brain is
designed but absent, or the memory wedge plus A2A fleet as the whole
product.** Everything hangs off this — the README's three-tier honesty
system, the 78 MB vendored tree, the `POST /agent` hook that currently runs a
deterministic echo, and the roadmap's first unchecked box. If the LangGraph
core will not land this quarter, say so in the README's headline (not only in
component-status) and consider slimming the vendored surface to what the
wedge actually uses; if it will, the `orchestrator.run_agent_step` seam is
the right place to slot it in, and the recall/persist contract it must keep
is already pinned by tests. Either answer is defensible; the current
"platform-shaped repo, wedge-shaped product" state is the one configuration
that costs the most to keep explaining.

### Bottom line

8.1/10. The bones are right — one identity, one store seam, honest
envelopes, a governed vendored boundary. The two Highs are both
map-versus-territory failures (a packaged install that lies about migrating,
and a router doc that lies about branches and dependencies), and both are
cheap to fix. Nothing found here suggests the architecture needs re-plumbing;
it needs its documentation and packaging paths brought up to the standard
the code already meets.


## What this role would do first

Fix ARCH-02 (rewrite repository-layout.md's stale branch landscape + MCP/dep facts, plus the two sibling doc lines) — it is a docs-only ~30-line edit that CLAUDE.md actively routes every agent through, so it removes the highest per-reader misdirection risk per unit of effort; then land the ARCH-01 packaging fix before anyone builds a Docker image from this tree.

