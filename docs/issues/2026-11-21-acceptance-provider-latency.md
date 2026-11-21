# Acceptance runs fail on embedding-provider latency from the dev host

- **Recorded:** 2026-11-21 (0.3.0 release exit of the
  [release rescue](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md))
- **Status:** open, low. Product side (option 3) done on 2026-11-21 (R5); the network side remains.
  Test-environment reliability, not a product defect.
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

## Product side done (R5, 2026-11-21)

`apply_model_profile` in
[`extensions/memory/ragflow_models.py`](../../extensions/memory/ragflow_models.py) now repeats a
provider's whole recipe once when the failure is transient. A RAGFlow 5xx or transport error is
`ragflow_unavailable`. A RAGFlow answer whose message reports a timeout or a dropped connection
(for example `Timeout accessing embedding model(...)`, `Connection error`, `SSLEOFError`) is the
new reason `provider_unavailable`. A key rejection stays `provider_rejected` and is never
repeated. The repeat is safe: the provider already exists, so the instance is listed and updated
in place, not duplicated. `unavailable()` in
[`ragflow_tenants.py`](../../extensions/memory/ragflow_tenants.py) counts `provider_unavailable`
as unavailable, so the reconciler reports it with RAGFlow outages, not as a failure.

Effect: one slow provider check during a new workspace's first document call no longer parks the
tenant in `failed`, so the caller gets the tenant instead of `503 WORKSPACE_PREPARING`. Two
faults in a row still park it in `failed` with the retryable 503 and `Retry-After`; the next call
or the reconciler provisions again. Tests:
[`test_ragflow_models.py`](../../extensions/memory/test_ragflow_models.py)
(`test_provider_failure_retries_only_transient`, `test_provider_timeout_once_then_applied`) and
[`test_ragflow_tenants.py`](../../extensions/memory/test_ragflow_tenants.py)
(`test_provider_timeout_is_retried_for_a_member_under_rls`: the real tenants module as `am_app`
for a team member on the QA database, RAGFlow faked at the HTTP boundary).

Not done: eager tenant provisioning at team create or first personal key. The first document call
already provisions synchronously, and the retry covers the observed fault; eager provisioning
would only move the provider-check latency off the first request.

## What remains (host network)

- Slow or dropped embedding calls during parse and `search_corpus` are not on the tenant path; the
  product does not retry them (the acceptance suite absorbs one per step). Options 1 and 2 above
  still apply on the dev host.
- Not yet measured: two consecutive `bash scripts/acceptance/run.sh --fleet up --require all`
  passes with the retry in place. Record both run ids here when they are run.

## Fix prompt (original)

> In `extensions/memory/ragflow_models.py`, `_apply` sends one POST for the provider instance.
> Retry it once when RAGFlow's message shows a verification timeout or connection error. Never
> retry a key rejection. Add a test in `extensions/memory/test_ragflow_models.py` with a fake
> client that fails once with a timeout message. Then run `bash scripts/acceptance/run.sh --fleet up
> --require all` twice and record both run ids.

## Observed in 0.3.1

The 0.3.1 release ran five full acceptance runs on `aa1692f`; runs 4 and 5 passed consecutively
([release 0.3.1](../changelogs/2026-11-21-release-0.3.1.md#release-gate)). Runs 1-3 failed
persona setup with `model profile not applied: provider_unavailable`: the R5 retry fired, and the
second attempt also timed out (`Timeout accessing embedding model`). Run 3 also failed
`assistant.llm.retrieval` with 0 citations although the note parsed `DONE`, the index was
refreshed 25 s earlier and the query embedding succeeded; both Elasticsearch searches returned 0
chunks. That check failed in 5 of 32 recorded runs since 2026-11-20. Next time it fails in a
release run, the run keeps the tenant index by itself
([Resuming a killed run](../usage/acceptance.md#resuming-a-killed-run)); inspect the chunk's
vector and `available_int` before deciding whether it is a provider fault.
