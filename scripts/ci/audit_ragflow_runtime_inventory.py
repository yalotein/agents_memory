"""Check matrix operator/tool classes against the locked RAGFlow registry.

Run with ``ragflow/.venv/bin/python scripts/ci/audit_ragflow_runtime_inventory.py``.
This checks importability only; it does not claim a component workflow passed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAGFLOW = ROOT / "ragflow"
MATRIX = ROOT / "in-depth test" / "feature-matrix.json"


def _audit_features(features: list[dict], component_class) -> dict:
    entries = [row for row in features if row["category"] in {"operator", "tool"}]
    missing = []
    invalid_missing_status = []
    missing_reason = []

    for row in entries:
        feature = row["feature"]
        unavailable = []
        for class_name in (feature, f"{feature}Param"):
            try:
                component_class(class_name)
            except AssertionError:
                unavailable.append(class_name)
        if not unavailable:
            continue
        missing.append({"id": row["id"], "classes": unavailable})
        if row["local_result"] == "PASS":
            invalid_missing_status.append(row["id"])
        note = row.get("local_note", "").lower()
        if not any(word in note for word in ("missing", "fails", "absent", "cannot execute")):
            missing_reason.append(row["id"])

    return {
        "status": "PASS" if not invalid_missing_status and not missing_reason else "FAIL",
        "entries": len(entries),
        "resolved_pairs": len(entries) - len(missing),
        "missing_pairs": missing,
        "invalid_missing_status": invalid_missing_status,
        "missing_explanation": missing_reason,
        "scope": "production class and Param registry resolution only; no workflow/provider acceptance",
    }


def audit() -> dict:
    sys.path.insert(0, str(RAGFLOW))
    from agent.component import component_class

    features = json.loads(MATRIX.read_text(encoding="utf-8"))["features"]
    return _audit_features(features, component_class)


def main() -> int:
    result = audit()
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
