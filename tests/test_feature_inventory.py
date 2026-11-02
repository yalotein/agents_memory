import json
import re
import subprocess
import sys
from pathlib import Path

from scripts.ci.audit_ragflow_runtime_inventory import _audit_features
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
        if feature["id"] == "http:GET /teams/{tenant}/members"
    )
    assert row["source"] == "extensions/custom_services/langchain_agent/web_admin.py"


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

    assert json.loads(result.stdout)["feature_count"] == 164
    generated = json.loads(output.read_text())
    assert len(generated["features"]) == 164
    assert len({row["id"] for row in generated["features"]}) == 164


def test_readme_feature_map_covers_advertised_rows_and_valid_acceptance_cases():
    matrix = json.loads((ROOT / "in-depth test/feature-matrix.json").read_text())
    coverage = (ROOT / "in-depth test/readme-feature-coverage.md").read_text()
    case_spec = (ROOT / "in-depth test/web-cases.md").read_text()

    advertised = {row["id"] for row in matrix["features"] if row["id"].startswith("advertised:")}
    assert len(advertised) == 18
    assert all(f"`{feature_id}`" in coverage for feature_id in advertised)

    known_cases = set(re.findall(r"\b(?:W|R|D)\d{2}\b|\bC0[12]\b|\bSDK01\b", case_spec))
    mapped_cases = set(re.findall(r"\b(?:W|R|D)\d{2}\b|\bC0[12]\b|\bSDK01\b", coverage))
    for prefix, start, end in re.findall(r"\b([WRD])(\d{2})[–-](?:[WRD])?(\d{2})\b", coverage):
        mapped_cases.update(f"{prefix}{number:02d}" for number in range(int(start), int(end) + 1))

    assert mapped_cases <= known_cases
    assert {case for case in known_cases if case.startswith("W")} == {
        f"W{number:02d}" for number in range(1, 35)
    }
    assert {case for case in known_cases if case.startswith("R")} == {
        f"R{number:02d}" for number in range(1, 62)
    }
    assert {case for case in known_cases if case.startswith("D")} == {
        f"D{number:02d}" for number in range(1, 8)
    }
    assert {"C01", "C02", "SDK01"} <= known_cases
    assert len(known_cases) == 105


def test_runtime_inventory_audit_requires_missing_components_to_stay_open_and_explained():
    rows = [
        {
            "id": "operator:Begin",
            "category": "operator",
            "feature": "Begin",
            "local_result": "PASS",
            "local_note": "",
        },
        {
            "id": "tool:Bing",
            "category": "tool",
            "feature": "Bing",
            "local_result": "BLOCKED",
            "local_note": "Registry lookup fails for Bing; implementation is absent.",
        },
    ]

    def resolve(name):
        if name in {"Bing", "BingParam"}:
            raise AssertionError(name)
        return object

    result = _audit_features(rows, resolve)

    assert result["status"] == "PASS"
    assert result["resolved_pairs"] == 1
    assert result["missing_pairs"] == [{"id": "tool:Bing", "classes": ["Bing", "BingParam"]}]
    assert result["invalid_missing_status"] == []
    assert result["missing_explanation"] == []
