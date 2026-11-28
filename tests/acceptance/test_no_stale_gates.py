"""The superseded live gates stay retired: no live file names them (P8-13)."""

import subprocess

STALE = (
    r"gate_real_user_scenarios|gate_team_shared_reads|gate_team_corpus|gate_four_surface_matrix|"
    r"smoke_live_stdio|strict_live_gate|scripts/ci/realuser|realuser\.|run_gate\.sh"
)


def test_no_live_reference_to_deleted_gates():
    out = subprocess.run(
        [
            "git",
            "grep",
            "-nE",
            STALE,
            "--",
            ":!docs/changelogs",
            ":!docs/plans",
            ":!docs/review",
            ":!docs/issues",
            ":!tests/acceptance/test_no_stale_gates.py",
        ],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    assert out == ""
