# Gap closure G1-G3: file splits, failed ranges, Docmind config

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
