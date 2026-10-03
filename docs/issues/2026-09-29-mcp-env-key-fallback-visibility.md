# Memory MCP server silently applies the env API key — name the source at startup

## Status: RESOLVED 2026-10-03 (lane of docs/plans/2026-10-03-review-lows-closure.md)

`main()` (extensions/memory/server.py) now prints exactly one startup line naming
the credential source — `credential source: AGENTS_MEMORY_API_KEY env` or
`credential source: no env key — per-call arguments only` — to **stderr** only
(stdout would corrupt the MCP stdio JSON-RPC stream). The line never contains
key material. Evidence: 3 new tests in extensions/memory/test_server_keyring.py
(env set / env unset / explicitly empty) asserting the source line, no key bytes,
and empty stdout — red-first, now green; full module suite 547 passed.
Live check: a real-subprocess stdio probe (SDK client, both env modes) completes
the MCP initialize + tools/list handshake with all 20 tools while the new stderr
line is emitted — stdout framing is intact. The full
`scripts/ci/smoke_live_stdio.py` could not run here: this machine's
`secrets.env` has no `AGENTS_MEMORY_DEMO_KEY` (minting one against the shared
dev DB is an operator action, out of lane scope). Note: an explicitly empty
`AGENTS_MEMORY_API_KEY=` already disables the fallback behaviorally
(`os.environ.get` returns `''`, which is falsy — the same rule `_presented_key`
applies), so it lands on the no-env line; no behavior change was needed and the
empty-string case is pinned by test.

**Recorded:** 2026-09-29 · **Source:** LOW finding in the
[2026-09-04 CodeSpace review](../review/2026-09-04-codespace-review/README.md) —
[security #8](../review/2026-09-04-codespace-review/security.md).

## What is wrong

The memory MCP server resolves the caller credential as explicit `api_key` argument >
key-ring alias > `AGENTS_MEMORY_API_KEY` env fallback (`extensions/memory/server.py`, the
`_resolve_key` path behind `_guard`). The env fallback is documented in the module
docstring but **silent at runtime**: a key exported in the shell profile authenticates
sessions the user did not intend, and nothing in the server output says which source won.
Verified 2026-09-29: the module has no logger/startup line at all.

## Risk

Low — on stdio the transport is the trust boundary; the exposure is a shared shell profile
key silently authorizing an MCP session.

## Bounded fix prompt

Log one startup line naming the active credential source (`AGENTS_MEMORY_API_KEY env`,
`key-ring alias <name>`, or `no env key — per-call arguments only`), and ideally support
`AGENTS_MEMORY_API_KEY=` (empty) as an explicit way to disable the fallback. Keep the line
free of any key material.

## Acceptance checks

- Booting the server with the env key set prints a source line containing `env` and no
  key bytes; booting without it prints the no-env-key line.
- Existing stdio smoke (`scripts/ci/smoke_live_stdio.py`) still passes.
