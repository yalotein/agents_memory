"""Validate the acceptance ledger; every case must pass or be explicitly out of scope."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ALLOWED_STATUSES = {"PASS", "PARTIAL", "BLOCKED", "NOT_RUN", "FAIL", "OUT_OF_SCOPE"}
EXPECTED_IDS = {
    *(f"W{i:02d}" for i in range(1, 35)),
    *(f"R{i:02d}" for i in range(1, 62)),
    *(f"D{i:02d}" for i in range(1, 8)),
    "C01",
    "C02",
    "SDK01",
}


def audit(payload: object, repo_root: Path) -> dict[str, object]:
    errors: list[str] = []
    if not isinstance(payload, dict) or not isinstance(payload.get("cases"), list):
        return {"status": "FAIL", "errors": ["ledger must contain a cases list"]}

    cases = payload["cases"]
    ids = [case.get("id") for case in cases if isinstance(case, dict)]
    counts = Counter(ids)
    duplicates = sorted(case_id for case_id, count in counts.items() if count > 1)
    missing = sorted(EXPECTED_IDS - set(ids))
    unexpected = sorted(set(ids) - EXPECTED_IDS, key=str)
    if duplicates:
        errors.append(f"duplicate ids: {duplicates}")
    if missing:
        errors.append(f"missing ids: {missing}")
    if unexpected:
        errors.append(f"unexpected ids: {unexpected}")

    status_counts: Counter[str] = Counter()
    for case in cases:
        if not isinstance(case, dict):
            errors.append("case entries must be objects")
            continue
        case_id = case.get("id", "<missing>")
        status = case.get("status")
        if status not in ALLOWED_STATUSES:
            errors.append(f"{case_id}: invalid status {status!r}")
            continue
        status_counts[status] += 1
        if not isinstance(case.get("description"), str) or not case["description"].strip():
            errors.append(f"{case_id}: missing description")
        evidence = case.get("evidence", [])
        if not isinstance(evidence, list) or any(not isinstance(item, str) for item in evidence):
            errors.append(f"{case_id}: evidence must be a string list")
            continue
        if status == "PASS" and not evidence:
            errors.append(f"{case_id}: PASS requires evidence")
        if status == "OUT_OF_SCOPE":
            basis = case.get("scope_basis")
            if not isinstance(basis, str) or not basis.strip():
                errors.append(f"{case_id}: OUT_OF_SCOPE requires scope_basis")
            if not evidence:
                errors.append(f"{case_id}: OUT_OF_SCOPE requires evidence")
        for item in evidence:
            path = (repo_root / item.split("#", 1)[0]).resolve()
            if not path.is_file():
                errors.append(f"{case_id}: missing evidence file {item}")

    complete = (
        not errors
        and len(cases) == len(EXPECTED_IDS)
        and status_counts["PASS"] + status_counts["OUT_OF_SCOPE"] == len(EXPECTED_IDS)
    )
    return {
        "status": "PASS" if complete else "FAIL",
        "total": len(cases),
        "expected": len(EXPECTED_IDS),
        "counts": {key: status_counts[key] for key in sorted(ALLOWED_STATUSES)},
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "ledger",
        nargs="?",
        type=Path,
        default=Path("in-depth test/acceptance-cases.json"),
    )
    args = parser.parse_args(argv)
    try:
        payload = json.loads(args.ledger.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "FAIL", "reason": type(exc).__name__}))
        return 1
    result = audit(payload, Path.cwd())
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
