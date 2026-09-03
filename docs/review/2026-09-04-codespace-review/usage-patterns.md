# Usage Patterns — Experienced Developer + User Perspective

**Verdict.** As a daily driver, CodeSpace (`agents_memory`) today is two genuinely usable
products wearing one repo's clothes: a **memory wedge** that is excellent (`am` CLI +
memory MCP server + one-tap login, real and tested end-to-end) and an **A2A demo fleet**
that works today (compose + REPL + scripted suite), glued to a **single-agent RAG path
whose own launcher script and README quickstart are broken or misleading**. The secrets
management story is best-in-class for a repo this size, and the docs are unusually honest
about drift — but honesty in `component-status.md` does not compensate for the fact that
the *primary* entry point a new user follows (README quickstart step 3) fails on a clean
machine. The `scripts/` directory has also become a junk drawer where five demo-video
one-offs with hardcoded credentials and another machine's absolute paths sit next to the
real operational CLIs. Usage patterns are an accumulation of three eras (RAGFlow-agent
era, A2A demo era, memory-first era) rather than one coherent surface.
**Overall score: 5/10** — real, working flows exist and are pleasant; the front door is
broken and the surface is fragmented.

## Strengths

- **Secrets management is the best thing here.** One git-ignored `secrets.env`
  (`secrets.env.example:1-29`), a generator that only fills placeholders and never
  clobbers or echoes values (`scripts/gen_secrets.sh:81-99`), a sourceable loader that
  exports everything, renders RAGFlow's YAML conf, and warns by *name* which vars are
  still placeholders (`scripts/secrets.sh:45-114`), plus a scanner
  (`scripts/security/scan_secrets.py`) and `.gitignore` coverage for `secrets.env` and
  its backup. A new developer can reason about every secret from one file.
- **The memory-wedge user surface is real and polished.** `am` is a proper console
  script (`pyproject.toml:35-36`) with `login` / `logout` / `keys list|revoke` /
  `investigations` / `recall`, atomic 0600 credential writes
  (`extensions/memory/cli.py:322-343`), structured JSON error envelopes, and
  differentiated exit codes (`cli.py:29-33`). `verify_supabase.sh` is a genuinely
  well-engineered one-command smoke test: reads keys from their source files, runs a
  negative verify, and self-creates a disposable user with trap-guaranteed cleanup
  (`scripts/verify_supabase.sh:52-158`).
- **The A2A demo path is fully runnable today** and the REPL is decent:
  `docker-compose.test.yml` pins images, fails fast with a helpful message when
  `A2A_*_KEY` is unset (`docker-compose.test.yml:41`), and `interactive_test.py` offers
  `/agents /skills /switch /trace /save /load` with session persistence.
- **Docs are honest about their own lies.** `QUICK_START.md` carries a "superseded"
  banner; `component-status.md` maintains an explicit drift list; `testing-and-development.md`
  adds reality checks under every command block. The "keep docs true" rule in
  `AGENTS.md` is visibly practiced.
- **gstack team workflow is documented concretely** (command translation table, install
  source, subagent prompt boilerplate) in both `CLAUDE.md:99-140` and `AGENTS.md`, so an
  AI-assisted developer has an actual on-ramp rather than a mention.

## Findings

### Critical

1. **README quickstart step 3 does not work as written — the primary user entry point
   fails.** README tells the user to run `bash scripts/start_all.sh` and presents it as
   starting "RAGFlow(9380) + MCP(9382) + orchestrator(8009)" (`README.md`, "Three steps").
   In reality `start_all.sh` only *precondition-checks* 9380/9382 and `exit 1`s if they
   are down (`scripts/start_all.sh:83-110`) — it never starts them — and the quickstart's
   prerequisites mention only Docker, not a running RAGFlow stack, not
   `pip install -e .` (which step 3's `python -m extensions.memory.migrate` needs for
   its `sqlalchemy`/`psycopg` imports). A newcomer following the README on a clean machine
   fails at step 3 with no on-ramp. The README's own architecture mermaid compounds this
   by labeling the memory MCP as ":9382" (`README.md`, "How it works") — 9382 is
   RAGFlow's MCP; the memory MCP is stdio-only and has no port.

### High

