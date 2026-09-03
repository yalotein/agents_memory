# User Logic — End-User Perspective

**Verdict.** As a product a person can actually use, `agents_memory` currently ships
exactly one coherent end-to-end user journey — the analyst driving the memory/provenance
MCP server from an AI client (`extensions/memory/`), optionally wrapped by the `am` CLI —
and that journey is genuinely well built (honest tool ordering, closed error envelopes,
key-based auth, a written runbook, a live stdio smoke test). Everything else a visitor
would expect from the README — the web UI at :9222, "chat assistants with memory",
the three-step quick start, the demo video's sign-in→chat flow — is either not started
by anything in the repo, is vendored RAGFlow functionality that requires infrastructure
no script provisions, or terminates in an intentional echo placeholder. The README
sells a memory-augmented RAG product; the reachable product is a memory wedge plus an
auth/key-management seam whose agent brain is absent. **Score: 4/10** — excellent
foundations and unusually honest failure modes, but the headline user flows are broken
or unreachable as documented.

## Strengths

- **The memory-wedge journey is real and complete.** `extensions/memory/server.py:218`
  registers 14 tools with memory verbs first and the single `search_corpus` (an honestly
  labeled mock) last; the runbook (`docs/RUNBOOK_ANALYST_DOGFOOD.md`) walks an analyst
  through one investigation end to end, including expected recall output and
  correctness invariants; `scripts/ci/smoke_live_stdio.py` proves cross-process
  persistence with a runnable check. This is the only place where "read this doc, do
  these steps, get the promised result" actually holds.
- **Failures are designed, not accidental.** Every MCP tool routes through `_guard`
  (`extensions/memory/server.py:161`) and returns a closed envelope (`UNAUTHORIZED`,
  `NOT_FOUND`, `MEMORY_STORE_UNAVAILABLE`) — a user never sees a traceback or a silent
  empty result. The CLI maps these to distinct exit codes
  (`extensions/memory/cli.py:29-32`). `chat_with_agent.py:95-97` turns a 401 into a
  "re-run `supabase_login.py`" instruction. This is rare discipline and pays off
  directly in user trust.
- **The unreachable agent is honest about being unreachable.** `_run_agent`
  (`extensions/custom_services/langchain_agent/app.py:126-148`) returns a structured
  `{status: "accepted", note: "agent core not wired in this checkout", echo}` instead of
  fabricating an answer, and the chat client handles that shape gracefully
  (`scripts/chat_with_agent.py:88-94`). A placeholder that admits it is a placeholder is
  the right failure mode — it just shouldn't be the *destination* of a user journey.
- **Auth/key UX has real thought in it.** `am login` (`extensions/memory/cli.py:356`)
  goes from password prompt to provisioned `sk_am_` key to a ready-to-paste MCP config in
  one step, with atomic 0600 credential writes (`cli.py:322-343`), a loud warning on
  `--password` (`cli.py:366-370`), and a logout that revokes the server-side key.
- **The MCP tool *descriptions* are the product spec.** `record_finding` /
  `record_ruled_out` / `record_claim_provenance` descriptions
  (`server.py:294-408`) instruct the calling agent to *propose* captures proactively —
  the low-friction-capture UX bet is encoded where it actually executes (in the tool
  contract an LLM reads), not just in a design doc.

## Findings

### Critical

**C1. The README quick start cannot be followed to a working product.**
`README.md:143-148` says: run `gen_secrets.sh`, run `python -m extensions.memory.migrate`,
run `bash scripts/start_all.sh`, then "Open **http://localhost:9222** — register an account
and create your first knowledge base." Every step after the first has a gap:

- The comment on `README.md:145` claims `start_all.sh` starts "RAGFlow(9380) + MCP(9382) +
  orchestrator(8009)" — in reality `scripts/start_all.sh:83-110` *precondition-checks*
  RAGFlow and MCP and `exit 1`s if they are down (this is documented as drift #3 in
  `docs/architecture/component-status.md:58-60`, but the README was never fixed). Nothing
  in the repo starts RAGFlow's full infrastructure (ES/infinity, Redis, MySQL-or-Postgres
  doc store), so the precondition check fails on a fresh clone.
