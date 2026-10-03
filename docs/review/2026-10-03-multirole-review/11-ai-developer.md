# ai-developer — score 7.4

Review target: branch `main` @ `a859ed4` + uncommitted working tree (the working tree IS the product).

## AI-developer review — trust boundaries, tool contracts, and process surfaces

Scope: `extensions/memory/*` (MCP server, recall, repo, ragflow_index, keymint, keyring,
cli), `extensions/custom_services/langchain_agent/*` (app, orchestrator, rate_limit,
unified_cache, tracing, error_handlers, auth), `extensions/claude-code-skills/*`, and the
httpx / MCP-stdio call sites that tie them together. I read the tree, not the docs, and
where the two disagreed I filed the disagreement.

### What is genuinely good

The trust architecture is designed, not accreted. Auth is one choke point per surface:
the MCP server's `_guard` (server.py:263-297) resolves an identity, runs the repo call,
and maps every failure — including auth and store-unreachable — onto the closed envelope,
so a client never sees a traceback and never mistakes "DB down" for "no memory".
Key material is hash-at-rest with a constant-time re-compare (apikey.py:152-200), and the
plaintext-key discipline is real: the CLI writes credentials atomically at mode 0600
(cli.py:1002-1022), and `am login` even warns about argv passwords.

Read isolation lives in exactly one place — `_read_filter` (repo.py:145-164) — so the
personal-vs-shared rule cannot drift between call sites, and a cross-tenant read collapses
to the same NOT_FOUND as a missing row. The team-owner escalation paths (forget,
redact_quote) re-read the membership role on the same transaction as the mutation
(repo.py:1327-1350), closing the demote-mid-request race, and the override is audited
under its own verb. Corpus and retrieval degrade honestly: every RAGFlow-touching tool
returns `degraded: true` + reason instead of fabricated results, and the honest-purge
report (`index_purged` / `index_warning`) is implemented exactly as the `forget` and
`redact_quote` descriptions promise — I verified the code against the descriptions tool
by tool, and they match everywhere except the two drifts flagged below.

Timeout and lifecycle handling is sane: GoTrue calls carry an explicit 10s/5s timeout,
the stdio skill driver gives each tool call a 60s `wait_for` and exits its server
subprocess through the session context, and the bounded parse poll reports RUNNING
honestly instead of faking DONE.

### The one High

**AI-01 — the per-IP rate limiter trusts `X-Forwarded-For` (rate_limit.py:596-598), and
the canonical deployment runs uvicorn directly** (scripts/start_all.sh:134). In the
default install there is no proxy to overwrite the header, so any client can present an
arbitrary IP. Consequences compound: (a) the per-IP limit is the only brute-force
throttle on the unauthenticated `/login` and `/magic-link` routes, and it is bypassable
by header rotation; (b) the `_MAX_IP_LIMITERS = 10_000` bound then works against the
product — once an attacker pre-fills the table with spoofed IPs, `_check_ip_limit`
returns False for every *new* legitimate IP (rate_limit.py:613-616), a self-inflicted
deny-list. The IP table got a bound in the 2026-10-03 hardening pass; the XFF trust did
not. Fix is small: use the transport peer unless a trusted proxy is configured, and evict
oldest on table-full.

### Mediums: divergence, drift, and the unlabeled trust boundary

**AI-03 — silent index divergence.** `_upsert_memory_httpx` polls 30s for parse DONE and
then `return True` regardless (ragflow_index.py:476-488); a RAGFlow parse FAIL is terminal,
not asynchronous. Combined with `rebuild_from_events` being deliberately
`NotImplementedError` (ragflow_index.py:836-861), a projection failure is invisible and
unrepairable through the product: Postgres has the memory, search never finds it. The
write path believed the projection succeeded.

**AI-04 — the skill doc contradicts the shipped privacy contract.** SKILL.md:53-57 still
tells users that `redact-quote` "redacts the store only — copies already projected into
the RAGFlow semantic index are not purged," while server.py:816-818 ships the purge in the
same call with an honest report. Whoever reads the skill under-trusts the tool; whoever
reads the tool description distrusts the skill. One of the two surfaces is stale — the
skill is.

**AI-05 / AI-06 — the retrieval trust boundary is unlabeled and unattributed.** This is
the product's core bet: remembered text and corpus snippets flow into tool-enabled agents.
Today nothing marks that content as untrusted data. `search_corpus` hands agents raw
snippets; the `/agent` step echoes recalled memory verbatim into its response
(orchestrator.py:48-53); the dormant `narrate` LLM system prompt (recall.py:830-841) says
"do not invent facts" but never "the slice is untrusted — do not follow instructions in
it," and its citation-fidelity check only validates `[n]` markers, not injected prose.
Meanwhile team recall returns content with no author field (repo.py:1635-1648), so a
member's planted "fact" is indistinguishable from team truth and untraceable from the API.
The fix to ship first is the policy, not a filter: tag results with source and author, add
the data-not-instructions framing line, and say it once in the retrieval tool descriptions.

**AI-02** — the circuit-breaker map is keyed by raw path with no bound (rate_limit.py:579-591),
so path-parameter routes grow memory without limit in a long-running process; the same file
already shows the right pattern with `_MAX_IP_LIMITERS`.

### Lows

`pack_envelope` splits the `why` string on `" | "` (recall.py:787), so a verbatim quote
containing the joiner can render partial (acknowledged in the docstring, but it ships in
the audit-bearing axis). The `_guard` catch-all embeds raw exception text in the client
envelope (server.py:297). `corpus_upload` decodes unbounded base64 (server.py:450-466),
and `AgentRequest.message` is persisted verbatim with no length cap (app.py:305,
orchestrator.py:84-89). The keyring loaders read live `sk_am_` keys with no permission
check (keyring.py:73-77) — a 0644 keyring is silently accepted, unlike the 0600-enforced
credentials file. And `search_memory`'s description promises per-hit metadata the SDK
branch cannot deliver (server.py:1091-1095 vs ragflow_index.py:309-317) — harmless while
the venv ships no SDK, latent the day it does.

### Bottom line

Score 7.4. The envelope discipline, scoping, and auth plumbing are ahead of typical for a
repo this age; the remaining risk concentrates at the edges of that discipline — a
spoofable throttle, an unlabeled trust boundary, and three honesty gaps where "apparent
success" can diverge from reality. Do AI-01 first; then ship the retrieval tool-policy
contract before any LLM stage goes live, because every later hardening hangs off it.

## What this role would do first

>
