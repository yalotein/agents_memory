# Gap closure G1-G5: file splits, failed ranges, Docmind config, fresh tenants, keys/agents

Date: 2026-10-04. Plan: `retire-mineru-and-gaps` in the parent `agents_home`
repository (`docs/plans/2026-10-04-retire-mineru-and-gaps/`).

## What changed

- G1: `extensions/memory/recall.py` (884) split into `recall_select.py` /
  `recall_llm.py` / `recall.py`; `test_repo.py` (1953) split into eight
  topic files sharing fixtures in `extensions/memory/conftest.py` (82 tests
  kept); the Docmind glue moved from vendored `rag/app/naive.py` into the
  sibling `naive_docmind.py` with a thin `by_docmind` hook.
- G2: failed page-range tasks keep documents FAIL. The Docmind glue raises on
  a real parse failure instead of returning empty; `set_progress` refuses a
  late non-negative progress for a task row already at -1 (both executor
  modes call it); `scripts/test_docmind_dataset.py` fails on any failed task
  of the document. Real-DB tests: `tests/test_partial_document_fail.py`.
- G3: Docmind provisioning (`common/constants.py` DOCMIND_ENV_KEYS) no longer
  stores DOCMIND_MAX_MB/DOCMIND_MAX_PAGES copies — the env knobs are the only
  source at runtime. `scripts/check_tenant_models.py` gained
  `docmind_canonical_config` / `cleanup_docmind_instances`: report mode lists
  stale instance rows (old shapes, duplicates, limit copies), `--fix` removes
  them with their model rows. The dataset check counts Docmind jobs by
  document id (task rows' `[Docmind] success` marker), not global log lines.
  Real-DB tests: `tests/test_docmind_provisioning.py` (rolled-back
  transaction).

## Evidence

Both hosts: red/green runs; `--fix` removed 10 (Mac) / 6 (remote) stale rows;
after restart a parse re-provisioned exactly one canonical 4-key instance;
`check_tenant_models.py` prints RESULT OK; dataset check
`docmind_jobs=1 failed_tasks=0`, `DOCMIND_DATASET_OK`.

## G4 (added 2026-10-05): fresh tenants seed their embedding

`user_register` now calls `ensure_default_embedding_for_tenant`
(`api/db/joint_services/tenant_model_service.py`): on registration the tenant
gets a provider/instance/model row from the rendered `user_default_llm`
embedding (DashScope) and its `embd_id`/`tenant_embd_id` are set, so
`check_tenant_models.py` report mode is OK for a brand-new user with no
`--fix`. Best-effort: seeding never blocks registration. Proven by
`tests/test_fresh_tenant.py` (registers a throwaway through the real API,
gives it an api_token row so the check script lists it, runs the script, then
deletes every row it created) on both hosts.

## G5 (added 2026-10-05): keys and agents

- `scripts/secrets.sh` derives `OPENAI_API_KEY` from `RAGFLOW_LLM_API_KEY`
  when unset/placeholder (a real key always wins), and derives the
  `agents_debate` flow-control knobs `MODERATOR_LLM_PROVIDER` (openrouter),
  `MODERATOR_LLM_MODEL` (from `OPENROUTER_CHAT_MODEL`) and
  `MODERATOR_LLM_API_KEY` (from `RAGFLOW_LLM_API_KEY`) the same way; the
  duplicate `OPENAI_API_KEY` line was dropped from `yalotein-remote`'s
  secrets.env (fingerprints only: both sides now resolve to the same
  fingerprint after sourcing). Tests: `tests/test_secrets_derivation.py`.
- The demo agents' `/chat` now requires the agent's own key in
  `X-Agent-API-Key` exactly like `/a2a/ask` (`tests/test_demo_chat_auth.py`);
  `scripts/interactive_test.py`, `tests/test_real_a2a.py` and
  `scripts/test_a2a_fleet.sh` send it (two new fleet checks, 30 total).
- One `agents-debate` CLI run with the model-backed moderator completed on
  both hosts (exit 0, model-written conclusion in the archived JSON).

## Post-acceptance fix (2026-10-05)

- The recall facade dropped `_citation_index` in the G1 split; the real-user
  gate imports it from `extensions.memory.recall`, so a fresh gate run failed
  at import. Re-exported it (f89ee0a); 10 narrative tests and the gate pass
  again on both hosts.