2. **`start_all.sh` is internally broken as a launcher.** Four separate defects:
   (a) it runs `pip install -e . -q` from `AGENT_DIR` (`scripts/start_all.sh:115-126`),
   but `extensions/custom_services/langchain_agent/` contains **no** `pyproject.toml` or
   `setup.py`, so under `set -e` the script aborts exactly when dependencies are missing;
   (b) it launches `python -m langchain_agent` (`start_all.sh:134`) — an undocumented
   PYTHONPATH-shim invocation, not the canonical `python -m
   extensions.custom_services.langchain_agent` that `component-status.md:28` and the
   `__main__.py` docstring advertise; (c) it unconditionally clobbers a user-supplied
   `OPENROUTER_API_KEY` with the literal placeholder (`start_all.sh:53`, no `:-` guard,
   unlike line 43); (d) it defaults `SUPABASE_URL` to `http://127.0.0.1:8000`
   (`start_all.sh:43`), contradicting the external Pigsty stack that is the repo's stated
   architecture — a silent wrong-backend default when `secrets.env` is absent.

3. **`requests` is an undeclared dependency of the two primary user CLIs.**
   `scripts/chat_with_agent.py:14` and `scripts/supabase_login.py:26` both `import
   requests`, but neither `pyproject.toml:25-33` `[project.dependencies]` nor
   `[project.optional-dependencies].dev` includes it (httpx is the declared HTTP client).
   In a fresh `pip install -e .[dev]` virtualenv — the documented dev setup
   (`CLAUDE.md:66-69`) — both scripts die with `ModuleNotFoundError: No module named
   'requests'`. They only work because the conda `ragflow` environment happens to have it.

### Medium

4. **Two parallel, undocumented credential systems for the same human.** Path A:
   `supabase_login.py` mints a Supabase user JWT into `~/.supabase_jwt`
   (`scripts/supabase_login.py:32-33,165-175`), consumed by `chat_with_agent.py`
   (`scripts/chat_with_agent.py:20-25`) — which talks to `POST /agent`, whose agent body
   is a **placeholder** (`component-status.md:27`). Path B: `am login` mints an `sk_am_`
   key into `~/.config/agents_memory/credentials.json` (`extensions/memory/cli.py:425-441`)
   — which powers the memory MCP, the **real, pilot-ready** path (`component-status.md:39`).
   Nothing in README, SECRETS.md, or the CLI help explains which path a user should take
   when; the flashier-looking path (chat with the agent) is the dead one.

5. **Demo-media one-offs with hardcoded credentials and foreign paths live in the
   operational scripts directory.** `scripts/burn_cursor.py:14`,
   `scripts/capture_screenshots.py:11-12`, `scripts/record_demo_video.py:10-16`,
   `scripts/record_hybrid.py:7-13`, and `scripts/record_one_take.sh:6` hardcode
   another machine's paths; **five scripts** hardcode `EMAIL, PASSWORD =
   "demo@agents-memory.dev", "Demo123456"`. They cannot run on this machine, they pollute
   tab-completion and discoverability next to real entry points, and they normalize
   credential-in-source for anyone copy-pasting from them. (Also: Playwright/PIL/ffmpeg
   are undeclared deps, same class as Finding 3.)

6. **`config/test_agents.yaml`'s `acl` block is dead configuration.** The `acl:` section
   (`config/test_agents.yaml:50-62`) specifies who may call whom, but the demo server only
   prefix-checks `sk_a2a_` (`component-status.md:65`, drift item 5) — the ACL is never
   enforced, and the per-agent `api_key` fields are likewise decorative (real keys come
   from `A2A_*_KEY` env at `docker-compose.test.yml:41`). Configuration that silently does
   nothing trains operators to trust the wrong knobs.

7. **`interactive_test.py` silently ships with placeholder keys.** The REPL defaults to
   `sk_a2a_agent_alpha_CHANGEME` etc. (`scripts/interactive_test.py:52-56`) instead of
   reading `secrets.env` (which the compose stack already consumes) or failing fast with
   a "run gen_secrets.sh" message; every A2A call 401s until the user reverse-engineers
   the `A2A_*_KEY` env contract. Related: its `test_sessions/` save directory
   (`interactive_test.py:81`) is **not** git-ignored.

### Low

8. **Doc drift goes both ways.** `CLAUDE.md:36` claims the repo lives at
   `/home/frankji/Projects/Yalotein/agents_memory` — it does not (this checkout is under
   `/Users/frankji/...`; CLAUDE.md repeats the machine-path sin it warns about).
   Conversely, `AGENTS.md` and `component-status.md:51` still call `stop_all.sh`
   "hardcoded", but it now derives `REPO_ROOT` like its sibling (`scripts/stop_all.sh:5`).
   Stale warnings cost credibility the same way stale commands do.
9. **Test fleet uses hardcoded `postgres:postgres`** (`docker-compose.test.yml:163-164`).
   Acceptable for a throwaway test network, but worth generating into `secrets.env` like
   everything else for consistency with the repo's own single-source-of-truth rule.
10. **The gstack block is duplicated verbatim across `CLAUDE.md` and `AGENTS.md`** (~40
    lines that must be hand-kept in sync; AGENTS.md says "mirrors CLAUDE.md"). No CI or
    lint checks the sync. Minor, but it is exactly the kind of duplicated usage
    documentation that rots.

## Recommendations

Prioritized, actionable:

1. **Fix the README quickstart before anything else** (Critical): either teach
   `start_all.sh` to actually bring up RAGFlow + MCP (even via the vendored
   `docker/launch_backend_service.sh` + `mcp/server/server.py` commands it already prints
   on failure), or rewrite step 3 to document the manual bring-up honestly; add the
   missing `pip install -e .` step; correct the mermaid's memory-MCP port label to stdio.
2. **Rewrite `start_all.sh`'s launch sequence** (High): launch
   `python -m extensions.custom_services.langchain_agent` from the repo root after
   ensuring the repo is pip-installed (run `pip install -e .` from `REPO_ROOT`, not from
   `AGENT_DIR`); guard `OPENROUTER_API_KEY` with `${VAR:-...}`; remove the
   `http://127.0.0.1:8000` Supabase default and fail loudly if `SUPABASE_URL` is unset.
