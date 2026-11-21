# Acceptance runs fail on embedding-provider latency from the dev host

- **Recorded:** 2026-11-21 (0.3.0 release exit of the
  [release rescue](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md))
- **Status:** open, low. Test-environment reliability, not a product defect.
- **Evidence:** the `### 0.3.0` block of the
  [release gate record](../plans/2026-11-17-github-refresh.md#030) and
  [release 0.3.0](../changelogs/2026-11-20-release-0.3.0.md#release-exit-2026-11-21).

## What is wrong

On the dev host, calls to the embedding provider (DashScope) go through a local TUN proxy. They are
intermittently very slow: one embedding call took 75-155 s instead of about 1 s, a TLS read was
dropped (`SSLEOFError`), or RAGFlow's 10 s provider-key check (`LLM_TIMEOUT_SECONDS`, default 10)
timed out while a new workspace tenant was being created. The release exit ran 25 full
`run.sh --fleet up --require all` runs. On the final commit (`89b3d9b`), 3 of 8 passed, and two
of them were consecutive. The failing runs showed:

- a parse that missed its wait, or a document left in `FAIL`;
- `search_corpus` failing with `_RetrievalError` or `ReadTimeout` because the query embedding failed;
- `model profile not applied: provider_rejected` or `ragflow_unavailable`, which parks the new tenant
  in `failed`. The first document call then answers `WORKSPACE_PREPARING`, and the next call
  provisions again.

Since the release exit (`929e6d8`, `89b3d9b`), the suite absorbs one fault per step: a 180 s parse
wait with one re-parse, and one retry of a persona's first document call. A second fault in the same
step still fails the run. That is still correct, because the oracle must not hide a broken provider.

## Target

Release runs pass on the first two attempts. Options, cheapest first:

1. Run acceptance from a host or network path with a stable route to the provider. On the dev host,
   bypass the TUN proxy for the provider hosts.
2. On a slow network, start the local RAGFlow with a longer `LLM_TIMEOUT_SECONDS` (for example
   `60`). It also lowers RAGFlow's chat timeout from its 600 s default, so check that first.
3. Product: when a tenant's model-profile step fails transiently (`ragflow_unavailable`, or a
   provider check that timed out), retry it once before parking the tenant in `failed`.

## Fix prompt

> In `extensions/memory/ragflow_models.py`, `_apply` sends one POST for the provider instance.
> Retry it once when RAGFlow's message shows a verification timeout or connection error. Never
> retry a key rejection. Add a test in `extensions/memory/test_ragflow_models.py` with a fake
> client that fails once with a timeout message. Then run `bash scripts/acceptance/run.sh --fleet up
> --require all` twice and record both run ids.
