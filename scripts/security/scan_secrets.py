#!/usr/bin/env python3
"""Single source-of-truth secret scanner for agents_memory.

This module is THE canonical secret scanner. It is consumed by:

  * the P0 startup preflight (``scripts/security/preflight_secrets.py``),
  * the P0b pre-scrub / history-rewrite verification (``--refs`` mode), and
  * CI (``--tracked --fail-on-defaults``).

It deliberately hard-codes the *known* insecure default/demo secret literals
that were committed to this repository. Every one of these values is to be
treated as COMPROMISED: the point of this scanner is to make sure the working
tree (and, via ``--refs``, history) never carries these live/forgeable
literals again. The roadmap and plans refer to these only by redacted label;
the actual byte patterns live here and nowhere else.

NOTHING in this file is a *new* secret. Each ``SENTINELS`` entry is an
already-compromised default whose only remaining purpose is detection.

Usage
-----
    # scan all git-tracked files for known sentinels
    python scripts/security/scan_secrets.py --tracked

    # CI gate: nonzero exit if any known default/secret literal is present
    python scripts/security/scan_secrets.py --tracked --fail-on-defaults

    # scan a single env file for default values
    python scripts/security/scan_secrets.py --env-file path/to/.env

    # P0b: scan blobs reachable from given refs (history rewrite verification)
    python scripts/security/scan_secrets.py --refs "HEAD origin/main" --fail-on-defaults

Exit codes
----------
    0  clean (no sentinels found), or findings printed without --fail-on-defaults
    1  --fail-on-defaults set and at least one sentinel found
    2  usage / runtime error (e.g. not a git repo when git mode requested)
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

# The sentinel catalogue and the scope/suppression rules live in
# scan_secrets_rules.py (re-exported here); same two-way import as
# preflight_secrets.py so this runs as a module and as a bare script.
try:  # pragma: no cover - import-path shim
    from scripts.security.scan_secrets_rules import (
        SENTINELS,
        Sentinel,
        _in_scope_for_known_defaults,
        _line_is_comment,
        _suppress,
    )
except ImportError:  # pragma: no cover
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from scan_secrets_rules import (
        SENTINELS,
        Sentinel,
        _in_scope_for_known_defaults,  # noqa: F401 - re-exported for callers
        _line_is_comment,
        _suppress,
    )


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------


@dataclass
class Finding:
    location: str  # "path:line" or "ref:path" or "<env>:line"
    label: str
    redacted: str

    def render(self) -> str:
        return f"{self.location}\t{self.label}\t{self.redacted}"


def _redact(matched: str) -> str:
    """Return a short, non-revealing tag for a matched literal."""
    matched = matched.strip()
    if len(matched) <= 8:
        head = matched[:2]
        return f"{head}… (len={len(matched)})"
    return f"{matched[:4]}…{matched[-2:]} (len={len(matched)})"


# Filenames we never want to read as text (binary / vendored noise that
# produces only false positives for the broad JWT-ish patterns). We keep this
# tiny and conservative: scanning is content-pattern based, so we only skip
# things that cannot contain a real env/config secret.
_SKIP_SUFFIXES = (
    ".svg",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".ico",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".lock",
)
_SKIP_SUBSTRINGS = (
    "package-lock.json",
    "/locales/",
    "/web/dist/",
    "node_modules/",
    # The secret scanner's OWN ruleset + its test fixtures legitimately embed
    # the sentinel literals as the single source of truth, so scanning them is a
    # false positive by definition. Exclude them from --tracked self-scans.
    "scripts/security/scan_secrets.py",
    "scripts/security/scan_secrets_rules.py",
    "scripts/security/fixtures/",
    "tests/security/",
)


def _should_skip(path: str) -> bool:
    low = path.lower()
    if low.endswith(_SKIP_SUFFIXES):
        return True
    return any(s in low for s in _SKIP_SUBSTRINGS)


# ---------------------------------------------------------------------------
# Core scanning over arbitrary text
# ---------------------------------------------------------------------------


def scan_text(
    text: str,
    location_prefix: str,
    sentinels: Sequence[Sentinel] = SENTINELS,
    path: str | None = None,
) -> list[Finding]:
    """Scan a blob of text line-by-line for every sentinel.

    ``path`` is the source file path used for context suppression
    (``.example``/``.template`` checks). It defaults to ``location_prefix`` so
    callers that pass a bare path (env-file / tracked modes) keep working; the
    ``--refs`` caller passes the real path separately since its
    ``location_prefix`` is ``"<sha>:<path>"``.
    """
    src_path = path if path is not None else location_prefix
    compiled = [(s, s.compile()) for s in sentinels]
    findings: list[Finding] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for sentinel, rx in compiled:
            m = rx.search(line)
            if not m:
                continue
            if _suppress(sentinel, m.group(0), line, src_path):
                continue
            findings.append(
                Finding(
                    location=f"{location_prefix}:{lineno}",
                    label=sentinel.label,
                    redacted=_redact(m.group(0)),
                )
            )
    return findings


# ---------------------------------------------------------------------------
# Mode: --env-file
# ---------------------------------------------------------------------------


def scan_env_file(path: str, sentinels: Sequence[Sentinel] = SENTINELS) -> list[Finding]:
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    findings = scan_text(text, location_prefix=path, sentinels=sentinels)

    # gen_secrets.sh deliberately creates runtime A2A keys as
    # ``sk_a2a_<48 lowercase hex chars>`` (24 random bytes). Those values are
    # expected in an ignored operator env file, but must still be forbidden
    # in source/history scans where any A2A key is a credential leak. Keep the
    # exception narrow to the four documented A2A variables and exact format;
    # weak/predictable values remain findings.
    a2a_env_names = {
        "A2A_ALPHA_KEY",
        "A2A_BETA_KEY",
        "A2A_GAMMA_KEY",
        "A2A_API_KEY",
    }
    generated_a2a_lines: set[int] = set()
    for lineno, line in enumerate(text.splitlines(), start=1):
        if _line_is_comment(line) or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if name in a2a_env_names and re.fullmatch(r"sk_a2a_[0-9a-f]{48}", value):
            generated_a2a_lines.add(lineno)

    if not generated_a2a_lines:
        return findings
    return [
        finding
        for finding in findings
        if not (
            finding.label == "a2a.api_key.sk_a2a_pattern"
            and finding.location.rsplit(":", 1)[-1].isdigit()
            and int(finding.location.rsplit(":", 1)[-1]) in generated_a2a_lines
        )
    ]


# ---------------------------------------------------------------------------
# Mode: --tracked (git ls-files)
# ---------------------------------------------------------------------------


def _git(*args: str, repo: str | None = None) -> str:
    """Run a git command and return stdout decoded as UTF-8 (lossy).

    Bytes are read raw and decoded with ``errors="replace"`` so that binary
    blobs (images, pem/DER, archives) reachable via ``--refs`` cannot crash the
    scanner on invalid UTF-8.
    """
    cmd = ["git"]
    if repo:
        cmd += ["-C", repo]
    cmd += list(args)
    proc = subprocess.run(
        cmd,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        out = proc.stdout.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git {' '.join(args)} failed: {err or out}")
    return proc.stdout.decode("utf-8", errors="replace")


def scan_tracked(
    repo: str | None = None, sentinels: Sequence[Sentinel] = SENTINELS
) -> list[Finding]:
    out = _git("ls-files", repo=repo)
    findings: list[Finding] = []
    base = repo or "."
    for rel in out.splitlines():
        rel = rel.strip()
        if not rel or _should_skip(rel):
            continue
        full = os.path.join(base, rel)
        try:
            with open(full, "rb") as fh:
                raw = fh.read()
        except (OSError, IsADirectoryError):
            continue
        if b"\x00" in raw[:8192]:  # binary guard
            continue
        text = raw.decode("utf-8", errors="replace")
        findings.extend(scan_text(text, location_prefix=rel, sentinels=sentinels))
    return findings


# ---------------------------------------------------------------------------
# Mode: --refs (history blobs reachable from refs)
# ---------------------------------------------------------------------------


def scan_refs(
    refs: Sequence[str],
    repo: str | None = None,
    sentinels: Sequence[Sentinel] = SENTINELS,
) -> list[Finding]:
    """Scan all blobs reachable from the given refs.

    Used by P0b to verify a history rewrite actually removed the sentinels.
    """
    if not refs:
        return []
    # rev-list --objects emits "<sha> [path]" lines for commits, trees, blobs.
    out = _git("rev-list", "--objects", "--no-object-names", *refs, repo=repo)
    # Re-run with names so we can attribute a path to each blob.
    named = _git("rev-list", "--objects", *refs, repo=repo)
    sha_to_path: dict[str, str] = {}
    for line in named.splitlines():
        parts = line.split(" ", 1)
        if len(parts) == 2:
            sha_to_path[parts[0]] = parts[1]
        elif parts:
            sha_to_path.setdefault(parts[0], "")

    findings: list[Finding] = []
    seen: set[str] = set()
    for sha in out.split():
        sha = sha.strip()
        if not sha or sha in seen:
            continue
        seen.add(sha)
        # Only blobs have content worth scanning.
        try:
            kind = _git("cat-file", "-t", sha, repo=repo).strip()
        except RuntimeError:
            continue
        if kind != "blob":
            continue
        path = sha_to_path.get(sha, "")
        if path and _should_skip(path):
            continue
        try:
            content = _git("cat-file", "-p", sha, repo=repo)
        except RuntimeError:
            continue
        prefix = f"{sha[:12]}:{path or '<blob>'}"
        findings.extend(
            scan_text(
                content,
                location_prefix=prefix,
                sentinels=sentinels,
                path=path,
            )
        )
    return findings


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _print_findings(findings: Iterable[Finding], stream=sys.stdout) -> int:
    count = 0
    for f in findings:
        print(f.render(), file=stream)
        count += 1
    return count


def run(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="scan_secrets",
        description="Canonical secret scanner for agents_memory (P0).",
    )
    parser.add_argument(
        "--tracked",
        action="store_true",
        help="scan all git-tracked files for known sentinels",
    )
    parser.add_argument(
        "--env-file",
        metavar="PATH",
        help="scan a single env file for known default values",
    )
    parser.add_argument(
        "--refs",
        metavar='"ref1 ref2"',
        help="scan blobs reachable from the given git refs (space-separated)",
    )
    parser.add_argument(
        "--repo",
        metavar="PATH",
        default=None,
        help="git repo root (defaults to current directory)",
    )
    parser.add_argument(
        "--fail-on-defaults",
        action="store_true",
        help="exit nonzero if any known insecure default/secret literal is found",
    )
    args = parser.parse_args(argv)

    if not (args.tracked or args.env_file or args.refs):
        parser.error("choose at least one of --tracked, --env-file, --refs")

    all_findings: list[Finding] = []
    try:
        if args.env_file:
            all_findings.extend(scan_env_file(args.env_file))
        if args.tracked:
            all_findings.extend(scan_tracked(repo=args.repo))
        if args.refs:
            refs = [r for r in args.refs.split() if r]
            all_findings.extend(scan_refs(refs, repo=args.repo))
    except FileNotFoundError as exc:
        print(f"error: file not found: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    n = _print_findings(all_findings)
    if n == 0:
        print("OK: no known insecure default secrets found.", file=sys.stderr)
        return 0

    print(
        f"\nFOUND {n} insecure default secret reference(s) above.",
        file=sys.stderr,
    )
    if args.fail_on_defaults:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
