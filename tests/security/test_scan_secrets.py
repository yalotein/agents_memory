"""Tests for the canonical secret scanner and the startup preflight guard.

These assert the two halves of P0 secret containment:

  * an env file full of known compromised defaults FAILS, and
  * an env file with obviously-fake fresh placeholders PASSES.

Both the scanner (``scan_secrets``) and the boot guard
(``preflight_secrets``) are exercised so a regression in either surfaces here.
"""

from __future__ import annotations

import importlib.util
import os
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SEC_DIR = os.path.join(REPO_ROOT, "scripts", "security")
FIXTURES = os.path.join(SEC_DIR, "fixtures")
INSECURE_ENV = os.path.join(FIXTURES, "insecure.env")
FRESH_ENV = os.path.join(FIXTURES, "fresh.env")


def _load(module_name: str, filename: str):
    """Load a module from scripts/security by absolute path."""
    if SEC_DIR not in sys.path:
        sys.path.insert(0, SEC_DIR)
    spec = importlib.util.spec_from_file_location(module_name, os.path.join(SEC_DIR, filename))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


scan_secrets = _load("scan_secrets", "scan_secrets.py")
preflight_secrets = _load("preflight_secrets", "preflight_secrets.py")


# --- fixtures exist -------------------------------------------------------


def test_fixtures_present():
    assert os.path.isfile(INSECURE_ENV), "insecure fixture missing"
    assert os.path.isfile(FRESH_ENV), "fresh fixture missing"


# --- scanner: env-file mode ----------------------------------------------


def test_scanner_flags_insecure_env():
    findings = scan_secrets.scan_env_file(INSECURE_ENV)
    assert findings, "scanner found no secrets in the insecure fixture"
    labels = {f.label for f in findings}
    # spot-check a few critical sentinels are caught
    assert "supabase.jwt_secret.default" in labels
    assert "ragflow.secret_key.default" in labels
    assert "supabase.realtime.db_enc_key.default" in labels


def test_scanner_clean_on_fresh_env():
    findings = scan_secrets.scan_env_file(FRESH_ENV)
    assert findings == [], f"fresh fixture should be clean, got: {[f.label for f in findings]}"


def test_scanner_does_not_leak_full_secret():
    findings = scan_secrets.scan_env_file(INSECURE_ENV)
    # redacted output must not contain the full JWT secret literal
    for f in findings:
        assert "your-super-secret-jwt-token-with-at-least-32-characters-long" not in f.redacted


# --- scanner: context suppression of curated known-defaults ---------------
#
# These exercise the false-positive fixes: a curated known-default literal
# documented in a comment, shipped in a ``.example``/``.template`` scaffold, or
# written as an obvious placeholder must NOT trip the gate, while real leaks
# still do.

# A synthetic, NON-real OpenRouter-shaped key used only to prove the live
# regex fires. It is fabricated (all-zero hex tail) -- not a real provider key.
FAKE_LIVE_OPENROUTER_KEY = "sk-or-v1-" + ("0" * 48)


def test_example_file_with_placeholder_does_not_trip():
    """A .example file whose curated-default value is a CHANGEME placeholder
    is clean (placeholder + .example context both suppress)."""
    text = "MYSQL_PASSWORD=infini_rag_flow_CHANGEME\n"
    findings = scan_secrets.scan_text(
        text,
        location_prefix="supabase-project/.env.example",
        path="supabase-project/.env.example",
    )
    assert findings == [], [f.label for f in findings]


def test_template_file_known_default_is_suppressed():
    """The exact infini_rag_flow literal in a .template scaffold is suppressed
    (it is scaffolding, not a live leak)."""
    text = "password: 'infini_rag_flow'\n"
    findings = scan_secrets.scan_text(
        text,
        location_prefix="ragflow/docker/service_conf.yaml.template",
        path="ragflow/docker/service_conf.yaml.template",
    )
    assert findings == [], [f.label for f in findings]


def test_comment_documenting_old_default_does_not_trip():
    """A comment documenting an old default value must not be flagged."""
    yaml_comment = "#   password: 'infini_rag_flow'  # old default\n"
    shell_comment = "# DB_ENC_KEY was the hardcoded 'supabaserealtime'\n"
    for line in (yaml_comment, shell_comment):
        findings = scan_secrets.scan_text(
            line,
            location_prefix="ragflow/conf/service_conf.yaml",
            path="ragflow/conf/service_conf.yaml",
        )
        assert findings == [], (line, [f.label for f in findings])


def test_regex_default_placeholder_is_suppressed():
    """A curated regex default (sk_a2a_...) written as a CHANGEME placeholder
    in real code/config is suppressed."""
    text = 'api_key: "sk_a2a_agent_alpha_CHANGEME"  # placeholder via env\n'
    findings = scan_secrets.scan_text(
        text,
        location_prefix="config/test_agents.yaml",
        path="config/test_agents.yaml",
    )
    assert findings == [], [f.label for f in findings]


