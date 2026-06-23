#!/usr/bin/env bash
# =============================================================================
# verify_supabase.sh — smoke-test the agents_memory <-> Supabase integration
# =============================================================================
# One command instead of manually re-reading secrets.env / the auth code / tests.
# Confirms the orchestrator is wired to the (Pigsty) Supabase using ONLY
# SUPABASE_URL + SUPABASE_ANON_KEY, and that the real auth path works live.
#
# Usage:
#   scripts/verify_supabase.sh
#       → posture + reachability + a REAL negative verify (garbage token -> 401)
#         + unit tests + lint. On the Pigsty host (when /opt/supabase/.env is
#         readable) ALSO runs a self-contained positive round-trip: creates a
#         disposable user, verifies, and deletes it. No hardcoded keys.
#
#   TEST_EMAIL=u@example.com TEST_PASSWORD=secret scripts/verify_supabase.sh
#       → positive round-trip against an existing user instead (no admin key).
#
# Keys are always READ from their source (secrets.env for the app's URL+anon;
# $PIGSTY_ENV for the disposable-user admin ops) — never hardcoded, so this
# survives a key rotation.
#
# Env it reads (from secrets.env, sourced automatically):
#   SUPABASE_URL, SUPABASE_ANON_KEY        (required)
#   JWT_SECRET, SUPABASE_SERVICE_ROLE_KEY  (expected ABSENT — url+anon only)
# Optional: PIGSTY_ENV (default /opt/supabase/.env) — source of the Pigsty
#   SERVICE_ROLE_KEY used only to create/delete the disposable test user.
#
# Exit code: 0 if all checks pass, 1 otherwise.
# Docs: docs/SUPABASE_PIGSTY_INTEGRATION.md
# =============================================================================
set -uo pipefail

cd "$(git rev-parse --show-toplevel 2>/dev/null || echo .)"

PASS=0; FAIL=0; SKIP=0
ok()   { printf '  \033[32m✅ %s\033[0m\n' "$*"; PASS=$((PASS+1)); }
bad()  { printf '  \033[31m❌ %s\033[0m\n' "$*"; FAIL=$((FAIL+1)); }
skip() { printf '  \033[33m–  %s\033[0m\n' "$*"; SKIP=$((SKIP+1)); }
hdr()  { printf '\n\033[1m== %s ==\033[0m\n' "$*"; }

PY=python

# Source of truth for the Pigsty Supabase's own keys (only used, when present,
# for the optional self-contained positive test: create + delete a disposable
# user). Never hardcode key values — read them from here. Override with PIGSTY_ENV=.
PIGSTY_ENV="${PIGSTY_ENV:-/opt/supabase/.env}"

# Read KEY=value from a dotenv file (no quotes expected on Supabase key lines).
_dotenv_get() { grep -E "^$2=" "$1" 2>/dev/null | head -1 | sed -E "s/^$2=//"; }

# Disposable-user cleanup (kept bulletproof via an EXIT trap).
_PROBE_ID=""; _PROBE_SVC=""
_cleanup_probe() {
  [ -n "$_PROBE_ID" ] && curl -s -o /dev/null -X DELETE \
    "${SUPABASE_URL:-}/auth/v1/admin/users/$_PROBE_ID" \
    -H "apikey: $_PROBE_SVC" -H "Authorization: Bearer $_PROBE_SVC" 2>/dev/null
  _PROBE_ID=""
}
trap _cleanup_probe EXIT

# The real app round-trip: password_login -> verify_token -> tenant_for.
# Reads TEST_EMAIL/TEST_PASSWORD from env; uses only SUPABASE_URL + anon.
_roundtrip_py() {
  $PY - <<'PY'
import importlib, os
gotrue = importlib.import_module("extensions.custom_services.langchain_agent.auth.gotrue")
jv     = importlib.import_module("extensions.custom_services.langchain_agent.auth.jwt_verify")
prov   = importlib.import_module("extensions.custom_services.langchain_agent.auth.provisioning")
sess   = gotrue.password_login(os.environ["TEST_EMAIL"], os.environ["TEST_PASSWORD"])
claims = jv.verify_token(sess["access_token"])
rec    = prov.tenant_for(claims)
assert claims.get("sub") and claims["sub"] == rec["tenant_id"], claims
assert rec["provisioned"] is False, rec
print(f"     login+verify ok: sub={claims['sub']} email={claims.get('email')} provisioned={rec['provisioned']}")
PY
}

# Load the app's env (SUPABASE_URL + SUPABASE_ANON_KEY). secrets.env has
# JWT_SECRET / SERVICE_ROLE_KEY commented out, so they stay unset here.
if [ -f ./secrets.env ]; then
  set -a; . ./secrets.env >/dev/null 2>&1; set +a
else
  bad "secrets.env not found at repo root"
fi

# ----------------------------------------------------------------------------
hdr "1. Credential posture — only URL + anon"
[ -n "${SUPABASE_URL:-}" ]      && ok "SUPABASE_URL set ($SUPABASE_URL)"            || bad "SUPABASE_URL unset"
[ -n "${SUPABASE_ANON_KEY:-}" ] && ok "SUPABASE_ANON_KEY set (${#SUPABASE_ANON_KEY} chars)" || bad "SUPABASE_ANON_KEY unset"
[ -z "${JWT_SECRET:-}" ]                 && ok "JWT_SECRET absent (app verifies remotely)"      || bad "JWT_SECRET present — app must not need it"
[ -z "${SUPABASE_SERVICE_ROLE_KEY:-}" ]  && ok "SUPABASE_SERVICE_ROLE_KEY absent"               || bad "service-role key present — app must not hold it"

