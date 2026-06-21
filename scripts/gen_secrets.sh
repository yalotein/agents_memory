#!/bin/sh
# =============================================================================
# scripts/gen_secrets.sh — mint strong random values into secrets.env.
#
#     ./scripts/gen_secrets.sh
#
# - Creates <repo-root>/secrets.env from secrets.env.example if it doesn't exist.
# - Backs up any existing secrets.env to secrets.env.bak first.
# - Fills every AUTO-GENERATABLE secret IN PLACE with a fresh strong random,
#   ONLY where the current value is still a CHANGEME/placeholder (so re-running
#   never clobbers values you've already set or filled by hand).
# - The Supabase key set is generated via supabase-project/utils/generate-keys.sh
#   so the JWT triad (JWT_SECRET -> ANON_KEY / SERVICE_ROLE_KEY) stays derived.
# - Provider/hosted secrets (RAGFLOW_LLM_API_KEY, OPENAI_API_KEY, SUPABASE_URL,
#   SUPABASE_ANON_KEY) are LEFT as placeholders — only you have them.
#   (The per-user SUPABASE_USER_JWT is NOT in secrets.env — mint it at runtime
#   via scripts/supabase_login.py; the scripts read it from env / ~/.supabase_jwt.)
# - NEVER echoes a secret value; prints only WHICH vars were set vs left.
#
# Safe to run repeatedly. Requires openssl (and python3 for the strong tokens).
# =============================================================================
set -eu

ROOT="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "${ROOT}" ]; then
    ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
fi

EXAMPLE="${ROOT}/secrets.env.example"
TARGET="${ROOT}/secrets.env"
GENKEYS="${ROOT}/supabase-project/utils/generate-keys.sh"

if ! command -v openssl >/dev/null 2>&1; then
    echo "ERROR: openssl is required but not found." >&2
    exit 1
fi

# --- create / back up secrets.env --------------------------------------------
if [ -f "${TARGET}" ]; then
    cp -f "${TARGET}" "${TARGET}.bak"
    echo "Backed up existing secrets.env -> secrets.env.bak"
else
    if [ ! -f "${EXAMPLE}" ]; then
        echo "ERROR: ${EXAMPLE} not found; cannot bootstrap secrets.env." >&2
        exit 1
    fi
    cp -f "${EXAMPLE}" "${TARGET}"
    echo "Created secrets.env from secrets.env.example"
fi

# --- helpers -----------------------------------------------------------------
# Is the CURRENT value of $1 in secrets.env still a placeholder we may fill?
# Matches scan_secrets.py markers (changeme / your- / < / example / placeholder)
# or an empty value. Returns 0 (true) when fillable.
_current_is_placeholder() {
    # $1 = var name
    _line="$(grep -E "^$1=" "${TARGET}" 2>/dev/null | head -n1 || true)"
    [ -z "${_line}" ] && return 1            # var not present -> don't touch
    _val="${_line#*=}"
    [ -z "${_val}" ] && return 0
    _lc="$(printf '%s' "${_val}" | tr '[:upper:]' '[:lower:]')"
    case "${_lc}" in
        *changeme*|*your-*|*'<'*|*example*|*placeholder*) return 0 ;;
        *) return 1 ;;
    esac
}

# Replace VALUE for KEY in secrets.env without echoing the value.
# $1 = var name, $2 = value. Uses '|' delimiter (safe: base64/base64url/hex
# never contain '|'). Escapes '&' and '\' on the replacement side for sed.
_set_var() {
    _k="$1"
    _v="$2"
    _esc="$(printf '%s' "${_v}" | sed -e 's/[\\&|]/\\&/g')"
    # portable in-place edit (BSD/GNU): write to temp then move
    _tmp="${TARGET}.sed.$$"
    sed -e "s|^${_k}=.*\$|${_k}=${_esc}|" "${TARGET}" > "${_tmp}"
    mv -f "${_tmp}" "${TARGET}"
}

SET_LIST=""
SKIP_LIST=""

_maybe_set() {
    # $1 = var name, $2 = value
    if _current_is_placeholder "$1"; then
        _set_var "$1" "$2"
        SET_LIST="${SET_LIST} $1"
    else
        SKIP_LIST="${SKIP_LIST} $1"
    fi
}

