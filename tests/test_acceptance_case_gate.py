import copy
import json
import re
from pathlib import Path

from scripts.ci.acceptance_case_gate import EXPECTED_IDS, audit


def _complete_ledger(evidence: str) -> dict:
    return {
        "cases": [
            {"id": case_id, "description": case_id, "status": "PASS", "evidence": [evidence]}
            for case_id in sorted(EXPECTED_IDS)
        ]
    }


def test_complete_ledger_passes(tmp_path: Path):
    evidence = tmp_path / "proof.md"
    evidence.write_text("proof")
    assert audit(_complete_ledger(evidence.name), tmp_path)["status"] == "PASS"


def test_open_case_fails_closed(tmp_path: Path):
    evidence = tmp_path / "proof.md"
    evidence.write_text("proof")
    ledger = _complete_ledger(evidence.name)
    ledger["cases"][0]["status"] = "PARTIAL"
    assert audit(ledger, tmp_path)["status"] == "FAIL"


def test_out_of_scope_requires_explicit_basis_and_evidence(tmp_path: Path):
    evidence = tmp_path / "scope.md"
    evidence.write_text("approved scope decision")
    ledger = _complete_ledger(evidence.name)
    ledger["cases"][0]["status"] = "OUT_OF_SCOPE"
    result = audit(ledger, tmp_path)
    assert result["status"] == "FAIL"
    assert any("requires scope_basis" in error for error in result["errors"])

    ledger["cases"][0]["scope_basis"] = "Not directly promised in README; owner-approved exclusion."
    assert audit(ledger, tmp_path)["status"] == "PASS"


def test_out_of_scope_requires_existing_evidence(tmp_path: Path):
    ledger = _complete_ledger("missing.md")
    ledger["cases"][0]["status"] = "OUT_OF_SCOPE"
    ledger["cases"][0]["scope_basis"] = "Not directly promised in README."
    result = audit(ledger, tmp_path)
    assert result["status"] == "FAIL"
    assert any("missing evidence file" in error for error in result["errors"])


def test_missing_duplicate_and_missing_evidence_fail(tmp_path: Path):
    ledger = _complete_ledger("missing.md")
    ledger["cases"].pop()
    ledger["cases"].append(copy.deepcopy(ledger["cases"][0]))
    result = audit(json.loads(json.dumps(ledger)), tmp_path)
    assert result["status"] == "FAIL"
    assert any("duplicate ids" in error for error in result["errors"])
    assert any("missing ids" in error for error in result["errors"])
    assert any("missing evidence file" in error for error in result["errors"])


def test_current_open_ledger_is_structurally_valid_and_not_release_ready():
    repo_root = Path(__file__).resolve().parents[1]
    ledger = json.loads((repo_root / "in-depth test/acceptance-cases.json").read_text())
    result = audit(ledger, repo_root)
    assert result["total"] == result["expected"] == 105
    assert result["errors"] == []
    assert result["status"] == "FAIL"
    assert result["counts"] == {
        "BLOCKED": 0,
        "FAIL": 0,
        "NOT_RUN": 2,
        "PARTIAL": 0,
        "OUT_OF_SCOPE": 5,
        "PASS": 98,
    }


def test_current_ledger_matches_case_specification_text():
    repo_root = Path(__file__).resolve().parents[1]
    ledger = json.loads((repo_root / "in-depth test/acceptance-cases.json").read_text())
    specification = (repo_root / "in-depth test/web-cases.md").read_text()
    spec_rows = {}
    for line in specification.splitlines():
        match = re.match(r"^\| ((?:W|R|D|C)\d{2}|SDK01) \| (.*?) \| (.*?) \|$", line)
        if match:
            spec_rows[match.group(1)] = {
                "description": match.group(2).strip(),
                "acceptance": match.group(3).strip(),
            }
    ledger_rows = {
        case["id"]: {
            "description": case["description"],
            "acceptance": case["acceptance"],
        }
        for case in ledger["cases"]
    }
    assert set(spec_rows) == EXPECTED_IDS
    assert ledger_rows == spec_rows


