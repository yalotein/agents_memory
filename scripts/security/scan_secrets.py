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

# ---------------------------------------------------------------------------
# Sentinel catalogue (the source of truth).
#
# Each Sentinel is a known-compromised default literal. ``label`` is the
# redacted name used in reports/plans; ``pattern`` is a compiled regex that
# matches the literal in file content. Set ``regex=True`` if ``pattern`` is a
# real regex; otherwise it is treated as a fixed string and escaped.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Sentinel:
    label: str
    pattern: str
    regex: bool = False
    # When True this is a *live-secret* pattern (e.g. a real provider API key
    # shape), not a curated known-default literal. Live patterns are flagged
    # EVERYWHERE -- including comments and ``.example``/``.template`` files --
    # because a real key committed anywhere is a leak. They are only ignored
    # when the matched value is an obvious placeholder (see ``_is_placeholder``).
    #
    # When False (the default) this is a curated known-default sentinel: a
    # value already published in this repo's history whose only purpose is
    # detection. Such matches are *context-suppressed* (see
    # ``_suppress_known_default``) when they appear in a comment, in an
    # ``.example``/``.template`` file, or as an obvious placeholder, so the
    # P0 gate is not tripped by documentation, examples, or scaffolding.
    live: bool = False
    # Optional: human-readable note used in reports/plans.
    note: str = ""

    def compile(self) -> re.Pattern[str]:
        body = self.pattern if self.regex else re.escape(self.pattern)
        return re.compile(body)