# Strong URL-safe token (>=32 chars). Prefer python3's secrets.token_urlsafe(48);
# fall back to openssl base64url if python3 is unavailable.
_gen_token() {
    if command -v python3 >/dev/null 2>&1; then
        python3 -c 'import secrets; print(secrets.token_urlsafe(48))'
    else
        openssl rand -base64 48 | tr '+/' '-_' | tr -d '=\n'
    fi
}

_gen_hex() {
    openssl rand -hex "$1"
}

# --- A2A keys (sk_a2a_<hex>) -------------------------------------------------
for _ak in A2A_ALPHA_KEY A2A_BETA_KEY A2A_GAMMA_KEY A2A_API_KEY; do
    _maybe_set "${_ak}" "sk_a2a_$(_gen_hex 24)"
done

# --- RAGFlow store passwords + secret key ------------------------------------
_maybe_set RAGFLOW_SECRET_KEY "$(_gen_token)"
_maybe_set MYSQL_PASSWORD "$(_gen_hex 24)"
_maybe_set MINIO_PASSWORD "$(_gen_hex 24)"
_maybe_set ELASTIC_PASSWORD "$(_gen_hex 24)"
_maybe_set OPENSEARCH_PASSWORD "$(_gen_hex 24)"
_maybe_set REDIS_PASSWORD "$(_gen_hex 24)"

# --- Supabase set: reuse generate-keys.sh so the JWT triad stays derived -----
if [ -f "${GENKEYS}" ]; then
    # generate-keys.sh, when stdin is NOT a tty, prints KEY=value lines and
    # exits 0 BEFORE prompting to edit any .env. Capture without echoing.
    GENOUT="$(sh "${GENKEYS}" < /dev/null 2>/dev/null || true)"

    # Pull a single value for a given key out of the captured output.
    _from_genout() {
        printf '%s\n' "${GENOUT}" | grep -E "^$1=" | head -n1 | cut -d= -f2-
    }

    for _sk in \
        JWT_SECRET ANON_KEY SERVICE_ROLE_KEY \
        POSTGRES_PASSWORD DASHBOARD_PASSWORD \
        SECRET_KEY_BASE VAULT_ENC_KEY PG_META_CRYPTO_KEY DB_ENC_KEY \
        LOGFLARE_PUBLIC_ACCESS_TOKEN LOGFLARE_PRIVATE_ACCESS_TOKEN \
        MINIO_ROOT_USER MINIO_ROOT_PASSWORD \
        S3_PROTOCOL_ACCESS_KEY_ID S3_PROTOCOL_ACCESS_KEY_SECRET
    do
        _gv="$(_from_genout "${_sk}")"
        if [ -n "${_gv}" ]; then
            _maybe_set "${_sk}" "${_gv}"
        else
            SKIP_LIST="${SKIP_LIST} ${_sk}(no-output)"
        fi
        _gv=""
    done
    GENOUT=""
else
    echo "WARNING: ${GENKEYS} not found; Supabase keys NOT generated." >&2
    echo "         Generate them yourself and fill the SELF-HOSTED SUPABASE section." >&2
fi

# --- summary (names only) ----------------------------------------------------
echo ""
echo "Secrets written into secrets.env (values not shown):"
for _v in ${SET_LIST}; do echo "  + ${_v}"; done
[ -z "${SET_LIST}" ] && echo "  (none — all were already set)"

echo ""
echo "Left untouched (already set, or you must supply):"
echo "  Provider/hosted (you must fill): RAGFLOW_LLM_API_KEY OPENAI_API_KEY SUPABASE_URL SUPABASE_ANON_KEY"
echo "  Per-user token: SUPABASE_USER_JWT — not stored here; mint via 'python scripts/supabase_login.py'"
for _v in ${SKIP_LIST}; do echo "  . ${_v} (already set)"; done

echo ""
echo "Next:"
echo "  1. Fill the provider/hosted placeholders in secrets.env."
echo "  2. source scripts/secrets.sh   # exports + renders RAGFlow local config"
