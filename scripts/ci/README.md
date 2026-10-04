# ci

CI helper scripts.

| Path | What it is |
| --- | --- |
| [provision_test_db.sql](provision_test_db.sql) | File |
| [run_memory_gates.sh](run_memory_gates.sh) | File |
| [smoke_live_stdio.py](smoke_live_stdio.py) | File |
| [gate_team_shared_reads.py](gate_team_shared_reads.py) | Live M2 lead gate: two-member team shared reads, owner override, RAGFlow index purge (SKIPs clean without the live stack) |
| [gate_team_corpus.py](gate_team_corpus.py) | Live M3 lead gate: team corpus cross-member round trip, `list_my_teams`, CLI `--team` keyring (SKIPs clean without the live stack) |
| [gate_four_surface_matrix.py](gate_four_surface_matrix.py) | Live M4 lead gate: API/MCP/CLI/Skill four-surface matrix; drives the stdio two-key smoke (SKIPs clean without the live stack) |
| [gate_real_user_scenarios.py](gate_real_user_scenarios.py) | Real-user gate (86 checks). Run through `scripts/run_gate.sh [heuristic\|llm\|either]`; `AM_GATE_NARRATIVE` pins the recall narrative path, `AM_GATE_ONLY` runs one scenario. See `docs/usage/2026-10-04-hardening-runbook.md`. |