- **Nothing starts port 9222.** The Vue frontend is design-only
  (`component-status.md:26`); what exists is vendored RAGFlow's React source at
  `ragflow/web/`, which needs a manual Node 20 `npm install && npm run dev` with
  non-obvious requirements (see the aside at `README.md:168-170` referencing
  `docs/plans/2026-08-26-bring-up-backend-for-web.md`). No script, compose file, or
  documented command in the quick start launches it. Step 3's promised destination does
  not exist.
- The demo video (`README.md:17-19`) and screenshots (`README.md:46-51`) show the full
  RAGFlow UI (sign in → home → cited chat). A new user following the README will never
  reach that screen.

Net: the primary acquisition flow — README → running product — is broken at its final
and most important step, and the README's own text misrepresents what its script does.

### High

**H1. The headline "chat assistants with memory" journey does not exist for any user.**
The README's core promise is "💬 Chat assistants with memory — every answer carries
citations" (`README.md:41`) and the feature list repeats it (`README.md:88-92`). Tracing
the actual flows: chat via the RAGFlow vendored API/UI (`ragflow/api`, port 9380/9222)
has **no path** into `agents_memory` memory — no code wires the RAGFlow chat endpoints to
the orchestrator or the memory MCP. Chat via the repo's own script,
`scripts/chat_with_agent.py:69-74`, calls `POST /agent`, which authenticates and returns
the echo placeholder (`app.py:141-148`) because the LangGraph orchestrator is absent
(`component-status.md:27`). So for an end user of a chatbot — the audience the README's
positioning table (`README.md:61-72`) compares against Mem0/Zep/Letta — the
differentiating feature is zero percent reachable: they get either vanilla RAGFlow chat
(no memory) or a terminal echo (no answer at all). Memory is only reachable by a
*developer/analyst operating an AI coding client*, which is a different and much narrower
persona than the README markets to.

**H2. Two parallel, unreconciled identity flows confuse the "who am I" story.**
There are two full auth UX stacks with different credentials, different storage, and no
doc saying which to use when:

- The **Supabase-JWT path**: `scripts/supabase_login.py` → `~/.supabase_jwt` +
  `~/.supabase_refresh` → `scripts/chat_with_agent.py` → `POST /agent` (Bearer) → echo
  dead-end. Provisioning is *always* `provisioned=False`
  (`component-status.md:37`), so `/tenant` tells the user they aren't provisioned.
- The **`sk_am_` key path**: `am login` (or `POST /login` + `/provision-key`) →
  `~/.config/agents_memory/credentials.json` (0600) → MCP tools / `am recall`. This is
  the path that actually works.

A user who logs in via `supabase_login.py` (prominently documented in
`scripts/chat_with_agent.py:2-8`) gets a valid token that unlocks only the placeholder
endpoint; the runbook then expects a *different* credential (`AGENTS_MEMORY_DEMO_KEY`,
`docs/RUNBOOK_ANALYST_DOGFOOD.md:19-22`). Worse, the two files have different security
postures: the JWT file is written with default umask (`scripts/supabase_login.py:167-168`)
while the CLI credential file is explicitly 0600 (`cli.py:329-342`) — an inconsistent
signal about which credential matters.

### Medium

