#!/usr/bin/env python3
"""Boot-time secret preflight guard (P0).

A single guard that refuses to start the application when known insecure
default secrets are present. It reuses the canonical scanner in
``scan_secrets`` so there is exactly one source of truth for what counts as a
compromised default.

Call this at process startup (before binding ports / connecting to the DB) and
abort if it returns nonzero. It is both importable and runnable as a CLI.

Importable
----------
    from scripts.security.preflight_secrets import preflight

    rc = preflight(env_file=os.environ.get("ENV_FILE"), check_tracked=True)
    if rc != 0:
        raise SystemExit(rc)

CLI
---
    # gate on a specific env file
    python scripts/security/preflight_secrets.py --env-file path/to/.env

    # gate on the whole tracked tree (e.g. in CI / container build)
    python scripts/security/preflight_secrets.py --tracked

Exit codes
----------
    0  safe to start (no insecure defaults found)
    1  refused: insecure default secret(s) present
    2  usage / runtime error
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence

# Allow running both as a module (-m scripts.security.preflight_secrets) and as
# a bare script (python scripts/security/preflight_secrets.py).
try:  # pragma: no cover - import-path shim
    from scripts.security import scan_secrets  # type: ignore
except Exception:  # pragma: no cover
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import scan_secrets  # type: ignore


def preflight(
    env_file: str | None = None,
    check_tracked: bool = False,
    repo: str | None = None,
    *,
    verbose: bool = True,
) -> int:
    """Return 0 if safe to start, 1 if insecure defaults are present.

    At least one of ``env_file`` or ``check_tracked`` must be provided; if
    neither is given, defaults to scanning the tracked tree.
    """
    if not env_file and not check_tracked:
        check_tracked = True

    findings: list[scan_secrets.Finding] = []
    if env_file:
        findings.extend(scan_secrets.scan_env_file(env_file))
    if check_tracked:
        findings.extend(scan_secrets.scan_tracked(repo=repo))

    if not findings:
        if verbose:
            print(
                "preflight: OK — no insecure default secrets detected.",
                file=sys.stderr,
            )
        return 0

    if verbose:
        print(
            "preflight: REFUSING TO START — insecure default secret(s) present:",
            file=sys.stderr,
        )
        for f in findings:
            print(f"  {f.render()}", file=sys.stderr)
        print(
            "\nRotate/replace every secret above (use env vars or freshly "
            "generated values), then retry.",
            file=sys.stderr,
        )
    return 1


def run(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="preflight_secrets",
        description="Refuse to start when known insecure default secrets exist.",
    )
    parser.add_argument(
        "--env-file",
        metavar="PATH",
        help="env file to gate on",
    )
    parser.add_argument(
        "--tracked",
        action="store_true",
        help="also gate on all git-tracked files",
    )
    parser.add_argument(
        "--repo",
        metavar="PATH",
        default=None,
        help="git repo root (defaults to current directory)",
    )
    args = parser.parse_args(argv)

    try:
        return preflight(
            env_file=args.env_file,
            check_tracked=args.tracked,
            repo=args.repo,
        )
    except FileNotFoundError as exc:
        print(f"preflight: error — file not found: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"preflight: error — {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(run())
