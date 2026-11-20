"""Sentinel catalogue and scope/suppression rules for the secret scanner.

A pure move out of ``scan_secrets.py`` (P7-1), which re-exports these names unchanged.
Every sentinel is an already-compromised default or a live-key shape whose only
purpose is detection.
"""

from __future__ import annotations

import re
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