def test_real_a2a_key_still_trips():
    """A genuine (non-placeholder) sk_a2a_ key is still flagged."""
    text = "A2A_API_KEY=sk_a2a_agent_alpha_test\n"
    findings = scan_secrets.scan_text(
        text,
        location_prefix="config/real.yaml",
        path="config/real.yaml",
    )
    labels = {f.label for f in findings}
    assert "a2a.api_key.sk_a2a_pattern" in labels


def test_generated_a2a_env_key_passes_only_env_file_scan(tmp_path):
    """The documented strong runtime format passes env checks but not source scans."""
    generated = "sk_a2a_" + "a1" * 24
    env_file = tmp_path / "secrets.env"
    env_file.write_text(f"A2A_ALPHA_KEY={generated}\n", encoding="utf-8")

    assert scan_secrets.scan_env_file(str(env_file)) == []

    source_findings = scan_secrets.scan_text(
        f"A2A_ALPHA_KEY={generated}\n",
        location_prefix="config/example.py",
        path="config/example.py",
    )
    assert "a2a.api_key.sk_a2a_pattern" in {f.label for f in source_findings}


def test_weak_a2a_env_key_still_fails(tmp_path):
    env_file = tmp_path / "secrets.env"
    env_file.write_text("A2A_API_KEY=sk_a2a_agent_alpha_test\n", encoding="utf-8")
    findings = scan_secrets.scan_env_file(str(env_file))
    assert "a2a.api_key.sk_a2a_pattern" in {f.label for f in findings}


# --- scanner: scope policy for curated known-defaults ---------------------
#
# Curated known-default sentinels are evaluated ONLY for in-scope paths:
# anything NOT under the vendored ``ragflow/`` tree, plus the whitelisted
# RAGFlow local-mod config files. Upstream vendored RAGFlow files carry
# upstream's OWN published defaults and must NOT trip our gate. Live-secret
# patterns remain global (flagged even inside ``ragflow/``).


def test_known_default_in_vendored_upstream_path_not_flagged():
    """A curated known-default literal in an upstream vendored RAGFlow path
    (e.g. ragflow/helm/values.yaml) is out of scope and NOT flagged."""
    text = "  password: infini_rag_flow\n  os_password: infini_rag_flow_OS_01\n"
    findings = scan_secrets.scan_text(
        text,
        location_prefix="ragflow/helm/values.yaml",
        path="ragflow/helm/values.yaml",
    )
    assert findings == [], [f.label for f in findings]


def test_known_default_in_other_vendored_paths_not_flagged():
    """The same curated default in assorted other vendored RAGFlow paths
    (docs, admin, agent, docker scripts) is out of scope and NOT flagged."""
    vendored_paths = (
        "ragflow/docs/configurations.md",
        "ragflow/admin/client/README.md",
        "ragflow/agent/tools/exesql.py",
        "ragflow/docker/README.md",
        "ragflow/docker/launch_backend_service.sh",
    )
    text = "password = infini_rag_flow\n"
    for p in vendored_paths:
        findings = scan_secrets.scan_text(
            text,
            location_prefix=p,
            path=p,
        )
        assert findings == [], (p, [f.label for f in findings])


def test_known_default_in_upstream_pure_service_conf_not_flagged():
    """``ragflow/conf/service_conf.yaml`` is byte-identical to upstream
    v0.27.2 again (the vendored sync 7afd3f2 reverted the old local-mod;
    ragflow/UPSTREAM.md records "Local modifications: None"). Upstream's own
    published defaults there are curated exactly like every other vendored
    upstream path: out of scope for known-default checks, so the tracked CI
    gate is not tripped by them. (Live-secret patterns still apply; see
    test_live_key_in_vendored_path_still_flagged.)"""
    # shape mirrors upstream v0.27.2 service_conf.yaml (values = upstream's
    # published loopback defaults; not live secrets)
    text = (
        "  password: 'infini_rag_flow'\n"
        "  os_password: 'infini_rag_flow_OS_01'\n"
        "  password: infini_rag_flow\n"
    )
    findings = scan_secrets.scan_text(
        text,
        location_prefix="ragflow/conf/service_conf.yaml",
        path="ragflow/conf/service_conf.yaml",
    )
    labels = {f.label for f in findings}
    assert "ragflow.shared_password.infini_rag_flow" not in labels, labels
    assert "ragflow.os_password.default" not in labels, labels


def test_known_default_in_supabase_inscope_path_is_flagged():
    """The same curated default in an in-scope (non-vendored) path
    (e.g. supabase-project/.env) IS flagged."""
    text = "MYSQL_PASSWORD=infini_rag_flow\n"
    findings = scan_secrets.scan_text(
        text,
        location_prefix="supabase-project/.env",
        path="supabase-project/.env",
    )
    labels = {f.label for f in findings}
    assert "ragflow.shared_password.infini_rag_flow" in labels, labels


