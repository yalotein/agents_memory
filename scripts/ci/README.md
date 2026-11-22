# ci

Helpers for the test and release gates. Most are run by
[`scripts/gate_local.sh`](../gate_local.sh) or by the acceptance suite; you can also run
them by hand from the repository root.

The live acceptance suite in [`../acceptance/`](../acceptance/run.sh)
([usage](../../docs/usage/acceptance.md)) is what decides whether a release is ready. The
scripts here check narrower things.

## Memory gates

| File | What it does |
| --- | --- |
| [run_memory_gates.sh](run_memory_gates.sh) | Memory hard gates on a throwaway Postgres: provisions with `python -m agents_memory.memory.provision`, migrates, runs `agents_memory/memory`, `agents_memory/auth` and `tests/test_provision_postgres.py`. It then rehearses the row-level security kill switch (turn it off, check, turn it back on) and needs `psql` on `PATH`. |
| [restore_drill.sh](restore_drill.sh) | The `restore` step of the gate: on its own throwaway Postgres it dumps a migrated database, drops the database and roles, shows that `pg_restore` fails before the roles exist, then follows the runbook order (provision, `dropdb`, `createdb`, `pg_restore`, provision and migrate) and checks the restored dump equals the source. Needs a container runtime (`container` or `docker`) and `psql`. |
| [memory_skill_selftest.py](memory_skill_selftest.py), [memory_skill_selftest_support.py](memory_skill_selftest_support.py) | A live check of the Claude Code skill client: creates a throwaway key, writes and reads back a session, then removes it |
| [scope_dataset_cleanup.py](scope_dataset_cleanup.py) | Removes workspace dataset bindings left by live tests, matching datasets by id, never by name |

`run_memory_gates.sh` reads its database settings from the environment (`PGHOST`, `PGPORT`,
`SUPERUSER_DSN`, `AGENTS_MEMORY_MIGRATE_DSN`, `AGENTS_MEMORY_DSN`,
`AGENTS_MEMORY_TEST_QA_DSN` and the role passwords). The header of the script lists them
all. Use throwaway values only.

## Feature inventory

Run the source inventory from the repository root:

```bash
python scripts/ci/feature_inventory.py --output /tmp/feature-inventory.json
```

It writes a fresh list of the features the source code advertises. Every entry starts as
`NOT_RUN`, because finding a feature in the source does not prove it works. Keep this file
separate from the executed acceptance results unless you mean to merge evidence and results.

| File | What it does |
| --- | --- |
| [feature_inventory.py](feature_inventory.py) | Source/advertised-surface inventory; source presence is not acceptance |

## RAGFlow checks

These exercise parts of the vendored RAGFlow engine. Most need the locked RAGFlow Python
runtime. A *Canvas* is a RAGFlow agent workflow built from components.

| File | What it does |
| --- | --- |
| [ragflow_live_preflight.py](ragflow_live_preflight.py) | Checks a read-only RAGFlow dataset-list response before live test setup |
| [run_ragflow_parser_template_smoke.py](run_ragflow_parser_template_smoke.py) | Runs the document parser on in-memory samples across eleven chunking templates |
| [run_ragflow_deterministic_operator_e2e.py](run_ragflow_deterministic_operator_e2e.py), [run_ragflow_mock_model_operator_e2e.py](run_ragflow_mock_model_operator_e2e.py) | Run real Canvas workflows without a model provider, or with a fake model |
| [run_ragflow_waiting_dialogue_e2e.py](run_ragflow_waiting_dialogue_e2e.py) | Checks that a Canvas workflow can pause for a reply and resume |
| [run_ragflow_browser_local_e2e.py](run_ragflow_browser_local_e2e.py) | Runs the Browser Canvas component against a local HTML page with a fake model (`--live-httpbin` uses a public test site instead) |
| [run_ragflow_invoke_smoke.py](run_ragflow_invoke_smoke.py) | Runs the Invoke Canvas component against the public HTTPBin site |
| [run_ragflow_email_smtp_smoke.py](run_ragflow_email_smtp_smoke.py) | Exercise the real Email Canvas tool against a loopback STARTTLS+AUTH sink; no external email is sent. Requires `aiosmtpd==1.4.6` in the RAGFlow test environment. |
| [run_ragflow_doc_generator_smoke.py](run_ragflow_doc_generator_smoke.py), [run_ragflow_doc_generator_smoke.sh](run_ragflow_doc_generator_smoke.sh) | Runs the DocGenerator Canvas component without remote storage. The shell wrapper needs `RAGFLOW_PYTHON` set to the RAGFlow interpreter. |
| [Dockerfile.ragflow-docgen-qa](Dockerfile.ragflow-docgen-qa) | An image with pinned pandoc and LaTeX versions for the DocGenerator check |
