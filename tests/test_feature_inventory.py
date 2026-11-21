import json
import subprocess
import sys
from pathlib import Path

from scripts.ci.feature_inventory import source_inventory

ROOT = Path(__file__).resolve().parents[1]


def test_agent_inventory_counts_callable_component_surfaces_only():
    entries = source_inventory()
    operators = {entry["feature"] for entry in entries if entry["category"] == "operator"}
    tools = {entry["feature"] for entry in entries if entry["category"] == "tool"}

    assert len(operators) == 23
    assert {"RewriteQuestion", "WaitingDialogue"} <= operators
    assert len(tools) == 29
    assert "CodeExec" in tools
    assert "Bing" in tools
    assert not {"ContractError", "Language", "CodeExecutionRequest"} & tools


def test_inventory_reports_effective_team_member_route_source(tmp_path):
    output = tmp_path / "inventory.json"
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/ci/feature_inventory.py"),
            "--output",
            str(output),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    inventory = json.loads(output.read_text())

    row = next(
        feature
        for feature in inventory["features"]
        if feature["id"] == "http:GET /teams/{team_id}/members"  # mounted under /am/v1 (P4-6)
    )
    assert row["source"] == "extensions/custom_services/langchain_agent/app_routes_teams.py"


def test_inventory_script_runs_directly_and_writes_machine_readable_output(tmp_path):
    output = tmp_path / "inventory.json"
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/ci/feature_inventory.py"),
            "--output",
            str(output),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )

    summary = json.loads(result.stdout)
    generated = json.loads(output.read_text())
    assert summary["feature_count"] == len(generated["features"]) > 0
    assert len({r["id"] for r in generated["features"]}) == len(generated["features"])