**M1. `start_all.sh` "already running" health check can never match.**
`scripts/start_all.sh:129` greps the `/health` response for `'"ok": true'`, but the app
returns `{"status": "ok", "service": "langchain-agent"}`
(`extensions/custom_services/langchain_agent/app.py:232`). The check always fails, so a
re-run spawns a second agent process (or silently no-ops on bind failure, leaving the
user unsure which state they're in).

**M2. Broken internal navigation from the docs hub.**
`docs/plans/QUICK_START.md:10` links to `README.md#mcp-quickstart-run-one-investigation`,
an anchor that does not exist in the current README (the section is titled "Using the
memory MCP from Claude Code / Cursor", `README.md:172`). The superseded-notice page — the
place a confused user lands when they find the stale script docs — points into a 404
fragment. Relatedly, the runbook's `tools/list` invariant
(`docs/RUNBOOK_ANALYST_DOGFOOD.md:42-48`) lists 8 tools while the server now registers 14
(`server.py:218-233`, the general-memory verbs were added later); minor, but it erodes
trust in the runbook's exact-output promises.

**M3. `ragflow/chat_demo/index.html` is a broken, hardcoded demo artifact.**
`ragflow/chat_demo/index.html:1` embeds an iframe pointing at
`http://localhost:9222/next-chats/widget?shared_id=9dcfc686...&auth=U4MDU3...` — a
machine-specific shared chat ID and auth token captured from some developer's session.
Any user who opens this demo on their own machine gets a dead widget; worse, it models
shipping a captured auth token in a static file (the exact anti-pattern the repo
elsewhere works to eliminate — cf. drift #7, `component-status.md:69-75`).

### Low

**L1. `chat_with_agent.py` sessions don't persist or resume.** A fresh random UUID is
minted per launch (`scripts/chat_with_agent.py:47`) with no way to pass or recover a
prior `session_id`, so even after the orchestrator lands, the terminal journey will
amnesiacally contradict the platform's entire reason to exist. There is also no
`list_my_memory`-style discovery at this layer.

**L2. `am login --host` provisions twice and revokes once.** `_cmd_login`
(`extensions/memory/cli.py:387-423`) calls `/provision-key` a second time just to attach
the host label, then revokes the first key — two INSERTs, a DELETE, and a warning-prone
cleanup path, when the first call could have included the label from the start.

**L3. Language and audience mismatch in the CLI scripts.** `chat_with_agent.py`,
`interactive_test.py`, and `start_all.sh` are Chinese-only in their prompts and output,
while the README, runbook, and memory tooling are English. The multi-agent
`interactive_test.py` is also a developer/test harness (it drives the docker-compose test
fleet), not an end-user surface — fine, but it sits in `scripts/` alongside user-facing
tools with no distinction.

## Recommendations

1. **Fix the README quick start before anything else (C1).** Either (a) add a
   `docker-compose.yml`/script that genuinely brings up RAGFlow + its infra + MCP +
   orchestrator + the `ragflow/web` dev server on 9222, or (b) rewrite the quick start to
   match the memory-first reality: gen_secrets → migrate → `am login` → point an MCP
   client at `python -m extensions.memory` → run one investigation (the runbook flow).
   Today the docs *inside* `docs/` tell the truth while the docs *on the storefront*
   don't. Remove or clearly caption the demo video/screenshots if their flow isn't
   reproducible from the README.
2. **Pick one front-door identity and make the other a deprecated fallback (H2).**
   The `sk_am_` key path is the one that works; demote the Supabase-JWT chat path
   (or gate `chat_with_agent.py` behind a clear "agent core not landed yet" banner), set
   0600 on `~/.supabase_jwt`, and reconcile `supabase_login.py` with `am login` so there
   is one login ritual. When `/agent` starts doing real work, make it accept the same
   `sk_am_` key it provisions.
3. **Bridge memory into *some* chat surface as soon as the orchestrator lands (H1).**
   The minimum coherent product is one chat endpoint whose answers are informed by
   `recall_investigation`. Until then, consider scoping the README's claims to the
   analyst/MCP persona so the marketing/docs gap doesn't keep widening.
4. **Fix the small sharp edges (M1, M2, M3, L1, L2).** Correct the `/health` grep in
   `start_all.sh` (or have `/health` emit `"ok": true`); add the missing README anchor;
   refresh the runbook tool list to the 14-tool reality; delete or de-tokenize
   `ragflow/chat_demo/index.html`; let `chat_with_agent.py` accept `--session-id` and
   persist the last one; pass `host`/`label` on the first `/provision-key` call.

## Summary

- **One real user journey exists and it's good**: the memory/provenance MCP wedge (plus
  `am` CLI) is coherent, honest, well-documented by the runbook, and has a runnable
  smoke test — this is the model the rest of the product should copy.
- **The README quick start is broken at its final step**: nothing in the repo starts the
  :9222 web UI it sends the user to, `start_all.sh` doesn't do what its comment claims,
  and the demo video/screenshots depict an unreachable flow (Critical).
- **The flagship promise — "chat assistants with memory" — has no working path**: the
  orchestrator is absent, `/agent` echoes, and vendored RAGFlow chat is disconnected
  from agents_memory memory (High).
- **Two unreconciled auth flows** (`~/.supabase_jwt`+JWT vs `credentials.json`+`sk_am_`)
  send users down a dead-end path with weaker file permissions than the path that works
  (High).
- **Failure-mode design is a genuine strength** — closed error envelopes, honest
  placeholders, labeled mocks — but right now users encounter those well-designed
  failures far more often than success.