def test_whitelist_covers_only_template_after_upstream_sync():
    """After the v0.27.2 vendored sync, ``ragflow/conf/service_conf.yaml`` is
    upstream-pure again (UPSTREAM.md: "Local modifications: None"), so only the
    deliberately maintained ``.template`` scaffold remains in the
    known-default whitelist."""
    assert scan_secrets._in_scope_for_known_defaults("ragflow/docker/service_conf.yaml.template")
    assert not scan_secrets._in_scope_for_known_defaults("ragflow/conf/service_conf.yaml")
    assert not scan_secrets._in_scope_for_known_defaults("ragflow/helm/values.yaml")


def test_tracked_service_conf_yaml_has_no_known_default_findings():
    """Regression guard for the CI tracked gate: the real tracked
    ``ragflow/conf/service_conf.yaml`` (upstream v0.27.2 published defaults)
    must scan clean of known-default findings."""
    conf = os.path.join(REPO_ROOT, "ragflow", "conf", "service_conf.yaml")
    with open(conf, encoding="utf-8") as fh:
        text = fh.read()
    findings = scan_secrets.scan_text(
        text,
        location_prefix="ragflow/conf/service_conf.yaml",
        path="ragflow/conf/service_conf.yaml",
    )
    assert findings == [], [f.label for f in findings]


def test_live_key_in_vendored_path_still_flagged():
    """A live sk-or-v1- key in a vendored RAGFlow path (e.g. ragflow/test/foo.py)
    IS still flagged -- live secrets are global, scope policy does not apply."""
    text = f'API_KEY = "{FAKE_LIVE_OPENROUTER_KEY}"\n'
    findings = scan_secrets.scan_text(
        text,
        location_prefix="ragflow/test/foo.py",
        path="ragflow/test/foo.py",
    )
    labels = {f.label for f in findings}
    assert "live.openrouter.api_key" in labels, labels


# --- scanner: live-secret detection EVERYWHERE ----------------------------


def test_live_key_trips_in_template_file():
    """A live sk-or-v1- key DOES trip even inside a .template file."""
    text = f'api_key: "{FAKE_LIVE_OPENROUTER_KEY}"\n'
    findings = scan_secrets.scan_text(
        text,
        location_prefix="ragflow/docker/service_conf.yaml.template",
        path="ragflow/docker/service_conf.yaml.template",
    )
    labels = {f.label for f in findings}
    assert "live.openrouter.api_key" in labels, labels


def test_live_key_trips_in_comment():
    """A live sk-or-v1- key DOES trip even when commented out."""
    text = f"# leftover: {FAKE_LIVE_OPENROUTER_KEY}\n"
    findings = scan_secrets.scan_text(
        text,
        location_prefix="ragflow/test/foo.py",
        path="ragflow/test/foo.py",
    )
    labels = {f.label for f in findings}
    assert "live.openrouter.api_key" in labels, labels


def test_live_key_placeholder_does_not_trip():
    """A placeholder-shaped live key (contains <YOUR...>) is NOT flagged."""
    text = 'api_key: "sk-or-v1-<YOUR_OPENROUTER_KEY_HERE>"\n'
    findings = scan_secrets.scan_text(
        text,
        location_prefix="config/x.yaml",
        path="config/x.yaml",
    )
    assert findings == [], [f.label for f in findings]


def test_live_jwt_token_detected():
    """A three-segment JWT is caught by the live catch-all."""
    text = "TOKEN=eyJabcdefghij.eyKlmnopqrst.SiGnAtUrEvAlUe123\n"
    findings = scan_secrets.scan_text(
        text,
        location_prefix="config/x.yaml",
        path="config/x.yaml",
    )
    labels = {f.label for f in findings}
    assert "live.jwt.token" in labels, labels


def test_live_supabase_sb_key_detected():
    """An sb_publishable_/sb_secret_ key is caught everywhere unless placeholder."""
    real = "SUPABASE_KEY=sb_secret_AbCdEf0123456789AbCdEf01\n"
    findings = scan_secrets.scan_text(
        real,
        location_prefix="config/x.yaml",
        path="config/x.yaml",
    )
    assert "live.supabase.publishable_or_secret_key" in {f.label for f in findings}


# --- scanner: CLI exit codes ---------------------------------------------


def test_scanner_cli_fails_on_defaults():
    rc = scan_secrets.run(["--env-file", INSECURE_ENV, "--fail-on-defaults"])
    assert rc == 1


def test_scanner_cli_clean_exit_zero():
    rc = scan_secrets.run(["--env-file", FRESH_ENV, "--fail-on-defaults"])
    assert rc == 0


# --- preflight guard ------------------------------------------------------


def test_preflight_refuses_insecure_env():
    rc = preflight_secrets.preflight(env_file=INSECURE_ENV, verbose=False)
    assert rc == 1


def test_preflight_allows_fresh_env():
    rc = preflight_secrets.preflight(env_file=FRESH_ENV, verbose=False)
    assert rc == 0


def test_preflight_cli_insecure_nonzero():
    rc = preflight_secrets.run(["--env-file", INSECURE_ENV])
    assert rc == 1


def test_preflight_cli_fresh_zero():
    rc = preflight_secrets.run(["--env-file", FRESH_ENV])
    assert rc == 0