# NOTE: ordering is by source for readability only; detection is order-free.
SENTINELS: tuple[Sentinel, ...] = (
    # --- RAGFlow conf/service_conf.yaml -----------------------------------
    Sentinel(
        "ragflow.secret_key.default",
        "ragflow-dev-secret-key-please-change-20251218",
        note="RAGFlow token signing key committed in service_conf.yaml",
    ),
    Sentinel(
        "ragflow.shared_password.infini_rag_flow",
        "infini_rag_flow",
        note="default mysql/minio/es/redis password reused across RAGFlow",
    ),
    Sentinel(
        "ragflow.os_password.default",
        "infini_rag_flow_OS_01",
        note="default OpenSearch password in service_conf.yaml",
    ),
    # --- Supabase .env (.env.example / .env.old) --------------------------
    Sentinel(
        "supabase.jwt_secret.default",
        "your-super-secret-jwt-token-with-at-least-32-characters-long",
        note="Supabase demo JWT_SECRET; anyone can forge tokens",
    ),
    Sentinel(
        "supabase.anon_key.demo_jwt",
        # demo "anon" role JWT shipped by supabase self-host kit
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyAgCiAgICAicm9sZSI6ICJhbm9u"
        "[A-Za-z0-9_.\\-]*dc_X5iR_VP_qT0zsiyj_I_OZ2T9FtRU2BBNWN8Bu4GE",
        regex=True,
        note="Supabase demo ANON_KEY JWT",
    ),
    Sentinel(
        "supabase.service_role_key.demo_jwt",
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyAgCiAgICAicm9sZSI6ICJzZXJ2"
        "[A-Za-z0-9_.\\-]*DaYlNEoUrrEn2Ig7tqibS-PHK5vgusbcbo7X36XVt4Q",
        regex=True,
        note="Supabase demo SERVICE_ROLE_KEY JWT",
    ),
    Sentinel(
        "supabase.dashboard_password.default",
        "this_password_is_insecure_and_should_be_updated",
        note="Supabase Studio dashboard default password",
    ),
    Sentinel(
        "supabase.secret_key_base.default",
        "UpNVntn3cDxHJpq99YMc1T1AQgQpc8kfYTuRgBiYa15BLrx8etQoXz3gZv1/u2oq",
        note="Supabase SECRET_KEY_BASE demo value",
    ),
    Sentinel(
        "supabase.vault_enc_key.default",
        "your-32-character-encryption-key",
        note="Supabase VAULT_ENC_KEY placeholder used as a real value",
    ),
    Sentinel(
        "supabase.pg_meta_crypto_key.default",
        "your-encryption-key-32-chars-min",
        note="Supabase PG_META_CRYPTO_KEY placeholder used as a real value",
    ),
    Sentinel(
        "supabase.postgres_password.example_default",
        "your-super-secret-and-long-postgres-password",
        note="Supabase POSTGRES_PASSWORD demo default (.env.example)",
    ),
    Sentinel(
        "supabase.postgres_password.envold_literal",
        "asdfghjkl0987654321",
        note="committed POSTGRES_PASSWORD literal in .env.old",
    ),
    Sentinel(
        "supabase.logflare_public.default",
        "your-super-secret-and-long-logflare-key-public",
        note="Supabase LOGFLARE_PUBLIC_ACCESS_TOKEN default",
    ),
    Sentinel(
        "supabase.logflare_private.default",
        "your-super-secret-and-long-logflare-key-private",
        note="Supabase LOGFLARE_PRIVATE_ACCESS_TOKEN default",
    ),
    # --- Supabase docker-compose.yml hard-coded value ---------------------
    Sentinel(
        "supabase.realtime.db_enc_key.default",
        "supabaserealtime",
        note="DB_ENC_KEY hard-coded in supabase-project/docker-compose.yml",
    ),
    # --- A2A test-fleet API keys ------------------------------------------
    Sentinel(
        "a2a.api_key.sk_a2a_pattern",
        r"sk_a2a_[A-Za-z0-9_]+",
        regex=True,
        note="committed A2A agent API keys (.env.a2a / compose / test config)",
    ),
    # --- Hosted Supabase project identifiers + keys in scripts/ -----------
    Sentinel(
        "scripts.hosted_supabase.project_url",
        "onmsolyfvldzgortcvup.supabase.co",
        note="hosted Supabase project URL hard-coded in scripts/*.py",
    ),
    Sentinel(
        "scripts.hosted_supabase.publishable_key",
        "sb_publishable_ndYGJtXrYvMRvlUIhm6RrA_X_yGSXXn",
        note="hosted Supabase publishable key in scripts/supabase_login.py",
    ),
    Sentinel(
        "scripts.hosted_supabase.test_jwt",
        # the specific hard-coded test JWT in setup_provisioning.py
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ0ZXN0LXVzZXItMDAx"
        "[A-Za-z0-9_.\\-]*a4F1MAZnspi0R_VnkwCrFYoJEqTo7L-ZH3BPvwKD6nY",
        regex=True,
        note="hard-coded test JWT in scripts/setup_provisioning.py",
    ),
    # --- Tracked private key material -------------------------------------
    Sentinel(
        "pem.rsa_private_key.header",
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----",
        regex=True,
        note="committed private key material (e.g. ragflow/conf/private.pem)",
    ),
    # --- Live provider-key shapes (flagged EVERYWHERE; see Sentinel.live) ---
    # These are NOT known defaults: they match the *shape* of a real, live
    # secret. A match here means a genuine key was committed -- including in a
    # comment or a ``.example``/``.template`` file -- so it is reported unless
    # the matched value is an obvious placeholder. The OpenRouter key in
    # ``ragflow/docker/service_conf.yaml.template`` is the canonical example.
    Sentinel(
        "live.openrouter.api_key",
        r"sk-or-v1-[A-Za-z0-9]{20,}",
        regex=True,
        live=True,
        note="live OpenRouter API key (sk-or-v1-...) committed in the tree",
    ),
    Sentinel(
        "live.openai_style.api_key",
        # Generic OpenAI-style "sk-" key. Ordered AFTER the OpenRouter rule so
        # that key is reported under its specific label too. Requires a hyphen
        # after "sk", so it never matches "sk_a2a_..." style A2A keys.
        r"sk-[A-Za-z0-9]{20,}",
        regex=True,
        live=True,
        note="live OpenAI-style API key (sk-...) committed in the tree",
    ),
    Sentinel(
        "live.supabase.publishable_or_secret_key",
        r"sb_(?:publishable|secret)_[A-Za-z0-9]{20,}",
        regex=True,
        live=True,
        note="live Supabase publishable/secret key (sb_...) committed in the tree",
    ),
    Sentinel(
        "live.jwt.token",
        # Any three-segment base64url JWT. Demo Supabase JWTs are also caught by
        # their specific known-default sentinels above; this is the catch-all so
        # a freshly-minted, real JWT committed anywhere is still detected.
        r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
        regex=True,
        live=True,
        note="live JWT (three base64url segments) committed in the tree",
    ),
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
    "scripts/security/fixtures/",
    "tests/security/",
)


