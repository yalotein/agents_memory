# user — score 6.5

Review target: branch `main` @ `a859ed4` + uncommitted working tree (the working tree IS the product).

# Review — user / first-three-minutes (role: user)

**Verdict first:** the documentation is more honest than most shipping
products — and the flagship path still dead-ends at minute three for anyone
who is not the maintainer. Score: **6.5/10**.

## What the first three minutes look like today

Minute 0 is genuinely good. `README.md:121-190` presents three honest tiers,
says tier (c) is **not** runnable in this snapshot, and the tier (a) A2A
fleet block (`README.md:140-147`) is copy-paste complete: clone, install,
compose, run the suite, tear down. Tier (b) — the memory/provenance wedge,
the product's differentiator and the block marked "fully runnable ⭐" —
starts equally well: `pip install -e .[dev]`, `./scripts/gen_secrets.sh`,
edit `secrets.env`, `python -m extensions.memory.migrate`. `SECRETS.md` is a
model of its kind: one file, one entry point, a render step explained by a
consumer table, and a candid known-exposure section.

Minute three is where it breaks: **there is no documented way to get a key.**

- `README.md:176` says to use the CLI "(`am login` once, then
  `am investigations` / `am recall`)". But `am login` POSTs to the
  orchestrator at `:8009` (`extensions/memory/cli.py:1059`), and tier (b)
  never starts the orchestrator — tier (c), the one that does, is the tier
  declared not runnable. It also brokers GoTrue against the *hosted*
  Supabase configured in `secrets.env`; a fresh self-hoster has no account
  there. I ran it: with nothing on `:8009` the CLI returns
  `INTERNAL_ERROR "unexpected memory error: ConnectError: [Errno 61] Connection refused"`
  (`cli.py:619-624`) — the wrong code, no remediation, a leaked exception
  name (finding USER-03).
- The command that actually works for a Postgres-only user —
  `am keys mint --local --identity <name>` — exists, is tested, and is even
  called "the documented bootstrap" in `docs/plans/2026-09-29-real-user-scenario-acceptance.md:12`…
  but it appears **nowhere** in the README, the analyst runbook, the usage
  index, or the skill's Setup section. You can only find it via `am --help`
  or by reading `cli.py`.
- The runbook's fallback is worse: `RUNBOOK_ANALYST_DOGFOOD.md:21-22`
  requires `AGENTS_MEMORY_DEMO_KEY`, calls it "a seeded `sk_am_…` API key",
  and says "To mint another, see the README". Nothing seeds it —
  `gen_secrets.sh:118-134` generates A2A keys and store passwords only;
  `secrets.env.example:216-221` (the file `gen_secrets.sh` copies from) does
  not even contain the variable. And the README contains no minting
  instructions at all. The doc pair disagrees with the code, which is a
  finding by this review's own rules.
- The same phantom key breaks the runbook's self-check:
  `scripts/ci/smoke_live_stdio.py:1095-1097` exits with
  "AGENTS_MEMORY_DEMO_KEY not set in env (source secrets.env)" — advice that
  cannot work, because sourcing `secrets.env` cannot produce a key nothing
  generates (USER-02).

Smaller first-run friction, verified live:

- **Migrate step (USER-04).** `python -m extensions.memory.migrate` with the
  DSN unset raises an uncaught `RuntimeError` traceback (`migrate.py:63` →
  `_dsn.py:61`); with the shipped `CHANGEME` placeholder it will be a raw
  sqlalchemy connect traceback instead. This is the quick start's step 3.
- **Wrong prerequisite hint (README.md:157).** Tier (b)'s edit comment lists
  "SUPABASE_URL / SUPABASE_ANON_KEY / DSN" — the two Supabase vars are
  irrelevant to the wedge (the skill itself says "Plain PostgreSQL only —
  no Supabase, no JWT", `SKILL.md:24`), and the required
  `AGENTS_MEMORY_MIGRATE_DSN` is never named.
- **Language regression (USER-05).** `scripts/supabase_login.py` — the login
  front door — is entirely Chinese: docstring (`:3`), menu (`:199-203`),
  errors (`:44-47`). The 2026-10-03 closure changelog (`Lane A`) claims
  "all user-facing scripts translated to English". One script was missed.
- **Token file permissions (USER-06).** The same script writes
  `~/.supabase_jwt` with a plain `open()` (`:168`) while both sibling
  credential writers use 0600 atomic writes (`cli.py:1009-1022`,
  `chat_with_agent.py:72-82`). A ~1h bearer token lands umask-readable.
- **Broken anchor (USER-07).** The analyst runbook's link to
  `../README.md#mcp-quickstart-run-one-investigation` (`:9`) targets a
  heading that does not exist.
- **REPL crash (USER-08).** `interactive_test.py:286` logs
  `Agent list failed for {aid}` where `aid` is bound only inside the loop
  below — `/agents <id>` against a down agent kills the demo client with
  NameError.

## What is genuinely strong

The failure *envelopes* are excellent where they exist: `am investigations`
with no key returns a clean `UNAUTHORIZED`/`{"reason": "missing"}` with exit
code 2 (verified). `interactive_test.py:542-554` fails fast with an
actionable fix for missing fleet keys. `am login` warns that `--password`
leaks via shell history and prefers getpass (`cli.py:1041-1052`). The MCP
server names its credential source on stderr without ever touching the stdio
framing or printing key material (`server.py:1373-1388`). The skill's
verb-selection guide and honest-degraded-envelope contract
(`SKILL.md:28-78`) are the best user-facing writing in the tree. And the
docs layer's discipline — usage index with audiences, a component-status
matrix, a real doc map — means these fixes land in a maintainable place.

## The first three minutes, rewritten

## What this role would do first

>