def test_remaining_queue_matches_every_non_pass_case_exactly():
    repo_root = Path(__file__).resolve().parents[1]
    ledger = json.loads((repo_root / "in-depth test/acceptance-cases.json").read_text())
    queue = json.loads((repo_root / "in-depth test/remaining-case-queue.json").read_text())
    expected_open = {
        case["id"] for case in ledger["cases"]
        if case["status"] not in {"PASS", "OUT_OF_SCOPE"}
    }
    queued_ids = [case["id"] for case in queue["cases"]]
    assert queue["open_case_count"] == len(expected_open)
    assert len(queued_ids) == len(set(queued_ids))
    assert set(queued_ids) == expected_open
    for case in queue["cases"]:
        assert case["current_status"] != "PASS"
        assert case["agent_next_step"].strip()
        assert isinstance(case["blockers"], list)
        assert isinstance(case["owner_action_required"], list)
        assert isinstance(case["defer_heavy_execution_until_d06_finishes"], bool)
        assert case["defer_heavy_execution_until_d06_finishes"] is False


def test_d04_live_model_and_index_recovery_is_passed_with_evidence():
    repo_root = Path(__file__).resolve().parents[1]
    ledger = json.loads((repo_root / "in-depth test/acceptance-cases.json").read_text())
    queue = json.loads((repo_root / "in-depth test/remaining-case-queue.json").read_text())
    case = next(case for case in ledger["cases"] if case["id"] == "D04")
    assert case["status"] == "PASS"
    assert "in-depth test/results/2026-10-19-d04-live-model-index-recovery.md" in case["evidence"]
    assert all(case["id"] != "D04" for case in queue["cases"])


def test_d05_is_out_of_scope_by_user_decision():
    repo_root = Path(__file__).resolve().parents[1]
    ledger = json.loads((repo_root / "in-depth test/acceptance-cases.json").read_text())
    queue = json.loads((repo_root / "in-depth test/remaining-case-queue.json").read_text())
    case = next(case for case in ledger["cases"] if case["id"] == "D05")
    assert case["status"] == "OUT_OF_SCOPE"
    assert "user explicitly said D03 and D05" in case["scope_basis"]
    assert "in-depth test/results/2026-10-20-user-scope-decision-d03-d05.md" in case["evidence"]
    assert all(item["id"] != "D05" for item in queue["cases"])


def test_d03_is_out_of_scope_by_user_decision():
    repo_root = Path(__file__).resolve().parents[1]
    ledger = json.loads((repo_root / "in-depth test/acceptance-cases.json").read_text())
    queue = json.loads((repo_root / "in-depth test/remaining-case-queue.json").read_text())
    case = next(case for case in ledger["cases"] if case["id"] == "D03")
    assert case["status"] == "OUT_OF_SCOPE"
    assert "user explicitly said D03 and D05" in case["scope_basis"]
    assert "in-depth test/results/2026-10-20-user-scope-decision-d03-d05.md" in case["evidence"]
    assert all(item["id"] != "D03" for item in queue["cases"])


def test_enterprise_case_is_out_of_scope_by_user_decision():
    repo_root = Path(__file__).resolve().parents[1]
    ledger = json.loads((repo_root / "in-depth test/acceptance-cases.json").read_text())
    queue = json.loads((repo_root / "in-depth test/remaining-case-queue.json").read_text())
    case = next(case for case in ledger["cases"] if case["id"] == "R61")
    assert case["status"] == "OUT_OF_SCOPE"
    assert "no Enterprise backend is available" in case["scope_basis"]
    assert all(item["id"] != "R61" for item in queue["cases"])


def test_every_external_account_blocker_has_an_owner_action():
    repo_root = Path(__file__).resolve().parents[1]
    queue = json.loads((repo_root / "in-depth test/remaining-case-queue.json").read_text())
    external = {"specialized_provider_or_enterprise_access"}
    for case in queue["cases"]:
        if external.intersection(case["blockers"]):
            assert case["owner_action_required"], case["id"]


def test_revoked_openrouter_key_is_not_a_remaining_owner_blocker():
    repo_root = Path(__file__).resolve().parents[1]
    queue = json.loads((repo_root / "in-depth test/remaining-case-queue.json").read_text())
    assert all("rotated_openrouter_key" not in case["blockers"] for case in queue["cases"])
    assert all(
        "previously exposed key has been revoked" not in "\n".join(case["owner_action_required"])
        for case in queue["cases"]
    )