def _should_skip(path: str) -> bool:
    low = path.lower()
    if low.endswith(_SKIP_SUFFIXES):
        return True
    return any(s in low for s in _SKIP_SUBSTRINGS)


# ---------------------------------------------------------------------------
# Scope policy: curated known-defaults vs. live secrets
#
# This scanner enforces TWO different scopes depending on the sentinel kind:
#
#   * LIVE secret sentinels (``Sentinel.live`` -- sk-or-v1-, sk-, sb_*, eyJ
#     JWTs): evaluated against EVERY tracked file, everywhere, including under
#     the vendored ``ragflow/`` tree. A real, forgeable key committed anywhere
#     is a leak regardless of provenance, so these are GLOBAL.
#
#   * CURATED KNOWN-DEFAULT sentinels (the ``infini_rag_flow`` family, the
#     RAGFlow dev ``secret_key`` default, the Supabase demo literals, etc.):
#     evaluated ONLY for IN-SCOPE paths. "In scope" means a tracked path that
#     this project owns and can fix: anything NOT under ``ragflow/``, PLUS the
#     whitelisted RAGFlow local-mod config file we deliberately maintain
#     (``ragflow/docker/service_conf.yaml.template``).
#
# WHY exclude the rest of ``ragflow/`` from known-default checks: those are
# *upstream's own published defaults in upstream's own docs/helm/scripts*
# (e.g. ``ragflow/helm/values.yaml``, ``ragflow/docs/**``, ``ragflow/admin/**``,
# ``ragflow/agent/**``, ``ragflow/docker/README.md``,
# ``ragflow/docker/launch_backend_service.sh``). The repo rule is to not touch
# vendored code beyond documented local mods, so editing upstream to silence
# these is out of bounds -- and they are not OUR leak to fix. They must not fail
# our gate. Vendored files remain fully subject to the LIVE checks above, so a
# genuine API key accidentally committed into ``ragflow/`` is still caught.
#
# NOTE on ``ragflow/conf/service_conf.yaml``: it used to be a maintained
# local-mod (CHANGEME placeholders rendered from env), hence it was whitelisted
# here. The v0.27.2 vendored sync (commit ``7afd3f2``, 2026-09-26) reverted it
# to upstream's own content, and ``ragflow/UPSTREAM.md`` records the tree as
# byte-identical to upstream (no local mods). It is therefore curated like any
# other vendored upstream path: out of scope for known-default checks.
# ---------------------------------------------------------------------------

# Vendored upstream tree: known-default sentinels are NOT evaluated here ...
_VENDORED_PREFIX = "ragflow/"

# ... except for this whitelisted local-mod config file, which this project
# owns and edits, so it stays in scope for known-default checks.
# ``ragflow/conf/service_conf.yaml`` is deliberately NOT here: since the
# v0.27.2 vendored sync it is byte-identical to upstream (see UPSTREAM.md),
# i.e. vendored content curated by the out-of-scope rule above.
_VENDORED_KNOWN_DEFAULT_WHITELIST = frozenset(
    {
        "ragflow/docker/service_conf.yaml.template",
    }
)


def _normalize_path(path: str) -> str:
    """Normalize a path for scope comparison (forward slashes, no ``./``)."""
    p = path.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def _in_scope_for_known_defaults(path: str) -> bool:
    """True if curated KNOWN-DEFAULT sentinels apply to ``path``.

    In scope: any path NOT under the vendored ``ragflow/`` tree, plus the
    whitelisted RAGFlow local-mod config file. Everything else under
    ``ragflow/`` is upstream vendored and excluded from known-default checks
    (but still subject to LIVE checks elsewhere).
    """
    norm = _normalize_path(path)
    if not norm.startswith(_VENDORED_PREFIX):
        return True
    return norm in _VENDORED_KNOWN_DEFAULT_WHITELIST