3. **Declare what you import** (High): either add `requests` to `pyproject.toml` or —
   better — port `chat_with_agent.py` / `supabase_login.py` to `httpx`, which is already
   a core dependency, leaving one HTTP client in the tree. Do the same sweep for
   Playwright/PIL/ffmpeg if the media scripts stay.
4. **Make the `sk_am_` path the primary user flow and demote or repair the JWT chat
   path** (Medium): let `chat_with_agent.py` accept `AGENTS_MEMORY_API_KEY` /
   `credentials.json` (it is already the *real* backend), and add one paragraph to README
   + SECRETS.md explaining the two auth systems and when each applies. If `/agent` stays
   a placeholder, say so in the script's banner instead of burying it in a comment.
5. **Quarantine the media scripts** (Medium): move `burn_cursor.py`, `capture_screenshots.py`,
   `record_*.py`, `record_one_take.sh`, `seed_demo_data.py`, `ragflow_page_api.py` into
   `scripts/media/` (or a repo-external tooling dir), parameterize output paths via env,
   and move the demo credentials to `secrets.env`. Add `test_sessions/` to `.gitignore`.
6. **Make `interactive_test.py` fail fast** (Low): read keys from the environment as it
   does, but detect the `CHANGEME` defaults and print "run ./scripts/gen_secrets.sh and
   export A2A_*_KEY" instead of attempting doomed calls.
7. **Implement or delete the A2A `acl` block** (Low): a config file with an unenforced
   security section is worse than no section.
8. **Sweep the low-grade doc drift** (Low): fix the repo path in `CLAUDE.md:36`; update
   the `stop_all.sh` note in `AGENTS.md` / `component-status.md`; consider a CI check that
   `CLAUDE.md` and `AGENTS.md` gstack sections match.

## Summary

- The **memory wedge (`am` CLI + stdio MCP) and the A2A demo fleet are real and usable
  today**; the secrets toolchain (`gen_secrets.sh` / `secrets.sh` / scanner) is genuinely
  excellent and the single best usage-pattern in the repo.
- The **primary entry point is broken**: README quickstart step 3 claims `start_all.sh`
  starts the whole stack, but the script only precondition-checks RAGFlow/MCP and exits;
  it also `pip install -e .`s from a directory with no `pyproject.toml` and clobbers
  `OPENROUTER_API_KEY`. Score 5/10.
- Top findings: **Critical** — README quickstart fails on a clean machine; **High** —
  `start_all.sh` launcher is internally broken; **High** — `requests` is an undeclared
  dependency of the two main user CLIs.
- Usage is **three eras accumulated, not one designed surface**: JWT chat path (dead
  agent body) vs `sk_am_` memory path (real) vs A2A demo path, with no doc saying which
  to use when; `scripts/` mixes operational CLIs with foreign-path demo-video one-offs
  carrying hardcoded credentials.
- The docs' honesty culture (`component-status.md` drift list, superseded banners) is a
  real asset — but it currently documents breakage faster than it fixes it; the next
  usage-milestone should be making the front door true, then deleting the warnings.
