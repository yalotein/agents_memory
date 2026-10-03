# fullstack — score 6.8

Review target: branch `main` @ `a859ed4` + uncommitted working tree (the working tree IS the product).

## Fullstack review — scripts, HTTP surface, CLI, compose, secrets, packaging

Scope: `scripts/*.py` + `scripts/*.sh`, the `:8009` app routes
(`extensions/custom_services/langchain_agent/app.py`), the `am` CLI
(`extensions/memory/cli.py`), `docker-compose.test.yml`, `secrets.env.example` +
`gen_secrets.sh` + `secrets.sh`, `pyproject.toml`/`setup.py`, and the README
quick start. Where docs and code disagreed, I trusted the tree and ran the
commands.

### What holds up

The single-secret-file model is real engineering, not sloganeering.
`gen_secrets.sh` fills only values that are still placeholders and never echoes
a secret (scripts/gen_secrets.sh:94-134); `secrets.sh` is source-safe — it
`return`s nonzero instead of `exit`ing your shell — and delegates the RAGFlow
render to a Python script that copies WHOLE base config sections because
RAGFlow's merge is shallow (scripts/render_ragflow_conf.py:7-22). The env-var
contract is consistent end-to-end: I cross-checked every `${VAR}` in compose
against `secrets.env.example` and the demo agent's resolver — zero missing
names. The `am` CLI fails closed with structured envelopes and stable exit
codes everywhere (cli.py:596-645), and `start_all.sh` verifies `/health` before
claiming success (scripts/start_all.sh:129-153).

### Findings (worst first)

**1. CI's compose hard gate fails on every push (High).** The 2026-10-03 lane-B
change correctly wired `POSTGRES_PASSWORD` from a generated
`A2A_FLEET_PG_PASSWORD` (docker-compose.test.yml:174, `:?`-required) but never
added a dummy for it in the CI job, which sets only the three A2A keys
(.github/workflows/ci.yml:155-158). I reproduced the failure with the exact CI
environment: `docker compose config` exits rc=15. Because the same commit
removed `continue-on-error` and made this job a hard gate, every push and PR is
red right now. Fix is one line.

**2. `stop_all.sh --with-ragflow` silently skips the compose teardown
(Medium).** Line 13 builds `REPO_ROOT` with
`git ... || cd ... && pwd`, which left-associates: inside a git repo the
substitution captures both the toplevel and a stray `pwd`, so `RAGFLOW_DIR`
becomes a two-line string and the `-f` test at line 80 never matches — the
script prints a garbled "not found, skipping compose down" and leaves the
compose stack up. Verified live; the fix already exists in the sibling script
(start_all.sh:21-24 does the if-form).

**3. The README quick start cannot run end-to-end (Medium).** Tier (a)
(README.md:140-147) never generates or loads secrets, yet `docker compose up`
hard-requires `A2A_*_KEY`. Tier (b) (README.md:154-176) migrates the schema but
never creates the `sk_am_` key that both the MCP server and CLI need, and its
CLI path — `am login` — POSTs to the :8009 orchestrator (cli.py:1058-1059),
which tier (b) never starts. Both dead-ends are one documented command away
from working.

**4. `supabase_login.py` breaks the repo's own credential conventions
(Medium).** Password via echoing `input()` (lines 207/221; the CLI uses getpass
and even warns about argv leakage) and a live bearer token written to
`~/.supabase_jwt` non-atomically with the default umask (lines 168-176), versus
the atomic 0600 write cli.py:1002-1023 demonstrates.

**5. No `.dockerignore` with a repo-root build context (Medium).** The fleet
Dockerfile needs ~30KB under `extensions/testing/demo_agent/`, but
`build.context: .` (docker-compose.test.yml:33) plus the absence of any
`.dockerignore` ships ~700MB — `ragflow/rag/res` alone is 638MB — to the daemon
on every README tier-(a) build and CI run.

**6-12 (Lows).** SECRETS.md never documents how to obtain an `sk_am_` key, and
the runbook's `AGENTS_MEMORY_DEMO_KEY` is created by nothing and read only by
the CLI, not the MCP server (server.py:260). The scripts-language issue claims
"all user-facing scripts English" while `stop_all.sh` and `supabase_login.py`
remain Chinese-only. Two docs still link the never-existing
`#mcp-quickstart-run-one-investigation` anchor. `config/test_agents.yaml`
points operators at removed `.env.a2a` files. The secrets placeholder warning
nags about a correctly-empty `MINERU_APISERVER` and omits `MINERU_API_TOKEN`.
`cli.py` (1747 lines, five responsibilities) has no recorded modularity issue
despite the repo rule. And `chat_with_agent.py` — the flagship demo client —
only speaks Supabase JWT, so the server's PRIMARY `sk_am_` path can't drive it.

### Score and bottom line

6.8/10. This surface is more coherent than most production repos I review: the
secrets model, env contract, and fail-closed CLI are genuinely good. But the
three things a first-time user does — push, `docker compose up`, and tear down —
are each broken by a different one-line drift between files that are each
individually careful. Fixing the CI dummy variable takes minutes and unblocks
every other change; the README and `stop_all.sh` fixes are the same afternoon.
None of it is architectural, all of it is user-visible, and the evidence for
every claim above is reproducible from the working tree.


## What this role would do first

Add the one-line A2A_FLEET_PG_PASSWORD dummy to .github/workflows/ci.yml's compose job and re-run it — verified failing with the exact CI environment, blocking every push and PR through a gate that 2026-10-03 intentionally made hard.