# ---------------------------------------------------------------------------
# Context suppression for curated known-default sentinels
#
# A curated default literal documented in a comment, shipped in a
# ``.example``/``.template`` scaffold, or written as an obvious placeholder is
# NOT a live leak -- suppress it so the P0 gate is not tripped by docs/examples.
# Live-secret patterns (``Sentinel.live``) are exempt from comment/example
# suppression: a real key committed anywhere is always a leak. They are only
# suppressed when the matched value itself is an obvious placeholder.
# ---------------------------------------------------------------------------

# File suffixes whose committed values are scaffolding, not real config.
_EXAMPLE_SUFFIXES = (".example", ".template")

# Case-insensitive markers that make a matched value an obvious placeholder
# rather than a real secret (e.g. "sk_a2a_agent_alpha_CHANGEME",
# "your-anon-key-here", "<YOUR_TOKEN>").
_PLACEHOLDER_MARKERS = (
    "changeme",
    "your-",
    "<",
    "example",
    "placeholder",
)


def _is_placeholder(value: str) -> bool:
    """True if ``value`` is an obviously-fake placeholder, not a real secret."""
    low = value.lower()
    return any(marker in low for marker in _PLACEHOLDER_MARKERS)


def _path_is_example(path: str) -> bool:
    """True if ``path`` ends in a scaffolding suffix (.example / .template)."""
    return path.lower().endswith(_EXAMPLE_SUFFIXES)


# A line is a comment when, after optional leading whitespace, it begins with a
# comment marker (``#`` for YAML/shell/Python/Dockerfile, ``//`` for JS-ish).
_COMMENT_RE = re.compile(r"^\s*(#|//)")


def _line_is_comment(line: str) -> bool:
    """True if the whole line is a YAML/shell/Python/JS comment."""
    return bool(_COMMENT_RE.match(line))


def _suppress(sentinel: Sentinel, matched: str, line: str, path: str) -> bool:
    """Decide whether a raw regex match should be ignored.

    Suppression rules, by sentinel kind:

    * **Live-secret patterns** (``sentinel.live``): a real key committed
      anywhere is a leak, so they are flagged in comments and
      ``.example``/``.template`` files too. They are suppressed ONLY when the
      matched value is itself an obvious placeholder
      (e.g. ``sk-or-v1-<YOUR_KEY>``).
    * **Curated regex defaults** (``sentinel.regex`` and not ``live``): the
      matched value varies (e.g. ``sk_a2a_<name>``), so an obvious-placeholder
      value (``sk_a2a_agent_alpha_CHANGEME``) is suppressed -- as well as
      comment / ``.example`` / ``.template`` context.
    * **Curated fixed-string defaults** (the exact compromised literal): the
      match IS the leaked literal, so a *placeholder check on the value is NOT
      applied* -- some real Supabase demo defaults (e.g.
      ``your-super-secret-jwt-token-...``) deceptively look like placeholders
      yet ship as live values and MUST fail. These are suppressed only by
      comment / ``.example`` / ``.template`` context.
    """
    if sentinel.live:
        return _is_placeholder(matched)
    # Curated known-default sentinel: only evaluated for in-scope paths. Matches
    # in the vendored upstream ``ragflow/`` tree (outside the whitelisted
    # local-mod config files) are upstream's own published defaults and are out
    # of scope for this project -- suppress them so the gate isn't tripped by
    # vendored docs/helm/scripts.
    if not _in_scope_for_known_defaults(path):
        return True
    # In scope -> context suppression (comments / examples / placeholders).
    if _line_is_comment(line):
        return True
    if _path_is_example(path):
        return True
    # Placeholder-value suppression applies only to variable (regex) defaults,
    # never to exact-literal defaults (which are the leak themselves).
    return bool(sentinel.regex and _is_placeholder(matched))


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
