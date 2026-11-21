# ci

CI helper scripts.

Run the source inventory from the repository root with `python scripts/ci/feature_inventory.py --output /tmp/feature-inventory.json`. It writes a fresh source-only catalog whose results all start as `NOT_RUN`; keep it separate from the executed acceptance matrix unless deliberately merging evidence and results.

| Path | What it is |
| --- | --- |
| [feature_inventory.py](feature_inventory.py) | Source/advertised-surface inventory; source presence is not acceptance |
| [strict_live_gate.py](strict_live_gate.py) | PASS-line gate wrapper; refuses skips, failures, or an unexpected check count even when the child exits zero |
| [run_memory_gates.sh](run_memory_gates.sh) | Memory hard gates on a throwaway Postgres: provisions with `python -m extensions.memory.provision`, migrates, runs `extensions/memory`, `extensions/auth` and `tests/test_provision_postgres.py` |
| [smoke_live_stdio.py](smoke_live_stdio.py) | File |
| [gate_team_shared_reads.py](gate_team_shared_reads.py) | Live M2 lead gate: two-member team shared reads, owner override, RAGFlow index purge (SKIPs clean without the live stack) |
| [gate_team_corpus.py](gate_team_corpus.py) | Live M3 lead gate: team corpus cross-member round trip, `list_my_teams`, CLI `--team` keyring (SKIPs clean without the live stack) |
| [gate_four_surface_matrix.py](gate_four_surface_matrix.py) | Live M4 lead gate: API/MCP/CLI/Skill four-surface matrix; drives the stdio two-key smoke (SKIPs clean without the live stack) |
| [gate_real_user_scenarios.py](gate_real_user_scenarios.py) | Real-user gate (86 checks). Run through `scripts/run_gate.sh [heuristic\|llm\|either]`; `AM_GATE_NARRATIVE` pins the recall narrative path, `AM_GATE_ONLY` runs one scenario. See `docs/usage/2026-10-04-hardening-runbook.md`. |
| [run_ragflow_email_smtp_smoke.py](run_ragflow_email_smtp_smoke.py) | Exercise the real Email Canvas tool against a loopback STARTTLS+AUTH sink; no external email is sent. Requires `aiosmtpd==1.4.6` in the RAGFlow test environment. |
