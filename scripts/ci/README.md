# ci

CI helper scripts.

Run the source inventory from the repository root with `python scripts/ci/feature_inventory.py --output /tmp/feature-inventory.json`. It writes a fresh source-only catalog whose results all start as `NOT_RUN`; keep it separate from the executed acceptance matrix unless deliberately merging evidence and results.

The live release oracle is the acceptance suite in [`../acceptance/`](../acceptance/run.sh)
([usage](../../docs/usage/acceptance.md)); the earlier live gates here were retired in 0.2.2.

| Path | What it is |
| --- | --- |
| [feature_inventory.py](feature_inventory.py) | Source/advertised-surface inventory; source presence is not acceptance |
| [run_memory_gates.sh](run_memory_gates.sh) | Memory hard gates on a throwaway Postgres: provisions with `python -m extensions.memory.provision`, migrates, runs `extensions/memory`, `extensions/auth` and `tests/test_provision_postgres.py` |
| [run_ragflow_email_smtp_smoke.py](run_ragflow_email_smtp_smoke.py) | Exercise the real Email Canvas tool against a loopback STARTTLS+AUTH sink; no external email is sent. Requires `aiosmtpd==1.4.6` in the RAGFlow test environment. |
