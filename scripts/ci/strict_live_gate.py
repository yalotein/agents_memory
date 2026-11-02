"""Run a PASS-line live gate, refusing zero-exit skips or incomplete execution.

This checks execution, not feature coverage. --expected-passes must come from
the reviewed case list for the candidate, never from whichever run was green.
Only safe counts are printed; child output is not included in the public summary.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys


def verdict(output: str, returncode: int, expected_passes: int) -> dict:
    passes = len(re.findall(r"^PASS\s", output, flags=re.MULTILINE))
    skips = len(re.findall(r"\bSKIP(?:PED)?\b", output, flags=re.IGNORECASE))
    failures = len(re.findall(r"^FAIL\s", output, flags=re.MULTILINE))
    ok = returncode == 0 and skips == 0 and failures == 0 and passes == expected_passes
    return {"status": "PASS" if ok else "FAIL", "returncode": returncode,
            "passes": passes, "expected_passes": expected_passes,
            "skips": skips, "failures": failures}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-passes", type=int, required=True)
    parser.add_argument("--timeout", type=float, default=600)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if args.expected_passes < 1 or args.timeout <= 0 or not command:
        parser.error("positive expected-passes/timeout and a command are required")
    try:
        child = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, timeout=args.timeout, check=False)
        result = verdict(child.stdout, child.returncode, args.expected_passes)
    except (OSError, subprocess.TimeoutExpired) as exc:
        result = {"status": "FAIL", "reason": type(exc).__name__}
    print(json.dumps(result))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
