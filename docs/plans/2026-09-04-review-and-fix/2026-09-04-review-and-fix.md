# Review & Fix — harden and perfect the repo (2026-09-04)

**Status:** in_progress · **Branch:** `review-and-fix` · **Tracker:** [`2026-09-04-review-and-fix.track.yaml`](2026-09-04-review-and-fix.track.yaml)

## Trigger and authority

The 15-dimension multi-role review of this repo (mean 5.6/10) found excellent verified
engineering in the memory/auth wedge but a missing center (the orchestrator is design-only),
a broken front door (README quickstart not followable), and red gates
([`../../review/2026-09-04-codespace-review/README.md`](../../review/2026-09-04-codespace-review/README.md)).
The owner directed: "harden and perfect the repo," with deployment capability
(`~/Projects/setup-pigsty`, Apple container) available for validation. That directive is the
authority for this plan; individual review findings remain advisory evidence for scoping.

## Outcome (acceptance-dependent)

Review Criticals/Highs are resolved or explicitly re-scoped with evidence; the documented
front door is truthful; `ruff` + `pytest` are green on a fresh `pip install -e .[dev]`; the
stack is validated against the Pigsty Supabase deployment.

## Milestones

> Technical-lead brief: outcomes + acceptance evidence. The dev worker authors the concrete
> engineering detail per milestone in the Execution Log below before implementing.

### M1 — Truthful front door (docs & run scripts)

- **Outcome:** a fresh clone can follow the README to a running path — or the README states
  exactly what cannot run and why. `start_all.sh`/`stop_all.sh` do what they claim.
- **Covers:** README quickstart (currently dead-ends twice: nothing starts RAGFlow/MCP/:9222),
  `start_all.sh` (pip-installs from wrong dir, clobbers `OPENROUTER_API_KEY`, launches
  nonexistent `python -m langchain_agent`, health-grep can never match), `stop_all.sh`
  (over-broad `pkill`, tears down a compose file nothing starts), stale drift entries in
  `component-status.md` (items already fixed in code).
- **Acceptance evidence:** scripted fresh-clone walkthrough (clean checkout → README steps →
  observable running service or honest README limits); script `--help`/smoke behavior matches
  README prose; drift ledger re-verified item by item.

### M2 — Gates green (dependencies, lint, test wiring)

- **Outcome:** clean `pip install -e .[dev]` yields green `ruff check .` and green
  `pytest`, including the credential-endpoint tests.
- **Covers:** pin `mcp<2` (mcp 2.x removed `FastMCP` — memory server fails at import today),
  declare `requests` (both user CLIs import it undeclared), fix the 18 ruff errors on the
  committed tree, bring `test_provision_key.py` into `testpaths`/CI.
- **Acceptance evidence:** run in a fresh venv: install → `ruff check .` (0 errors) →
  `pytest` (all non-skipped pass; provision-key tests collected and run in CI job list).

### M3 — Error-path integrity

- **Outcome:** an unhandled exception in the agent app returns the closed error envelope; the
  catch-all handler never crashes.
- **Covers:** `error_handlers.py:202,233,377` import absent `langchain_agent.*` modules
  (verified empty-body 500 today); add a regression test for the catch-all.
- **Acceptance evidence:** new test fails before the fix (imports absent) and passes after;
  manual probe of an endpoint that raises returns the documented envelope.

### M4 — Identity unification decision

- **Outcome:** one documented identity model (or an explicit bridge contract) covering GoTrue
  JWT `sub` vs hashed `sk_am_` keys and `thread_id` vs `investigation_id` scoping.
- **Acceptance evidence:** decision record in this plan folder + the seam implemented and
  tested for whichever option is chosen.

### M5 — Secrets hygiene

- **Outcome:** no reachable secrets in git history; rotation done or ruled; history scan is
  CI-gated.
- **Covers:** 65 `--refs HEAD` findings (live OpenRouter key in 3 blobs, JWTs in a plan doc);
  plaintext HTTP + demo JWT secret on the Pigsty deployment.
- **Acceptance evidence:** `scan_secrets.py --refs HEAD` clean (or SECRETS.md ruling);
  rotation confirmation; CI job added. **Note:** history rewrite + rotation is destructive
  and owner-confirmable — execute only with explicit go-ahead recorded here.

### M6 — Minimal orchestrator slice (the missing center)

- **Outcome:** the smallest real agent behind `POST /agent` — enough to make "orchestrator
  owns memory" true in code: request → identity → memory recall/write via the existing
  `Scope`/repo seam → response. Not the full LangGraph roadmap.
- **Acceptance evidence:** end-to-end test: authenticated chat request persists and recalls a
  memory through the orchestrator path; `component-status.md` updated to 🟢 for the slice.

### M7 — Deployment validation

- **Outcome:** the stack is brought up against the Pigsty Supabase (via `setup-pigsty`,
  Apple container where useful) and the M1 walkthrough + memory wedge + A2A fleet are
  exercised live.
- **Acceptance evidence:** recorded run — services healthy, e2e smoke outputs, transcript or
  screenshots archived under `docs/usage/` or the changelog entry.

### Sequencing

M1–M3 are independent of each other and parallelizable (separate files, no shared state
beyond `pyproject.toml` in M2). M4 blocks M6. M5 is owner-gated and can proceed in parallel
once approved. M7 last — it validates the whole.

## Execution log

- [x] 2026-09-04 — Branch `review-and-fix` created off `main`.
- [x] 2026-09-04 — Repo organization initiated per clean-repo-org: `docs/index.md`,
  `docs/usage/`, `docs/changelogs/`, `docs/issues/`, `docs/HANDOFF.md`,
  `docs/practices/technical-lead-dev-worker-ops.md`; `CLAUDE.md`/`AGENTS.md` rewritten as
  thin routers (branch truth, ports, hold-out rules fixed); router check passes.
- [x] 2026-09-04 — Tracker initialized (`*.track.yaml` + history).
- [ ] M1 front door — dev-worker engineering detail pending.
- [ ] M2 gates green — dev-worker engineering detail pending.
- [ ] M3 error paths — dev-worker engineering detail pending.
- [ ] M4 identity decision.
- [ ] M5 secrets hygiene (owner-gated).
- [ ] M6 orchestrator slice.
- [ ] M7 deployment validation.

## Dev-worker engineering detail

(To be authored before each milestone's implementation, per the ops guide. M1–M3 detail is
next; this plan is the tracking record and will be updated in the same change sets as the
work.)