# ----------------------------------------------------------------------------
hdr "2. Pigsty GoTrue reachable"
if [ -n "${SUPABASE_URL:-}" ] && [ -n "${SUPABASE_ANON_KEY:-}" ]; then
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 8 \
        "$SUPABASE_URL/auth/v1/health" -H "apikey: $SUPABASE_ANON_KEY" 2>/dev/null)
  [ "$code" = "200" ] && ok "GET /auth/v1/health -> 200" || bad "GET /auth/v1/health -> ${code:-no-response}"
else
  skip "GoTrue check (URL/anon not set)"
fi

# ----------------------------------------------------------------------------
hdr "3. Real verify_token — negative (no user created)"
if $PY - <<'PY' 2>/dev/null
import importlib, sys
jv = importlib.import_module("extensions.custom_services.langchain_agent.auth.jwt_verify")
# empty token: rejected with no network
try:
    jv.verify_token("")
    sys.exit(11)
except jv.AuthError:
    pass
# garbage token against the REAL GoTrue: must be 401
try:
    jv.verify_token("garbage.token.value")
    sys.exit(12)            # accepted -> fail
except jv.AuthError as e:
    sys.exit(0 if e.status_code == 401 else 13)
PY
then ok "empty -> AuthError; garbage -> live 401"
else bad "negative verify_token check failed (rc=$?)"
fi

# ----------------------------------------------------------------------------
hdr "4. Real verify_token — positive round-trip"
if [ -n "${TEST_EMAIL:-}" ] && [ -n "${TEST_PASSWORD:-}" ]; then
  # (a) Operator-supplied existing user — no admin key needed.
  if _roundtrip_py; then ok "password_login -> verify_token -> tenant_for (TEST_EMAIL)"
  else bad "positive round-trip failed (check TEST_EMAIL/TEST_PASSWORD)"; fi
elif [ -r "$PIGSTY_ENV" ] && [ -n "${SUPABASE_URL:-}" ] && [ -n "${SUPABASE_ANON_KEY:-}" ]; then
  # (b) Self-contained on the Pigsty host: create a disposable user (anon signup),
  #     run the round-trip, then delete it. Keys are READ from $PIGSTY_ENV — never
  #     hardcoded — so this survives a key rotation.
  _PROBE_SVC=$(_dotenv_get "$PIGSTY_ENV" SERVICE_ROLE_KEY)
  pemail="__verify_probe_$$@example.invalid"; ppw="Probe-$$-${RANDOM}-Ab1!"
  _PROBE_ID=$(curl -s -X POST "$SUPABASE_URL/auth/v1/signup" \
        -H "apikey: $SUPABASE_ANON_KEY" -H "Content-Type: application/json" \
        -d "{\"email\":\"$pemail\",\"password\":\"$ppw\"}" \
        | $PY -c 'import sys,json; print(json.load(sys.stdin).get("user",{}).get("id",""))' 2>/dev/null)
  if [ -z "$_PROBE_ID" ] || [ -z "$_PROBE_SVC" ]; then
    bad "self-test setup failed (signup id='${_PROBE_ID}', service key read from $PIGSTY_ENV: $([ -n "$_PROBE_SVC" ] && echo yes || echo no))"
  else
    if TEST_EMAIL="$pemail" TEST_PASSWORD="$ppw" _roundtrip_py; then
      ok "self-test: signup -> login -> verify -> tenant_for (disposable user)"
    else
      bad "self-test round-trip failed"
    fi
    dc=$(curl -s -o /dev/null -w "%{http_code}" -X DELETE \
         "$SUPABASE_URL/auth/v1/admin/users/$_PROBE_ID" \
         -H "apikey: $_PROBE_SVC" -H "Authorization: Bearer $_PROBE_SVC")
    [ "$dc" = "200" ] && { ok "disposable user deleted"; _PROBE_ID=""; } \
                      || bad "disposable user cleanup -> $dc (id $_PROBE_ID)"
  fi
else
  skip "positive round-trip — set TEST_EMAIL/TEST_PASSWORD, or run on the Pigsty host (need \$PIGSTY_ENV readable: $PIGSTY_ENV)"
fi

# ----------------------------------------------------------------------------
hdr "5. Auth unit tests + lint"
if $PY -m pytest tests/test_auth_lib.py tests/test_auth_app.py -q >/tmp/.verify_supa_pytest 2>&1; then
  ok "pytest auth suite: $(grep -oE '[0-9]+ passed' /tmp/.verify_supa_pytest | tail -1)"
else
  bad "pytest auth suite failed — see /tmp/.verify_supa_pytest"; tail -5 /tmp/.verify_supa_pytest
fi
if command -v ruff >/dev/null 2>&1; then
  if ruff check extensions/custom_services/langchain_agent/auth/ tests/test_auth_lib.py tests/test_auth_app.py >/dev/null 2>&1; then
    ok "ruff clean"
  else
    bad "ruff reported issues"
  fi
else
  skip "ruff not installed"
fi

# ----------------------------------------------------------------------------
printf '\n\033[1m== summary ==\033[0m\n'
printf '  passed: %d   failed: %d   skipped: %d\n' "$PASS" "$FAIL" "$SKIP"
[ "$FAIL" -eq 0 ] && { printf '\033[32mintegration OK\033[0m\n'; exit 0; } \
                  || { printf '\033[31mintegration has problems\033[0m\n'; exit 1; }
